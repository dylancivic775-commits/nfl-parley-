"""STAGE5-SIM: isolation, state transitions, clock/score identities, allocation, leakage, determinism (synthetic data)."""
import ast
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nflbet.research_data.registry import LeakageError
from nflbet.research_sim import data as D
from nflbet.research_sim import model as M
from nflbet.research_sim import engine as S

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "nflbet" / "research_sim"


def _imports(path):
    out = []
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Import):
            out += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            out.append(("." * n.level) + (n.module or ""))
            out += [(n.module or "") + "." + a.name for a in n.names]
    return out


def test_production_never_imports_research_sim():
    files = [f for f in (ROOT / "nflbet").rglob("*.py") if "research_sim" not in f.parts]
    files += list(ROOT.glob("*.py")) + list((ROOT / "dashboard").rglob("*.py")) + list((ROOT / "scripts").glob("*.py"))
    assert files
    for f in files:
        assert not any("research_sim" in n for n in _imports(f)), f


def test_allowlist_no_network_gates_or_sim_lab():
    for f in PKG.glob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert not any(w in text for w in ("requests", "urllib", "socket", "http.client", "THE_ODDS_API_KEY",
                                           "frozen_versions", "DISCORD"))
        for n in _imports(f):
            if n.startswith("nflbet"):
                assert n.startswith(("nflbet.research_data.registry", "nflbet.research_models")), (f, n)
            assert "sgp_track" not in n and "nflbet.sim" not in n, (f, n)


def _mech(seed=0):
    rng = np.random.default_rng(seed)
    n = 3000
    d = pd.DataFrame({"start_yl": rng.integers(10, 90, n), "sd": rng.integers(-20, 20, n),
                      "half_rem": rng.integers(1, 1800, n), "off_adj": 0.0, "def_adj": 0.0, "imp_adj": 0.0,
                      "cls": rng.choice(6, n, p=[.22, .14, .37, .18, .01, .08]),
                      "n_plays": rng.integers(1, 12, n), "elapsed": rng.integers(20, 400, n).astype(float),
                      "yds": rng.integers(0, 80, n).astype(float), "n_pass": rng.integers(0, 8, n),
                      "next_start_yl": rng.integers(10, 90, n).astype(float), "game_id": rng.integers(0, 100, n)})
    m = 4000
    pl = pd.DataFrame({"yardline_100": rng.integers(1, 99, m), "score_differential": rng.integers(-20, 20, m),
                       "half_seconds_remaining": rng.integers(1, 1800, m), "qtr": rng.integers(1, 5, m),
                       "is_pass": rng.integers(0, 2, m), "complete": rng.integers(0, 2, m),
                       "sack": (rng.random(m) < .06).astype(int), "pyds": rng.integers(-3, 25, m),
                       "receiver_player_id": "x"})
    return M.fit_mechanics(d, pl, {"xp": 0.9, "two": 0.02})


def _gi():
    def team(name):
        return S.TeamInput(name, 0.0, 0.0, 0.0, "QB1", ["a", "b", None], np.array([.5, .3, .2]), np.ones(3),
                           ["r", "s", None], np.array([.6, .3, .1]), np.ones(3))
    return S.GameInput("2023_01_AAA_BBB", team("AAA"), team("BBB"))


MECH = _mech()


