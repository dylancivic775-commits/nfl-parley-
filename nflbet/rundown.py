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
from .decision.blockers import (HARD_BLOCKERS, PLAYER_LEVEL, blocked_lines, blocked_players,  # noqa: F401
                               engine_blockers, line_key as _line_key, screen_flags)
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
             "book", "price", "take_at", "tag", "support"]
# Engine hard blockers (HARD_BLOCKERS etc.) live in decision/blockers.py: one rule for the card, the
# prediction log and the workflow's Discord alerts.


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
    tier: str = ""                            # strong / moderate / weak support
    tier_why: str = ""
    analysts: List[str] = field(default_factory=list)   # "Source (date)" agreeing with this bet
    raw_ev: Optional[float] = None            # model_p * decimal(best price) - 1
    blended_ev: Optional[float] = None        # (0.5 model + 0.5 market) at the best price (the take_at() blend)
    market_ev: Optional[float] = None         # consensus no-vig market_p at the best price
    qual: str = "not computed"                # production qualification verdict (qual-v3), see attach_qualification


# ---------------------------------------------------------------------------------------------- analysts --
# Analyst picks come from a web search done when the rundown is asked for (0 credits). They are passed in as a
# CSV: game, market, player, side, point, source, date, url, recycled. Only this week's pages count.

MARKET_ALIASES = {"receptions": "player_receptions", "receiving yards": "player_reception_yds",
                  "rec yds": "player_reception_yds", "rushing yards": "player_rush_yds", "rush yds": "player_rush_yds",
                  "passing yards": "player_pass_yds", "pass yds": "player_pass_yds", "passing tds": "player_pass_tds",
                  "pass tds": "player_pass_tds", "ml": "moneyline"}
ANALYST_NOTE = ("Agreement between analysts is not an edge: it shows what is popular, and popular sides are often "
                "already priced in.")


def load_analysts(path, now: pd.Timestamp, max_age_days: int = 7) -> tuple:
    """(usable picks, number ignored as old / undated / recycled)."""
    df = pd.read_csv(path, dtype=str).fillna("")
    if df.empty:
        return df, 0
    df["dt"] = pd.to_datetime(df["date"], utc=True, errors="coerce")
    rec = df.get("recycled", pd.Series("", index=df.index)).str.lower().isin(["1", "true", "yes", "y"])
    ok = df["dt"].notna() & (df["dt"] >= now - pd.Timedelta(days=max_age_days)) & \
        (df["dt"] <= now + pd.Timedelta(days=1)) & ~rec
    d = df[ok].copy()
    d["market"] = d["market"].str.strip().str.lower().map(lambda m: MARKET_ALIASES.get(m, m))
    d["side"] = d["side"].str.strip()
    d["pt"] = pd.to_numeric(d.get("point", ""), errors="coerce")
    d["nm"] = d["player"].map(norm_name)
    return d, int((~ok).sum())


def _norm_side(side: str, home: str, away: str) -> str:
    s = side.strip().lower()
    if s in ("over", "under", "home", "away"):
        return s
    ab = to_abbr(side.strip()) or side.strip().upper()
    return "home" if ab == home else "away" if ab == away else s


def analysts_for_game(d: pd.DataFrame, g: dict) -> pd.DataFrame:
    """This game's analyst picks, one row per distinct pick with its sources."""
    if d is None or d.empty:
        return pd.DataFrame()
    teams = {g["home"], g["away"]}
    def in_game(x):
        return any((to_abbr(t.strip()) or t.strip().upper()) in teams for t in str(x).replace("@", ",").replace(" vs ", ",").split(","))
    x = d[d["game"].map(in_game)].copy()
    if x.empty:
        return x
    x["side_n"] = x["side"].map(lambda s: _norm_side(s, g["home"], g["away"]))
    rows = []
    for (mk, nm, side, pt), grp in x.groupby(["market", "nm", "side_n", x["pt"].fillna(-999)], dropna=False):
        srcs = grp.drop_duplicates("source")
        rows.append({"market": mk, "nm": nm, "player": grp["player"].iloc[0], "side": side,
                     "point": None if pt == -999 else float(pt), "n": len(srcs),
                     "sources": [f"{r.source} ({pd.Timestamp(r.date).strftime('%b %-d')})" for r in srcs.itertuples()]})
    return pd.DataFrame(rows).sort_values("n", ascending=False)


def analysts_matching(av: pd.DataFrame, market: str, player: str, side: str, point) -> List[str]:
    if av is None or av.empty:
        return []
    x = av[(av["market"] == market) & (av["nm"] == norm_name(player or "")) & (av["side"] == side)]
    # same selection AND an explicit matching line: a pick with no line never counts as agreement with a line
    if point is None or pd.isna(point):
        x = x[x["point"].isna()]
    else:
        x = x[x["point"].notna() & (x["point"].astype(float) - float(point)).abs().lt(1e-9)]
    return sorted({s for lst in x["sources"] for s in lst})


