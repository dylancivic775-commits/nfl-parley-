"""Workload engine tests: synthetic fixtures run without data/; data tests skip when the corrected table is absent."""
import os
import numpy as np, pandas as pd
import pytest
from v2 import workload as W, paths as P


def synth(n_weeks=8, seed=0):
    rng = np.random.default_rng(seed); rows = []
    for w in range(1, n_weeks + 1):
        for team in ("AAA", "BBB"):
            for i, pos in enumerate(("WR", "WR", "TE", "RB", "QB")):
                rows.append(dict(season=2024, week=w, game_id=f"g{w}_{'AAA' if team in ('AAA', 'BBB') else ''}", team=team, gsis_id=f"{team}{i}", position=pos,
                                 status="played_with_stats", targets=float(rng.poisson(6)) if pos != "QB" else 0.0, carries=float(rng.poisson(10)) if pos == "RB" else 0.0,
                                 attempts=float(rng.poisson(33)) if pos == "QB" else 0.0, receptions=3.0, receiving_yards=float(rng.poisson(40)),
                                 rushing_yards=float(rng.poisson(40)), passing_yards=float(rng.poisson(240)) if pos == "QB" else 0.0))
    return pd.DataFrame(rows)


def test_prob_at_least_monotone_even_for_noisy_input():
    s = np.random.default_rng(1).gamma(3, 20, 500)
    thr = np.array([100, 5, 60, 20, 80, 40])
    p = W.prob_at_least(s, thr)
    order = np.argsort(thr)
    assert np.all(np.diff(p[order]) <= 1e-12) and p.min() >= 0 and p.max() <= 1


def _model():
    ud = {"receiving_yards": {"WR": np.array([0, 0, 5, 12, 30.0])}, "rushing_yards": {"RB": np.array([0, 3, 4, 8.0])}, "passing_yards": {"QB": np.array([0, 6, 8, 12.0])}}
    X = pd.DataFrame({"season": [2023] * 50, "n_prior": 6, "mu": 6.0, "targets": np.random.default_rng(0).poisson(6, 50).astype(float), "attempts": 30.0,
                      "pm_attempts": 30.0})
    return W.WorkloadModel({"receiving_yards": X, "receptions": X}, 2024, ud)


def test_deterministic_with_seed_and_monotone_probs():
    m = _model()
    a = m.simulate("receiving_yards", "WR", 6.0, 8.0, seed=[1, 2]); b = m.simulate("receiving_yards", "WR", 6.0, 8.0, seed=[1, 2])
    c = m.simulate("receiving_yards", "WR", 6.0, 8.0, seed=[1, 3])
    assert np.array_equal(a, b) and not np.array_equal(a, c)
    p = W.prob_at_least(a, [10, 20, 30, 40, 60]); assert np.all(np.diff(p) <= 0)


def test_negbin_opportunity_mean_close_to_mu():
    m = _model()
    # receptions with catch rate 1 -> receptions == targets drawn from NegBin(mu)
    s = m.simulate("receptions", "WR", 6.0, 0.98, n_sims=40000, seed=3)
    assert abs(s.mean() - 6.0 * 0.98) < 0.1


def test_features_have_no_future_leakage():
    A = synth()
    F1 = W.build_features(A)
    B = A.copy(); late = B.week >= 6
    B.loc[late, ["targets", "carries", "attempts", "receiving_yards", "receptions", "rushing_yards", "passing_yards"]] *= 7   # change only weeks >= 6
    F2 = W.build_features(B)
    cols = [c for c in F1.columns if c.startswith(("cs_", "ew_", "pm_", "fc_"))] + ["n_prior"]
    key = ["gsis_id", "week"]
    M = F1.merge(F2, on=key, suffixes=("_a", "_b")); M = M[M.week <= 6]   # week 6 features may only use weeks <= 5
    for c in cols:
        a, b = M[c + "_a"].values.astype(float), M[c + "_b"].values.astype(float)
        assert np.allclose(a, b, equal_nan=True), c
    # and the first week has no prior information
    assert (F1[F1.week == 1].n_prior == 0).all()


def test_thresholds_rounding():
    assert W.thresholds("receptions", 5.0) == [1, 2, 3, 4, 5, 6, 7]
    assert all(t % 5 == 0 and t >= 5 for t in W.thresholds("receiving_yards", 52.0))


needs_data = pytest.mark.skipif(not os.path.exists(P.PLAYER_GAMES), reason="corrected player-game table absent")


@needs_data
def test_real_table_features_prior_only():
    F = W.build_features(pd.read_parquet(P.PLAYER_GAMES))
    first = F[F.week == F.groupby(["gsis_id", "season"]).week.transform("min")]
    dup = F.duplicated(["gsis_id", "season", "week"], keep=False)   # one known player-on-two-teams-in-one-week row in the Stage 1 table
    first = first[~first.index.isin(F.index[dup])]
    assert (first.n_prior == 0).all()
    X = W.stat_table(F, "receiving_yards")
    assert X.loc[X.n_prior >= 4, ["mu", "eff"]].notna().all().all()
