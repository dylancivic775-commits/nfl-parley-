"""Prospective prediction log: frozen, versioned models scored only on lines priced after they were frozen.

Every rundown appends one row per evaluated prop line and per frozen model version. Each row records:
  * timestamped odds: best FanDuel/DraftKings price, book, and when MoneyLine last polled the book;
  * the model probability and the market benchmark: consensus no-vig probability, method and book count;
  * the frozen qualification rule's decision and each of its parts;
  * which external sources named the same selection at the same line.
Outcomes are graded later from nflverse (0 credits).

Rules that keep the evaluation clean:
  * A model version is FROZEN in ``VERSIONS`` before it makes predictions. Any change means a new version string
    with a new freeze time. Old rows keep their version, and nothing is recalculated.
  * Evaluation uses only rows created after that version's freeze time and before kickoff. Development data
    (week 10, pseudo-lines) is never written here.
  * Probability accuracy (log loss vs the market) and betting returns (the actual selection rule) are reported
    separately. Uncertainty uses a GAME-clustered bootstrap: lines from the same game or player are not independent.
  * ``validated`` is always False here. A verified edge needs the promotion rule in docs/IMPROVEMENT_LOG.md,
    judged by a person, never automatically.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from . import odds as O
from .decision.engine import norm_name

PRED_FILE = Path("picks/predictions.csv")
QUAL_RULE = "qual-v1"          # model EV > 0 at best FD/DK price, |model - market| <= 12 pts, status ok, >= 1 source
GAP_LIMIT = 0.12               # existing project gate: decision.max_model_market_gap (0.08) x 1.5 for props

# Frozen model versions. ``temp_a`` = per-market logit scale from experiment E-005 V1 (fitted on 2025 + 2026 wk 1-6
# pseudo-lines; FAILED its development test, so it is tracked prospectively as a challenger, never used for picks).
VERSIONS: Dict[str, dict] = {
    "props-v1|w=0.5|raw": {"freeze": "2026-11-19T19:30:00Z", "role": "champion", "temp_a": None},
    "props-v1|temp-e005v1": {"freeze": "2026-11-19T19:30:00Z", "role": "challenger",
                             "temp_a": {"player_receptions": 0.78, "player_reception_yds": 0.54,
                                        "player_rush_yds": 0.46}},
}
COLS = ["created_at", "version", "rule", "event_id", "game_id", "kickoff", "market", "player", "side", "point",
        "best_book", "best_price", "fd_price", "odds_seen_at", "model_p", "market_p", "market_method", "market_books",
        "breakeven", "model_ev", "market_ev", "gate_ok", "status_ok", "status_reason", "sources", "n_sources",
        "qualifies", "validated"]


def apply_version(version: str, market: str, p: float) -> float:
    a = (VERSIONS[version]["temp_a"] or {}).get(market)
    if a is None or p is None:
        return p
    p = min(max(p, 1e-6), 1 - 1e-6)
    return float(1 / (1 + np.exp(-a * np.log(p / (1 - p)))))


def rows_for_game(cands, offers, gate, av, teams, event_id, game_id, now: pd.Timestamp, novig_method: str) -> List[dict]:
    from . import rundown as RD
    out = []
    created = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    for c in cands:
        if c.event_id != event_id or not c.market.startswith("player_") or c.model_prob is None or c.market_prob is None:
            continue
        book, price = RD.best_price(offers, c.market, c.player, c.selection, c.point)
        if book is None:
            continue
        x = offers[(offers["book"] == book) & (offers["market"] == c.market) & (offers["outcome"] == c.selection)
                   & (offers["player"].fillna("") == c.player)]
        seen = None
        if len(x):
            r = x.iloc[0]
            seen = r.get("provider_fetched_at") or r.get("ingested_at")
        why = RD.status_drop(gate, event_id, game_id, c.player, teams)
        sources = RD.analysts_matching(av, c.market, c.player, c.selection, c.point)
        dec = O.american_to_decimal(price)
        method = (f"median of {c.market_books} other books' {novig_method} no-vig" if c.market_books
                  else "FanDuel's own no-vig (fewer than 3 other books)")
        for v in VERSIONS:
            mp = apply_version(v, c.market, c.model_prob)
            gate_ok = abs(mp - c.market_prob) <= GAP_LIMIT
            model_ev = mp * dec - 1
            q = model_ev > 0 and gate_ok and why is None and len(sources) >= 1
            out.append({"created_at": created, "version": v, "rule": QUAL_RULE, "event_id": event_id, "game_id": game_id,
                        "kickoff": c.commence_time, "market": c.market, "player": c.player, "side": c.selection,
                        "point": c.point, "best_book": book, "best_price": price, "fd_price": c.price_american,
                        "odds_seen_at": seen, "model_p": round(mp, 6), "market_p": round(c.market_prob, 6),
                        "market_method": method, "market_books": c.market_books, "breakeven": round(1 / dec, 6),
                        "model_ev": round(model_ev, 6), "market_ev": round(c.market_prob * dec - 1, 6),
                        "gate_ok": gate_ok, "status_ok": why is None, "status_reason": why or "",
                        "sources": "; ".join(sources), "n_sources": len(sources), "qualifies": q, "validated": False})
    return out


def append(rows: List[dict], path: Optional[Path] = None) -> int:
    path = Path(path or PRED_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        if new:
            w.writeheader()
        for r in rows:
            w.writerow(r)
    return len(rows)


# ----------------------------------------------------------------------------------------------- evaluation --

def prospective(df: pd.DataFrame) -> pd.DataFrame:
    """Rows created after their version's freeze and before kickoff; the latest pre-kickoff row per line."""
    if df.empty:
        return df
    d = df.copy()
    d["created"] = pd.to_datetime(d["created_at"], utc=True)
    d["ko"] = pd.to_datetime(d["kickoff"], utc=True)
    d["freeze"] = pd.to_datetime(d["version"].map(lambda v: VERSIONS.get(v, {}).get("freeze")), utc=True)
    d = d[d["freeze"].notna() & (d["created"] >= d["freeze"]) & (d["created"] < d["ko"])]
    key = ["version", "event_id", "market", "player", "side", "point"]
    return d.sort_values("created").groupby(key, dropna=False).tail(1)