def analyst_lines(av: pd.DataFrame, ignored: int, checked: bool) -> List[str]:
    if not checked:
        return ["  not checked (no analyst picks were gathered for this rundown)"]
    L = []
    if av is None or av.empty:
        L.append("  no picks found from this week's credible sources")
    else:
        for r in av.itertuples():
            what = " ".join(x for x in (r.player, r.market.replace("player_", "").replace("_", " "), r.side,
                                        "" if r.point is None or pd.isna(r.point) else f"{r.point:g}") if x)
            tag = f"{r.n} sources agree" if r.n >= 2 else "single source"
            L.append(f"  {what}: {tag} - {', '.join(r.sources)}")
    if ignored:
        L.append(f"  ({ignored} old-season, undated or recycled item(s) ignored)")
    L.append(f"  Note: {ANALYST_NOTE}")
    return L


def classify(l: "Lean", price_ok: bool) -> None:
    """strong / moderate / weak support. Weak is never presented as value."""
    moved = l.move is not None and l.move > 0.005
    agree = len(l.analysts) >= 2
    model = l.model_p is not None and l.market_p is not None and l.model_p > l.market_p
    have = [w for w, ok in (("price at or better than take-it-at", price_ok), ("line moved this way", moved),
                            (f"{len(l.analysts)} analysts agree", agree), ("model leans this way", model)) if ok]
    miss = [w for w, ok in (("price worse than take-it-at", not price_ok), ("no line move this way", not moved),
                            ("fewer than 2 analysts agree", not agree)) if ok]
    if price_ok and moved and agree:
        l.tier = "strong support"
    elif price_ok and (moved or agree):
        l.tier = "moderate support"
    else:
        l.tier = "weak support"
    l.tier_why = "has: " + (", ".join(have) or "nothing") + ("; lacks: " + ", ".join(miss) if miss else "")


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


def ev_breakdown(model_p: float, market_p: float, price_american: float) -> tuple:
    """(raw-model EV, blended EV, market EV) at one price. Blend = 0.5 model + 0.5 market, as in take_at()."""
    dec = O.american_to_decimal(price_american)
    return model_p * dec - 1, (0.5 * model_p + 0.5 * market_p) * dec - 1, market_p * dec - 1


def attach_qualification(leans: List["Lean"], rows: List[dict], max_age_min: float) -> None:
    """Set each lean's production qualification verdict from the champion's prediction-log rows (qual-v3).
    Only player props are evaluated by the rule; anything without a row says so rather than guessing."""
    from . import predlog as PL
    champ = {v for v, s in PL.load_versions().items() if s.get("role") == "champion" and not s.get("retired")}
    for l in leans:
        if not l.market.startswith("player_"):
            l.qual = f"not evaluated ({PL.QUAL_RULE} covers player props only)"
            continue
        r = next((r for r in rows if r["version"] in champ and r["market"] == l.market and r["player"] == l.player
                  and r["side"] == l.side and l.point is not None and abs(float(r["point"]) - float(l.point)) < 1e-9
                  and r["best_book"] == l.book and abs(float(r["best_price"]) - float(l.price)) < 1e-9), None)
        if r is None:
            l.qual = f"not evaluated (no {PL.QUAL_RULE} row for this line and price)"
        elif r["qualifies"] and r["evidence"] == "clean":
            l.qual = f"QUALIFIES under {PL.QUAL_RULE} (opinion, no proven edge; not validated)"
        else:
            why = []
            if not r["model_ev"] > 0:
                why.append(f"raw-model EV {r['model_ev']:+.1%} is not positive")
            if not r["gate_ok"]:
                why.append("model and market differ by more than the 12-pt gate")
            if r["blockers"]:
                why.append(f"engine blocker: {r['blockers']}")
            if not r["status_ok"]:
                why.append(r["status_reason"] or "status check failed")
            if not r["analysts_checked"]:
                why.append("analysts not checked")
            elif not r["n_sources"]:
                why.append("no analyst source names this bet")
            if r["odds_age_min"] is None or r["odds_age_min"] > max_age_min:
                why.append("odds missing or stale")
            if r["qualifies"] and r["evidence"] != "clean":
                why.append(f"rule met but evidence class is '{r['evidence']}'")
            l.qual = f"does NOT qualify under {PL.QUAL_RULE}: " + ("; ".join(why) or "see prediction log")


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


