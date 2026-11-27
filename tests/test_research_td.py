"""STAGE4-TD: isolation, leakage, availability handling and probability math (synthetic data; no network, no files)."""
import ast
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nflbet.research_data.registry import LeakageError
from nflbet.research_td import data as D
from nflbet.research_td import models as M

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "nflbet" / "research_td"


def _imports(path):
    out = []
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Import):
            out += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            out.append(("." * n.level) + (n.module or ""))
            out += [(n.module or "") + "." + a.name for a in n.names]
    return out


# ------------------------------------------------------------ isolation
def test_production_never_imports_research_td():
    files = [f for f in (ROOT / "nflbet").rglob("*.py") if "research_td" not in f.parts
             and "research_prospective" not in f.parts]  # research_prospective builds on it (own tests)
    files += list(ROOT.glob("*.py")) + list((ROOT / "dashboard").rglob("*.py")) + list((ROOT / "scripts").glob("*.py"))
    assert files
    for f in files:
        assert not any("research_td" in n for n in _imports(f)), f


def test_research_td_import_allowlist_no_network_or_gates():
    for f in PKG.glob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert not any(w in text for w in ("requests", "urllib", "socket", "http.client", "THE_ODDS_API_KEY",
                                           "frozen_versions", "DISCORD"))
        for n in _imports(f):
            if n.startswith("nflbet"):
                assert n.startswith(("nflbet.research_data.registry", "nflbet.research_models",
                                     "nflbet.research_td")), (f, n)
            assert "sgp_track" not in n and "postgame" not in n, (f, n)


# ------------------------------------------------------------ probability math
def test_p_any_poisson_and_nb_limits():
    mu = np.array([0.0, 0.3, 1.2])
    assert np.allclose(M.p_any(mu), 1 - np.exp(-mu))
    assert np.allclose(M.p_any(mu, 1e8), M.p_any(mu), atol=1e-6)      # r -> inf recovers Poisson
    assert np.allclose(M.p_any(mu, 1.0), mu / (1 + mu))               # r=1 geometric
    assert np.all(M.p_any(mu, 2.0) <= M.p_any(mu) + 1e-12)            # mixing lowers P(>=1) at equal mean


def test_two_plus_matches_direct_sum():
    mu = np.array([0.4, 1.7])
    r = 3.0
    k = np.arange(0, 400)
    from scipy.stats import nbinom
    p = r / (r + mu)
    direct = np.array([1 - nbinom.pmf(0, r, pi) - nbinom.pmf(1, r, pi) for pi in p])
    assert np.allclose(M.p_two_plus(mu, r), direct)
    assert np.all(M.p_two_plus(mu) <= M.p_any(mu))
    assert np.allclose(M.p_two_plus(mu), 1 - np.exp(-mu) * (1 + mu))


def test_poisson_fit_recovers_coefficients():
    rng = np.random.default_rng(0)
    x = rng.normal(size=4000)
    y = rng.poisson(np.exp(0.5 + 0.7 * x))
    b = M.poisson_fit(np.column_stack([np.ones_like(x), x]), y)
    assert abs(b[0] - 0.5) < 0.05 and abs(b[1] - 0.7) < 0.05


# ------------------------------------------------------------ availability
def _frame(inj, pos="RB"):
    n = len(inj)
    d = pd.DataFrame({"game_id": "g1", "team": "AAA", "position": pos, "inj": inj, "played": 1})
    for c in M.FCOLS:
        d[c] = 0.1
    d["f_car"] = [0.5, 0.3, 0.1][:n] if n == 3 else 0.2
    return d


def test_out_is_zero_and_doubtful_downweighted():
    a = M.avail_weight(pd.Series(["Out", "Doubtful", "Questionable", "none"]), 0.2)
    assert a.tolist() == [0.0, 0.2, 1.0, 1.0]


def test_zero_weight_gives_zero_probability():
    df = _frame(["Out", "none", "none"])
    a = M.avail_weight(df.inj, 0.1)
    W = {p: np.ones(6) for p in M.POS}
    mu = M.mu_from_weights(df, df[M.FCOLS].to_numpy(float), np.full(3, 2.0), a, W)
    assert mu[0] == 0 and M.p_any(mu)[0] == 0 and mu[1] > 0


def test_redistribution_conserves_share_mass():
    df = _frame(["Out", "none", "none"])
    a = M.avail_weight(df.inj, 0.1)
    F = M.redistributed_features(df, a, True)
    tot0 = df[M.FCOLS].to_numpy(float).sum(axis=0)
    assert np.allclose((F * a[:, None]).sum(axis=0), tot0)
    assert np.all(F[1] > df[M.FCOLS].to_numpy(float)[1] - 1e-12)
    assert np.allclose(M.redistributed_features(df, a, False), df[M.FCOLS].to_numpy(float))


def test_role_change_uses_smaller_r():
    df = pd.DataFrame({"opp_share_out": [0.0, 0.2]})
    r = M.r_vector(df, M.Cfg(r_base=8.0, r_role=3.0))
    assert r.tolist() == [8.0, 3.0]


def test_doubtful_play_rate_fallback_small_sample():
    d = pd.DataFrame({"inj": ["Doubtful"] * 5, "played": [1] * 5})
    assert M.doubtful_play_rate(d) == 0.1


