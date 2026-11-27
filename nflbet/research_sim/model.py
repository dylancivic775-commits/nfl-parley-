"""Fitted mechanics (all from the fit seasons only): drive outcome softmax, run/pass logistic, duration/yardage pools,
start-position pools, play-yard pools, player efficiency shrinkage."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import minimize

K_OUT = 6
YL_EDGES = np.array([5, 10, 20, 40, 60])      # field buckets of yardline_100 for yard pools


def drive_features(yl, sd, half_rem, off_adj, def_adj, imp_adj):
    """Feature rows for the drive-outcome model. sd = score diff from the possessing team's view."""
    yl, sd, hr = np.atleast_1d(yl).astype(float), np.atleast_1d(sd).astype(float), np.atleast_1d(half_rem).astype(float)
    sdc = np.clip(sd, -24, 24) / 10.0
    late = (hr <= 300).astype(float)
    return np.column_stack([np.ones_like(yl), yl / 100.0, (yl / 100.0) ** 2, sdc, late, late * sdc, hr / 1800.0,
                            (hr <= 120).astype(float), np.atleast_1d(off_adj), np.atleast_1d(def_adj),
                            np.atleast_1d(imp_adj)])


def play_features(yl, sd, half_rem, qtr):
    yl, sd, hr = np.atleast_1d(yl).astype(float), np.atleast_1d(sd).astype(float), np.atleast_1d(half_rem).astype(float)
    qtr = np.atleast_1d(qtr)
    sdc = np.clip(sd, -24, 24) / 10.0
    q4 = (qtr == 4).astype(float)
    two = (hr <= 120).astype(float)
    return np.column_stack([np.ones_like(yl), sdc, sdc ** 2, q4, q4 * sdc, hr / 1800.0, two, two * sdc, yl / 100.0,
                            (yl <= 20).astype(float), (yl <= 5).astype(float)])


def fit_softmax(X, y, K, l2=1.0):
    n, f = X.shape
    Y = np.eye(K)[y]

    def fg(w):
        W = w.reshape(f, K)
        Z = X @ W
        Z -= Z.max(1, keepdims=True)
        P = np.exp(Z)
        P /= P.sum(1, keepdims=True)
        loss = -np.log(P[np.arange(n), y] + 1e-12).sum() + 0.5 * l2 * (W[1:] ** 2).sum()
        G = X.T @ (P - Y)
        G[1:] += l2 * W[1:]
        return loss, G.ravel()
    r = minimize(fg, np.zeros(f * K), jac=True, method="L-BFGS-B", options={"maxiter": 500})
    return r.x.reshape(f, K)


def softmax(X, W):
    Z = X @ W
    Z = Z - Z.max(1, keepdims=True)
    P = np.exp(Z)
    return P / P.sum(1, keepdims=True)


def _ybucket(yl):
    return np.searchsorted(YL_EDGES, np.asarray(yl, float), side="left")


def lead_bin(sd, half_rem):
    sd = np.asarray(sd, float)
    lb = np.where(sd < -8, 0, np.where(sd < 0, 1, np.where(sd <= 8, 2, 3)))
    return lb * 2 + (np.asarray(half_rem, float) <= 600).astype(int)


@dataclass
class Mechanics:
    W_out: np.ndarray
    W_pass: np.ndarray
    pools: dict                    # (cls, bin) -> array [n_plays, elapsed, yds_ratio, n_pass]
    pools_cls: dict                # cls -> same (fallback)
    start_pools: dict              # prev cls group -> start yardline_100 array
    pass_pools: list               # per field bucket: arrays (complete, yds, sack)
    run_pools: list                # per field bucket: yards
    lg_ypt: float
    lg_ypc: float
    xp: dict
    meta: dict = field(default_factory=dict)


def fit_mechanics(drives: pd.DataFrame, plays: pd.DataFrame, xp: dict, min_pool: int = 40) -> Mechanics:
    d = drives
    X = drive_features(d.start_yl, d.sd, d.half_rem, d.off_adj, d.def_adj, d.imp_adj)
    W_out = fit_softmax(X, d.cls.values, K_OUT, l2=1.0)
    pl = plays[plays.yardline_100.notna() & plays.score_differential.notna()]
    Xp = play_features(pl.yardline_100, pl.score_differential, pl.half_seconds_remaining, pl.qtr)
    W_pass = fit_softmax(Xp, pl.is_pass.values.astype(int), 2, l2=1.0)
    lb = lead_bin(d.sd, d.half_rem)
    ratio = np.where(d.start_yl > 0, d.yds / d.start_yl.clip(lower=1), 0.0)
    arr = np.column_stack([d.n_plays.clip(lower=1), d.elapsed, ratio, d.n_pass])
    pools, pools_cls = {}, {}
    for c in range(K_OUT):
        m = (d.cls == c).values
        pools_cls[c] = arr[m] if m.sum() else arr
        for b in range(8):
            mm = m & (lb == b)
            pools[(c, b)] = arr[mm] if mm.sum() >= min_pool else pools_cls[c]
    grp = lambda c: 0 if c in (0, 1, 4) else (1 if c == 2 else 2)
    nxt = d.dropna(subset=["next_start_yl"])
    start_pools = {g: nxt[nxt.cls.map(grp) == g].next_start_yl.values for g in range(3)}
    first = d.groupby("game_id").head(1)
    start_pools["kick"] = first.start_yl.values
    pa = pl[(pl.is_pass == 1)]
    bk = _ybucket(pa.yardline_100.values)
    pass_pools = []
    for b in range(len(YL_EDGES) + 1):
        x = pa[bk == b]
        pass_pools.append((x.complete.values.astype(float), x.pyds.values.astype(float), x.sack.values.astype(float)))
    ru = pl[pl.is_pass == 0]
    br = _ybucket(ru.yardline_100.values)
    run_pools = [ru[br == b].pyds.values.astype(float) for b in range(len(YL_EDGES) + 1)]
    t = pa[(pa.sack != 1) & pa.receiver_player_id.notna()]
    return Mechanics(W_out, W_pass, pools, pools_cls, start_pools, pass_pools, run_pools, float(t.pyds.mean()),
                     float(ru.pyds.mean()), xp, meta={"n_drives": int(len(d)), "n_plays": int(len(pl))})