def grade(d: pd.DataFrame, games: pd.DataFrame, stats, snaps) -> pd.DataFrame:
    from .paper import grade_leg
    played = set()
    if snaps is not None and len(snaps):
        s = snaps[snaps["offense_snaps"].fillna(0) > 0]
        played = set(zip(s["game_id"], s["player"].map(norm_name)))
    res = []
    for r in d.itertuples():
        leg = {"game_id": r.game_id, "market": r.market, "selection": r.side, "point": float(r.point), "player": r.player}
        g = grade_leg(leg, games, stats)
        if g == "review":
            g = O.grade_line(0.0, float(r.point), r.side) if (r.game_id, norm_name(r.player)) in played else O.VOID
        res.append(g or "pending")
    return d.assign(result=res)


def _ll(p, y):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def _cluster_mean_ci(x, cluster, reps: int = 4000, seed: int = 0):
    df = pd.DataFrame({"x": np.asarray(x, float), "c": np.asarray(cluster)})
    g = df.groupby("c")["x"].agg(["sum", "count"])
    if len(g) < 2:
        return float(df["x"].mean()), float("nan"), float("nan")
    s, n = g["sum"].to_numpy(), g["count"].to_numpy()
    idx = np.random.default_rng(seed).integers(0, len(g), size=(reps, len(g)))
    m = s[idx].sum(1) / n[idx].sum(1)
    return float(df["x"].mean()), float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))


MIN_LINES, MIN_GAMES = 300, 8


