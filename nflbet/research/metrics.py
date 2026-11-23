"""Scoring for the research framework. Every interval is a game-clustered bootstrap (lines and bets from the same
game are resampled together), never a line-level one."""
from __future__ import annotations

from typing import Dict, Optional

import numpy as np
import pandas as pd

from .. import odds as O
from ..evaluation import metrics as M

EPS = 1e-6
MIN_LINES, MIN_GAMES = 300, 50          # the project's evidence rule for market-level claims


def line_ll(p, y) -> np.ndarray:
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    y = np.asarray(y, float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def calibration_fit(p, y) -> Dict[str, float]:
    """Logistic recalibration y ~ a + b*logit(p): a perfectly calibrated forecast has a = 0, b = 1; b < 1 means
    over-confident."""
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    y = np.asarray(y, float)
    if len(y) < 30 or y.min() == y.max():
        return {"intercept": float("nan"), "slope": float("nan")}
    X = np.column_stack([np.ones(len(p)), np.log(p / (1 - p))])
    b = M.fit_logistic(X, y, l2=1e-6)
    return {"intercept": float(b[0]), "slope": float(b[1])}


def score(p, y) -> dict:
    p, y = np.asarray(p, float), np.asarray(y, float)
    return {"lines": int(len(y)), "hit_rate": float(y.mean()), "mean_p": float(p.mean()),
            "log_loss": float(line_ll(p, y).mean()), "brier": float(M.brier(p, y)), "ece": float(M.ece(p, y)),
            "mae": float(np.abs(p - y).mean()), **calibration_fit(p, y)}


def reliability(p, y, bins: int = 10) -> list:
    return M.calibration_table(np.asarray(p, float), np.asarray(y, float), bins).to_dict("records")


def diff_ci(p_a, p_b, y, cluster, reps: int) -> dict:
    """Mean per-line log-loss difference a - b with a game-clustered 95% CI (negative = a better)."""
    a, b = line_ll(p_a, y), line_ll(p_b, y)
    if pd.Series(cluster).nunique() < 2:
        return {"mean": float((a - b).mean()), "lo": float("nan"), "hi": float("nan")}
    return M.cluster_bootstrap_diff(a, b, np.asarray(cluster), reps=reps)


def cluster_mean_ci(x, cluster, reps: int, seed: int = 0) -> dict:
    x, cl = np.asarray(x, float), np.asarray(cluster)
    if len(x) == 0:
        return {"mean": float("nan"), "lo": float("nan"), "hi": float("nan"), "clusters": 0}
    g = pd.DataFrame({"x": x, "c": cl}).groupby("c")["x"].agg(["sum", "count"])
    if len(g) < 2:
        return {"mean": float(x.mean()), "lo": float("nan"), "hi": float("nan"), "clusters": int(len(g))}
    s, n = g["sum"].to_numpy(), g["count"].to_numpy()
    idx = np.random.default_rng(seed).integers(0, len(g), (reps, len(g)))
    m = s[idx].sum(1) / n[idx].sum(1)
    return {"mean": float(x.mean()), "lo": float(np.percentile(m, 2.5)), "hi": float(np.percentile(m, 97.5)),
            "clusters": int(len(g))}


def select_bets(rows: pd.DataFrame, p_over: np.ndarray, min_ev: float) -> pd.DataFrame:
    """One bet per line at most: the side whose expected value under ``p_over`` at the available price is largest,
    if it is >= min_ev. Returns predicted EV, realised profit (1 unit) and CLV (pts) where a close exists."""
    out = []
    for i, r in enumerate(rows.itertuples(index=False)):
        p = p_over[i]
        if not np.isfinite(p):
            continue
        best = None
        for side, price, prob in (("over", r.price_over, p), ("under", r.price_under, 1 - p)):
            if price is None or not np.isfinite(price) or abs(float(price)) < 100:
                continue                                   # not a valid American price (e.g. an average across +/-)
            dec = O.american_to_decimal(float(price))
            ev = prob * dec - 1
            if ev >= min_ev and (best is None or ev > best[2]):
                best = (side, dec, ev)
        if best is None:
            continue
        side, dec, ev = best
        won = r.y == 1.0 if side == "over" else r.y == 0.0
        close_side = r.close_over if side == "over" else (1 - r.close_over if np.isfinite(r.close_over) else np.nan)
        out.append({"game_id": r.game_id, "market": r.market, "side": side, "decimal": dec, "pred_ev": ev,
                    "profit": dec - 1 if won else -1.0,
                    "clv_pp": 100 * (close_side - 1 / dec) if np.isfinite(close_side) else np.nan})
    return pd.DataFrame(out, columns=["game_id", "market", "side", "decimal", "pred_ev", "profit", "clv_pp"])


def bet_summary(b: pd.DataFrame, reps: int) -> dict:
    if b.empty:
        return {"bets": 0, "games": 0}
    roi = cluster_mean_ci(b["profit"], b["game_id"], reps)
    c = b.dropna(subset=["clv_pp"])
    clv = cluster_mean_ci(c["clv_pp"], c["game_id"], reps) if len(c) else {"mean": float("nan"), "lo": float("nan"),
                                                                            "hi": float("nan"), "clusters": 0}
    return {"bets": int(len(b)), "games": int(b["game_id"].nunique()), "mean_pred_ev": float(b["pred_ev"].mean()),
            "roi": roi["mean"], "roi_lo": roi["lo"], "roi_hi": roi["hi"],
            "clv_bets": int(len(c)), "clv_pp": clv["mean"], "clv_lo": clv["lo"], "clv_hi": clv["hi"]}


def sufficient(lines: int, games: int) -> bool:
    return lines >= MIN_LINES and games >= MIN_GAMES
