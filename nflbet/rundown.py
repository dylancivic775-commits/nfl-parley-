"""On-demand betting rundown, for fun. Nothing here runs on a schedule, posts anywhere or records paper bets.

    python -m nflbet.cli rundown                 # today's remaining games (ET), capped at 60 credits
    python -m nflbet.cli rundown --game BAL      # one game (team abbreviation or name)
    python -m nflbet.cli rundown --dry-run       # show the plan and credit cost only (1 credit for the schedule)
    python -m nflbet.cli grade-picks             # grade saved leans from nflverse (0 credits)

Per game (MoneyLine single-game endpoints): lines 3 + props 4 + both injury reports 2 + line history 1 = 10
credits. Over the cap, the biggest games are kept: prime time first, then late afternoon, then the rest.

The card is the data half. News, weather and analyst takes come from a web search done when the rundown is
asked for, cited with dates. The model is one input, labelled as such: it has no proven edge.

Drops: any player Out, Doubtful or Questionable (or IR, Suspended, NFI, PUP, Day-to-Day, Unknown) on MoneyLine's
team injury report (unofficial); anything that depends on an unconfirmed starting QB (no passing line posted,
or two QBs priced). A QB change (confirmed, different from last week) is not a drop but is shown as a risk.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

from . import odds as O
from .decision import lineup_gate as LG
from .decision import market_gap as MG
from .decision.engine import norm_name
from .teams import ABBR_TO_FULL, to_abbr

CREDITS_PER_GAME = 10          # 3 lines + 4 props + 2 injury reports + 1 line history
SCHEDULE_CREDITS = 1           # /events lookup
DEFAULT_CAP = 60
BOOKS = ("fanduel", "draftkings")
BOOK_NAMES = {"fanduel": "FanDuel", "draftkings": "DraftKings"}
DROP_STATUS = LG.BLOCK_STATUS
MAX_LEANS = 5
PICKS_FILE = Path("picks/rundown_picks.csv")
PICK_COLS = ["date", "game", "kickoff", "event_id", "game_id", "label", "market", "player", "side", "point",
             "book", "price", "take_at", "tag"]


def _et(ts) -> str:
    return pd.Timestamp(ts).tz_convert("America/New_York").strftime("%a %-I:%M %p ET")


# ------------------------------------------------------------------------------------------------- plan --

def size_rank(kickoff: pd.Timestamp) -> int:
    """Bigger games first: prime time (7 PM ET or later), then late afternoon (4-6 PM), then the rest."""
    h = pd.Timestamp(kickoff).tz_convert("America/New_York").hour
    return 0 if h >= 19 else 1 if h >= 16 else 2


def plan(events: List[dict], now: pd.Timestamp, game: str = "", cap: int = DEFAULT_CAP) -> dict:
    """Choose games and the credit cost. ``events``: MoneyLine /events rows (eventId, startTime, team names)."""
    ev = []
    for e in events:
        ko = pd.Timestamp(e["startTime"])
        ko = ko.tz_localize("UTC") if ko.tzinfo is None else ko
        if ko <= now:
            continue
        home, away = to_abbr(e.get("homeTeamName")), to_abbr(e.get("awayTeamName"))
        ev.append({**e, "kickoff": ko, "home": home, "away": away, "label": f"{away} @ {home}"})
    if game:
        g = game.strip()
        ab = to_abbr(g) or g.upper()
        ev = [e for e in ev if ab in (e["home"], e["away"]) or any(
              len(g) >= 3 and g.lower() in (e.get(k) or "").lower() for k in ("homeTeamName", "awayTeamName"))]
        ev = sorted(ev, key=lambda e: e["kickoff"])[:1]
    else:
        today = now.tz_convert("America/New_York").date()
        ev = [e for e in ev if e["kickoff"].tz_convert("America/New_York").date() == today]
    ev.sort(key=lambda e: (size_rank(e["kickoff"]), e["kickoff"]))
    room = max((cap - SCHEDULE_CREDITS) // CREDITS_PER_GAME, 0)
    keep, skip = ev[:room], ev[room:]
    keep.sort(key=lambda e: e["kickoff"])
    return {"games": keep, "skipped": skip, "credits": SCHEDULE_CREDITS + CREDITS_PER_GAME * len(keep), "cap": cap}


# ------------------------------------------------------------------------------------------------ leans --

@dataclass
class Lean:
    label: str
    market: str
    player: str
    side: str
    point: Optional[float]
    book: str
    price: float
    take_at: Optional[float]
    model_p: float
    market_p: float
    move: Optional[float]                     # consensus no-vig change since open, toward this side (+)
    support: List[str] = field(default_factory=list)
    risks: List[str] = field(default_factory=list)
    tag: str = "opinion, no proven edge"


def best_price(offers: pd.DataFrame, market: str, player: str, side: str, point) -> tuple:
    x = offers[offers["book"].isin(BOOKS) & (offers["market"] == market) & (offers["outcome"] == side)
               & (offers["player"].fillna("") == (player or ""))]
    if point is not None:
        x = x[(x["point"].astype(float) - float(point)).abs() < 1e-9]
    if x.empty:
        return None, None
    r = x.loc[x["price_american"].map(O.american_to_decimal).idxmax()]
    return r["book"], float(r["price_american"])


def take_at(model_p: float, market_p: float, min_ev: float = 0.02) -> Optional[float]:
    """Worst price still worth it if the model and the market count equally (the model gets no extra weight)."""
    final = 0.5 * model_p + 0.5 * market_p
    d = O.min_acceptable_decimal(final, 0.0, min_ev)
    return O.decimal_to_american(d) if d and d > 1 else None


def status_drop(gate: LG.LineupGate, event_id: str, game_id: str, player: str, teams: List[str]) -> Optional[str]:
    """Reason to drop (player O/D/Q, unconfirmed QB, no injury report), or None."""
    if player:
        t = gate.player_team(player, event_id, game_id)
        if t is None:
            return f"{player}: team unknown"
        teams = [t]
    for team in teams:
        rep, _ = gate.injury_report(team)
        if rep is None:
            return f"{team}: no injury report"
        if player:
            hit = rep[rep["nm"] == norm_name(player)]
            if len(hit) and str(hit.iloc[-1]["status"]).lower() in DROP_STATUS:
                return f"{player} {hit.iloc[-1]['status']}"
        qbs, _ = gate.starter(team, event_id)
        if len(qbs) != 1:
            return f"{team} starting QB unconfirmed"
        hit = rep[rep["nm"] == norm_name(qbs[0])]
        if len(hit) and str(hit.iloc[-1]["status"]).lower() in DROP_STATUS:
            return f"{team} QB {qbs[0]} {hit.iloc[-1]['status']}"
    return None


def qb_change(gate: LG.LineupGate, event_id: str, teams: List[str]) -> List[str]:
    out = []
    for team in teams:
        qbs, _ = gate.starter(team, event_id)
        last, wk = gate.last_week_qb(team)
        if len(qbs) == 1 and last and norm_name(last) != norm_name(qbs[0]):
            out.append(f"{team} QB change: {last} ({wk}) -> {qbs[0]}; the model's history is from other QBs")
    return out


def move_toward(history: pd.DataFrame, market: str, player: str, side: str, point) -> Optional[float]:
    """Consensus no-vig P(side) now minus at open, from MoneyLine odds-history (same line), or None."""
    if history is None or history.empty:
        return None
    h = history.copy()
    oc = side.title() if side in ("over", "under") else None
    if "alternate" in h:
        h = h[h["alternate"] == 0]
    x = h[(h["market"] == market) & (h["player"].fillna("").map(norm_name) == norm_name(player or ""))]
    if oc:
        x = x[x["outcome"] == oc]
    if point is not None and "point" in x:
        x = x[(x["point"].astype(float) - float(point)).abs() < 1e-9]
    x = x.dropna(subset=["fair_prob"]).sort_values("snapshot_ts")
    if len(x) < 2:
        return None
    return float(x.iloc[-1]["fair_prob"] - x.iloc[0]["fair_prob"])


def build_leans(cands, offers, gate, history, matchup_teams, event_id, game_id, recent: Dict[str, str]):
    """Model leans inside the 12-pt gate -> (kept leans ranked, pass list [(label, reason)])."""
    keep, passed = [], []
    risks_qb = qb_change(gate, event_id, matchup_teams)
    for c in cands:
        if c.event_id != event_id or c.model_prob is None or c.market_prob is None:
            continue
        gap = c.model_prob - c.market_prob
        if gap <= 0 or gap > 0.12:
            continue
        prop = c.market.startswith("player_")
        why = status_drop(gate, event_id, game_id, c.player if prop else "", matchup_teams)
        if why:
            passed.append((c.label, why)); continue
        book, price = best_price(offers, c.market, c.player if prop else "", c.selection, c.point)
        if book is None:
            passed.append((c.label, "no FanDuel/DraftKings price")); continue
        ta = take_at(c.model_prob, c.market_prob)
        if ta is None or O.american_to_decimal(price) < O.american_to_decimal(ta):
            passed.append((c.label, f"best price {price:+.0f} worse than take-it-at {ta:+.0f}" if ta else "no playable price"))
            continue
        mv = move_toward(history, c.market, c.player if prop else "", c.selection, c.point) if prop else None
        ln = Lean(c.label, c.market, c.player or "", c.selection, c.point, book, price, ta, c.model_prob, c.market_prob, mv)
        ln.support.append(f"model {c.model_prob:.0%} vs market {c.market_prob:.0%} (model = one input, no proven edge)")
        if mv is not None and mv > 0.005:
            ln.support.append(f"line moved this way since open (+{mv * 100:.1f} pts)")
        elif mv is not None and mv < -0.005:
            ln.risks.append(f"line moved against since open ({mv * 100:.1f} pts)")
        if prop and recent.get(norm_name(c.player)):
            ln.support.append(recent[norm_name(c.player)])
        team = gate.player_team(c.player, event_id, game_id) if prop else None
        ln.risks += [r for r in risks_qb if not prop or r.startswith(str(team))]
        ln.risks.append("market fair price says this is a small negative bet; the lean rests on the model")
        keep.append(ln)
    keep.sort(key=lambda l: (-(len(l.support)), -(l.model_p - l.market_p)))
    return keep[:MAX_LEANS], passed + [(l.label, "outside the top 5") for l in keep[MAX_LEANS:]]


def gap_bets(offers, cfg, now, gate, matchup_teams, event_id, game_id):
    out, passed = [], []
    for f in MG.find(offers, cfg, now):
        if f.app not in BOOKS:
            continue
        prop = f.market.startswith("player_")
        why = status_drop(gate, event_id, game_id, f.player if prop else "", matchup_teams)
        if why:
            passed.append((f.label, why)); continue
        out.append(f)
    return out, passed


# ------------------------------------------------------------------------------------------------- card --

def card(g: dict, gate, offers, flags, leans, passed, history, cfg) -> str:
    teams = [g["away"], g["home"]]
    L = [f"=== {g['label']} - {_et(g['kickoff'])} ==="]
    inj_lines = []
    for t in teams:
        rep, at = gate.injury_report(t)
        if rep is None:
            inj_lines.append(f"{t}: no injury report")
            continue
        out = [f"{r.player} {r.status}" for r in rep.itertuples() if r.player != "__report__"
               and str(r.status).lower() in ("out", "doubtful", "questionable")]
        inj_lines.append(f"{t} (MoneyLine injury report, unofficial, {_et(at)}): " + (", ".join(out) or "no one Out/D/Q"))
        qbs, qat = gate.starter(t, g["eventId"])
        last, wk = gate.last_week_qb(t)
        if len(qbs) == 1:
            ch = f"; last week {last}" + (" (CHANGE)" if last and norm_name(last) != norm_name(qbs[0]) else "") if last else ""
            inj_lines.append(f"{t} QB {qbs[0]} confirmed by books' passing lines ({_et(qat)}){ch}")
        else:
            inj_lines.append(f"{t} QB UNCONFIRMED" + (f" (lines for {', '.join(qbs)})" if qbs else ""))
    L += ["NEWS/STATUS:"] + [f"  {x}" for x in inj_lines]
    L.append("MARKET:")
    for mk in ("spread", "total", "moneyline"):
        x = offers[offers["book"].isin(BOOKS) & (offers["market"] == mk)]
        if x.empty:
            continue
        side = "home" if mk != "total" else "over"
        r = x[x["outcome"] == side]
        if r.empty:
            continue
        r = r.iloc[0]
        pt = "" if pd.isna(r["point"]) else f" {r['point']:+g}" if mk == "spread" else f" {r['point']:g}"
        what = f"{g['home']}{pt}" if mk != "total" else f"total{pt}"
        mv = ""
        if history is not None and len(history):
            oc = "Over" if mk == "total" else ABBR_TO_FULL.get(g["home"], "")
            h = history[(history["market"] == mk) & (history["outcome"] == oc) & (history["alternate"] == 0)]
            h = h.dropna(subset=["fair_prob"]).sort_values("snapshot_ts")
            if len(h) >= 2:
                a, b = h.iloc[0], h.iloc[-1]
                pa = "" if pd.isna(a["point"]) else f"{a['point']:g}"
                pb = "" if pd.isna(b["point"]) else f"{b['point']:g}"
                mv = f" | open {pa} {a['fair_prob']:.0%} -> now {pb} {b['fair_prob']:.0%}"
        L.append(f"  {mk}: {what} {BOOK_NAMES.get(r['book'], r['book'])} {r['price_american']:+.0f}{mv}")
    L.append("PRICE-GAP BETS:")
    fees, me = cfg["market_gap"].get("fees", {}), cfg["market_gap"]["min_edge_pp"]
    L += [f"  {MG.alert_line(f, me, fees)} | price-gap" for f in flags] or ["  none (no FanDuel/DraftKings price 2+ pts better than fair)"]
    L.append(f"LEANS (up to {MAX_LEANS}):")
    if not leans:
        L.append("  none qualify")
    for i, l in enumerate(leans, 1):
        pt = f" {l.point:g}" if l.point is not None else ""
        L.append(f"  {i}. {l.label} | best {BOOK_NAMES[l.book]} {l.price:+.0f} | take it at {l.take_at:+.0f} or better | {l.tag}")
        L.append(f"     support: {'; '.join(l.support)}")
        L.append(f"     could go wrong: {'; '.join(l.risks)}")
    L.append("PASS LIST:")
    L += [f"  {lab}: {why}" for lab, why in passed[:15]] or ["  none"]
    if len(passed) > 15:
        L.append(f"  ... and {len(passed) - 15} more")
    L.append("Flat small stakes, singles only, no parlays.")
    return "\n".join(L)


# ------------------------------------------------------------------------------------------- pick file --

def save_picks(leans_by_game: List[tuple], flags_by_game: List[tuple], now: pd.Timestamp,
               path: Optional[Path] = None) -> int:
    path = Path(path or PICKS_FILE)                  # resolved at call time
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    n = 0
    with open(path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=PICK_COLS)
        if new:
            w.writeheader()
        date = now.tz_convert("America/New_York").strftime("%Y-%m-%d")
        for g, flags in flags_by_game:
            for f in flags:
                w.writerow({"date": date, "game": g["label"], "kickoff": str(g["kickoff"]), "event_id": g["eventId"],
                            "game_id": f.game_id, "label": f.label, "market": f.market, "player": f.player,
                            "side": f.selection, "point": f.point, "book": f.app, "price": f.price_american,
                            "take_at": MG.min_price(f.app, f.fair_prob, 0.02, {}), "tag": "price-gap"}); n += 1
        for g, game_id, leans in leans_by_game:
            for l in leans:
                w.writerow({"date": date, "game": g["label"], "kickoff": str(g["kickoff"]), "event_id": g["eventId"],
                            "game_id": game_id, "label": l.label, "market": l.market, "player": l.player, "side": l.side,
                            "point": l.point, "book": l.book, "price": l.price, "take_at": l.take_at, "tag": l.tag}); n += 1
    return n


def grade_picks(picks: pd.DataFrame, games: pd.DataFrame, stats: Optional[pd.DataFrame],
                snaps: Optional[pd.DataFrame]) -> pd.DataFrame:
    """win / loss / push / void (did not play) / pending, and profit at 1 unit per pick."""
    from .paper import grade_leg
    played = set()
    if snaps is not None and len(snaps):
        s = snaps[snaps["offense_snaps"].fillna(0) > 0]
        played = set(zip(s["game_id"], s["player"].map(norm_name)))
    res, prof = [], []
    for r in picks.itertuples():
        point = None if pd.isna(r.point) or r.point == "" else float(r.point)
        leg = {"game_id": r.game_id, "market": r.market, "selection": r.side, "point": point,
               "player": "" if pd.isna(r.player) else r.player}
        g = grade_leg(leg, games, stats)
        if g == "review":
            g = O.grade_line(0.0, point, r.side) if (r.game_id, norm_name(leg["player"])) in played else "void"
        g = g or "pending"
        res.append(g)
        dec = O.american_to_decimal(float(r.price))
        prof.append(dec - 1 if g == O.WIN else -1.0 if g == O.LOSS else 0.0)
    return picks.assign(result=res, profit=prof)


def record_text(graded: pd.DataFrame) -> str:
    if graded.empty:
        return "No saved picks yet."
    done = graded[graded["result"].isin([O.WIN, O.LOSS, O.PUSH])]
    w, l, p = (done["result"] == O.WIN).sum(), (done["result"] == O.LOSS).sum(), (done["result"] == O.PUSH).sum()
    L = [f"Record {w}-{l}-{p}, {done['profit'].sum():+.2f} units at 1 unit each "
         f"({(graded['result'] == 'pending').sum()} pending, {(graded['result'] == 'void').sum()} void)"]
    for tag, x in done.groupby("tag"):
        L.append(f"  {tag}: {(x['result'] == O.WIN).sum()}-{(x['result'] == O.LOSS).sum()}, {x['profit'].sum():+.2f} u")
    for r in graded.itertuples():
        L.append(f"  {r.date} {r.label} ({r.game}) {BOOK_NAMES.get(r.book, r.book)} {float(r.price):+.0f}: {r.result}")
    return "\n".join(L)