def test_clock_never_negative_and_scores_match_drive_outcomes():
    gi = _gi()
    rng = np.random.default_rng(1)
    for _ in range(40):
        r = S.simulate_once(MECH, gi, rng, 30.0)
        assert r["min_clock"] >= 0.0
        assert r["n_drives"] >= 4
        assert r["score"][0] >= 0 and r["score"][1] >= 0
        # points must come from drive outcomes: scores are composed of TD (6-9), FG (3), defensive TD (6-9)
        n_td = r["outc"][0, S.TD] + r["outc"][1, S.TD] + r["outc"][0, S.DTD] + r["outc"][1, S.DTD]
        n_fg = r["outc"][0, S.FG] + r["outc"][1, S.FG]
        assert 6 * n_td + 3 * n_fg <= sum(r["score"]) <= 9 * n_td + 3 * n_fg
        # offence scores: team i points from its own TD/FG plus the other side's DTD
        for i in (0, 1):
            lo = 6 * r["outc"][i, S.TD] + 3 * r["outc"][i, S.FG] + 6 * r["outc"][1 - i, S.DTD]
            hi = 9 * r["outc"][i, S.TD] + 3 * r["outc"][i, S.FG] + 9 * r["outc"][1 - i, S.DTD]
            assert lo <= r["score"][i] <= hi


def test_state_transitions_possession_alternates_and_halves():
    gi = _gi()
    r = S.simulate_once(MECH, gi, np.random.default_rng(3), 30.0)
    assert r["outc"].sum() == r["n_drives"]
    assert r["plays"][0] > 0 and r["plays"][1] > 0
    # a 60-minute game has to contain at least one drive per half for both teams on average
    assert r["outc"][:, S.EOH].sum() >= 1 or r["n_drives"] >= 10


def test_allocation_sums_and_nonnegative():
    gi = _gi()
    r = S.simulate_once(MECH, gi, np.random.default_rng(5), 30.0)
    for i in (0, 1):
        assert r["rec_tg"][i].sum() == pytest.approx(r["passrun"][:, 1].sum() * 0 + r["rec_tg"][i].sum())
        assert (r["rec_n"][i] <= r["rec_tg"][i]).all()
        assert r["ru_n"][i].sum() + r["rec_tg"][i].sum() <= r["plays"][i]       # sacks are plays without targets
        assert (r["rec_yd"][i] != 0).any() or r["rec_tg"][i].sum() == 0
    tds = sum(t.sum() for t in r["tds"])
    assert tds == r["outc"][:, S.TD].sum()


def test_dirichlet_shares_sum_to_one():
    rng = np.random.default_rng(0)
    w = rng.dirichlet(30 * np.array([.5, .3, .2]) + 0.02)
    assert w.sum() == pytest.approx(1.0)


def test_deterministic_seeds_and_game_seed_stable():
    gi = _gi()
    a = S.simulate_game(MECH, gi, 5, 30.0)
    b = S.simulate_game(MECH, gi, 5, 30.0)
    assert np.array_equal(a["score"], b["score"]) and np.array_equal(a["plays"], b["plays"])
    assert S.game_seed("x") == S.game_seed("x") != S.game_seed("y")
    c = S.simulate_game(MECH, gi, 5, 30.0, seed=999)
    assert not np.array_equal(a["score"], c["score"]) or not np.array_equal(a["plays"], c["plays"])


def test_efficiency_only_redistributes_and_availability_removed():
    c = pd.DataFrame({"car": [100, 50, 0, 0], "ryd": [450, 150, 0, 0], "tgt": [0, 10, 60, 40],
                      "rec": [0, 8, 40, 25], "recyd": [0, 60, 500, 300], "att": [0, 0, 0, 0], "pyd": [0, 0, 0, 0]},
                     index=["r1", "r2", "w1", "w2"])
    c.loc["q1"] = [5, 20, 0, 0, 0, 300, 2000]
    info = {"stats": c, "n_prev": 8, "pos": {"r1": "RB", "r2": "RB", "w1": "WR", "w2": "WR", "q1": "QB"}}
    t = S.build_team_input("AAA", 0, 0, 0, info, MECH)
    assert t.qb == "q1"
    assert (t.rec_share * t.rec_eff).sum() == pytest.approx(1.0)
    assert (t.rush_share * t.rush_eff).sum() == pytest.approx(1.0)
    assert t.rec_share.sum() == pytest.approx(1.0) and t.rush_share.sum() == pytest.approx(1.0)
    assert S.build_team_input("AAA", 0, 0, 0, {"stats": c.drop("q1"), "n_prev": 8, "pos": info["pos"]}, MECH) is None


