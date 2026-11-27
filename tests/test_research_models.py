"""STAGE3-STATS research package: isolation, leakage (shift and walk-forward), shrinkage / mixture / quantile math on
synthetic data, bootstrap sanity, one-shot holdout guard, and equivalence of M1 with the POSTGAME-1126 estimator."""
import ast
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nflbet.research_data.registry import LeakageError
from nflbet.research_models import data as D
from nflbet.research_models import evaluate as E
from nflbet.research_models import metrics as X
from nflbet.research_models import models as M
from nflbet.research_models import run as R

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "nflbet" / "research_models"


# ---------------------------------------------------------------- isolation
def _imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            names.append(("." * n.level) + (n.module or ""))
            names += [(n.module or "") + "." + a.name for a in n.names]
    return names


def test_production_never_imports_research_models():
    files = [f for f in (ROOT / "nflbet").rglob("*.py")
             if "research_models" not in f.parts and "research_td" not in f.parts
             and "research_sim" not in f.parts
             and "research_prospective" not in f.parts]  # research_td / research_sim / research_prospective build on it
    files += list(ROOT.glob("*.py")) + list((ROOT / "dashboard").rglob("*.py")) + list((ROOT / "scripts").glob("*.py"))
    assert files
    for f in files:
        assert not any("research_models" in n for n in _imports(f)), f


def test_research_models_import_policy_and_no_network_or_gates():
    for f in PKG.glob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert not any(w in text for w in ("requests", "urllib", "socket", "http.client", "THE_ODDS_API_KEY",
                                           "frozen_versions", "DISCORD"))
        for n in _imports(f):
            if n.startswith("nflbet"):
                assert n.startswith(("nflbet.research_data.registry", "nflbet.research_models")), (f, n)
            assert "sgp_track" not in n and "postgame" not in n, (f, n)


