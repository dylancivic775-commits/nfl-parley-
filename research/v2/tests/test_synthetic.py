"""Synthetic-fixture tests: run without data/."""
import numpy as np, pandas as pd
import pytest
from v2 import features as F, quality as Q, dataset as D


def mk(rows):
    base = {c: np.nan for c in D.STATC}
    base.update(season=2024, team="AAA", position="WR", status="played_with_stats", receptions=0.0, targets=0.0, receiving_yards=0.0,
                onfield_plays=np.nan, offense_snaps=np.nan, pbp_targets=0.0)
    return pd.DataFrame([{**base, **r} for r in rows])


def test_alias_is_season_aware():
    assert D.canon_team("LV", {"OAK", "KC"}) == "OAK"
    assert D.canon_team("OAK", {"LV", "KC"}) == "LV"
    assert D.canon_team("LA", {"LAR"}) == "LAR" and D.canon_team("STL", {"LAR"}) == "LAR"
    assert D.canon_team("SD", {"LAC"}) == "LAC" and D.canon_team("JAC", {"JAX"}) == "JAX" and D.canon_team("WSH", {"WAS"}) == "WAS"
    assert D.canon_team("KC", {"KC"}) == "KC"


def test_quality_flags_duplicates_and_unevidenced_zero_fill():
    A = mk([dict(gsis_id="a", game_id="g1", status="played_zero_stats", onfield_plays=0, offense_snaps=np.nan),
            dict(gsis_id="a", game_id="g1")])
    assert not Q.check_unique(A)["passed"]
    assert not Q.check_zero_fill_has_evidence(A)["passed"]
    ok = mk([dict(gsis_id="a", game_id="g1", status="played_zero_stats", onfield_plays=12, **{c: 0.0 for c in D.STATC})])
    assert Q.check_zero_fill_has_evidence(ok)["passed"]


def test_quality_flags_impossible_stats_and_fabrication():
    A = mk([dict(gsis_id="a", game_id="g1", receptions=5, targets=3)])
    assert not Q.check_internal_consistency(A)["passed"]
    B = mk([dict(gsis_id="a", game_id="g1", status="did_not_play", targets=0.0)])
    assert not Q.check_no_fabricated_stats(B)["passed"]
    C = mk([dict(gsis_id="a", game_id="g1", status="did_not_play", **{c: np.nan for c in D.STATC})])
    assert Q.check_no_fabricated_stats(C)["passed"]


def test_zero_with_pbp_targets_is_contradiction():
    A = mk([dict(gsis_id="a", game_id="g1", status="played_zero_stats", pbp_targets=2)])
    assert not Q.check_no_zero_with_pbp_targets(A)["passed"]


def _team(weeks_vals, pid="p", team="AAA", season=2024):
    return [dict(gsis_id=pid, game_id=f"g{w}{pid}", week=w, team=team, season=season, position="WR", targets=v, receiving_yards=v * 8.0, receptions=v / 2) for w, v in weeks_vals]


def test_prior_workload_never_uses_current_or_future_weeks():
    rows = _team([(1, 5), (2, 7), (3, 9), (4, 2)])
    df = pd.DataFrame(rows)
    out = F.add_prior_workload(df, "targets").set_index("week").cum_prior
    assert out.to_dict() == {1: 0, 2: 5, 3: 12, 4: 21}
    # changing the current and later weeks must not change the value at week 3
    df2 = df.copy(); df2.loc[df2.week >= 3, "targets"] = 1000
    assert F.add_prior_workload(df2, "targets").set_index("week").cum_prior[3] == 12