def build_leans(cands, offers, gate, history, matchup_teams, event_id, game_id, recent: Dict[str, str],
                av: Optional[pd.DataFrame] = None):
    """Best 5 for the game, ALWAYS ranked even when support is weak, each labelled strong / moderate / weak support.
    Pool: model leans inside the 12-pt gate plus any bet 1+ analysts named. Injury and QB drops still apply, and
    so do the engine's hard blockers (STALE, STARTED, DATA, INJURY, INJURY/ROLE): analyst support never overrides them.
    Returns (best 5, pass list [(label, reason)])."""
    pool, passed = [], []
    blocked = blocked_lines(cands, event_id)
    risks_qb = qb_change(gate, event_id, matchup_teams)
    for c in cands:
        if c.event_id != event_id or c.model_prob is None or c.market_prob is None:
            continue
        prop = c.market.startswith("player_")
        named = analysts_matching(av, c.market, c.player if prop else "", c.selection, c.point)
        gap = c.model_prob - c.market_prob
        if not named and (gap <= 0 or gap > 0.12):
            continue
        blk = blocked.get(_line_key(c.event_id, c.market, c.player if prop else "", c.selection, c.point))
        if blk:
            passed.append((c.label, f"engine blocker: {blk[0]}")); continue
        why = status_drop(gate, event_id, game_id, c.player if prop else "", matchup_teams)
        if why:
            passed.append((c.label, why)); continue
        book, price = best_price(offers, c.market, c.player if prop else "", c.selection, c.point)
        if book is None:
            passed.append((c.label, "no FanDuel/DraftKings price")); continue
        ta = take_at(c.model_prob, c.market_prob)
        price_ok = ta is not None and O.american_to_decimal(price) >= O.american_to_decimal(ta)
        mv = move_toward(history, c.market, c.player if prop else "", c.selection, c.point) if prop else None
        ln = Lean(c.label, c.market, c.player or "", c.selection, c.point, book, price, ta, c.model_prob, c.market_prob, mv)
        ln.analysts = named
        ln.raw_ev, ln.blended_ev, ln.market_ev = ev_breakdown(c.model_prob, c.market_prob, price)
        ln.support.append(f"model {c.model_prob:.0%} vs market {c.market_prob:.0%} (model = one input, no proven edge)")
        if mv is not None and mv > 0.005:
            ln.support.append(f"line moved this way since open (+{mv * 100:.1f} pts)")
        elif mv is not None and mv < -0.005:
            ln.risks.append(f"line moved against since open ({mv * 100:.1f} pts)")
        if named:
            ln.support.append(("analysts: " if len(named) >= 2 else "single source: ") + ", ".join(named))
        if prop and recent.get(norm_name(c.player)):
            ln.support.append(recent[norm_name(c.player)])
        if gap <= 0:
            ln.risks.append(f"the model disagrees ({c.model_prob:.0%} vs market {c.market_prob:.0%})")
        if gap > 0.12:
            ln.risks.append(f"model and market disagree by {gap:.0%}: usually missing information, not edge")
        team = gate.player_team(c.player, event_id, game_id) if prop else None
        ln.risks += [r for r in risks_qb if not prop or r.startswith(str(team))]
        classify(ln, price_ok)
        pool.append(ln)
    order = {"strong support": 0, "moderate support": 1, "weak support": 2}
    pool.sort(key=lambda l: (order[l.tier], -len(l.analysts), -(l.move or 0), -(l.model_p - l.market_p)))
    return pool[:MAX_LEANS], passed + [(l.label, f"outside the best 5 ({l.tier})") for l in pool[MAX_LEANS:]]


def gap_bets(offers, cfg, now, gate, matchup_teams, event_id, game_id, cands):
    """Price-gap bets for the card. ``cands`` (the engine's candidates) is required: flags are screened fail-closed
    by ``decision.blockers.screen_flags`` (exact-line, player-level and game-level engine blockers; no engine
    candidate = not validated), then by the injury/QB drop. Rejections go to the pass list with their reason."""
    out, passed = [], []
    flags = [f for f in MG.find(offers, cfg, now) if f.app in BOOKS]
    ok, rejected = screen_flags(flags, cands)
    passed += [(f.label, why) for f, why in rejected]
    for f in ok:
        prop = f.market.startswith("player_")
        why = status_drop(gate, event_id, game_id, f.player if prop else "", matchup_teams)
        if why:
            passed.append((f.label, why)); continue
        out.append(f)
    return out, passed


# ------------------------------------------------------------------------------------------------- card --

