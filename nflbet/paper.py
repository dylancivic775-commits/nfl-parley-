"""Paper-trading ledger: record recommendations, size them, settle them, measure closing-line value.

No bet is ever placed. ``eligible`` candidates become paper bets sized by bankroll rules. When
``paper.track_watchlist`` is on, watchlist candidates are also recorded as 1-unit SHADOW bets (excluded
from exposure) so unvalidated signals accumulate forward evidence.

CLV is recorded only when a primary-book snapshot of the same line exists within
``paper.close_window_minutes`` before kickoff; otherwise it is left empty, never estimated.
"""
from __future__ import annotations

import json
import logging
import uuid
from dataclasses import asdict
from typing import List

import pandas as pd

from . import odds as O
from .decision import bankroll as BR
from .decision.engine import Candidate, norm_name
from .storage import Store
from .timeutil import RESULT_DELAY, iso

log = logging.getLogger(__name__)


def leg_of(c: Candidate) -> dict:
    return {"game_id": c.game_id, "event_id": c.event_id, "market": c.market, "selection": c.selection,
            "player": c.player, "point": c.point, "price_american": c.price_american, "label": c.label,
            "final_prob": c.final_prob, "model_push": c.model_push}


def record(store: Store, cfg: dict, cands: List[Candidate], model_version: str, now: pd.Timestamp) -> dict:
    run_id = f"{now.strftime('%Y%m%dT%H%M')}-{uuid.uuid4().hex[:6]}"
    created = iso(now)
    open_bets = store.df("SELECT * FROM paper_bets WHERE status = 'open' AND COALESCE(notes,'') NOT LIKE 'shadow%'")
    exp = BR.exposure_from_ledger(open_bets)
    existing = store.df("SELECT legs FROM paper_bets WHERE status = 'open'")
    held = set()
    for legs in existing["legs"]:
        for l in json.loads(legs):
            held.add((l["game_id"], l["market"], l["selection"], l.get("player") or "", l.get("point")))
    day = now.tz_convert(cfg["general"]["timezone"]).strftime("%Y-%m-%d")
    track_watch = cfg.get("paper", {}).get("track_watchlist", True)
    counts = {"eligible": 0, "watchlist": 0, "pass": 0, "paper_bets": 0, "shadow_bets": 0, "role_blocked": 0}
    for c in cands:
        counts[c.status] += 1
        stake, cap_note = 0.0, ""
        key = (c.game_id, c.market, c.selection, c.player or "", c.point)
        role = getattr(c, "role_status", "") or None
        blocked = role == "ROLE_BLOCKED"          # pre-pick role check: Out/Doubtful player -> no paper bet
        if blocked and c.status != "pass":
            counts["role_blocked"] += 1
        if c.status == "eligible" and key not in held and not blocked:
            p_cons = c.conservative_prob * (1 - c.model_push)
            raw = BR.base_stake(cfg, p_cons, c.model_push, O.american_to_decimal(c.price_american))
            stake, cap_note = BR.apply_caps(cfg, raw, [c.game_id], day, exp)
            if cap_note:
                c.risks.append(f"stake reduced by {cap_note}")
            if stake > 0:
                BR.commit(exp, stake, [c.game_id], day)
        c.stake = stake
        rec_id = store.insert("recommendations", {
            "run_id": run_id, "created_at": created, "model_version": model_version, "is_demo": int(c.is_demo),
            "game_id": c.game_id, "event_id": c.event_id, "commence_time": c.commence_time, "matchup": c.matchup,
            "market": c.market, "selection": c.selection, "player": c.player, "point": c.point, "book": c.book,
            "price_american": c.price_american, "price_published_at": c.price_published_at,
            "price_ingested_at": c.price_ingested_at, "model_prob": c.model_prob, "model_push": c.model_push,
            "prob_sd": c.prob_sd, "market_prob": c.market_prob, "final_prob": c.final_prob,
            "conservative_prob": c.conservative_prob, "ev": c.ev, "conservative_ev": c.conservative_ev,
            "fair_american": c.fair_american, "min_american": c.min_american, "status": c.status,
            "reasons": json.dumps(c.reasons), "factors": json.dumps({"factors": c.factors, "risks": c.risks,
                                                                     "scenarios": c.scenarios,
                                                                     "label": c.label}), "stake": stake,
            "role_status": role, "role_notes": json.dumps(getattr(c, "role_notes", []) or [])})
        shadow = c.status == "watchlist" and track_watch and key not in held and not blocked
        if (stake > 0) or shadow:
            store.insert("paper_bets", {
                "created_at": created, "recommendation_id": rec_id, "run_id": run_id, "model_version": model_version,
                "is_demo": int(c.is_demo), "kind": "single", "game_id": c.game_id, "commence_time": c.commence_time,
                "description": f"{c.label} ({c.matchup})", "legs": json.dumps([leg_of(c)]), "book": c.book,
                "price_american": c.price_american, "stake": stake if stake > 0 else 1.0,
                "final_prob": c.final_prob, "ev": c.ev, "notes": "shadow-watchlist" if shadow else "",
                "role_status": role})
            held.add(key)
            counts["shadow_bets" if shadow else "paper_bets"] += 1
    counts["run_id"] = run_id
    return counts