def test_role_rank_is_prior_only():
    # B has the bigger season total but A led before week 3; the week-3 rank must reflect only weeks 1-2.
    rows = _team([(1, 9), (2, 8), (3, 0), (4, 0)], "A") + _team([(1, 1), (2, 2), (3, 50), (4, 50)], "B")
    x = F.role_rank(pd.DataFrame(rows), "WR", "targets")
    r3 = x[x.week == 3].set_index("gsis_id").rk
    assert r3["A"] == 1 and r3["B"] == 2
    r1 = x[x.week == 1].set_index("gsis_id").rk   # no history: tie broken by order only, both prior 0
    assert sorted(r1.values) == [1, 2]


def test_baselines_use_prior_values_only_and_need_four():
    assert all(np.isnan(v) for v in F.baselines([10, 20, 30]).values())
    b = F.baselines([10, 20, 30, 40])
    assert b["season"] == 25 and b["last3"] == 30
    assert F.baselines([10, 20, 30, 40])["rec84"] < 40 and F.baselines([10, 20, 30, 40])["rec84"] > 25
    assert F.workload_baseline([5, 5, 5, 5], [50, 50, 50, 50]) == pytest.approx(5 * (200 + 225) / (20 + 30))


def test_build_pool_includes_zero_stat_games_and_excludes_dnp():
    rows = []
    for w in range(1, 8):
        rows += [dict(gsis_id="p", game_id=f"g{w}", week=w, team="AAA", season=2024, position="WR", status="played_with_stats", targets=6.0, receptions=3.0, receiving_yards=48.0)]
    rows[5].update(status="played_zero_stats", targets=0.0, receptions=0.0, receiving_yards=0.0)
    rows[6].update(status="did_not_play", targets=np.nan, receptions=np.nan, receiving_yards=np.nan)
    df = pd.DataFrame(rows).reindex(columns=list(pd.DataFrame(rows).columns) + [c for c in D.STATC if c not in rows[0]])
    pool = F.build_pool(df)
    w1 = pool[(pool.role == "WR1")].set_index("week")
    assert 7 not in w1.index                         # did_not_play row is never an outcome
    assert w1.loc[6, "receiving_yards"] == 0         # zero-stat game is an outcome
    assert w1.loc[6, "b_season_receiving_yards"] == pytest.approx(48.0)   # built from weeks 1-5 only
    assert 5 in w1.index and w1.loc[5, "b_season_receiving_yards"] == pytest.approx(48.0)
    # baseline for week 7 would include the zero game, but week 7 is not a row; build one more week to check
    rows.append(dict(gsis_id="p", game_id="g8", week=8, team="AAA", season=2024, position="WR", status="played_with_stats", targets=6.0, receptions=3.0, receiving_yards=48.0))
    pool = F.build_pool(pd.DataFrame(rows).reindex(columns=list(df.columns))); w1 = pool[pool.role == "WR1"].set_index("week")
    assert w1.loc[8, "b_season_receiving_yards"] == pytest.approx(48.0 * 5 / 6)   # zero game included, DNP excluded


def test_roster_rank_counts_dnp_holder_as_slot_change():
    rows = _team([(1, 9), (2, 8), (3, 7)], "A") + _team([(1, 2), (2, 2), (3, 2)], "B")
    for r in rows: r["status"] = "played_with_stats"
    rows.append(dict(gsis_id="A", game_id="g4A", week=4, team="AAA", season=2024, position="WR", status="did_not_play", targets=np.nan))
    rows.append(dict(gsis_id="B", game_id="g4B", week=4, team="AAA", season=2024, position="WR", status="played_with_stats", targets=3.0))
    df = pd.DataFrame(rows)
    for c in D.STATC:
        if c not in df: df[c] = np.nan
    played = F.role_slots(df, False); roster = F.role_slots(df, True)
    w1p = played[(played.role == "WR1") & (played.week == 4)].gsis_id.iloc[0]
    w1r = roster[(roster.role == "WR1") & (roster.week == 4)]
    assert w1r.gsis_id.iloc[0] == "A" and w1r.status.iloc[0] == "did_not_play"   # roster holder DNP -> void, not scored
    assert w1p == "B"   # played-only ranking has only B in week 4
