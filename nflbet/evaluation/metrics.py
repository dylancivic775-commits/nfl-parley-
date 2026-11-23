"""Probability scoring, calibration, betting summaries and week-clustered bootstrap."""
from __future__ import annotations

from typing import Dict, Optional

import numpy as np
import pandas as pd

EPS = 1e-6


def brier(p, y) -> float:
    p, y = np.asarray(p, float), np.asarray(y, float)
    return float(np.mean((p - y) ** 2))


def log_loss(p, y) -> float:
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    y = np.asarray(y, float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def calibration_table(p, y, bins: int = 10) -> pd.DataFrame:
    p, y = np.asarray(p, float), np.asarray(y, float)
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges) - 1, 0, bins - 1)
    rows = []
    for b in range(bins):
        m = idx == b
        if m.sum():
            rows.append({"bin": f"{edges[b]:.1f}-{edges[b + 1]:.1f}", "n": int(m.sum()),
                         "mean_pred": float(p[m].mean()), "obs_rate": float(y[m].mean())})
    return pd.DataFrame(rows)


def ece(p, y, bins: int = 10) -> float:
    t = calibration_table(p, y, bins)
    if t.empty:
        return float("nan")
    return float((t["n"] * (t["mean_pred"] - t["obs_rate"]).abs()).sum() / t["n"].sum())


def max_drawdown(profits) -> float:
    c = np.cumsum(np.asarray(profits, float))
    if len(c) == 0:
        return 0.0
    peak = np.maximum.accumulate(np.concatenate([[0.0], c]))[1:]
    return float((peak - c).max())


def longest_losing_streak(results) -> int:
    best = cur = 0
    for r in results:
        if r == "loss":
            cur += 1
            best = max(best, cur)
        elif r == "win":
            cur = 0
    return best


def bet_summary(bets: pd.DataFrame) -> Dict[str, float]:
    """bets needs columns: stake, profit, result (win/loss/push), cluster."""
    if bets.empty:
        return {"bets": 0, "turnover": 0.0, "net_units": 0.0, "roi": float("nan"), "win_rate": float("nan"),
                "max_drawdown": 0.0, "longest_losing_streak": 0}
    decided = bets[bets["result"].isin(["win", "loss"])]
    return {
        "bets": int(len(bets)),
        "turnover": float(bets["stake"].sum()),
        "net_units": float(bets["profit"].sum()),
        "roi": float(bets["profit"].sum() / bets["stake"].sum()),
        "win_rate": float((decided["result"] == "win").mean()) if len(decided) else float("nan"),
        "pushes": int((bets["result"] == "push").sum()),
        "max_drawdown": max_drawdown(bets["profit"]),
        "longest_losing_streak": longest_losing_streak(bets["result"]),
    }


def cluster_bootstrap_roi(bets: pd.DataFrame, reps: int = 2000, seed: int = 0) -> Dict[str, float]:
    """ROI confidence interval resampling whole clusters (the caller's ``cluster`` column: season-week in the
    historical backtests, the game in the forward paper ledger), so bets that share a cluster are kept together.
    Also returns P(ROI <= 0) under the bootstrap distribution. With fewer than 2 clusters there is no resampling
    variability at all (every resample equals the observed ROI), so the interval and P(ROI <= 0) are NaN, never a
    falsely certain 0 or 1."""
    if bets.empty:
        return {"roi_lo": float("nan"), "roi_hi": float("nan"), "p_roi_le_0": float("nan"), "clusters": 0}
    rng = np.random.default_rng(seed)
    g = bets.groupby("cluster").agg(profit=("profit", "sum"), stake=("stake", "sum"))
    pr, st = g["profit"].to_numpy(), g["stake"].to_numpy()
    k = len(g)
    if k < 2:
        return {"roi_lo": float("nan"), "roi_hi": float("nan"), "p_roi_le_0": float("nan"), "clusters": int(k)}
    idx = rng.integers(0, k, size=(reps, k))
    roi = pr[idx].sum(1) / st[idx].sum(1)
    return {"roi_lo": float(np.percentile(roi, 2.5)), "roi_hi": float(np.percentile(roi, 97.5)),
            "p_roi_le_0": float((roi <= 0).mean()), "clusters": int(k)}


def cluster_bootstrap_diff(a, b, cluster, reps: int = 2000, seed: int = 0) -> Dict[str, float]:
    """CI for mean(a - b) (e.g. log-loss difference model - market), clustered."""
    df = pd.DataFrame({"d": np.asarray(a) - np.asarray(b), "c": np.asarray(cluster)})
    g = df.groupby("c")["d"].agg(["sum", "count"])
    s, n = g["sum"].to_numpy(), g["count"].to_numpy()
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(g), size=(reps, len(g)))
    m = s[idx].sum(1) / n[idx].sum(1)
    return {"mean": float(df["d"].mean()), "lo": float(np.percentile(m, 2.5)), "hi": float(np.percentile(m, 97.5))}


def fit_logistic(X: np.ndarray, y: np.ndarray, l2: float = 1.0, w: Optional[np.ndarray] = None) -> np.ndarray:
    """L2-regularised logistic regression (Newton). Intercept is column 0 and is not penalised."""
    X = np.asarray(X, float); y = np.asarray(y, float)
    w = np.ones(len(y)) if w is None else np.asarray(w, float)
    beta = np.zeros(X.shape[1])
    pen = np.full(X.shape[1], l2); pen[0] = 0.0
    for _ in range(50):
        z = X @ beta
        p = 1 / (1 + np.exp(-z))
        g = X.T @ (w * (p - y)) + pen * beta
        H = (X.T * (w * p * (1 - p))) @ X + np.diag(pen) + 1e-9 * np.eye(X.shape[1])
        step = np.linalg.solve(H, g)
        beta -= step
        if np.abs(step).max() < 1e-9:
            break
    return beta


def logit(p):
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    return np.log(p / (1 - p))


def sigmoid(z):
    return 1 / (1 + np.exp(-np.asarray(z, float)))
