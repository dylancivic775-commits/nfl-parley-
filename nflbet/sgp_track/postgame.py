"""POSTGAME-1126 research: weather effects, conditional alt-line distributions, role-change uncertainty,
joint (shared-factor) probabilities. Research only; free local data (data/raw); no network; no production imports.

Leakage rules (tested in tests/test_postgame_research.py):
  * mu (trailing-six mean) and the volume filter use only EARLIER games of the player (shift(1)).
  * Pools (ratio distributions, copula correlations) are fit on seasons strictly before the test season.
  * Weather is the recorded game weather (a proxy for a forecast; forecast error is NOT modelled).
  * Role change uses the pregame injury report (Out) and trailing usage through the previous game.
"""
from __future__ import annotations

import glob
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

RAW = Path(__file__).resolve().parents[2] / "data" / "raw"
COLS = ["player_id", "player_display_name", "position", "season", "week", "season_type", "game_id", "team",
        "opponent_team", "attempts", "completions", "passing_yards", "passing_tds", "carries", "rushing_yards",
        "targets", "receptions", "receiving_yards"]
NUM = COLS[9:]
MARKETS = {  # name: (positions, stat, min_mu, volume column, min trailing volume)  -- same floors as analysis.SPECS
    "QB pass yds": (("QB",), "passing_yards", 150.0, "attempts", 15),
    "WR/TE rec yds": (("WR", "TE"), "receiving_yards", 25.0, "targets", 3),
    "RB rush yds": (("RB",), "rushing_yards", 25.0, "carries", 6)}
KS = (0.5, 0.8, 1.0, 1.3, 1.6)  # line = floor(k*mu)+0.5; fixed a priori. low: 0.5,0.8  mid: 1.0  high: 1.3,1.6
TAIL = 0.2  # near-zero tail event: y <= TAIL * mu
MIN_POOL = 200   # fixed a priori: smaller conditional pools fall back to the global pool
MIN_POOL_ROLE = 30
WIND_HI, COLD = 15.0, 40.0
OPP_LO, OPP_HI = 0.93, 1.07


# ------------------------------------------------------------------ data
def weather_bucket(roof, temp, wind) -> str:
    if roof in ("dome", "closed"):
        return "indoor"
    if roof not in ("outdoors", "open") or pd.isna(wind) or pd.isna(temp):
        return "unknown"
    if wind >= WIND_HI:
        return "windy"
    if temp < COLD:
        return "cold"
    return "mild"


def load_panel(raw: Path = RAW) -> pd.DataFrame:
    fs = sorted(glob.glob(str(raw / "stats_player_week_*.csv")))
    df = pd.concat([pd.read_csv(f, usecols=lambda c: c in COLS) for f in fs], ignore_index=True)
    df = df[(df.season_type == "REG") & df.position.isin(["QB", "RB", "WR", "TE"])].copy()
    for c in NUM:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    g = pd.read_csv(raw / "games.csv", usecols=["game_id", "roof", "temp", "wind"])
    g["wx"] = [weather_bucket(r, t, w) for r, t, w in zip(g.roof, g.temp, g.wind)]
    df = df.merge(g[["game_id", "wx", "temp", "wind", "roof"]], on="game_id", how="left")
    df["wx"] = df.wx.fillna("unknown")
    return df.sort_values(["season", "week", "player_id"]).reset_index(drop=True)


def load_out(raw: Path = RAW) -> set:
    fs = sorted(glob.glob(str(raw / "injuries_*.csv")))
    inj = pd.concat([pd.read_csv(f, usecols=["season", "week", "gsis_id", "report_status"]) for f in fs])
    inj = inj[inj.report_status == "Out"]
    return set(zip(inj.season, inj.week, inj.gsis_id))


def add_trailing(df: pd.DataFrame, window: int = 6) -> pd.DataFrame:
    """Adds prior-games-only mu / volume columns for every stat (shift(1) then rolling)."""
    d = df.sort_values(["season", "week"]).copy()
    g = d.groupby("player_id")
    for c in ("passing_yards", "attempts", "rushing_yards", "carries", "receiving_yards", "targets"):
        d["mu_" + c] = g[c].transform(lambda s: s.shift(1).rolling(window, min_periods=3).mean())
    return d