def record_parlay(store: Store, cfg: dict, legs: List[dict], quote_american: float, stake: float,
                  ev: float, joint_prob: float, now: pd.Timestamp, is_demo: bool, shadow: bool = False) -> int:
    """Real paper parlays need every leg eligible; otherwise it is a 1-unit shadow record (no exposure)."""
    if shadow:
        return store.insert("paper_bets", {
            "created_at": iso(now), "kind": "parlay", "is_demo": int(is_demo),
            "game_id": ",".join(sorted({l["game_id"] for l in legs})), "description": " + ".join(l["label"] for l in legs),
            "legs": json.dumps(legs), "book": cfg["odds"]["primary_book"], "price_american": quote_american,
            "stake": 1.0, "final_prob": joint_prob, "ev": ev, "notes": "shadow-parlay (legs not all eligible)",
            "commence_time": min(l.get("commence_time", "") for l in legs)})
    open_bets = store.df("SELECT * FROM paper_bets WHERE status = 'open' AND COALESCE(notes,'') NOT LIKE 'shadow%'")
    exp = BR.exposure_from_ledger(open_bets)
    day = now.tz_convert(cfg["general"]["timezone"]).strftime("%Y-%m-%d")
    games = sorted({l["game_id"] for l in legs})
    allowed, why = BR.apply_caps(cfg, stake, games, day, exp)
    if allowed <= 0:
        raise ValueError(f"parlay blocked by {why}")
    return store.insert("paper_bets", {
        "created_at": iso(now), "kind": "parlay", "is_demo": int(is_demo), "game_id": ",".join(games),
        "commence_time": min(l.get("commence_time", "") for l in legs) if legs else None,
        "description": " + ".join(l["label"] for l in legs), "legs": json.dumps(legs), "book": cfg["odds"]["primary_book"],
        "price_american": quote_american, "stake": allowed, "final_prob": joint_prob, "ev": ev,
        "notes": f"stake reduced by {why}" if why else ""})


# ------------------------------------------------------------------- settlement --

