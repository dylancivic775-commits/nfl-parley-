"""STAGE4-TD model math: team TD rate (Poisson regression), availability, share model (NNLS), probability maps,
baselines. Pure numpy/pandas/scipy; every fit uses only the training seasons it is handed."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import nnls

POS = ("QB", "RB", "WR", "TE")
K_TEAM = 8.0          # shrink pseudo-games for team offence / defence rates (fixed, not tuned)
K_PASS = 3.0          # pseudo-games for the pass-TD share
M_BASE = 4.0          # pseudo-games for the player trailing-rate baseline
ROLE_OUT_MIN = 0.10   # same-position unavailable teammates holding >= 10% of team opportunities => role change
INF = float("inf")


@dataclass(frozen=True)
class Cfg:
    W: int = 8
    c: float = 1.0
    team: str = "both"       # trail | mkt | both | const
    redist: int = 0
    r_base: float = INF
    r_role: float = INF

    def key(self):
        return f"W{self.W}_c{self.c}_{self.team}_rd{self.redist}_r{self.r_base}_{self.r_role}"


# ------------------------------------------------------------------ probability math
def p_any(mu, r=INF):
    """P(N >= 1) for a Poisson (r=inf) or gamma-mixed Poisson / negative binomial (mean mu, shape r)."""
    mu = np.maximum(np.asarray(mu, float), 0.0)
    r = np.broadcast_to(np.asarray(r, float), mu.shape)
    out = np.empty_like(mu)
    f = np.isinf(r)
    out[f] = 1 - np.exp(-mu[f])
    out[~f] = 1 - (1 + mu[~f] / r[~f]) ** (-r[~f])
    return out


def p_exact1(mu, r=INF):
    mu = np.maximum(np.asarray(mu, float), 0.0)
    r = np.broadcast_to(np.asarray(r, float), mu.shape)
    out = np.empty_like(mu)
    f = np.isinf(r)
    out[f] = mu[f] * np.exp(-mu[f])
    out[~f] = mu[~f] * (1 + mu[~f] / r[~f]) ** (-r[~f] - 1)
    return out


def p_two_plus(mu, r=INF):
    return np.clip(p_any(mu, r) - p_exact1(mu, r), 0.0, 1.0)


# ------------------------------------------------------------------ team distribution
def poisson_fit(X, y, iters=50, ridge=1e-8):
    """IRLS Poisson regression with log link; X includes the intercept column."""
    X = np.asarray(X, float); y = np.asarray(y, float)
    b = np.zeros(X.shape[1]); b[0] = np.log(max(y.mean(), 1e-6))
    for _ in range(iters):
        mu = np.exp(np.clip(X @ b, -20, 20))
        z = X @ b + (y - mu) / mu
        A = X.T @ (X * mu[:, None]) + ridge * np.eye(X.shape[1])
        nb = np.linalg.solve(A, X.T @ (mu * z))
        if np.max(np.abs(nb - b)) < 1e-9:
            b = nb; break
        b = nb
    return b


def team_design(tg: pd.DataFrame, L: float, variant: str, fill_imp: float):
    """Design matrix for the team TD regression. lam_trail = off_rate(team) x def_rate(opponent) / L, with both rates
    shrunk toward the league mean L by K_TEAM pseudo-games (trailing 16 games; shift(1) so earlier games only)."""
    t = tg.sort_values(["team", "tidx"]).copy()
    g = t.groupby("team", sort=False)
    n = g.tidx.transform(lambda s: s.shift(1).rolling(16, min_periods=1).count()).fillna(0)
    so = g.off_td.transform(lambda s: s.shift(1).rolling(16, min_periods=1).sum()).fillna(0)
    sd = g.allowed.transform(lambda s: s.shift(1).rolling(16, min_periods=1).sum()).fillna(0)
    t["off_rate"] = (so + K_TEAM * L) / (n + K_TEAM)
    t["def_rate"] = (sd + K_TEAM * L) / (n + K_TEAM)
    d = t[["game_id", "opp", "def_rate"]].rename(columns={"opp": "team", "def_rate": "opp_def"})
    t = t.merge(d, on=["game_id", "team"], how="left")
    t["opp_def"] = t.opp_def.fillna(L)
    t["lam_trail"] = t.off_rate * t.opp_def / L
    imp = t.imp.fillna(fill_imp).clip(lower=3.0)
    cols = [np.ones(len(t))]
    if variant in ("trail", "both"):
        cols.append(np.log(t.lam_trail.to_numpy()))
    if variant in ("mkt", "both"):
        cols.append(np.log(imp.to_numpy()))
    return t, np.column_stack(cols)


def fit_team(tg: pd.DataFrame, train_seasons, variant: str):
    """Returns (tg with columns lam [and lam_trail], info). L / fill value come from training seasons only."""
    tr = tg.season.isin(train_seasons)
    L = float(tg.loc[tr, "off_td"].mean())
    fill = float(tg.loc[tr, "imp"].mean())
    t, X = team_design(tg, L, variant, fill)
    trm = t.season.isin(train_seasons).to_numpy()
    b = poisson_fit(X[trm], t.off_td.to_numpy()[trm])
    t["lam"] = np.exp(np.clip(X @ b, -20, 20))
    mu = t.lam.to_numpy()[trm]; y = t.off_td.to_numpy()[trm]
    num = float(np.sum(mu ** 2)); den = float(np.sum((y - mu) ** 2 - mu))
    r_team = num / den if den > 1e-9 else INF
    return t, {"L": L, "beta": b.tolist(), "r_team": r_team, "fill_imp": fill}


def poisson_deviance(y, mu):
    y = np.asarray(y, float); mu = np.maximum(np.asarray(mu, float), 1e-9)
    t = np.where(y > 0, y * np.log(np.where(y > 0, y, 1) / mu), 0.0)
    return float(np.mean(2 * (t - (y - mu))))


# ------------------------------------------------------------------ availability and shares
def avail_weight(inj: pd.Series, p_doubtful: float) -> np.ndarray:
    return np.where(inj == "Out", 0.0, np.where(inj == "Doubtful", p_doubtful, 1.0))


def doubtful_play_rate(df: pd.DataFrame) -> float:
    d = df[df.inj == "Doubtful"]
    return float(d.played.mean()) if len(d) >= 20 else 0.1


FCOLS = ["f_car", "f_rz_car", "f_gl_car", "f_tgt", "f_rz_tgt", "f_gl_tgt"]


def redistributed_features(df: pd.DataFrame, a: np.ndarray, on: bool) -> np.ndarray:
    """Feature matrix after availability. off: f. on: f * S_total / S_available within (game, team, position), i.e. the
    unavailable teammate's trailing share is spread over the available same-position players proportionally (mass
    conserved). The weight ``a`` itself is applied later, to mu."""
    F = df[FCOLS].to_numpy(float)
    if not on:
        return F
    key = df.game_id.astype(str) + "|" + df.team + "|" + df.position
    out = F.copy()
    A = pd.DataFrame(F * a[:, None]); T = pd.DataFrame(F)
    s_av = A.groupby(key.to_numpy()).transform("sum").to_numpy()
    s_tot = T.groupby(key.to_numpy()).transform("sum").to_numpy()
    ok = s_av > 1e-12
    out[ok] = F[ok] * s_tot[ok] / s_av[ok]
    return out


def fit_weights(df: pd.DataFrame, F: np.ndarray, lam: np.ndarray, y: np.ndarray, a: np.ndarray):
    """Per-position non-negative weights w_pos so that lam * F @ w ~ y (least squares) on available training rows."""
    W = {}
    for p in POS:
        m = ((df.position == p) & (a >= 1.0)).to_numpy()
        if m.sum() < 30:
            W[p] = np.zeros(F.shape[1]); continue
        X = F[m] * lam[m, None]
        w, _ = nnls(X, y[m].astype(float))
        W[p] = w
    return W


def mu_from_weights(df, F, lam, a, W):
    w = np.vstack([W[p] for p in df.position]) if len(df) else np.zeros((0, F.shape[1]))
    return a * lam * np.einsum("ij,ij->i", F, w)


def r_vector(df, cfg: Cfg):
    rc = (df.opp_share_out >= ROLE_OUT_MIN).to_numpy()
    return np.where(rc, cfg.r_role, cfg.r_base)


# ------------------------------------------------------------------ baselines
def pos_rate(df, hit):
    d = pd.DataFrame({"pos": df.position.to_numpy(), "h": hit})
    return d.groupby("pos").h.mean().to_dict()


def baseline_b1(test: pd.DataFrame, rates: dict) -> np.ndarray:
    pr = test.position.map(rates).fillna(np.mean(list(rates.values()))).to_numpy()
    return (test.w_tdg.to_numpy() + M_BASE * pr) / (test.n_present.to_numpy() + M_BASE)


def role_rates(train: pd.DataFrame, hit: np.ndarray):
    d = pd.DataFrame({"k": train.position + "|" + train.role.astype(int).astype(str), "h": hit})
    return d.groupby("k").h.mean().to_dict()


def baseline_b2(test: pd.DataFrame, rr: dict, pr: dict) -> np.ndarray:
    k = test.position + "|" + test.role.astype(int).astype(str)
    return k.map(rr).fillna(test.position.map(pr)).fillna(np.mean(list(pr.values()))).to_numpy()