def add_role_change(df: pd.DataFrame, out: set) -> pd.DataFrame:
    """role_change=1 for a non-holder when the team's trailing-4 top holder (carries for RB, targets for WR/TE/RB,
    share >= 0.2, measured through the previous team game) is on the Out list this week. Mirrors analysis.py (b)."""
    d = df.copy()
    d["role_change"] = 0
    for stat, pos in (("carries", ["RB"]), ("targets", ["WR", "TE", "RB"])):
        t = d[d.position.isin(pos)].sort_values(["season", "week"]).copy()
        t["roll"] = t.groupby("player_id")[stat].transform(lambda s: s.rolling(4, min_periods=3).mean())
        flag = {}
        for (s, tm), g in t.groupby(["season", "team"]):
            weeks = sorted(g.week.unique())
            for prev, w in zip(weeks[:-1], weeks[1:]):
                pr = g[(g.week == prev) & g.roll.notna()]
                if len(pr) < 3 or pr.roll.sum() <= 0:
                    continue
                share = pr.roll / pr.roll.sum()
                top = pr.loc[share.idxmax()]
                if share.max() >= 0.2 and (s, w, top.player_id) in out:
                    flag[(s, tm, w)] = top.player_id
        key = list(zip(d.season, d.team, d.week))
        hit = np.array([(k in flag and flag[k] != p) for k, p in zip(key, d.player_id)])
        if stat == "carries":
            hit &= (d.position == "RB").to_numpy()
        else:
            hit &= d.position.isin(["WR", "TE", "RB"]).to_numpy()
        d["role_change"] |= hit.astype(int)
    return d


def add_opp_def(df: pd.DataFrame) -> pd.DataFrame:
    """Opponent defence: trailing-8 yards allowed per game by position group relative to league (prior games only)."""
    d = df.copy()
    d["opp_bin"] = "unknown"
    for pos, stat in ((["QB"], "passing_yards"), (["WR", "TE"], "receiving_yards"), (["RB"], "rushing_yards")):
        allowed = d[d.position.isin(pos)].groupby(["season", "week", "opponent_team"])[stat].sum().reset_index()
        allowed = allowed.sort_values(["season", "week"])
        allowed["roll"] = allowed.groupby("opponent_team")[stat].transform(
            lambda s: s.shift(1).rolling(8, min_periods=4).mean())
        allowed["rel"] = allowed.roll / allowed.groupby(["season", "week"]).roll.transform("mean")
        allowed["b"] = np.where(allowed.rel.isna(), "unknown", np.where(allowed.rel < OPP_LO, "tough",
                                np.where(allowed.rel > OPP_HI, "soft", "avg")))
        m = d.merge(allowed[["season", "week", "opponent_team", "b"]], on=["season", "week", "opponent_team"],
                    how="left")
        sel = d.position.isin(pos).to_numpy()
        d.loc[sel, "opp_bin"] = m.b.fillna("unknown").to_numpy()[sel]
    return d


def build(raw: Path = RAW) -> pd.DataFrame:
    return add_opp_def(add_role_change(add_trailing(load_panel(raw)), load_out(raw)))


def market_rows(panel: pd.DataFrame, name: str) -> pd.DataFrame:
    pos, stat, min_mu, vol, min_vol = MARKETS[name]
    d = panel[panel.position.isin(pos)].copy()
    d["mu"] = d["mu_" + stat]
    d["vol_prior"] = d["mu_" + vol]
    d = d[(d.vol_prior >= min_vol) & (d.mu >= min_mu)].copy()
    d["y"] = d[stat]
    d["market"] = name
    return d[["market", "player_id", "player_display_name", "team", "opponent_team", "game_id", "season", "week",
              "mu", "vol_prior", "y", "wx", "role_change", "opp_bin"]].reset_index(drop=True)