def evaluate(graded: pd.DataFrame) -> Dict[str, list]:
    """Probability accuracy (over side of each line) and betting returns (qualifying picks), per version."""
    from .evaluation import metrics as M
    out = {"accuracy": [], "returns": []}
    done = graded[graded["result"].isin([O.WIN, O.LOSS])]
    for v, x in done.groupby("version"):
        ov = x[x["side"] == "over"]
        ov = ov.assign(y=(ov["result"] == O.WIN).astype(float))
        for mk, z in list(ov.groupby("market")) + [("all", ov)]:
            if z.empty:
                continue
            a, b = _ll(z["model_p"], z["y"]), _ll(z["market_p"], z["y"])
            ci = M.cluster_bootstrap_diff(a, b, z["game_id"], reps=4000) if z["game_id"].nunique() > 1 else \
                {"mean": float((a - b).mean()), "lo": float("nan"), "hi": float("nan")}
            out["accuracy"].append({"version": v, "market": mk, "lines": len(z), "games": z["game_id"].nunique(),
                                    "players": z["player"].nunique(), "ll_model": float(a.mean()),
                                    "ll_market": float(b.mean()), "diff": ci["mean"], "lo": ci["lo"], "hi": ci["hi"],
                                    "enough": len(z) >= MIN_LINES and z["game_id"].nunique() >= MIN_GAMES})
        for name, z in (("qualifying picks (qual-v1)", x[x["qualifies"].astype(str) == "True"]),
                        ("all positive-model-EV lines (raw candidates)", x[x["model_ev"].astype(float) > 0])):
            if z.empty:
                out["returns"].append({"version": v, "set": name, "bets": 0, "games": 0})
                continue
            dec = z["best_price"].astype(float).map(O.american_to_decimal)
            profit = np.where(z["result"] == O.WIN, dec - 1, -1.0)
            m, lo, hi = _cluster_mean_ci(profit, z["game_id"])
            out["returns"].append({"version": v, "set": name, "bets": len(z), "games": z["game_id"].nunique(),
                                   "roi": m, "lo": lo, "hi": hi, "expected_roi_at_market": float(z["market_ev"].astype(float).mean()),
                                   "expected_roi_by_model": float(z["model_ev"].astype(float).mean()),
                                   "enough": z["game_id"].nunique() >= MIN_GAMES})
    return out


def report(ev: Dict[str, list], pending: int, voids: int) -> str:
    L = ["PROSPECTIVE EVALUATION (frozen versions, lines priced after the freeze only)",
         f"graded lines exclude {pending} pending and {voids} void. CIs: 95% game-clustered bootstrap.", "",
         "Probability accuracy: log loss, model minus market (negative = model more accurate):"]
    if not ev["accuracy"]:
        L.append("  no graded lines yet")
    for r in ev["accuracy"]:
        flag = "" if r["enough"] else f"  [too little data: need {MIN_LINES}+ lines and {MIN_GAMES}+ games]"
        L.append(f"  {r['version']} | {r['market']}: {r['lines']} lines, {r['games']} games | model {r['ll_model']:.4f} "
                 f"vs market {r['ll_market']:.4f} | diff {r['diff']:+.4f} [{r['lo']:+.4f}, {r['hi']:+.4f}]{flag}")
    L += ["", "Betting returns at the posted price (1 unit each; separate from accuracy):"]
    if not ev["returns"]:
        L.append("  no graded bets yet")
    for r in ev["returns"]:
        if not r["bets"]:
            L.append(f"  {r['version']} | {r['set']}: 0 bets")
            continue
        flag = "" if r["enough"] else f"  [too little data: need {MIN_GAMES}+ games]"
        L.append(f"  {r['version']} | {r['set']}: {r['bets']} bets, {r['games']} games | ROI {r['roi']:+.1%} "
                 f"[{r['lo']:+.1%}, {r['hi']:+.1%}] | expected at market {r['expected_roi_at_market']:+.1%}, "
                 f"by model {r['expected_roi_by_model']:+.1%}{flag}")
    L += ["", "No version is validated: a verified edge needs prospective evidence judged by a person (see the log)."]
    return "\n".join(L)
