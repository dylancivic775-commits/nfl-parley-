"""Team-strength points model (opponent-adjusted, recency-weighted ridge regression).

For each team-game row:   points = b0 + hfa * home + off[team] - def[opp] + rest * rest_diff_for_team + e

* Recency: weight = 0.5 ** (age_days / half_life_days); games older than 3 years are dropped.
* Partial pooling: off/def are penalised toward 0 (league average) with strength ``lam``, which
  automatically regresses early-season and new-season ratings toward the mean.
* Uncertainty: approximate Gaussian posterior covariance  s2 * (X'WX + P)^-1, propagated to the
  predicted margin and total means.
* Leakage guard: ``fit`` takes an ``as_of`` time and uses only games whose results were available
  (result_available_at <= as_of). It raises if asked to use anything later.

Margin and total means come from the same two expected scores, so moneyline, spread and total
probabilities are coherent (see score_dist).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from ..teams import ALL

TEAMS = sorted(ALL)
TIDX = {t: i for i, t in enumerate(TEAMS)}
NT = len(TEAMS)


class LeakageError(RuntimeError):
    pass


@dataclass
class TeamModel:
    as_of: pd.Timestamp
    beta: np.ndarray
    cov: np.ndarray
    sigma_team: float
    n_games: int
    params: Dict[str, float] = field(default_factory=dict)

    # column layout: [b0, hfa, rest, off_0..off_31, def_0..def_31]
    def _row(self, team: str, opp: str, home: int, rest: float) -> np.ndarray:
        x = np.zeros(3 + 2 * NT)
        x[0], x[1], x[2] = 1.0, home, rest
        x[3 + TIDX[team]] = 1.0
        x[3 + NT + TIDX[opp]] = -1.0
        return x

    def predict(self, home: str, away: str, neutral: int = 0, rest_diff: float = 0.0) -> dict:
        xh = self._row(home, away, 0 if neutral else 1, rest_diff / 2)
        xa = self._row(away, home, 0, -rest_diff / 2)
        mh, ma = float(xh @ self.beta), float(xa @ self.beta)
        cm, ct = xh - xa, xh + xa
        return {"home_pts": mh, "away_pts": ma, "margin": mh - ma, "total": mh + ma,
                "margin_sd_param": float(np.sqrt(max(cm @ self.cov @ cm, 0.0))),
                "total_sd_param": float(np.sqrt(max(ct @ self.cov @ ct, 0.0)))}

    def ratings(self) -> pd.DataFrame:
        off = self.beta[3:3 + NT]
        dfn = self.beta[3 + NT:]
        return pd.DataFrame({"team": TEAMS, "off": off, "def": dfn, "net": off + dfn}).sort_values(
            "net", ascending=False)


def fit(games: pd.DataFrame, as_of: pd.Timestamp, half_life_days: float = 300.0, lam: float = 6.0,
        use_rest: bool = True, lookback_days: int = 3 * 365) -> TeamModel:
    as_of = pd.Timestamp(as_of)
    g = games[games["played"] & (games["result_available_at"] <= as_of)
              & (games["kickoff"] >= as_of - pd.Timedelta(days=lookback_days))]
    if (g["result_available_at"] > as_of).any():  # defensive; filtered above
        raise LeakageError("future results in training data")
    g = g[g["home_team"].isin(TIDX) & g["away_team"].isin(TIDX)]
    n = len(g)
    if n < 50:
        raise ValueError(f"only {n} games available before {as_of}")
    age = (as_of - g["kickoff"]).dt.total_seconds().to_numpy() / 86400.0
    w = 0.5 ** (age / half_life_days)
    home = 1 - g["neutral"].to_numpy()
    rd = g["rest_diff"].fillna(0).to_numpy() / 2 if use_rest else np.zeros(n)
    hi = g["home_team"].map(TIDX).to_numpy()
    ai = g["away_team"].map(TIDX).to_numpy()
    p = 3 + 2 * NT
    X = np.zeros((2 * n, p))
    r = np.arange(n)
    X[:n, 0] = 1; X[:n, 1] = home; X[:n, 2] = rd
    X[r, 3 + hi] = 1; X[r, 3 + NT + ai] = -1
    X[n:, 0] = 1; X[n:, 1] = 0; X[n:, 2] = -rd
    X[n + r, 3 + ai] = 1; X[n + r, 3 + NT + hi] = -1
    y = np.concatenate([g["home_score"].to_numpy(float), g["away_score"].to_numpy(float)])
    W = np.concatenate([w, w])
    P = np.zeros(p)
    P[3:] = lam
    P[2] = 50.0  # rest effect: strongly shrunk toward 0
    if not use_rest:
        P[2] = 1e9
    XtW = X.T * W
    A = XtW @ X + np.diag(P) + np.eye(p) * 1e-9
    beta = np.linalg.solve(A, XtW @ y)
    resid = y - X @ beta
    s2 = float((W * resid ** 2).sum() / max(W.sum() - 1, 1))
    cov = s2 * np.linalg.inv(A)
    return TeamModel(as_of, beta, cov, float(np.sqrt(s2)), n,
                     {"half_life_days": half_life_days, "lam": lam, "use_rest": use_rest})
