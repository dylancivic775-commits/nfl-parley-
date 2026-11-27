"""Candidate and baseline predictive distributions for one market. Every model is ``fit(train_rows)`` on strictly
earlier seasons, then ``predict(test_rows)`` -> a Pred exposing ``sf(X, tag)`` = P(y >= X), ``cdf(X, tag)`` =
P(y <= X) and ``quant(q)``. Lines X are fixed from the trailing-six mean (``mu``) for every model so scores pair.

Baselines: M0 player-blind pool, M0b league hit rate, M1 trailing-six ratio pool (the POSTGAME-1126 estimator,
re-implemented here; tests check equality with ``nflbet.sgp_track.postgame``).
Candidates (pre-registered in docs/research/stage3_statistical_foundations.md):
  a1 / a2  empirical-Bayes shrinkage of the trailing mean toward the market / (market, usage tier) mean
  b        workload x efficiency simulation
  c        new-starter comparable-transition pool
  d1 / d2  early-exit mixture (recency-weighted pi; d2 adds a pre-game injury-listing multiplier)
  e        linear quantile regression y ~ mu on a 5%..95% grid, interpolated to a CDF
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize

MIN_POOL = 60            # min flagged comparables for (c); min exit-component n for (d)
LOW_FRAC = 0.5           # early-exit game: volume < 0.5 * trailing mean volume
RECENT_SEASONS = 2       # (d) pi uses the last 2 training seasons
MC_DRAWS = 1500
QGRID = np.round(np.arange(0.05, 0.951, 0.05), 2)


# ------------------------------------------------------------------ distributions in ratio space
class EmpDist:
    def __init__(self, ratios):
        self.pool = np.sort(np.asarray(ratios, float))
        if len(self.pool) == 0:
            raise ValueError("empty pool")

    def sf(self, r): return 1 - np.searchsorted(self.pool, r, side="left") / len(self.pool)
    def cdf(self, r): return np.searchsorted(self.pool, r, side="right") / len(self.pool)
    def ppf(self, q): return np.quantile(self.pool, q)


class MixDist:
    """Finite mixture of EmpDists. Quantiles by exact inversion of the mixture CDF over the pooled atoms."""

    def __init__(self, parts):
        w = np.array([p[0] for p in parts], float)
        self.w = w / w.sum(); self.d = [p[1] for p in parts]
        self.pts = np.unique(np.concatenate([d.pool for d in self.d]))   # exact: smallest atom with cdf >= q
        self._cdf = self.cdf(self.pts)

    def sf(self, r): return sum(w * d.sf(r) for w, d in zip(self.w, self.d))
    def cdf(self, r): return sum(w * d.cdf(r) for w, d in zip(self.w, self.d))

    def ppf(self, q):
        q = np.atleast_1d(q)
        return self.pts[np.clip(np.searchsorted(self._cdf, q - 1e-12, side="left"), 0, len(self.pts) - 1)]


class RatioPred:
    """y ~ center_i * R_{g(i)} with R drawn from per-row distribution index ``g``."""

    def __init__(self, center, gidx, dists):
        self.c = np.asarray(center, float); self.g = np.asarray(gidx); self.dists = dists

    def _apply(self, X, f):
        out = np.empty(len(self.c))
        for gi in np.unique(self.g):
            m = self.g == gi
            out[m] = f(self.dists[gi], X[m] / self.c[m])
        return out

    def sf(self, X, tag=None): return self._apply(np.asarray(X, float), lambda d, r: d.sf(r))
    def cdf(self, X, tag=None): return self._apply(np.asarray(X, float), lambda d, r: d.cdf(r))

    def quant(self, q):
        out = np.empty(len(self.c))
        for gi in np.unique(self.g):
            m = self.g == gi
            out[m] = self.dists[gi].ppf(q) * self.c[m]
        return out


class SamplePred:
    """Monte-Carlo samples (n, S)."""

    def __init__(self, s): self.s = s
    def sf(self, X, tag=None): return (self.s >= np.asarray(X)[:, None]).mean(1)
    def cdf(self, X, tag=None): return (self.s <= np.asarray(X)[:, None]).mean(1)
    def quant(self, q): return np.quantile(self.s, q, axis=1)


class KnotPred:
    """Per-row quantile knots (levels, values[n, L]) -> piecewise-linear CDF."""

    def __init__(self, vals):
        v = np.maximum.accumulate(np.sort(vals, axis=1), axis=1)
        left = np.zeros((len(v), 1))                                   # level 0 at 0 yards
        right = v[:, -1:] + 2 * np.maximum(v[:, -1:] - v[:, -2:-1], 1.0)  # level 1 beyond the 95% quantile
        self.v = np.hstack([left, v, right]) + np.arange(v.shape[1] + 2) * 1e-9
        self.lv = np.concatenate([[0.0], QGRID, [1.0]])

    def cdf(self, X, tag=None):
        return np.array([np.interp(x, row, self.lv) for x, row in zip(np.asarray(X, float), self.v)])

    def sf(self, X, tag=None): return 1 - self.cdf(np.asarray(X, float) - 1e-9)

    def quant(self, q):
        j = int(np.argmin(abs(self.lv - q)))
        return self.v[:, j]


class ConstPred:
    def __init__(self, n, rates): self.n = n; self.r = rates
    def sf(self, X, tag): return np.full(self.n, self.r[("sf", tag)])
    def cdf(self, X, tag): return np.full(self.n, self.r[("cdf", tag)])
    def quant(self, q): return None


# ------------------------------------------------------------------ helpers
def ratio(df): return (df.y / df.mu).to_numpy()


def tag_lines(df, ks, tail):
    """Line values by tag for rows ``df`` (fixed from mu so they are identical across models)."""
    out = {k: np.floor(df.mu.to_numpy() * k) + 0.5 for k in ks}
    out["tail"] = tail * df.mu.to_numpy()
    return out


def mom_shrinkage(mu, n, prior, y, player):
    """Method-of-moments empirical-Bayes variance components.
    mu: trailing mean of n earlier games per row; prior: the row's prior mean; y: next-game outcome;
    player: id per row. sigma2 = pooled within-player variance of y; tau2 = E[(mu - prior)^2] - sigma2 * E[1/n].
    Returns (sigma2, tau2, k) with k = sigma2 / tau2 = prior sample size in games."""
    df = pd.DataFrame({"p": player, "y": y})
    g = df.groupby("p").y
    cnt = g.transform("size"); dev = (df.y - g.transform("mean")) ** 2
    keep = cnt >= 2
    dof = keep.sum() - df[keep].p.nunique()
    sigma2 = float(dev[keep].sum() / dof) if dof > 0 else float(np.var(y, ddof=1))
    tau2 = float(np.mean((np.asarray(mu) - np.asarray(prior)) ** 2) - sigma2 * np.mean(1.0 / np.asarray(n)))
    tau2 = max(tau2, sigma2 / 200.0)           # k capped at 200 games (= full shrinkage)
    return sigma2, tau2, sigma2 / tau2


def eb_center(mu, n, prior, k):
    w = n / (n + k)
    return w * mu + (1 - w) * prior


def mixture_pi(low, season, last_season, recent=RECENT_SEASONS):
    m = season > last_season - recent
    return float(low[m].mean()) if m.sum() else float(low.mean())


# ------------------------------------------------------------------ models
class M0Blind:
    name = "M0_blind"
    def fit(self, tr): self.pool = EmpDist(tr.y); return self
    def predict(self, te): return RatioPred(np.ones(len(te)), np.zeros(len(te), int), [self.pool])


class M0League:
    """Naive league rate: the training hit rate of each tagged line (no player information)."""
    name = "M0b_league_rate"
    def fit(self, tr, ks=(0.5, 0.8, 1.0, 1.3, 1.6), tail=0.2):
        L = tag_lines(tr, ks, tail); self.r = {}
        for k, X in L.items():
            if k == "tail":
                self.r[("cdf", k)] = float((tr.y.to_numpy() <= X).mean()); self.r[("sf", k)] = 0.0
            else:
                self.r[("sf", k)] = float((tr.y.to_numpy() >= X).mean()); self.r[("cdf", k)] = 0.0
        return self
    def predict(self, te): return ConstPred(len(te), self.r)


class M1Trailing6:
    name = "M1_trailing6"
    def fit(self, tr): self.pool = EmpDist(ratio(tr)); return self
    def predict(self, te): return RatioPred(te.mu.to_numpy(), np.zeros(len(te), int), [self.pool])


class Shrink:
    """(a) y ~ mu_eb * R, mu_eb = w*mu + (1-w)*prior, w = n/(n+k), k = sigma2/tau2 estimated by MoM on training."""

    def __init__(self, tiers: bool, method: str = "mom"):
        self.tiers = tiers; self.method = method
        self.name = f"{'a2_eb_mom' if method == 'mom' else 'a4_eb_mse'}_tier" if tiers else \
            ("a1_eb_mom_market" if method == "mom" else "a3_eb_mse_market")

    def _prior(self, df):
        if not self.tiers:
            return np.full(len(df), self.p0)
        t = np.digitize(df.vol_prior.to_numpy(), self.edges)
        return np.array([self.pt[i] for i in t])

    def fit(self, tr):
        self.p0 = float(tr.y.mean())
        self.edges = np.quantile(tr.vol_prior, [1 / 3, 2 / 3])
        t = np.digitize(tr.vol_prior.to_numpy(), self.edges)
        self.pt = {i: float(tr.y[t == i].mean()) if (t == i).sum() >= 30 else self.p0 for i in range(3)}
        pr = self._prior(tr)
        self.sigma2, self.tau2, self.k = mom_shrinkage(tr.mu.to_numpy(), tr.n6.to_numpy(), pr, tr.y.to_numpy(),
                                                       tr.player_id.to_numpy())
        if self.method == "mse":   # k = the prior size minimising training squared error of the shrunk mean
            grid = (0, 0.25, 0.5, 1, 1.5, 2, 3, 4, 6, 8, 12, 20, 50, 200)
            err = [float(np.mean((tr.y.to_numpy() - eb_center(tr.mu.to_numpy(), tr.n6.to_numpy(), pr, g)) ** 2))
                   for g in grid]
            self.k = float(grid[int(np.argmin(err))])
        c = eb_center(tr.mu.to_numpy(), tr.n6.to_numpy(), pr, self.k)
        self.pool = EmpDist(tr.y.to_numpy() / c)
        return self

    def predict(self, te):
        c = eb_center(te.mu.to_numpy(), te.n6.to_numpy(), self._prior(te), self.k)
        return RatioPred(c, np.zeros(len(te), int), [self.pool])


class Workload:
    """(b) y = V * E. V = round(vol_prior * rv), rv from the training volume-ratio pool; E = shrunk yards per
    opportunity * re, re drawn from the training efficiency-ratio pool of the same volume-ratio quintile."""
    name = "b_workload_eff"

    def __init__(self, seed=7): self.seed = seed

    def _ypo(self, df, k):
        return (df.s_y.to_numpy() + k * self.pos) / (df.s_vol.to_numpy() + k)

    def fit(self, tr):
        self.pos = float(tr.y.sum() / max(tr.vol.sum(), 1))
        actual = tr.y.to_numpy() / np.maximum(tr.vol.to_numpy(), 1)
        ok = tr.vol.to_numpy() > 0
        best = None
        for k in (0, 5, 10, 20, 40, 80, 160, 320, 640, 1280):          # pseudo-opportunities, chosen on TRAINING data only
            e = float(np.sum(tr.vol.to_numpy()[ok] * (actual[ok] - self._ypo(tr, k)[ok]) ** 2))
            if best is None or e < best[0]:
                best = (e, k)
        self.k = best[1]
        self.rv = tr.vol.to_numpy() / tr.vol_prior.to_numpy()
        self.edges = np.quantile(self.rv, [0.2, 0.4, 0.6, 0.8])
        re = np.where(ok, actual / np.maximum(self._ypo(tr, self.k), 1e-6), 1.0)
        b = np.digitize(self.rv, self.edges)
        self.re = {i: re[(b == i) & ok] for i in range(5)}
        for i in range(5):
            if len(self.re[i]) < 20:
                self.re[i] = re[ok]
        return self

    def predict(self, te):
        rng = np.random.default_rng(self.seed)
        n = len(te)
        v = np.round(te.vol_prior.to_numpy()[:, None] * rng.choice(self.rv, size=(n, MC_DRAWS)))
        b = np.digitize(v / te.vol_prior.to_numpy()[:, None], self.edges)
        re = np.empty((n, MC_DRAWS))
        for i in range(5):
            m = b == i
            re[m] = rng.choice(self.re[i], size=int(m.sum()))
        e = self._ypo(te, self.k)[:, None]
        return SamplePred((v * e * re).astype(np.float32))


class NewStarter:
    """(c) rows flagged new_starter (incumbent Out per pre-game report, or last-game volume >= 2x baseline) use the
    ratio pool of historically flagged rows of the same market when >= MIN_POOL exist; others use M1."""
    name = "c_new_starter"

    def fit(self, tr):
        self.base = EmpDist(ratio(tr))
        f = tr[tr.new_starter == 1]
        self.n_comp = len(f)
        self.flag = EmpDist(ratio(f)) if len(f) >= MIN_POOL else None
        return self

    def predict(self, te):
        g = ((te.new_starter.to_numpy() == 1) & (self.flag is not None)).astype(int)
        return RatioPred(te.mu.to_numpy(), g, [self.base, self.flag or self.base])


class ExitMixture:
    """(d) explicit early-exit mixture. Exit game = volume < 0.5 * trailing mean volume (injury, benching, game
    state). R ~ (1-pi) N + pi E with N, E the training ratio pools of non-exit / exit games and pi estimated from
    the last two training seasons (d1) and, for d2, multiplied by the training exit-rate ratio of rows listed
    Questionable/Doubtful on the final pre-game injury report vs unlisted rows."""

    def __init__(self, injury: bool): self.injury = injury; self.name = "d2_exit_mix_inj" if injury else "d1_exit_mix"

    def fit(self, tr):
        r = ratio(tr)
        low = (tr.vol.to_numpy() < LOW_FRAC * tr.vol_prior.to_numpy())
        self.n_exit = int(low.sum())
        self.ok = self.n_exit >= MIN_POOL
        if not self.ok:
            self.base = EmpDist(r); return self
        self.N = EmpDist(r[~low]); self.E = EmpDist(r[low])
        self.pi = mixture_pi(low, tr.season.to_numpy(), int(tr.season.max()))
        listed = tr.inj.isin(["Questionable", "Doubtful", "Out"]).to_numpy()
        self.rate_all = float(low.mean())
        self.rate_unlisted = float(low[~listed].mean()) if (~listed).sum() >= 40 else self.rate_all
        self.rate_listed = float(low[listed].mean()) if (listed.sum() >= 40) else self.rate_all
        return self

    def predict(self, te):
        if not self.ok:
            return RatioPred(te.mu.to_numpy(), np.zeros(len(te), int), [self.base])
        listed = te.inj.isin(["Questionable", "Doubtful", "Out"]).to_numpy()
        if self.injury:   # pi_g = recent pi x (training exit rate of the injury-listing group / overall exit rate)
            pi_u = min(self.pi * self.rate_unlisted / self.rate_all, 0.5)
            pi_l = min(self.pi * self.rate_listed / self.rate_all, 0.5)
        else:
            pi_u = pi_l = self.pi
        dists = [MixDist([(1 - pi_u, self.N), (pi_u, self.E)]), MixDist([(1 - pi_l, self.N), (pi_l, self.E)])]
        return RatioPred(te.mu.to_numpy(), listed.astype(int), dists)


def _checkloss(par, X, y, q):
    r = y - (par[0] + par[1] * X)
    return float(np.mean(np.maximum(q * r, (q - 1) * r)))


class QuantReg:
    """(e) linear quantile regression of y on mu for each level in QGRID (Nelder-Mead on the check loss), sorted to
    avoid crossing, interpolated to a CDF with a 0-yard left knot and a 2x(Q95-Q90) right tail."""
    name = "e_quantile_reg"

    def fit(self, tr):
        X = tr.mu.to_numpy(); y = tr.y.to_numpy(); s = float(np.std(X)) or 1.0
        self.par = []
        for q in QGRID:
            b0 = float(np.quantile(y / X, q))
            res = minimize(_checkloss, [0.0, b0], args=(X, y, q), method="Nelder-Mead",
                           options={"xatol": 1e-3, "fatol": 1e-6, "maxiter": 400})
            self.par.append(res.x)
        self.par = np.array(self.par)
        return self

    def predict(self, te):
        vals = self.par[None, :, 0] + self.par[None, :, 1] * te.mu.to_numpy()[:, None]
        return KnotPred(np.maximum(vals, 0.0))


def baselines():
    return [M0Blind(), M0League(), M1Trailing6()]


def candidates():
    return [Shrink(False), Shrink(True), Shrink(False, "mse"), Shrink(True, "mse"), Workload(), NewStarter(), ExitMixture(False), ExitMixture(True),
            QuantReg()]


CANDIDATE_NAMES = ["a1_eb_mom_market", "a2_eb_mom_tier", "a3_eb_mse_market", "a4_eb_mse_tier", "b_workload_eff", "c_new_starter", "d1_exit_mix", "d2_exit_mix_inj",
                   "e_quantile_reg"]