def grade_leg(leg: dict, games: pd.DataFrame, stats: pd.DataFrame | None) -> str | None:
    g = games[games["game_id"] == leg["game_id"]]
    if g.empty or not bool(g.iloc[0]["played"]):
        return None
    g = g.iloc[0]
    m, sel, pt = leg["market"], leg["selection"], leg.get("point")
    if m == "moneyline":
        if g.margin == 0:
            return O.PUSH
        return O.WIN if (g.margin > 0) == (sel == "home") else O.LOSS
    if m == "spread":
        home_point = pt if sel == "home" else -pt
        r = O.grade_line(g.margin, home_point, "cover")
        if sel == "away" and r != O.PUSH:
            r = O.LOSS if r == O.WIN else O.WIN
        return r
    if m == "total":
        return O.grade_line(g.total_pts, pt, sel)
    if m.startswith("player_") and stats is not None:
        from .models.props import ODDS_MARKET, SPEC
        col = SPEC[ODDS_MARKET[m]][1]
        x = stats[(stats["game_id"] == leg["game_id"])
                  & (stats["player_display_name"].map(norm_name) == norm_name(leg["player"]))]
        if x.empty:
            return "review"  # no stat line: did not play (void) OR played with zero stats -> check manually
        return O.grade_line(float(x.iloc[0][col]), pt, sel)
    return None


def settle(store: Store, data: dict, now: pd.Timestamp, close_window_min: int) -> dict:
    """Settle open paper bets. ``close_window_min`` is ``paper.close_window_minutes`` from the config; it is required
    so the closing-price window can never silently fall back to a hard-coded value."""
    bets = store.df("SELECT * FROM paper_bets WHERE status = 'open'")
    out = {"settled": 0, "review": 0, "pending": 0}
    snaps = store.df("SELECT * FROM odds_snapshots")
    for b in bets.itertuples():
        legs = json.loads(b.legs)
        results = [grade_leg(l, data["games"], data.get("stats")) for l in legs]
        if any(r is None for r in results):
            out["pending"] += 1
            continue
        if any(r == "review" for r in results):
            store.update("paper_bets", b.id, notes=(b.notes or "") + " | needs manual review (no stat line)")
            out["review"] += 1
            continue
        dec = O.american_to_decimal(b.price_american)
        if b.kind == "parlay":
            if any(r in (O.PUSH, O.VOID) for r in results) and not any(r == O.LOSS for r in results):
                store.update("paper_bets", b.id, notes=(b.notes or "") + " | leg pushed: book reprices, settle manually")
                out["review"] += 1
                continue
            res = O.LOSS if O.LOSS in results else O.WIN
        else:
            res = results[0]
        profit = O.settle(res, b.stake, dec)
        close = closing_price(snaps, legs[0], b.book, data["games"], close_window_min) if b.kind == "single" else None
        store.update("paper_bets", b.id, status="settled", result=res, profit=profit, settled_at=iso(now),
                     closing_price_american=close)
        out["settled"] += 1
    return out


def closing_price(snaps: pd.DataFrame, leg: dict, book: str, games: pd.DataFrame, window_min: int):
    """Last snapshot of this book's line within ``window_min`` minutes before kickoff (None if there is none)."""
    if window_min is None or float(window_min) <= 0:
        raise ValueError(f"closing-price window must be a positive number of minutes, got {window_min!r}")
    g = games[games["game_id"] == leg["game_id"]]
    if g.empty or snaps.empty:
        return None
    ko = g.iloc[0]["kickoff"]
    s = snaps[(snaps["game_id"] == leg["game_id"]) & (snaps["book"] == book) & (snaps["market"] == leg["market"])
              & (snaps["outcome"] == leg["selection"]) & (snaps["player"] == (leg.get("player") or ""))]
    if s.empty:
        return None
    s = s.assign(t=pd.to_datetime(s["ingested_at"], utc=True))
    s = s[(s["t"] <= ko) & (s["t"] >= ko - pd.Timedelta(minutes=window_min))]
    if leg.get("point") is not None:
        s = s[(s["point"] - leg["point"]).abs() < 1e-9]
    if s.empty:
        return None
    return float(s.sort_values("t").iloc[-1]["price_american"])


