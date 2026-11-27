"""Scores, calibration, interval coverage, game-cluster bootstrap and power. Pure numpy/pandas."""
from __future__ import annotations

import numpy as np
import pandas as pd

EPS = 1e-3


def brier(p, h): return float(np.mean((np.asarray(p, float) - np.asarray(h, float)) ** 2))


def logloss_terms(p, h):
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS); h = np.asarray(h, float)
    return -(h * np.log(p) + (1 - h) * np.log(1 - p))


def logloss(p, h): return float(np.mean(logloss_terms(p, h)))


def cluster_sums(values, clusters):
    cl, ci = np.unique(np.asarray(clusters), return_inverse=True)
    G = len(cl)
    return np.bincount(ci, weights=np.asarray(values, float), minlength=G), np.bincount(ci, minlength=G).astype(float)


def cluster_boot_mean(values, clusters, n_boot=2000, seed=11, ci=0.95):
    """Mean with game-cluster bootstrap CI (whole games resampled with replacement)."""
    S, C = cluster_sums(values, clusters)
    G = len(S)
    rng = np.random.default_rng(seed)
    W = np.stack([np.bincount(rng.integers(0, G, G), minlength=G) for _ in range(n_boot)]).astype(float)
    bm = (W @ S) / (W @ C)
    a = (1 - ci) / 2
    return {"n": int(C.sum()), "clusters": G, "mean": float(S.sum() / C.sum()),
            "lo": float(np.quantile(bm, a)), "hi": float(np.quantile(bm, 1 - a)), "se": float(bm.std(ddof=1))}


def paired_diff(meta, P, cand, base, mask=None, metric="brier", n_boot=2000, seed=5, ci=0.95):
    """Mean (cand - base) per-line loss; negative = candidate better. P: {model: p array aligned with meta}."""
    h = meta.hit.to_numpy()
    m = np.ones(len(meta), bool) if mask is None else np.asarray(mask)
    if metric == "brier":
        d = (P[cand] - h) ** 2 - (P[base] - h) ** 2
    else:
        d = logloss_terms(P[cand], h) - logloss_terms(P[base], h)
    return cluster_boot_mean(d[m], meta.game_id.to_numpy()[m], n_boot=n_boot, seed=seed, ci=ci)


def score_table(meta, P, by, models=None, mask=None):
    rows = []
    sel = np.ones(len(meta), bool) if mask is None else np.asarray(mask)
    for key, idx in meta[sel].groupby(by).groups.items():
        pos = meta.index.get_indexer(idx)
        for m in (models or P):
            p = P[m][pos]; h = meta.hit.to_numpy()[pos]
            rows.append({**(dict(zip(by, key if isinstance(key, tuple) else (key,)))), "model": m, "n": len(pos),
                         "mean_p": float(p.mean()), "hit": float(h.mean()), "brier": brier(p, h),
                         "logloss": logloss(p, h)})
    return pd.DataFrame(rows)


def calibration_table(meta, P, model, nbins=10, mask=None):
    """Equal-width bins of predicted p: n, mean p, observed hit rate; plus ECE (n-weighted |p - hit|)."""
    sel = np.ones(len(meta), bool) if mask is None else np.asarray(mask)
    p = P[model][sel]; h = meta.hit.to_numpy()[sel]
    b = np.minimum((p * nbins).astype(int), nbins - 1)
    rows = []
    for i in range(nbins):
        m = b == i
        if m.sum():
            rows.append({"bin": i, "n": int(m.sum()), "mean_p": float(p[m].mean()), "hit": float(h[m].mean())})
    t = pd.DataFrame(rows)
    ece = float((t.n * (t.mean_p - t.hit).abs()).sum() / t.n.sum()) if len(t) else float("nan")
    return t, ece


def ece(meta, P, model, mask=None): return calibration_table(meta, P, model, mask=mask)[1]


def coverage_table(imeta, cover, width, by=("market",)):
    """imeta: one row per player-game. cover/width: {model: {level: array}}."""
    rows = []
    for key, idx in imeta.groupby(list(by)).groups.items():
        pos = imeta.index.get_indexer(idx)
        for m in cover:
            for lev in cover[m]:
                rows.append({**dict(zip(by, key if isinstance(key, tuple) else (key,))), "model": m, "level": lev,
                             "n": len(pos), "coverage": float(cover[m][lev][pos].mean()),
                             "width": float(width[m][lev][pos].mean())})
    return pd.DataFrame(rows)


def mdd(se, power_z=0.8416, alpha_z=1.96):
    """Minimum detectable (true) difference at 80% power, two-sided 5%: (z_a + z_b) * SE."""
    return (alpha_z + power_z) * se


def power_from_pilot(pilot_se, pilot_clusters, target_clusters):
    """Scale a pilot cluster-bootstrap SE to a different number of game clusters (SE ~ 1/sqrt(G))."""
    return pilot_se * np.sqrt(pilot_clusters / target_clusters)
