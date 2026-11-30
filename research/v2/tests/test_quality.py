"""Data-quality tests on the built player-game table.  Skipped cleanly when data/ is absent."""
import os
import pytest
from v2 import paths as P, dataset as D, quality as Q

pytestmark = pytest.mark.skipif(not P.data_present(), reason="data/ not available")


@pytest.fixture(scope="module")
def A():
    if not os.path.exists(P.PLAYER_GAMES):
        T, _ = D.build_all(verbose=False)
        D.write(T)
    return D.load()


@pytest.fixture(scope="module")
def games():
    return Q.load_games_reg()


def test_unique_gsis_game(A): assert Q.check_unique(A)["passed"]
def test_zero_fill_evidence(A): r = Q.check_zero_fill_has_evidence(A); assert r["passed"], r
def test_no_fabricated_stats(A): r = Q.check_no_fabricated_stats(A); assert r["passed"], r
def test_no_pbp_contradiction(A): r = Q.check_no_zero_with_pbp_targets(A); assert r["passed"], r
def test_internal_consistency(A): r = Q.check_internal_consistency(A); assert r["passed"], r
def test_games_membership(A, games): r = Q.check_games_membership(A, games); assert r["passed"], r
def test_team_week_unique(games): assert Q.check_team_week_unique(games)["passed"]
def test_opponent(A): assert Q.check_opponent(A)["passed"]
def test_target_mismatch(A): r = Q.check_target_mismatch(A); assert r["passed"], r
def test_status_counts(A): r = Q.check_status_counts(A); assert r["passed"], r


def test_every_season_has_zero_stat_recovery(A):
    c = Q.status_counts(A)
    assert (c.loc[2018:2025, "played_zero_stats"] > 0).all()


def test_no_alias_team_codes_left(A, games):
    valid = set(games.home_team) | set(games.away_team)
    assert set(A.team) <= valid and set(A.opp) <= valid


def test_prior_only_role_on_real_data(A):
    """Perturbing every current/future week must not change the prior workload at week 6."""
    from v2 import features as F
    x = A[(A.season == 2024) & (A.position == "WR") & A.status.isin(F.PLAYED)].copy()
    base = F.add_prior_workload(x, "targets").set_index(["gsis_id", "week"]).cum_prior
    y = x.copy(); y.loc[y.week >= 6, "targets"] = 999
    pert = F.add_prior_workload(y, "targets").set_index(["gsis_id", "week"]).cum_prior
    w6 = base.index.get_level_values("week") == 6
    assert (base[w6] == pert[w6]).all() and w6.any()
