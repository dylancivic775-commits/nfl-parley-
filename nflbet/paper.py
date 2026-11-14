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
    counts = {"eligible": 0, "watchlist": 0, "pass": 0, "paper_bets": 0, "shadow_bets": 0}
    for c in cands:
        counts[c.status] += 1
        stake, cap_note = 0.0, ""
        key = (c.game_id, c.market, c.selection, c.player or "", c.point)
        if c.status == "eligible" and key not in held:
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
                                                                     "label": c.label}), "stake": stake})
        shadow = c.status == "watchlist" and track_watch and key not in held
        if (stake > 0) or shadow:
            store.insert("paper_bets", {
                "created_at": created, "recommendation_id": rec_id, "run_id": run_id, "model_version": model_version,
                "is_demo": int(c.is_demo), "kind": "single", "game_id": c.game_id, "commence_time": c.commence_time,
                "description": f"{c.label} ({c.matchup})", "legs": json.dumps([leg_of(c)]), "book": c.book,
                "price_american": c.price_american, "stake": stake if stake > 0 else 1.0,
                "final_prob": c.final_prob, "ev": c.ev, "notes": "shadow-watchlist" if shadow else ""})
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


def settle(store: Store, data: dict, now: pd.Timestamp) -> dict:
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
        close = closing_price(snaps, legs[0], b.book, data["games"]) if b.kind == "single" else None
        store.update("paper_bets", b.id, status="settled", result=res, profit=profit, settled_at=iso(now),
                     closing_price_american=close)
        out["settled"] += 1
    return out


def closing_price(snaps: pd.DataFrame, leg: dict, book: str, games: pd.DataFrame, window_min: int = 30):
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


def forward_evidence(store: Store, bootstrap_reps: int = 1000) -> dict:
    """Per-market evidence from settled forward paper bets (incl. shadow bets), real data only."""
    from .evaluation.metrics import cluster_bootstrap_roi
    b = store.df("SELECT * FROM paper_bets WHERE status = 'settled' AND kind = 'single' AND is_demo = 0")
    out = {}
    if b.empty:
        return out
    b["market"] = b["legs"].map(lambda x: json.loads(x)[0]["market"])
    b["cluster"] = b["commence_time"].str[:10]
    for mk, g in b.groupby("market"):
        g = g[g["result"].isin(["win", "loss", "push"])]
        ci = cluster_bootstrap_roi(g, bootstrap_reps)
        out[mk] = {"bets": int(len(g)), "roi": float(g["profit"].sum() / g["stake"].sum()) if len(g) else 0.0, **ci}
    return out
