"""SIM-FIX tests: early-exit mechanics, clock, overtime, accounting, no arbitrary scale factors, leakage, isolation,
deterministic seeds (research only)."""
import ast
import dataclasses
from pathlib import Path

import numpy as np
import pandas as pd

from nflbet.research_sim import engine_v2 as S2
from nflbet.research_sim import exits as X
from test_research_sim import _gi, _mech

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "nflbet" / "research_sim"
MECH = _mech()
ALL_EXIT = {s: {"p_exit": 1.0, "times": np.array([0.5])} for s in ("QB", "RB1", "WR1")}
DNP = {s: {"p_exit": 1.0, "times": np.array([0.0])} for s in ("QB", "RB1", "WR1")}


def _runs(params, n=60, seed=3):
    rng = np.random.default_rng(seed)
    return [S2.simulate_once(MECH, _gi(), rng, 30.0, params) for _ in range(n)]


def test_dnp_starter_has_no_production_and_backup_takes_all():
    for r in _runs(S2.V2Params(exits=DNP, ot=False), 30):
        for t in range(2):
            assert r["qb_yd"][t, 0] == 0.0 and r["rec_yd"][t][0] == 0.0 and r["ru_yd"][t][0] == 0.0
            assert r["rec_tg"][t][0] == 0.0 and r["ru_n"][t][0] == 0.0
            assert r["rec_tg"][t].sum() > 0 or r["plays"][t] == 0       # work moved to the other players


def test_midgame_exit_splits_qb_yards_between_starter_and_backup():
    runs = _runs(S2.V2Params(exits=ALL_EXIT, ot=False), 80)
    q1 = np.mean([r["qb_yd"][:, 0].sum() for r in runs])
    q2 = np.mean([r["qb_yd"][:, 1].sum() for r in runs])
    full = np.mean([r["qb_yd"][:, 0].sum() for r in _runs(S2.V2Params(exits={}, ot=False), 80)])
    assert q2 > 0 and 0 < q1 < full               # exit at the midpoint: some starter yards, fewer than a full game
    assert 0.25 < q1 / (q1 + q2) < 0.75


def test_no_exit_params_means_starter_plays_whole_game():
    for r in _runs(S2.V2Params(exits={}, ot=False), 20):
        assert r["qb_yd"][:, 1].sum() == 0.0


def test_accounting_qb_plus_backup_equals_receivers_and_clock_nonnegative():
    for p in (S2.V2Params(exits=ALL_EXIT), S2.V2Params(exits={}, sd_common=3, sd_team=3, pts_per_imp=4)):
        for r in _runs(p, 40):
            for t in range(2):
                assert abs(r["qb_yd"][t].sum() - r["rec_yd"][t].sum()) < 1e-6
            assert r["min_clock"] >= 0.0
            assert all(r["score"][i] >= r["reg_score"][i] for i in range(2))
            assert r["outc"].sum() == r["n_drives"]


def _forced(cls):
    W = np.zeros_like(MECH.W_out)
    W[0, cls] = 40.0                      # every drive ends in class `cls`
    return dataclasses.replace(MECH, W_out=W)


def _force_runs(cls, n, seed, **kw):
    rng = np.random.default_rng(seed)
    return [S2.simulate_once(_forced(cls), _gi(), rng, 30.0, S2.V2Params(exits={}, **kw)) for _ in range(n)]


def test_overtime_only_after_regulation_tie_modified_sudden_death_td_first_drive_ends():
    runs = _force_runs(0, 500, 5, ot=True)
    ot = [r for r in runs if r["ot"]]
    assert ot and all(r["reg_score"][0] == r["reg_score"][1] for r in ot)
    assert all(r["reg_score"][0] != r["reg_score"][1] for r in runs if not r["ot"])
    assert all(r["score"] != r["reg_score"] and r["score"][0] != r["score"][1] for r in ot)    # TD on drive 1 ends it
    assert all(r["score"] == r["reg_score"] for r in runs if not r["ot"])
    assert not any(r["ot"] for r in _force_runs(0, 200, 5, ot=False))


def test_overtime_field_goal_rule_gives_other_team_a_possession():
    ot = [r for r in _force_runs(1, 400, 6, ot=True) if r["ot"]]       # every drive a field goal
    assert ot
    for r in ot:
        d = (r["score"][0] - r["reg_score"][0], r["score"][1] - r["reg_score"][1])
        assert sorted(d) in ([3, 3], [3, 6])          # A kicks, B always answers; a third kick only if 600 s remain
    assert any(sorted((r['score'][0] - r['reg_score'][0], r['score'][1] - r['reg_score'][1])) == [3, 6] for r in ot)


def test_overtime_clock_limited_and_no_score_ties():
    ot = [r for r in _force_runs(2, 300, 7, ot=True) if r["ot"]]       # every drive a punt: nobody scores, tie stands
    assert ot and all(r["score"] == r["reg_score"] and r["min_clock"] >= 0 for r in ot)


