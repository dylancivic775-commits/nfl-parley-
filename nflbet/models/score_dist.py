"""Discrete margin and total distributions.

NFL margins are lumpy (3 and 7 are far more common than 2 or 5) and ties are rare, so a continuous
normal misprices whole-number spreads and gives no push probability. Here:

    P(margin = m) ∝ Normal(m; mu, sd) * w(|m|)

where the key-number weights w are learned from TRAINING games only, as smoothed ratios of observed
to normal-expected counts, centred on each game's closing spread (or a supplied mean). Totals use the
same construction with their own weights. Weights are clipped to [0.05, 3].

From one margin pmf come moneyline (tie = push/void), every spread line incl. push, and from the
total pmf every total line incl. push. Alternate lines are monotone by construction.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np
import pandas as pd
from scipy.stats import norm

M_RANGE = np.arange(-80, 81)
T_RANGE = np.arange(0, 141)


@dataclass
class KeyWeights:
    margin_w: np.ndarray   # indexed by |m| 0..80
    total_w: np.ndarray    # indexed by t 0..140
    margin_sd: float
    total_sd: float


def _disc_normal(grid: np.ndarray, mu: float, sd: float) -> np.ndarray:
    return norm.cdf(grid + 0.5, mu, sd) - norm.cdf(grid - 0.5, mu, sd)


def fit_key_weights(margins: np.ndarray, margin_means: np.ndarray, totals: np.ndarray,
                    total_means: np.ndarray, smooth: float = 20.0) -> KeyWeights:
    margins = np.asarray(margins, float); margin_means = np.asarray(margin_means, float)
    totals = np.asarray(totals, float); total_means = np.asarray(total_means, float)
    msd = float(np.sqrt(np.mean((margins - margin_means) ** 2)))
    tsd = float(np.sqrt(np.mean((totals - total_means) ** 2)))
    # margin weights by |m|
    exp_m = np.zeros(81); obs_m = np.zeros(81)
    for mu in margin_means:
        pm = _disc_normal(M_RANGE, mu, msd)
        np.add.at(exp_m, np.abs(M_RANGE), pm)
    for m in margins:
        if abs(m) <= 80:
            obs_m[int(abs(m))] += 1
    wm = np.clip((obs_m + smooth * 0.01) / (exp_m + smooth * 0.01), 0.05, 3.0)
    exp_t = np.zeros(141); obs_t = np.zeros(141)
    for mu in total_means:
        exp_t += _disc_normal(T_RANGE, mu, tsd)
    for t in totals:
        if 0 <= t <= 140:
            obs_t[int(t)] += 1
    wt = np.clip((obs_t + smooth * 0.05) / (exp_t + smooth * 0.05), 0.2, 3.0)
    return KeyWeights(wm, wt, msd, tsd)


def default_weights() -> KeyWeights:
    return KeyWeights(np.ones(81), np.ones(141), 13.5, 13.5)


def margin_pmf(mu: float, sd: float, kw: KeyWeights) -> np.ndarray:
    p = _disc_normal(M_RANGE, mu, sd) * kw.margin_w[np.abs(M_RANGE)]
    return p / p.sum()


def total_pmf(mu: float, sd: float, kw: KeyWeights) -> np.ndarray:
    p = _disc_normal(T_RANGE, mu, sd) * kw.total_w[T_RANGE]
    return p / p.sum()


def moneyline_probs(pmf: np.ndarray) -> Tuple[float, float, float]:
    """(P home win, P away win, P tie)."""
    return float(pmf[M_RANGE > 0].sum()), float(pmf[M_RANGE < 0].sum()), float(pmf[M_RANGE == 0].sum())


def spread_probs(pmf: np.ndarray, home_point: float) -> Tuple[float, float, float]:
    """Home side at ``home_point`` (e.g. -3.5). Returns (P home covers, P away covers, P push)."""
    v = M_RANGE + home_point
    return float(pmf[v > 1e-9].sum()), float(pmf[v < -1e-9].sum()), float(pmf[np.abs(v) <= 1e-9].sum())


def total_probs(pmf: np.ndarray, line: float) -> Tuple[float, float, float]:
    """(P over, P under, P push)."""
    return (float(pmf[T_RANGE > line + 1e-9].sum()), float(pmf[T_RANGE < line - 1e-9].sum()),
            float(pmf[np.abs(T_RANGE - line) <= 1e-9].sum()))


def outcome_probs(market: str, outcome: str, point: Optional[float], mpmf: np.ndarray,
                  tpmf: np.ndarray) -> Tuple[float, float]:
    """(p_win, p_push) for a single outcome. Moneyline ties are treated as a push (stake returned)."""
    if market == "moneyline":
        h, a, t = moneyline_probs(mpmf)
        return (h if outcome == "home" else a), t
    if market == "spread":
        # point is the line for this outcome; convert to the home point
        home_point = point if outcome == "home" else -point
        h, a, p = spread_probs(mpmf, home_point)
        return (h if outcome == "home" else a), p
    if market == "total":
        o, u, p = total_probs(tpmf, point)
        return (o if outcome == "over" else u), p
    raise ValueError(f"not a game market: {market}")