def game_cluster(bets: pd.DataFrame) -> pd.Series:
    """Bootstrap cluster = the GAME of each bet.

    Bets on the same game are strongly dependent: the same game script, often the same player on two lines, or
    teammates sharing targets. Bets on different games are close to independent given the model, so the game is
    the unit to resample. The old key, the kickoff's UTC calendar date, also kept a game's bets together (each game
    lies in one date), but it pooled a whole Sunday slate into ONE cluster. A forward ledger then has only a
    handful of clusters, and a bootstrap over so few clusters badly understates uncertainty: with one cluster,
    every resample equals the observed ROI, so P(ROI <= 0) is 0 for any winning sample. A model bias shared
    across games, such as an over-bias, shifts the mean in every cluster alike; no resampling scheme can measure
    it, so a coarser clustering would not capture it either.
    Key: ``game_id``; else the legs' game ids; else the event id; else the kickoff date (old rows, coarser, safe)."""
    def one(r) -> str:
        gid = r.get("game_id")
        if isinstance(gid, str) and gid.strip():
            return "g:" + gid.strip()
        try:
            legs = json.loads(r.get("legs") or "[]")
        except (TypeError, ValueError):
            legs = []
        ids = sorted({str(l.get("game_id")) for l in legs if l.get("game_id")})
        if ids:
            return "g:" + ",".join(ids)
        eids = sorted({str(l.get("event_id")) for l in legs if l.get("event_id")})
        if eids:
            return "e:" + ",".join(eids)
        return "d:" + str(r.get("commence_time") or "")[:10]
    return pd.Series([one(r) for r in bets.to_dict("records")], index=bets.index, dtype=object)


def distinct_games(clusters: pd.Series) -> int:
    """Distinct NFL games behind these bets, by stable GAME id only. A bet known only by its event id or its
    kickoff date is not counted, so the same game can never be counted twice under two ids (fail-closed: the gate
    can only get harder to pass)."""
    return int(clusters[clusters.astype(str).str.startswith("g:")].nunique())


def forward_evidence(store: Store, bootstrap_reps: int = 1000) -> dict:
    """Per-market evidence from settled forward paper bets (incl. shadow bets), real data only."""
    from .evaluation.metrics import cluster_bootstrap_roi
    b = store.df("SELECT * FROM paper_bets WHERE status = 'settled' AND kind = 'single' AND is_demo = 0 "
                 "AND COALESCE(notes, '') NOT LIKE 'strategy:market-gap%'")
    out = {}
    if b.empty:
        return out
    b["market"] = b["legs"].map(lambda x: json.loads(x)[0]["market"])
    b["cluster"] = game_cluster(b)
    for mk, g in b.groupby("market"):
        g = g[g["result"].isin(["win", "loss", "push"])]
        ci = cluster_bootstrap_roi(g, bootstrap_reps)
        out[mk] = {"bets": int(len(g)), "games": distinct_games(g["cluster"]),
                   "roi": float(g["profit"].sum() / g["stake"].sum()) if len(g) else 0.0, **ci}
    return out


# Line-size buckets per market. Low lines (many 0-yard / 0-catch games) are hard to price, so they get
# their own bucket instead of being averaged in with normal lines.
LINE_BUCKETS = {
    "player_reception_yds": [(0, 15, "low (<15)"), (15, 40, "mid (15-40)"), (40, 1e9, "high (40+)")],
    "player_rush_yds": [(0, 25, "low (<25)"), (25, 60, "mid (25-60)"), (60, 1e9, "high (60+)")],
    "player_pass_yds": [(0, 200, "low (<200)"), (200, 250, "mid (200-250)"), (250, 1e9, "high (250+)")],
    "player_receptions": [(0, 2.5, "low (<=2.5)"), (2.5, 4.5, "mid (3.5-4.5)"), (4.5, 1e9, "high (5.5+)")],
    "player_pass_tds": [(0, 1.0, "0.5"), (1.0, 2.0, "1.5"), (2.0, 1e9, "2.5+")],
}