def test_latent_noise_widens_total_and_margin_distribution():
    W = MECH.W_out.copy()
    W[-1, :] = [0.8, 0.3, -0.4, -0.3, 0.0, 0.0]        # the synthetic fit has a constant imp_adj column: give it an effect
    m = dataclasses.replace(MECH, W_out=W)

    def runs(p):
        rng = np.random.default_rng(9)
        return [S2.simulate_once(m, _gi(), rng, 30.0, p) for _ in range(500)]
    base, lat = runs(S2.V2Params(exits={}, ot=False)), runs(S2.V2Params(exits={}, ot=False, sd_common=1.0, sd_team=1.0, pts_per_imp=1.0))
    sd = lambda rs, f: np.std([f(r["score"]) for r in rs])
    assert sd(lat, lambda s: s[0] + s[1]) > sd(base, lambda s: s[0] + s[1]) * 1.03
    assert sd(lat, lambda s: s[0] - s[1]) > sd(base, lambda s: s[0] - s[1]) * 1.03
    assert abs(np.mean([r["score"][0] - r["score"][1] for r in lat])) < 3.0


def test_deterministic_seeds_v2():
    gi, p = _gi(), S2.V2Params(exits=ALL_EXIT, sd_common=2.0, sd_team=2.0, pts_per_imp=3.0)
    a, b = S2.simulate_game(MECH, gi, 6, 30.0, p), S2.simulate_game(MECH, gi, 6, 30.0, p)
    assert np.array_equal(a["score"], b["score"]) and np.array_equal(a["qb_yd"], b["qb_yd"])
    c = S2.simulate_game(MECH, gi, 6, 30.0, p, seed=1234)
    assert not np.array_equal(a["qb_yd"], c["qb_yd"])


def test_no_arbitrary_constant_yard_multipliers():
    for f in (PKG / "engine_v2.py", PKG / "exits.py", PKG / "run_v2.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Mult, ast.Div)):
                for side, other in ((n.left, n.right), (n.right, n.left)):
                    if isinstance(side, ast.Constant) and isinstance(side.value, float) and side.value not in (0.5, 1.0, 2.0, 3600.0, 1e-9):
                        src = ast.unparse(other)
                        assert not any(w in src for w in ("yd", "yds", "yards", "ry", "y)")), (f.name, ast.unparse(n))
    fields = {f.name for f in dataclasses.fields(S2.V2Params)}
    assert not any(w in k for k in fields for w in ("mult", "factor", "yard", "bias"))
    assert fields == {"exits", "sd_common", "sd_team", "pts_per_imp", "ot", "version"}


def _mini(n_games=10):
    rows, pgr = [], []
    for g in range(n_games):
        gid = f"2020_{g + 1:02d}_AAA_BBB"
        qb = "B" if g == n_games - 1 else "A"        # the starter changes only in the LAST game
        for k in range(30):
            rows.append(dict(game_id=gid, posteam="AAA", season=2020, week=g + 1, play_id=k, is_pass=1, passer_player_id=qb,
                             rusher_player_id=None, receiver_player_id="W", game_seconds_remaining=3600 - 100 * k))
        pgr.append(dict(game_id=gid, team="AAA", player_id=qb, car=0, tgt=0, att=30))
        pgr.append(dict(game_id=gid, team="AAA", player_id="W", car=0, tgt=30, att=0))
    return pd.DataFrame(rows), pd.DataFrame(pgr)


def test_leakage_starter_identified_from_earlier_games_only():
    scrim, pg = _mini()
    st = X.starter_table(scrim, pg, 2020)
    q = st[st.slot == "QB"].set_index("game_id")
    last = "2020_10_AAA_BBB"
    assert q.loc[last, "starter"] == "A" and q.loc[last, "n_inv"] == 0 and q.loc[last, "exit"] == 1   # B's own game is not used
    assert "2020_01_AAA_BBB" not in q.index                                                          # no history -> no row
    assert q.loc["2020_05_AAA_BBB", "exit"] == 0
    # changing the future game must not change an earlier game's row
    s2 = scrim.copy()
    s2.loc[s2.game_id == last, "passer_player_id"] = "Z"
    q2 = X.starter_table(s2, pg, 2020).query("slot == 'QB'").set_index("game_id")
    assert q.loc["2020_09_AAA_BBB"].equals(q2.loc["2020_09_AAA_BBB"])


def test_fit_exits_uses_only_supplied_table_and_min_gap_rule():
    st = pd.DataFrame({"slot": ["QB"] * 4, "exit": [1, 0, 0, 0], "n_inv": [0, 20, 20, 20], "t_last": [0.0, 1.0, 1.0, 0.6]})
    f = X.fit_exits(st)
    assert f["QB"]["p_exit"] == 0.25 and list(f["QB"]["times"]) == [0.0] and f["QB"]["p_dnp"] == 0.25
    assert X.min_gap(0.9) >= 4 and X.min_gap(0.2) > X.min_gap(0.5)


def test_v2_files_isolated_from_production_and_network():
    for f in ("engine_v2.py", "exits.py", "run_v2.py", "rootcause.py"):
        text = (PKG / f).read_text(encoding="utf-8")
        assert not any(w in text for w in ("requests", "urllib", "socket", "THE_ODDS_API_KEY", "frozen_versions", "DISCORD"))