# ------------------------------------------------------------------ cluster bootstrap helpers
def boot_group_means(df: pd.DataFrame, value: str, group: str, cluster: str = "game_id", ref: str | None = None,
                     n_boot: int = 1000, seed: int = 11) -> pd.DataFrame:
    """Mean of `value` per group with game-cluster bootstrap 95% CI; optional difference vs group `ref`."""
    d = df[[value, group, cluster]].dropna()
    cl, ci = np.unique(d[cluster].to_numpy(), return_inverse=True)
    groups = sorted(d[group].unique())
    G = len(cl)
    S = np.zeros((G, len(groups))); C = np.zeros((G, len(groups)))
    for j, gr in enumerate(groups):
        m = (d[group] == gr).to_numpy()
        S[:, j] = np.bincount(ci[m], weights=d[value].to_numpy()[m], minlength=G)
        C[:, j] = np.bincount(ci[m], minlength=G)
    rng = np.random.default_rng(seed)
    W = np.stack([np.bincount(rng.integers(0, G, G), minlength=G) for _ in range(n_boot)])
    with np.errstate(invalid="ignore", divide="ignore"):
        bm = (W @ S) / (W @ C)
        pm = S.sum(0) / C.sum(0)
    out = []
    for j, gr in enumerate(groups):
        r = {"group": gr, "n": int(C[:, j].sum()), "mean": pm[j],
             "lo": np.nanpercentile(bm[:, j], 2.5), "hi": np.nanpercentile(bm[:, j], 97.5)}
        if ref is not None and ref in groups and gr != ref:
            k = groups.index(ref)
            dd = bm[:, j] - bm[:, k]
            r.update(diff=pm[j] - pm[k], diff_lo=np.nanpercentile(dd, 2.5), diff_hi=np.nanpercentile(dd, 97.5))
        out.append(r)
    return pd.DataFrame(out)


# ------------------------------------------------------------------ (A) weather effects
def weather_effects(panel: pd.DataFrame, seasons, n_boot: int = 1000) -> dict[str, pd.DataFrame]:
    """Bucket means of outcome/trailing-mu (ratio) vs mild-outdoor reference; completion rate and team rush volume
    are handled analogously. Seasons given explicitly so the caller controls which period is touched."""
    p = panel[panel.season.isin(list(seasons)) & (panel.wx != "unknown")]
    res = {}
    for name, stat in (("QB pass yds / trailing", "QB pass yds"), ("WR/TE rec yds / trailing", "WR/TE rec yds")):
        r = market_rows(p, stat); r = r[r.wx != "unknown"]
        r["ratio"] = r.y / r.mu
        res[name] = boot_group_means(r, "ratio", "wx", ref="mild", n_boot=n_boot)
    q = p[(p.position == "QB") & (p.attempts >= 15) & (p.mu_attempts >= 15)].copy()
    q["td_ratio"] = q.passing_tds - q.passing_tds.mean()  # centred only for the CI helper; raw means also kept
    res["QB pass TDs per game"] = boot_group_means(q, "passing_tds", "wx", ref="mild", n_boot=n_boot)
    q["cmp_rate"] = q.completions / q.attempts
    res["QB completion rate (per game, att>=15)"] = boot_group_means(q, "cmp_rate", "wx", ref="mild", n_boot=n_boot)
    rb = p[p.position == "RB"].groupby(["game_id", "team", "wx", "season", "week"], as_index=False).carries.sum()
    rb = rb.sort_values(["season", "week"])
    rb["prior"] = rb.groupby("team").carries.transform(lambda s: s.shift(1).rolling(6, min_periods=3).mean())
    rb = rb.dropna(subset=["prior"]); rb["ratio"] = rb.carries / rb.prior
    res["Team RB carries / trailing-6"] = boot_group_means(rb, "ratio", "wx", ref="mild", n_boot=n_boot)
    return res


# ------------------------------------------------------------------ (E) distribution estimators
class RatioPool:
    """Empirical distribution of y/mu, optionally conditioned on a key with fallback to the global pool."""

    def __init__(self, train: pd.DataFrame, key: str | None, min_n: int = MIN_POOL):
        self.key = key
        r = (train.y / train.mu).to_numpy()
        self.glob = np.sort(r)
        self.pools = {}
        if key:
            for k, g in train.groupby(key):
                if len(g) >= min_n and k != "unknown":
                    self.pools[k] = np.sort((g.y / g.mu).to_numpy())

    def _apply(self, rows: pd.DataFrame, f) -> np.ndarray:
        out = np.empty(len(rows))
        keys = rows[self.key].to_numpy() if self.key else np.array(["_"] * len(rows))
        for k in np.unique(keys):
            m = keys == k
            out[m] = f(self.pools.get(k, self.glob), m)
        return out

    def sf(self, rows: pd.DataFrame, x: np.ndarray) -> np.ndarray:
        """P(ratio >= x)."""
        return self._apply(rows, lambda pool, m: 1 - np.searchsorted(pool, x[m], side="left") / len(pool))

    def cdf(self, rows, x) -> np.ndarray:
        """P(ratio <= x)."""
        return self._apply(rows, lambda pool, m: np.searchsorted(pool, x[m], side="right") / len(pool))

    def quant(self, rows, q: float) -> np.ndarray:
        return self._apply(rows, lambda pool, m: np.full(m.sum(), np.quantile(pool, q)))