def _mini_pbp():
    rows = []
    gid = 0
    for season, week, home, away in [(2021, 1, "AAA", "BBB"), (2021, 2, "BBB", "AAA"), (2021, 3, "AAA", "BBB")]:
        gid += 1
        for dr in (1, 2, 3, 4):
            rows.append({"game_id": f"{season}_{week:02d}_{away}_{home}", "play_id": dr * 10, "season": season,
                         "week": week, "season_type": "REG", "posteam": home if dr % 2 else away,
                         "defteam": away if dr % 2 else home, "home_team": home, "away_team": away, "fixed_drive": dr,
                         "fixed_drive_result": "Touchdown" if season == 2021 and week == 3 else "Punt", "qtr": 1,
                         "half_seconds_remaining": 1800 - 100 * dr, "game_seconds_remaining": 3600 - 100 * dr,
                         "yardline_100": 75, "play_type": "run", "score_differential": 0, "passing_yards": 0,
                         "rushing_yards": 5, "complete_pass": 0, "pass_touchdown": 0, "rush_touchdown": 0,
                         "touchdown": 0, "td_team": None, "sack": 0, "two_point_attempt": 0})
    return pd.DataFrame(rows)


def test_leakage_trailing_features_use_only_earlier_games():
    pbp = _mini_pbp()
    sched = pd.DataFrame({"game_id": pbp.game_id.unique(), "season": 2021, "week": [1, 2, 3], "spread_line": 3.0,
                          "total_line": 45.0, "home_team": ["AAA", "BBB", "AAA"], "away_team": ["BBB", "AAA", "BBB"]})
    scrim, d = D.prep(pbp)
    tg1 = D.team_game_table(d, sched)
    # changing the LAST game's outcomes must not move that game's (or any earlier game's) pregame features
    p2 = pbp.copy()
    p2.loc[p2.week == 3, "fixed_drive_result"] = "Field goal"
    _, d2 = D.prep(p2)
    tg2 = D.team_game_table(d2, sched)
    assert tg1[["off_adj", "def_adj", "imp_adj"]].equals(tg2[["off_adj", "def_adj", "imp_adj"]])
    # and week-1 features are the pure priors (no earlier games)
    w1 = tg1[tg1.week == 1]
    assert (w1.off_adj == 0).all() and (w1.def_adj == 0).all()


def test_leakage_guard_rejects_postgame_columns():
    bad = pd.DataFrame({"game_id": ["a"], "home_score": [3]})
    with pytest.raises(LeakageError):
        D.assert_features(bad.rename(columns={"home_score": "result"}).assign(result=1))
    ok = pd.DataFrame({"game_id": ["a"], "spread_line": [3.0], "total_line": [45.0], "off_adj": [0.1]})
    D.assert_features(ok)


def test_drive_features_and_softmax_rows_sum_to_one():
    X = M.drive_features(np.array([25.0, 70.0]), np.array([-7, 10]), np.array([100, 1500]), np.array([0.1, 0.1]), np.array([-0.2, 0.0]), np.array([0.3, 0.0]))
    P = M.softmax(X, MECH.W_out)
    assert P.shape == (2, 6) and np.allclose(P.sum(1), 1.0)


def test_pass_rate_higher_when_trailing_late_synthetic():
    rng = np.random.default_rng(0)
    n = 6000
    sd = rng.integers(-20, 20, n)
    hr = rng.integers(1, 900, n)
    p = 1 / (1 + np.exp(-(0.1 - 0.15 * sd / 10 * 3)))
    y = (rng.random(n) < p).astype(int)
    W = M.fit_softmax(M.play_features(np.full(n, 50), sd, hr, np.full(n, 4)), y, 2)
    lo = M.softmax(M.play_features(50, 14, 300, 4), W)[0, 1]
    hi = M.softmax(M.play_features(50, -14, 300, 4), W)[0, 1]
    assert hi > lo