def line_bucket(market: str, point) -> str:
    if point is None or market not in LINE_BUCKETS:
        return "main line" if market in ("moneyline", "spread", "total") else "n/a"
    for lo, hi, name in LINE_BUCKETS[market]:
        if lo <= float(point) < hi or (hi >= 1e9 and float(point) >= lo):
            return name
    return "n/a"


def paper_breakdown(store: Store, bootstrap_reps: int = 1000, min_bets: int = 20,
                    warn_p: float = 0.90) -> pd.DataFrame:
    """Settled paper bets (incl. shadow) grouped by market x side x line size, real data only.

    EARLY WARNING ONLY: a group flagged here has lost enough that it is probably not an edge. Groups are
    never promoted to "eligible" from this split (picking the best of many small groups is multiple
    testing); eligibility stays per market in the engine.
    """
    from .evaluation.metrics import cluster_bootstrap_roi
    b = store.df("SELECT * FROM paper_bets WHERE status = 'settled' AND kind = 'single' AND is_demo = 0 "
                 "AND result IN ('win', 'loss', 'push')")
    cols = ["market", "side", "line", "bets", "W-L-P", "units", "roi", "roi_lo", "roi_hi", "p_losing", "flag"]
    if b.empty:
        return pd.DataFrame(columns=cols)
    legs = b["legs"].map(lambda x: json.loads(x)[0])
    strat = b["notes"].fillna("").map(lambda n: "GAP " if n.startswith("strategy:market-gap") else "")
    b["market"] = strat + legs.map(lambda l: l["market"])
    b["side"] = legs.map(lambda l: l["selection"])
    b["line"] = legs.map(lambda l: line_bucket(l["market"], l.get("point")))
    b["cluster"] = game_cluster(b)
    rows = []
    b["_strategy"] = strat
    tops = [(("ALL", "", ""), b)]
    if (strat != "").any():
        tops = [(("ALL model picks", "", ""), b[strat == ""]), (("ALL market-gap", "", ""), b[strat != ""])]
    for keys, g in tops + list(b.groupby(["market", "side", "line"])) + \
            [((m, s, "all lines"), g) for (m, s), g in b.groupby(["market", "side"])]:
        ci = cluster_bootstrap_roi(g, bootstrap_reps)
        n = len(g)
        p_losing = ci.get("p_roi_le_0", float("nan"))
        flag = ""
        if n >= min_bets and p_losing >= warn_p:
            flag = "WARNING: probably no edge"
        elif n < min_bets:
            flag = f"too few (<{min_bets})"
        elif ci.get("clusters", 0) < 2:
            flag = "too few games to assess (1 game: no resampling possible)"
        rows.append({"market": keys[0], "side": keys[1], "line": keys[2], "bets": n,
                     "W-L-P": f"{(g['result'] == 'win').sum()}-{(g['result'] == 'loss').sum()}-{(g['result'] == 'push').sum()}",
                     "units": round(float(g["profit"].sum()), 2),
                     "roi": round(float(g["profit"].sum() / g["stake"].sum()), 4),
                     "roi_lo": round(ci.get("roi_lo", float("nan")), 4), "roi_hi": round(ci.get("roi_hi", float("nan")), 4),
                     "p_losing": round(p_losing, 3), "flag": flag})
    return pd.DataFrame(rows, columns=cols)


def breakdown_text(df: pd.DataFrame) -> str:
    if df.empty:
        return "No settled paper bets yet."
    lines = ["PAPER RESULTS by market / side / line (early warning only; nothing here makes a bet eligible)"]
    for r in df.itertuples():
        name = r.market if r.market.startswith("ALL") else f"{r.market.replace('player_', '')} {r.side} {r.line}"
        lines.append(f"{name:<38} {r.bets:>4} bets  {r._5:<9} {r.units:+7.2f}u  ROI {r.roi:+.1%}"
                     f"  P(losing) {'n/a' if pd.isna(r.p_losing) else format(r.p_losing, '.0%')}  {r.flag}")
    return "\n".join(lines)