class BlindPool:
    """Player-blind: empirical distribution of raw y for the market."""

    def __init__(self, train):
        self.pool = np.sort(train.y.to_numpy())

    def sf_abs(self, X): return 1 - np.searchsorted(self.pool, X, side="left") / len(self.pool)
    def cdf_abs(self, X): return np.searchsorted(self.pool, X, side="right") / len(self.pool)
    def quant(self, q): return np.quantile(self.pool, q)


MODELS = {"M1_trailing6": None, "M2_weather": "wx", "M3_role": "role_change", "M4_opp": "opp_bin"}


def predict_market(train: pd.DataFrame, test: pd.DataFrame, models=MODELS) -> pd.DataFrame:
    """Long frame: one row per (test row, k-line or tail event, model) with p and hit. Includes M0 blind and
    80% interval coverage columns (rows with k == 'int80')."""
    out = []
    fits = {m: RatioPool(train, key, MIN_POOL_ROLE if key == "role_change" else MIN_POOL)
            for m, key in models.items()}
    blind = BlindPool(train)
    mu = test.mu.to_numpy(); y = test.y.to_numpy()
    base = test[["market", "player_id", "game_id", "season", "week", "wx", "role_change", "opp_bin", "mu", "y"]]

    def emit(model, k, p, hit):
        e = base.copy(); e["model"] = model; e["k"] = k; e["p"] = np.clip(p, 0, 1); e["hit"] = hit.astype(float)
        out.append(e)

    for k in KS:
        X = np.floor(mu * k) + 0.5
        hit = y >= X
        emit("M0_blind", k, blind.sf_abs(X), hit)
        for m, f in fits.items():
            emit(m, k, f.sf(test, X / mu), hit)
    hit = y <= TAIL * mu
    emit("M0_blind", "tail", blind.cdf_abs(TAIL * mu), hit)
    for m, f in fits.items():
        emit(m, "tail", f.cdf(test, np.full(len(test), TAIL)), hit)
    for m, f in fits.items():  # 80% central interval coverage: p column = 1 if covered
        lo, hi = f.quant(test, 0.1) * mu, f.quant(test, 0.9) * mu
        emit(m, "int80", ((y >= lo) & (y <= hi)).astype(float), np.ones(len(y), bool))
    lo, hi = blind.quant(0.1), blind.quant(0.9)
    emit("M0_blind", "int80", ((y >= lo) & (y <= hi)).astype(float), np.ones(len(y), bool))
    return pd.concat(out, ignore_index=True)


def walk_forward(panel: pd.DataFrame, test_seasons, final_week_cut: int | None = None) -> pd.DataFrame:
    """Pools for each test season use ONLY earlier seasons. `final_week_cut`: drop 2026 weeks >= cut from test rows."""
    res = []
    for name in MARKETS:
        d = market_rows(panel, name)
        for ts in test_seasons:
            tr, te = d[d.season < ts], d[d.season == ts]
            if final_week_cut is not None:
                te = te[~((te.season == 2026) & (te.week >= final_week_cut))]
            if len(tr) < 500 or te.empty:
                continue
            res.append(predict_market(tr, te))
    return pd.concat(res, ignore_index=True)


def brier(p, h): return float(np.mean((np.asarray(p) - np.asarray(h)) ** 2))


def logloss(p, h, eps=1e-3):
    p = np.clip(np.asarray(p, float), eps, 1 - eps); h = np.asarray(h, float)
    return float(-np.mean(h * np.log(p) + (1 - h) * np.log(1 - p)))