def card(g: dict, gate, offers, flags, leans, passed, history, cfg, av: Optional[pd.DataFrame] = None,
         ignored: int = 0, analysts_checked: bool = False) -> str:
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
    L += ["WHAT ANALYSTS ARE SAYING (this week only):"] + analyst_lines(av, ignored, analysts_checked)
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
    L.append(f"OPINION LIST - best {MAX_LEANS} ranked (NOT qualifying bets; see QUALIFYING below; weak ones are "
             "not value):")
    if not leans:
        L.append("  none: no bet passed the injury and QB checks with a FanDuel/DraftKings price")
    elif len(leans) < MAX_LEANS:
        L.append(f"  only {len(leans)} candidate(s) passed the injury and QB checks")
    for i, l in enumerate(leans, 1):
        ta = f"take it at {l.take_at:+.0f} or better" if l.take_at is not None else "no take-it-at price"
        verdict = " - NOT value at this price" if l.tier == "weak support" else ""
        L.append(f"  {i}. [{l.tier.upper()}{verdict}] {l.label} | best {BOOK_NAMES[l.book]} {l.price:+.0f} | {ta} | {l.tag}")
        L.append(f"     why this rating: {l.tier_why}")
        if l.raw_ev is not None:
            L.append(f"     raw-model EV: {l.raw_ev:+.1%} (model {l.model_p:.1%} at {l.price:+.0f})")
            L.append(f"     blended EV (50/50 model+market): {l.blended_ev:+.1%}")
            L.append(f"     market EV (no-vig consensus {l.market_p:.1%}): {l.market_ev:+.1%}")
        L.append(f"     production qualification: {l.qual}")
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
    """Append shown picks; a pick already saved (same date, event, line, side, book and price) is not saved again."""
    path = Path(path or PICKS_FILE)                  # resolved at call time
    path.parent.mkdir(parents=True, exist_ok=True)
    date = now.tz_convert("America/New_York").strftime("%Y-%m-%d")
    key = lambda r: (str(r["date"]), str(r["event_id"]), str(r["market"]), str(r["player"] or ""), str(r["side"]),
                     "" if r["point"] in (None, "") or pd.isna(r["point"]) else f"{float(r['point']):g}",
                     str(r["book"]), f"{float(r['price']):g}")
    have = set()
    if path.exists():
        have = {key(r) for r in pd.read_csv(path, dtype=str).fillna("").to_dict("records")}
    rows = []
    for g, flags in flags_by_game:
        for f in flags:
            rows.append({"date": date, "game": g["label"], "kickoff": str(g["kickoff"]), "event_id": g["eventId"],
                         "game_id": f.game_id, "label": f.label, "market": f.market, "player": f.player,
                         "side": f.selection, "point": f.point, "book": f.app, "price": f.price_american,
                         "take_at": MG.min_price(f.app, f.fair_prob, 0.02, {}), "tag": "price-gap",
                         "support": "price-gap"})
    for g, game_id, leans in leans_by_game:
        for l in leans:
            rows.append({"date": date, "game": g["label"], "kickoff": str(g["kickoff"]), "event_id": g["eventId"],
                         "game_id": game_id, "label": l.label, "market": l.market, "player": l.player, "side": l.side,
                         "point": l.point, "book": l.book, "price": l.price, "take_at": l.take_at, "tag": l.tag,
                         "support": l.tier})
    new = [r for r in rows if key(r) not in have]
    first = not path.exists()
    with open(path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=PICK_COLS)
        if first:
            w.writeheader()
        for r in new:
            w.writerow(r)
    return len(new)


def grade_picks(picks: pd.DataFrame, games: pd.DataFrame, stats: Optional[pd.DataFrame],
                snaps: Optional[pd.DataFrame]) -> pd.DataFrame:
    """win / loss / push / void (non-participation confirmed) / pending / review, and profit at 1 unit per pick."""
    from .grading import resolve
    res, prof = [], []
    for r in picks.itertuples():
        point = None if pd.isna(r.point) or r.point == "" else float(r.point)
        leg = {"game_id": r.game_id, "market": r.market, "selection": r.side, "point": point,
               "player": "" if pd.isna(r.player) else r.player}
        g = resolve(leg, games, stats, snaps)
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
         f"({(graded['result'] == 'pending').sum()} pending, {(graded['result'] == 'review').sum()} need review, "
         f"{(graded['result'] == 'void').sum()} void)"]
    for tag, x in done.groupby("tag"):
        L.append(f"  {tag}: {(x['result'] == O.WIN).sum()}-{(x['result'] == O.LOSS).sum()}, {x['profit'].sum():+.2f} u")
    for r in graded.itertuples():
        L.append(f"  {r.date} {r.label} ({r.game}) {BOOK_NAMES.get(r.book, r.book)} {float(r.price):+.0f}: {r.result}")
    return "\n".join(L)