# ---------------------------------------------------------------- synthetic panel
def _panel(n_players=6, weeks=12, seasons=(2020, 2021), seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for s in seasons:
        for w in range(1, weeks + 1):
            for p in range(n_players):
                rows.append(dict(player_id=f"p{p}", position="WR", season=s, week=w, season_type="REG",
                                 game_id=f"{s}_{w:02d}_T{p % 3}", team=f"T{p % 3}", opponent_team="Z",
                                 attempts=0, passing_yards=0, carries=0, rushing_yards=0,
                                 targets=float(rng.integers(3, 11)),
                                 receiving_yards=float(max(rng.normal(40 + 4 * p, 15), 0))))
    return pd.DataFrame(rows)


NOINJ = pd.DataFrame({"season": [], "week": [], "player_id": [], "report_status": []})


def test_shift_leakage_features_use_only_earlier_games():
    base = D.add_prior_features(_panel(), NOINJ)
    pert = _panel()
    i = pert[(pert.player_id == "p2") & (pert.season == 2020) & (pert.week == 6)].index[0]
    pert.loc[i, ["receiving_yards", "targets"]] = [999.0, 99.0]
    new = D.add_prior_features(pert, NOINJ)
    key = lambda d: d.set_index(["player_id", "season", "week"])
    b, n = key(base), key(new)
    cols = [c for c in b.columns if c.startswith(("mu_", "sum_", "last_", "base_")) or c == "n6"]
    same = b.loc[("p2", 2020, 6), cols].fillna(-1).equals(n.loc[("p2", 2020, 6), cols].fillna(-1))
    assert same, "features of the perturbed game itself must not change"
    assert (b.loc[("p2", 2020, 5), cols].fillna(-1) == n.loc[("p2", 2020, 5), cols].fillna(-1)).all()
    assert n.loc[("p2", 2020, 7), "mu_receiving_yards"] > b.loc[("p2", 2020, 7), "mu_receiving_yards"]
    other = b.loc[("p3", 2020, 7), cols].fillna(-1).equals(n.loc[("p3", 2020, 7), cols].fillna(-1))
    assert other, "other players unaffected"


def test_leakage_guard_rejects_raw_outcomes_and_accepts_features():
    rows = D.market_rows(D.add_prior_features(_panel(), NOINJ), NOINJ, "WR/TE rec yds")
    assert len(rows) > 0
    D.assert_features(D.feature_frame(rows))
    with pytest.raises(LeakageError):
        D.assert_features(rows)               # frame that still carries the outcome columns y / vol
    with pytest.raises(LeakageError):
        D.assert_features(D.feature_frame(rows).assign(receiving_yards=1.0))
    with pytest.raises(LeakageError):
        D.assert_features(D.feature_frame(rows).assign(epa=0.1))


def test_max_season_cap_hides_later_outcomes(tmp_path):
    ps = tmp_path / "player_stats"; ps.mkdir(); (tmp_path / "injuries").mkdir()
    cols = ["player_id", "position", "season", "week", "season_type", "game_id", "team", "opponent_team", "attempts",
            "passing_yards", "carries", "rushing_yards", "targets", "receiving_yards"]
    for s in (2022, 2023):
        p = _panel(seasons=(s,))[cols]; p.to_csv(ps / f"player_stats_{s}.csv", index=False)
        pd.DataFrame({"season": [s], "week": [1], "gsis_id": ["p1"], "report_status": ["Out"],
                      "date_modified": ["2022-01-01"]}).to_csv(tmp_path / "injuries" / f"injuries_{s}.csv", index=False)
    assert D.load_panel(tmp_path, max_season=2022).season.max() == 2022
    assert D.load_injuries(tmp_path, max_season=2022).season.max() == 2022


# ---------------------------------------------------------------- walk-forward
def _rows(seed=0):
    return {"WR/TE rec yds": D.market_rows(D.add_prior_features(_panel(seasons=(2019, 2020, 2021, 2022), n_players=14,
                                                                        weeks=17, seed=seed), NOINJ), NOINJ,
                                          "WR/TE rec yds")}


def test_walk_forward_predictions_ignore_test_and_later_outcomes():
    rows = _rows()
    names = ["M1_trailing6", "a3_eb_mse_market", "b_workload_eff", "c_new_starter", "d1_exit_mix", "e_quantile_reg"]
    ev0 = E.run(rows, [2021], model_names=names, min_train=100)
    pert = {k: v.copy() for k, v in rows.items()}
    r = pert["WR/TE rec yds"]
    r.loc[r.season >= 2021, "y"] = r.loc[r.season >= 2021, "y"] * 1.7 + 11     # test season and later outcomes
    ev1 = E.run(pert, [2021], model_names=names, min_train=100)
    # the same lines/hits move (lines are from mu), but pools/priors must not: compare model coverage-free quantiles
    for m in names:
        assert ev0.P[m].shape == ev1.P[m].shape
    # shift only a LATER season: 2021 predictions must be byte-identical
    pert2 = {k: v.copy() for k, v in rows.items()}
    r2 = pert2["WR/TE rec yds"]; r2.loc[r2.season == 2022, "y"] = 0.0
    ev2 = E.run(pert2, [2021], model_names=names, min_train=100)
    for m in names:
        assert np.array_equal(ev0.P[m], ev2.P[m]), m
    # a perturbation of the TRAINING seasons does change predictions (the test is sensitive)
    pert3 = {k: v.copy() for k, v in rows.items()}
    r3 = pert3["WR/TE rec yds"]; r3.loc[r3.season == 2020, "y"] = r3.loc[r3.season == 2020, "y"] * 3
    ev3 = E.run(pert3, [2021], model_names=names, min_train=100)
    assert not np.array_equal(ev0.P["M1_trailing6"], ev3.P["M1_trailing6"])


def test_training_pool_excludes_test_season():
    rows = _rows()["WR/TE rec yds"]
    tr = rows[rows.season < 2021]
    assert tr.season.max() == 2020
    m = M.Shrink(False, "mse").fit(tr)
    assert m.p0 == pytest.approx(tr.y.mean())


# ---------------------------------------------------------------- shrinkage math
def test_mom_shrinkage_recovers_known_k_on_synthetic():
    rng = np.random.default_rng(1)
    N, n, tau, sig, g0 = 4000, 5, 10.0, 30.0, 100.0
    theta = g0 + tau * rng.standard_normal(N)
    games = theta[:, None] + sig * rng.standard_normal((N, n + 3))
    mu = games[:, :n].mean(1)
    rows = np.repeat(np.arange(N), 3)                       # three later games per player as the outcomes
    y = games[:, n:].reshape(-1)
    s2, t2, k = M.mom_shrinkage(np.repeat(mu, 3), np.full(3 * N, n), np.full(3 * N, g0), y, rows)
    assert s2 == pytest.approx(sig ** 2, rel=0.08)
    assert t2 == pytest.approx(tau ** 2, rel=0.2)
    assert k == pytest.approx(sig ** 2 / tau ** 2, rel=0.25)       # true k = 9


def test_eb_center_is_the_conjugate_posterior_mean():
    mu, n, prior, tau2, sig2 = 140.0, 4, 100.0, 100.0, 900.0
    k = sig2 / tau2
    post = (n / sig2 * mu + prior / tau2) / (n / sig2 + 1 / tau2)       # normal-normal posterior mean
    assert M.eb_center(mu, n, prior, k) == pytest.approx(post)
    assert M.eb_center(mu, n, prior, 0.0) == mu
    assert M.eb_center(mu, n, prior, 1e9) == pytest.approx(prior, rel=1e-6)


def test_shrinkage_pulls_extreme_means_toward_prior_and_improves_mse_on_noisy_players():
    rng = np.random.default_rng(2)
    N, n = 3000, 3
    theta = 50 + 5 * rng.standard_normal(N)
    g = theta[:, None] + 20 * rng.standard_normal((N, n + 1))
    df = pd.DataFrame({"player_id": np.arange(N), "mu": g[:, :n].mean(1), "n6": n, "y": g[:, n], "vol_prior": 5.0,
                       "season": 2020, "inj": "none", "vol": 5.0, "new_starter": 0, "s_y": 0.0, "s_vol": 1.0})
    m = M.Shrink(False, "mse").fit(df)
    c = M.eb_center(df.mu.to_numpy(), df.n6.to_numpy(), np.full(N, m.p0), m.k)
    assert m.k > 3                                     # truth sigma2/tau2 = 16
    assert np.mean((df.y - c) ** 2) < np.mean((df.y - df.mu) ** 2)
    hi = df.mu > df.mu.quantile(0.95)
    assert (c[hi] < df.mu[hi]).all()


# ---------------------------------------------------------------- mixture math
def test_mixdist_matches_analytic_mixture_and_equals_pool_at_empirical_weights():
    rng = np.random.default_rng(3)
    a = rng.gamma(9, 1 / 9, 4000); b = np.clip(rng.beta(1, 8, 500), 0, None)
    pool = M.EmpDist(np.r_[a, b])
    mix = M.MixDist([(4000 / 4500, M.EmpDist(a)), (500 / 4500, M.EmpDist(b))])
    xs = np.array([0.05, 0.3, 0.9, 1.4])
    assert np.allclose(mix.cdf(xs), pool.cdf(xs)) and np.allclose(mix.sf(xs), pool.sf(xs))
    for q in (0.05, 0.5, 0.95):
        assert mix.ppf(q)[0] == pytest.approx(np.quantile(pool.pool, q), abs=0.02)
    # a different pi moves the tail mass exactly linearly
    lo = M.MixDist([(0.9, M.EmpDist(a)), (0.1, M.EmpDist(b))]).cdf(np.array([0.2]))[0]
    hi = M.MixDist([(0.8, M.EmpDist(a)), (0.2, M.EmpDist(b))]).cdf(np.array([0.2]))[0]
    pa, pb = M.EmpDist(a).cdf(np.array([0.2]))[0], M.EmpDist(b).cdf(np.array([0.2]))[0]
    assert lo == pytest.approx(0.9 * pa + 0.1 * pb) and hi == pytest.approx(0.8 * pa + 0.2 * pb)


def test_mixdist_quantile_handles_atom_at_zero():
    mix = M.MixDist([(0.9, M.EmpDist(np.r_[np.zeros(200), np.ones(800)])), (0.1, M.EmpDist(np.zeros(100)))])
    assert mix.ppf(0.05)[0] == 0.0 and mix.ppf(0.95)[0] == 1.0


def test_exit_mixture_recovers_pi_and_raises_tail_probability():
    rng = np.random.default_rng(4)
    n = 6000
    vp = np.full(n, 30.0)
    exit_ = rng.random(n) < 0.07
    vol = np.where(exit_, 5.0, 30.0 + rng.normal(0, 3, n))
    mu = np.full(n, 250.0)
    y = np.where(exit_, rng.uniform(0, 40, n), rng.normal(250, 50, n))
    df = pd.DataFrame({"y": y, "mu": mu, "vol": vol, "vol_prior": vp, "season": rng.choice([2019, 2020], n),
                       "inj": "none", "player_id": 1, "new_starter": 0})
    m = M.ExitMixture(False).fit(df)
    assert m.ok and abs(m.pi - 0.07) < 0.01
    te = df.iloc[:50]
    p_tail = m.predict(te).cdf(np.full(50, 0.2 * 250.0), "tail")
    assert p_tail.mean() == pytest.approx((y[:6000] <= 50).mean(), abs=0.015)
    # recency: a later season with a higher exit rate raises pi
    d2 = df.copy(); d2["season"] = 2019
    d2.loc[d2.index[: n // 2], "season"] = 2018
    late = rng.random(n) < 0.2
    d2.loc[d2.season == 2019, "vol"] = np.where(late[: (d2.season == 2019).sum()], 5.0, 30.0)
    assert M.ExitMixture(False).fit(d2).pi > 0.12
    assert M.mixture_pi(np.array([0, 0, 1, 1]), np.array([1, 1, 3, 3]), 3, recent=1) == 1.0


def test_new_starter_falls_back_to_m1_when_few_comparables():
    rng = np.random.default_rng(5)
    n = 500
    df = pd.DataFrame({"y": rng.gamma(9, 6, n), "mu": 50.0, "new_starter": 0, "vol": 1, "vol_prior": 1})
    df.loc[:9, "new_starter"] = 1                       # only 10 flagged < MIN_POOL
    c = M.NewStarter().fit(df); m1 = M.M1Trailing6().fit(df)
    te = df.iloc[:20].copy()
    X_ = np.full(20, 50.0)
    assert np.array_equal(c.predict(te).sf(X_, 1.0), m1.predict(te).sf(X_, 1.0)) and c.n_comp == 10


# ---------------------------------------------------------------- quantile math
def test_quantile_regression_recovers_known_conditional_quantiles():
    rng = np.random.default_rng(6)
    n = 8000
    mu = rng.uniform(40, 120, n)
    y = 10 + 0.8 * mu + 15 * rng.standard_normal(n)
    df = pd.DataFrame({"mu": mu, "y": y})
    qr = M.QuantReg().fit(df)
    j = list(M.QGRID).index(0.5)
    assert qr.par[j, 1] == pytest.approx(0.8, abs=0.06) and qr.par[j, 0] == pytest.approx(10, abs=5)
    te = pd.DataFrame({"mu": [60.0, 100.0]})
    pred = qr.predict(te)
    q90 = pred.quant(0.9)
    from scipy.stats import norm
    assert q90[0] == pytest.approx(10 + 0.8 * 60 + 15 * norm.ppf(0.9), abs=4)
    cdf = pred.cdf(np.array([58.0, 90.0]), None)
    assert cdf[0] == pytest.approx(norm.cdf((58 - 58) / 15), abs=0.06)
    xs = np.linspace(0, 250, 60)
    c0 = np.array([pred.cdf(np.array([x, x]), None)[0] for x in xs])
    assert (np.diff(c0) >= -1e-12).all() and c0[0] <= 0.01 and c0[-1] > 0.99


def test_ratio_pred_quantiles_match_empirical_pool():
    rng = np.random.default_rng(7)
    r = rng.gamma(8, 1 / 8, 2000)
    d = M.EmpDist(r)
    pred = M.RatioPred(np.array([100.0, 200.0]), np.zeros(2, int), [d])
    assert pred.quant(0.8)[1] == pytest.approx(2 * pred.quant(0.8)[0])
    assert pred.sf(np.array([100.0, 200.0]), None) == pytest.approx(d.sf(np.array([1.0, 1.0])))


# ---------------------------------------------------------------- metrics
def test_cluster_bootstrap_covers_true_mean_and_is_wider_with_clustering():
    rng = np.random.default_rng(8)
    G = 300
    g = np.repeat(np.arange(G), 6)
    shared = np.repeat(rng.standard_normal(G), 6)
    v = 1.0 + shared + 0.1 * rng.standard_normal(len(g))
    cl = X.cluster_boot_mean(v, g, n_boot=800)
    naive = X.cluster_boot_mean(v, np.arange(len(g)), n_boot=800)
    assert cl["lo"] < 1.0 < cl["hi"] or abs(cl["mean"] - 1) < 0.2
    assert (cl["hi"] - cl["lo"]) > 1.8 * (naive["hi"] - naive["lo"])      # correlated lines: honest CI is wider


def test_paired_diff_sign_and_scores():
    rng = np.random.default_rng(9)
    n = 4000
    p_true = rng.uniform(0.1, 0.9, n); hit = (rng.random(n) < p_true).astype(float)
    meta = pd.DataFrame({"hit": hit, "game_id": rng.integers(0, 200, n)})
    P = {"good": p_true, "bad": np.full(n, 0.5)}
    r = X.paired_diff(meta, P, "good", "bad", n_boot=500)
    assert r["mean"] < 0 and r["hi"] < 0
    assert X.brier(p_true, hit) < X.brier(np.full(n, 0.5), hit)
    assert X.brier([1, 0], [1, 0]) == 0 and X.logloss([0.5, 0.5], [1, 0]) == pytest.approx(np.log(2))
    t, e = X.calibration_table(meta, P, "good")
    assert e < 0.05


def test_mdd_and_power_scaling():
    assert X.mdd(1.0) == pytest.approx(2.8016, abs=1e-3)
    assert X.power_from_pilot(0.002, 800, 200) == pytest.approx(0.004)


# ---------------------------------------------------------------- one-shot guard and runner
def test_holdout_refuses_second_look_and_unfrozen(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "LOG", tmp_path / "look.jsonl")
    monkeypatch.setattr(R, "FROZEN", tmp_path / "frozen.json")
    with pytest.raises(SystemExit) as e:
        R.main(["holdout"])
    assert "no frozen candidate" in str(e.value)
    (tmp_path / "frozen.json").write_text(json.dumps({"candidate": "c_new_starter"}))
    R._log("holdout", note="x")
    with pytest.raises(SystemExit) as e:
        R.main(["holdout"])
    assert "one shot" in str(e.value).lower()


def test_advancement_rule_logic():
    def diffs(all_hi, dll, tune):
        d = {"all": {"dBrier": all_hi - 0.001, "dBrier_hi": all_hi, "dLogloss": dll}}
        return d
    val = {"diffs": {c: diffs(-0.0001, -0.001, 0) for c in R.CANDS}, "coverage_all": [], "n": {},
           "scores": {c: {"ece": 0.005} for c in R.CANDS + [R.BASE]}}
    val["diffs"]["c_new_starter"]["new_starter_only"] = diffs(-0.0001, -0.001, 0)
    val["n"]["new_starter_player_games"] = 100
    val["diffs"]["a1_eb_mom_market"] = diffs(0.001, 0.001, 0)
    val["scores"]["a2_eb_mom_tier"]["ece"] = 0.02
    tune = {"diffs": {c: {"all": {"dBrier": -0.001}} for c in R.CANDS}}
    tune["diffs"]["c_new_starter"]["new_starter_only"] = {"all": {"dBrier": -0.001}}
    tune["diffs"]["d1_exit_mix"]["all"]["dBrier"] = 0.001
    out, win = R.advancement(val, tune)
    assert not out["a1_eb_mom_market"]["passed"] and not out["a2_eb_mom_tier"]["passed"]
    assert not out["d1_exit_mix"]["passed"] and out["e_quantile_reg"]["passed"]
    val["n"]["new_starter_player_games"] = 10
    assert not R.advancement(val, tune)[0]["c_new_starter"]["passed"]


# ---------------------------------------------------------------- equivalence with POSTGAME-1126 M1
@pytest.mark.skipif(not (ROOT / "data" / "raw" / "stats_player_week_2023.csv").exists() or
                    not (ROOT / "data" / "research" / "raw" / "player_stats").exists(),
                    reason="local data not present")
def test_m1_reproduces_postgame_estimator_on_real_rows():
    from nflbet.sgp_track import postgame as P
    old = P.build()
    rows = D.build(max_season=2023)
    for name, m in (("QB pass yds", "QB pass yds"), ("RB rush yds", "RB rush yds")):
        o = P.market_rows(old, name); o = o[o.season <= 2023]
        n = rows[m]
        assert len(o) == len(n), (name, len(o), len(n))
        assert np.allclose(np.sort(o.mu.to_numpy()), np.sort(n.mu.to_numpy()))
        tr_o, te_o = o[o.season < 2023], o[o.season == 2023]
        tr_n, te_n = n[n.season < 2023], n[n.season == 2023]
        pool_old = P.RatioPool(tr_o, None)
        pool_new = M.M1Trailing6().fit(tr_n)
        for k in (0.5, 1.0, 1.6):
            Xo = np.floor(te_o.mu.to_numpy() * k) + 0.5
            po = pd.Series(pool_old.sf(te_o, Xo / te_o.mu.to_numpy()), index=te_o.player_id.astype(str) + te_o.game_id)
            Xn = np.floor(te_n.mu.to_numpy() * k) + 0.5
            pn = pd.Series(pool_new.predict(te_n).sf(Xn, k), index=te_n.player_id.astype(str) + te_n.game_id)
            assert np.allclose(po.sort_index().to_numpy(), pn.sort_index().to_numpy())