def score_table(long: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    d = long[long.k != "int80"]
    return d.groupby(by + ["model"]).apply(lambda x: pd.Series({
        "n": len(x), "mean_p": x.p.mean(), "hit": x.hit.mean(), "brier": brier(x.p, x.hit),
        "logloss": logloss(x.p, x.hit)}), include_groups=False).reset_index()


def coverage_table(long: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    d = long[long.k == "int80"]
    return d.groupby(by + ["model"]).apply(lambda x: pd.Series({"n": len(x), "coverage": x.p.mean()}),
                                           include_groups=False).reset_index()


def paired_brier_diff(long: pd.DataFrame, cand: str, base: str = "M1_trailing6", mask=None, n_boot: int = 1000,
                      seed: int = 5, ks=None) -> dict:
    """Mean (brier_cand - brier_base) over lines, 95% CI by game-cluster bootstrap. Negative = candidate better."""
    d = long[(long.k != "int80") & long.model.isin([cand, base])]
    if ks is not None:
        d = d[d.k.isin(ks)]
    if mask is not None:
        d = d[mask(d)]
    key = ["market", "player_id", "game_id", "k"]
    a = d[d.model == cand].set_index(key); b = d[d.model == base].set_index(key)
    j = a[["p", "hit"]].join(b[["p"]], rsuffix="_b", how="inner").reset_index()
    if j.empty:
        return {"n": 0}
    j["dd"] = (j.p - j.hit) ** 2 - (j.p_b - j.hit) ** 2
    t = boot_group_means(j.assign(g="all"), "dd", "g", n_boot=n_boot, seed=seed).iloc[0]
    return {"n": int(t.n), "diff": float(t["mean"]), "lo": float(t.lo), "hi": float(t.hi),
            "brier_cand": brier(j.p, j.hit), "brier_base": brier(j.p_b, j.hit)}


# ------------------------------------------------------------------ (G) joint probability
def _pit(pool_sorted: np.ndarray, r: np.ndarray, rng) -> np.ndarray:
    lo = np.searchsorted(pool_sorted, r, side="left") / len(pool_sorted)
    hi = np.searchsorted(pool_sorted, r, side="right") / len(pool_sorted)
    return np.clip(lo + rng.random(len(r)) * (hi - lo), 1e-4, 1 - 1e-4)


def joint_pairs(panel: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Pregame-selected leg pairs in the same game (selection by trailing usage only; players must have a row,
    i.e. played - DNP legs would be voided by a book; this is survivorship that cannot be removed with this data)."""
    qb = market_rows(panel, "QB pass yds"); wr = market_rows(panel, "WR/TE rec yds"); rb = market_rows(panel, "RB rush yds")
    qb = qb.sort_values("vol_prior").drop_duplicates(["game_id", "team"], keep="last")
    wr1 = wr.sort_values("vol_prior").drop_duplicates(["game_id", "team"], keep="last")
    rb1 = rb.sort_values("vol_prior").drop_duplicates(["game_id", "team"], keep="last")
    sfx = ("_a", "_b")
    qq = qb.merge(qb, on="game_id", suffixes=sfx)
    qq = qq[qq.team_a < qq.team_b]
    qw = qb.merge(wr1, on=["game_id", "team"], suffixes=sfx)
    rq = rb1.merge(qb, on=["game_id", "team"], suffixes=sfx)
    return {"QB+QB (opposing)": qq, "QB+own WR1/TE1": qw, "RB1+own QB": rq}


def _legs(pair: pd.DataFrame, kind: str, k: float):
    """Return (mu_a, y_a, X_a, mu_b, y_b, X_b). QB+QB uses an ABSOLUTE 175 line; others the k*mu line."""
    ma, mb = pair.mu_a.to_numpy(), pair.mu_b.to_numpy()
    if kind.startswith("QB+QB"):
        Xa = Xb = np.full(len(pair), 174.5)  # "175+" on integer yards
    else:
        Xa, Xb = np.floor(ma * k) + 0.5, np.floor(mb * k) + 0.5
    return ma, pair.y_a.to_numpy(), Xa, mb, pair.y_b.to_numpy(), Xb


def fit_rho(train_pairs: pd.DataFrame, pool_a, pool_b, seed: int = 3) -> float:
    rng = np.random.default_rng(seed)
    za = norm.ppf(_pit(pool_a, (train_pairs.y_a / train_pairs.mu_a).to_numpy(), rng))
    zb = norm.ppf(_pit(pool_b, (train_pairs.y_b / train_pairs.mu_b).to_numpy(), rng))
    return float(np.corrcoef(za, zb)[0, 1])


def joint_prob(pa: np.ndarray, pb: np.ndarray, rho: float, n_sim: int = 20000, seed: int = 9) -> np.ndarray:
    """P(both hit) under a one-factor gaussian model z_i = l_i f + sqrt(1-l_i^2) e_i with l_a*l_b = rho
    (l_a = sqrt|rho|, l_b = sign(rho) sqrt|rho|). Marginals are pinned to pa, pb. rho = 0 -> product."""
    rng = np.random.default_rng(seed)
    f = rng.standard_normal(n_sim); ea = rng.standard_normal(n_sim); eb = rng.standard_normal(n_sim)
    la = np.sqrt(abs(rho)); lb = np.sign(rho) * la
    za = la * f + np.sqrt(1 - la ** 2) * ea; zb = lb * f + np.sqrt(1 - lb ** 2) * eb
    ta = norm.ppf(1 - np.clip(pa, 1e-4, 1 - 1e-4)); tb = norm.ppf(1 - np.clip(pb, 1e-4, 1 - 1e-4))
    out = np.empty(len(pa))
    for i in range(0, len(pa), 500):
        s = slice(i, i + 500)
        out[s] = ((za[None, :] >= ta[s, None]) & (zb[None, :] >= tb[s, None])).mean(1)
    return out


def evaluate_joint(panel: pd.DataFrame, test_season_list, ks=(0.8, 1.0), n_sim: int = 20000,
                   windy_split: bool = True, final_week_cut: int | None = None) -> pd.DataFrame:
    """Rows: one per test pair/line. p_ind = pa*pb ; p_joint from the factor model with rho fit on EARLIER seasons
    (by weather: windy vs not when enough training pairs). Marginals = M1 trailing-six pools from earlier seasons."""
    pairs = joint_pairs(panel)
    out = []
    for kind, pr in pairs.items():
        for ts in test_season_list:
            tr_p, te_p = pr[pr.season_a < ts], pr[pr.season_a == ts]
            if final_week_cut is not None:
                te_p = te_p[~((te_p.season_a == 2026) & (te_p.week_a >= final_week_cut))]
            if len(tr_p) < 200 or te_p.empty:
                continue
            # marginals are fit on the TRAINING pairs themselves (same selection as the test pairs: e.g. the team's
            # WR1 by trailing volume), not on all players, which would mis-state the marginal of a WR1
            pa_pool = RatioPool(tr_p.rename(columns={"y_a": "y", "mu_a": "mu"}), None)
            pb_pool = RatioPool(tr_p.rename(columns={"y_b": "y", "mu_b": "mu"}), None)
            rho_all = fit_rho(tr_p, pa_pool.glob, pb_pool.glob)
            wind_tr = tr_p[tr_p.wx_a == "windy"]
            rho_wind = fit_rho(wind_tr, pa_pool.glob, pb_pool.glob) if (windy_split and len(wind_tr) >= 60) else None
            for k in (None,) if kind.startswith("QB+QB") else ks:
                ma, ya, Xa, mb, yb, Xb = _legs(te_p, kind, k)
                pa = pa_pool.sf(te_p.assign(mu=ma), Xa / ma); pb = pb_pool.sf(te_p.assign(mu=mb), Xb / mb)
                rho_row = np.where(te_p.wx_a.to_numpy() == "windy", rho_wind if rho_wind is not None else rho_all,
                                   rho_all)
                pj = np.empty(len(te_p))
                for r in np.unique(rho_row):
                    m = rho_row == r
                    pj[m] = joint_prob(pa[m], pb[m], float(r), n_sim)
                out.append(pd.DataFrame({"kind": kind, "k": "abs175" if k is None else k, "season": ts,
                                         "game_id": te_p.game_id.to_numpy(), "player_id": te_p.player_id_a.to_numpy(),
                                         "wx": te_p.wx_a.to_numpy(), "rho_used": rho_row, "pa": pa, "pb": pb,
                                         "p_ind": pa * pb, "p_joint": pj, "hit": ((ya >= Xa) & (yb >= Xb)).astype(float)}))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def joint_summary(j: pd.DataFrame, n_boot: int = 1000) -> pd.DataFrame:
    rows = []
    for (kind, k), g in j.groupby(["kind", "k"]):
        d = (g.p_joint - g.hit) ** 2 - (g.p_ind - g.hit) ** 2
        t = boot_group_means(g.assign(dd=d, a="all"), "dd", "a", n_boot=n_boot).iloc[0]
        rows.append({"kind": kind, "k": k, "n": len(g), "hit": g.hit.mean(), "mean_p_ind": g.p_ind.mean(),
                     "mean_p_joint": g.p_joint.mean(), "brier_ind": brier(g.p_ind, g.hit),
                     "brier_joint": brier(g.p_joint, g.hit), "ll_ind": logloss(g.p_ind, g.hit),
                     "ll_joint": logloss(g.p_joint, g.hit), "dBrier": t["mean"], "dBrier_lo": t.lo,
                     "dBrier_hi": t.hi})
    return pd.DataFrame(rows)