# ------------------------------------------------------------ leakage
def _plays(seasons=(2020,), weeks=12, td_week=None):
    rows = []
    for s in seasons:
        for w in range(1, weeks + 1):
            for tm, opp in (("AAA", "BBB"), ("BBB", "AAA")):
                gid = f"{s}_{w:02d}_BBB_AAA"
                for k in range(6):
                    td = int(k == 0 and (td_week is None or w != td_week or tm == "BBB"))
                    rows.append(dict(game_id=gid, week=w, season=s, posteam=tm, play_type="run",
                                     yardline_100=3.0 if k == 0 else 40.0, touchdown=td, pass_touchdown=0,
                                     rush_touchdown=td, td_team=tm if td else None, two_point_attempt=0, qb_kneel=0,
                                     qb_scramble=0, sack=0, rusher_player_id=f"{tm}_rb", receiver_player_id=None,
                                     passer_player_id=None))
                for k in range(8):
                    rows.append(dict(game_id=gid, week=w, season=s, posteam=tm, play_type="pass", yardline_100=15.0,
                                     touchdown=0, pass_touchdown=0, rush_touchdown=0, td_team=None,
                                     two_point_attempt=0, qb_kneel=0, qb_scramble=0, sack=0, rusher_player_id=None,
                                     receiver_player_id=f"{tm}_wr", passer_player_id=f"{tm}_qb"))
    return pd.DataFrame(rows)


def _sched(seasons=(2020,), weeks=12):
    return pd.DataFrame([dict(game_id=f"{s}_{w:02d}_BBB_AAA", season=s, spread_line=3.0, total_line=44.0)
                         for s in seasons for w in range(1, weeks + 1)])


def _assemble(plays):
    pl, tm = D.plays_to_counts(plays)
    tg = D.team_games(tm, _sched())
    scale = D.scales(tm)
    panel = pd.DataFrame({"player_id": ["AAA_rb", "BBB_rb", "AAA_wr", "BBB_wr", "AAA_qb", "BBB_qb"],
                          "position": ["RB", "RB", "WR", "WR", "QB", "QB"], "season": 2020, "week": 1})
    inj = pd.DataFrame({"season": [], "week": [], "player_id": [], "report_status": []})
    return D.assemble(pl, tg, 4, 1.0, scale, panel=panel, inj=inj)


def test_td_counts_exclude_two_point_and_returns():
    p = _plays(weeks=2)
    p.loc[p.index[0], "two_point_attempt"] = 1
    pl, tm = D.plays_to_counts(p)
    base = D.plays_to_counts(_plays(weeks=2))[1]
    assert tm.off_td.sum() == base.off_td.sum() - 1
    p2 = _plays(weeks=2)
    p2.loc[p2.index[0], "td_team"] = "ZZZ"          # defensive/return score is not an offensive TD
    assert D.plays_to_counts(p2)[1].off_td.sum() == base.off_td.sum() - 1


def test_features_use_only_earlier_games():
    a = _assemble(_plays())["any"]
    b = _assemble(_plays(td_week=8))["any"]        # remove AAA's week-8 TD: must change only later rows
    m = a.merge(b, on=["game_id", "team", "player_id"], suffixes=("_a", "_b"))
    for c in ("w_td", "w_gl_car", "f_gl_car", "T_off_td", "T_car"):
        same = np.isclose(m[c + "_a"], m[c + "_b"])
        assert same[m.week_a <= 8].all(), c            # rows up to the changed game itself: identical
    r = m[(m.week_a == 9) & (m.player_id == "AAA_rb")].iloc[0]
    assert r.w_td_a != r.w_td_b                      # the following game does see it


def test_first_team_game_has_no_row_and_window_excludes_current():
    a = _assemble(_plays())["any"]
    assert a.week.min() >= 2
    r = a[(a.week == 5) & (a.player_id == "AAA_rb")].iloc[0]
    assert r.n_present == 4 and r.w_td == 4           # weeks 1-4 only (W=4), not week 5


def test_guard_rejects_postgame_columns_and_accepts_features():
    a = _assemble(_plays())["any"]
    D.assert_features(a.drop(columns=["y_td", "y_ptd", "played"]))
    bad = a.drop(columns=["y_td", "y_ptd", "played"]).assign(home_score=1)
    with pytest.raises(LeakageError):
        D.assert_features(bad)
    with pytest.raises(LeakageError):
        D.assert_features(a.assign(result=1))


def test_market_implied_team_total_convention():
    tg = _assemble(_plays())["tg"]
    h = tg[tg.team == "AAA"].imp.iloc[0]; aw = tg[tg.team == "BBB"].imp.iloc[0]
    assert h == 23.5 and aw == 20.5 and h + aw == 44.0     # positive spread_line: home favoured


def test_fit_team_trains_only_on_given_seasons():
    tg = _assemble(_plays(seasons=(2020, 2021)))["tg"] if False else None
    plays = pd.concat([_plays((2020,)), _plays((2021,))], ignore_index=True)
    pl, tm = D.plays_to_counts(plays)
    sched = _sched((2020, 2021))
    tgm = D.team_games(tm, sched)
    t1, info1 = M.fit_team(tgm, [2020], "mkt")
    tgm2 = tgm.copy(); tgm2.loc[tgm2.season == 2021, "off_td"] += 5   # change the test season's outcomes
    t2, info2 = M.fit_team(tgm2, [2020], "mkt")
    assert info1["L"] == info2["L"] and np.allclose(info1["beta"], info2["beta"])
