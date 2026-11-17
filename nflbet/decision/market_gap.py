"""Market-only strategy (no model): flag lines where one of the user's apps pays more than the consensus fair.

fair      consensus no-vig P(side): each sportsbook quoting BOTH sides of the exact line -> odds-ratio no-vig,
          averaged with one vote per book. Exchanges, prediction markets and DFS never set the fair price
          (MoneyLine eligibility). Needs >= fair_min_books books.
app price the app's price for that side, made fee-inclusive:
            per_contract (Polymarket):  effective implied = P + rate * P * (1 - P)
            none (FanDuel, DraftKings, Novig): effective implied = 1 / decimal
edge      fair - effective implied (probability points). Flag when edge >= min_edge_pp.

Same freshness and kickoff rules as the slate: a flag needs a price seen <= odds_max_age_minutes ago (provider
poll time) for a game that has not started. Flags are paper-tracked as their own strategy and never placed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from .. import odds as O

STRATEGY_VERSION = "market-gap-v1"


@dataclass
class GapFlag:
    event_id: str
    game_id: str
    commence_time: str
    matchup: str
    market: str
    selection: str
    player: str
    point: Optional[float]
    app: str
    app_name: str
    price_american: float
    effective_implied: float
    fair_prob: float
    fair_books: int
    edge_pp: float
    price_seen_at: str
    label: str = ""
    others: List[str] = field(default_factory=list)   # other apps' prices for the same side
    size_available: Optional[float] = None             # exchanges: dollars at the price, when reported
    is_exchange: bool = False


def effective_implied(book: str, american: float, fees: Dict[str, dict]) -> float:
    p = 1.0 / O.american_to_decimal(american)
    f = fees.get(book, {"type": "none"})
    if f.get("type") == "per_contract":
        return p + float(f["rate"]) * p * (1 - p)
    if f.get("type") == "commission_on_winnings":
        d = O.american_to_decimal(american)
        return 1.0 / (1 + (d - 1) * (1 - float(f["rate"])))
    return p


def _size(r) -> Optional[float]:
    v = getattr(r, "size_available", None)
    return None if v is None or pd.isna(v) else float(v)


def _other(sel: str) -> str:
    return {"home": "away", "away": "home", "over": "under", "under": "over"}[sel]


def find(offers: pd.DataFrame, cfg: dict, now: pd.Timestamp, games: Optional[pd.DataFrame] = None) -> List[GapFlag]:
    mg = cfg["market_gap"]
    apps, fees = set(mg["apps"]), mg.get("fees", {})
    non_fair = set(mg.get("non_fair_books", []))
    max_age = cfg["data"]["odds_max_age_minutes"]
    if offers.empty:
        return []
    o = offers.copy()
    o = o[o["price_american"].abs() < 5000]                           # exchange placeholders (+-9900) are not prices
    seen = pd.to_datetime(o["ingested_at"], utc=True)
    if "provider_fetched_at" in o:
        pf = pd.to_datetime(o["provider_fetched_at"], utc=True, errors="coerce")
        seen = pd.concat([seen, pf.fillna(seen)], axis=1).min(axis=1)
    o["seen"] = seen
    o = o[(now - o["seen"]).dt.total_seconds() / 60 <= max_age]
    o = o[pd.to_datetime(o["commence_time"], utc=True) > now]
    o["pt"] = o["point"].astype(float).fillna(np.nan)
    flags: List[GapFlag] = []
    # line key: spreads pair +x with -x, so key on |point| for spreads
    o["line"] = np.where(o["market"] == "spread", o["pt"].abs(), o["pt"])
    gk = ["event_id", "market", "player", "line"]
    for _, grp in o.groupby(gk, dropna=False):
        # consensus fair per side from sportsbooks quoting both sides
        fair_by_side: Dict[str, List[float]] = {}
        for book, b in grp.groupby("book"):
            if book in non_fair or b["outcome"].nunique() < 2:
                continue
            sides = b.drop_duplicates("outcome").set_index("outcome")
            pair = [s for s in ("home", "away", "over", "under") if s in sides.index]
            if len(pair) != 2:
                continue
            try:
                ps = O.novig([O.american_to_decimal(sides.loc[s, "price_american"]) for s in pair], mg["fair_method"])
            except O.OddsError:
                continue
            for s, p in zip(pair, ps):
                fair_by_side.setdefault(s, []).append(p)
        for side, plist in fair_by_side.items():
            if len(plist) < mg["fair_min_books"]:
                continue
            fair = float(np.mean(plist))
            mine = grp[(grp["outcome"] == side) & grp["book"].isin(apps)]
            exch = set(mg.get("exchange_apps", []))
            min_size = float(mg.get("min_exchange_size", 0))
            if "size_available" in mine:          # an exchange reporting too little size at the price is not bettable
                too_small = mine["book"].isin(exch) & mine["size_available"].notna() & (mine["size_available"] < min_size)
                mine = mine[~too_small]
            best = None
            prices = []
            for r in mine.itertuples():
                eff = effective_implied(r.book, r.price_american, fees)
                prices.append((r.book, r.price_american, eff))
                if best is None or eff < best[2]:
                    best = (r.book, r.price_american, eff, r)
            if best is None:
                continue
            edge = fair - best[2]
            if edge < mg["min_edge_pp"]:
                continue
            r = best[3]
            names = mg.get("app_names", {})
            flags.append(GapFlag(r.event_id, r.game_id, r.commence_time, f"{r.away_team} @ {r.home_team}", r.market, side,
                                 r.player or "", None if pd.isna(r.point) else float(r.point), best[0],
                                 names.get(best[0], best[0]), float(best[1]), float(best[2]), fair, len(plist), float(edge),
                                 str(r.ingested_at),
                                 others=[f"{names.get(b, b)} {a:+.0f}" for b, a, _ in sorted(prices, key=lambda x: x[2]) if b != best[0]],
                                 size_available=_size(r), is_exchange=best[0] in exch))
    for f in flags:
        f.label = label(f)
    flags.sort(key=lambda f: -f.edge_pp)
    return flags


def label(f: GapFlag) -> str:
    if f.market == "moneyline":
        return f"{_team(f, f.selection)} ML"
    if f.market == "spread":
        return f"{_team(f, f.selection)} {f.point:+g}"
    if f.market == "total":
        return f"{f.selection.title()} {f.point:g}"
    stat = f.market.replace("player_", "").replace("_", " ").replace("reception yds", "receiving yds")
    return f"{f.player} {f.selection.title()} {f.point:g} {stat}"


def _team(f: GapFlag, sel: str) -> str:
    away, home = [t.strip() for t in f.matchup.split("@")]
    return home if sel == "home" else away


def record(store, flags: List[GapFlag], now: pd.Timestamp, is_demo: bool = False) -> int:
    """Paper-track each new flag once per line-side (1 unit, notes 'strategy:market-gap')."""
    import json
    held = set()
    for legs in store.df("SELECT legs FROM paper_bets WHERE notes LIKE 'strategy:market-gap%'")["legs"]:
        l = json.loads(legs)[0]
        held.add((l["event_id"], l["market"], l["selection"], l.get("player") or "", l.get("point")))
    n = 0
    for f in flags:
        key = (f.event_id, f.market, f.selection, f.player, f.point)
        if key in held:
            continue
        leg = {"game_id": f.game_id, "event_id": f.event_id, "market": f.market, "selection": f.selection,
               "player": f.player, "point": f.point, "price_american": f.price_american, "label": f.label,
               "final_prob": f.fair_prob, "model_push": 0.0, "app": f.app}
        store.insert("paper_bets", {
            "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "model_version": STRATEGY_VERSION, "is_demo": int(is_demo),
            "kind": "single", "game_id": f.game_id, "commence_time": f.commence_time,
            "description": f"{f.label} ({f.matchup}) @ {f.app_name}", "legs": json.dumps([leg]), "book": f.app,
            "price_american": f.price_american, "stake": 1.0, "final_prob": f.fair_prob,
            "ev": f.fair_prob / f.effective_implied - 1, "notes": f"strategy:market-gap edge={f.edge_pp:.4f} fair_books={f.fair_books}"})
        held.add(key)
        n += 1
    return n


STAT_NAMES = {"player_receptions": "receptions", "player_reception_yds": "receiving yds",
              "player_rush_yds": "rushing yds", "player_pass_yds": "passing yds", "player_pass_tds": "passing TDs"}


def min_price(app: str, fair: float, min_edge: float, fees: Dict[str, dict]) -> Optional[float]:
    """Worst American price at this app that still clears the edge rule (fee-inclusive)."""
    target = fair - min_edge                         # maximum effective implied probability
    if not 0 < target < 1:
        return None
    f = fees.get(app, {"type": "none"})
    if f.get("type") == "per_contract":              # p + r p (1-p) = target  ->  solve for p
        r = float(f["rate"])
        p = ((1 + r) - ((1 + r) ** 2 - 4 * r * target) ** 0.5) / (2 * r)
    elif f.get("type") == "commission_on_winnings":
        r = float(f["rate"])
        d_eff = 1 / target
        p = 1 / (1 + (d_eff - 1) / (1 - r))
    else:
        p = target
    return O.decimal_to_american(1 / p)


def _am(x: float) -> str:
    return f"{x:+.0f}"


def describe(f: GapFlag):
    """(who, prop, side, line) as shown in alerts."""
    away, home = [t.strip() for t in f.matchup.split("@")]
    if f.market.startswith("player_"):
        who, prop, side, line = f.player, STAT_NAMES.get(f.market, f.market), f.selection.title(), f"{f.point:g}"
    elif f.market == "total":
        who, prop, side, line = f.matchup, "total", f.selection.title(), f"{f.point:g}"
    elif f.market == "spread":
        team = home if f.selection == "home" else away
        who, prop, side, line = team, "spread", "cover", f"{f.point:+g}"
    else:
        team = home if f.selection == "home" else away
        who, prop, side, line = team, "moneyline", "win", "ML"
    return who, prop, side, line


def alert_line(f: GapFlag, min_edge: float, fees: Dict[str, dict]) -> str:
    """BET [APP]: player, prop, side, line @ price | take it at [min] or better | fair [x], edge +[y] pts | game + kickoff"""
    who, prop, side, line = describe(f)
    mp = min_price(f.app, f.fair_prob, min_edge, fees)
    fair_am = O.decimal_to_american(1 / f.fair_prob)
    kick = pd.Timestamp(f.commence_time).tz_convert("America/New_York").strftime("%a %-I:%M %p ET")
    size = ""
    if f.is_exchange:
        size = f" | size ${f.size_available:,.0f}" if f.size_available is not None else " | size unknown"
    return (f"BET {f.app_name}: {who}, {prop}, {side}, {line} @ {_am(f.price_american)} | "
            f"take it at {_am(mp) if mp is not None else 'n/a'} or better | fair {_am(fair_am)}, edge +{f.edge_pp*100:.1f} pts | "
            f"{f.matchup} {kick}{size}")


def alert_lines(flags: List[GapFlag], now: pd.Timestamp, min_edge: float, fees: Optional[Dict[str, dict]] = None) -> List[str]:
    """One line per bet, nothing else."""
    return [alert_line(f, min_edge, fees or {}) for f in flags[:25]]
