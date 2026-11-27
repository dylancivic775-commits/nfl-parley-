"""POSTGAME-1126 research code: isolation, leakage, estimator sanity, excluded-live log rule."""
import ast
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nflbet.sgp_track import log as L
from nflbet.sgp_track import postgame as P

ROOT = Path(__file__).resolve().parents[1]


def test_research_modules_exist_only_under_sgp_track_and_not_imported_by_production():
    mods = ("postgame", "postgame_run")
    for f in list((ROOT / "nflbet").rglob("*.py")) + list((ROOT / "dashboard").rglob("*.py")) + \
            list((ROOT / "scripts").glob("*.py")) + list(ROOT.glob("*.py")):
        if "sgp_track" in f.parts:
            continue
        t = ast.parse(f.read_text(encoding="utf-8"))
        for n in ast.walk(t):
            names = [a.name for a in n.names] if isinstance(n, (ast.Import, ast.ImportFrom)) else []
            mod = getattr(n, "module", "") or ""
            assert not any(m in x for x in names + [mod] for m in mods + ("sgp_track",)), f


def test_research_modules_have_no_network_or_production_imports():
    for name in ("postgame.py", "postgame_run.py"):
        t = (ROOT / "nflbet" / "sgp_track" / name).read_text(encoding="utf-8")
        assert not any(w in t for w in ("requests", "urllib", "socket", "THE_ODDS_API_KEY", "frozen_versions"))
        tree = ast.parse(t)
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and n.level == 0 and (n.module or "").startswith("nflbet"):
                assert n.module.startswith("nflbet.sgp_track"), n.module


def _panel(seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for s in (2019, 2020, 2021, 2022):
        for w in range(1, 15):
            for pid in range(30):
                rows.append(dict(player_id=f"p{pid}", player_display_name=f"P{pid}", position="WR", season=s,
                                 week=w, team=f"T{pid % 6}", opponent_team="Z", game_id=f"{s}_{w}_{pid % 6}",
                                 targets=6, attempts=0, passing_yards=0, carries=0, rushing_yards=0,
                                 receiving_yards=max(0.0, rng.normal(50, 15)),
                                 wx=rng.choice(["mild", "windy", "indoor"]), role_change=0, opp_bin="avg"))
    return P.add_trailing(pd.DataFrame(rows))


def test_trailing_mu_excludes_current_and_future_games():
    d = _panel()
    d2 = d.copy()
    d2.loc[(d2.season == 2022) & (d2.week == 14), "receiving_yards"] = 9999.0
    a = P.add_trailing(d2.drop(columns=[c for c in d2 if c.startswith("mu_")]))
    m = d.merge(a, on=["player_id", "season", "week"], suffixes=("", "_t"))
    assert np.allclose(m.mu_receiving_yards.fillna(-1), m.mu_receiving_yards_t.fillna(-1))  # no mu depends on a later/own game


def test_walk_forward_pools_use_only_earlier_seasons():
    d = _panel()
    base = P.walk_forward(d, [2022])
    d2 = d.copy()
    last = (d2.season == 2022) & (d2.week == 14)
    d2.loc[last, "receiving_yards"] = 9999.0  # tamper the LAST test week only
    d2 = P.add_trailing(d2.drop(columns=[c for c in d2 if c.startswith("mu_")]))
    tam = P.walk_forward(d2, [2022])
    key = ["market", "player_id", "game_id", "k", "model"]
    j = base.merge(tam, on=key, suffixes=("_a", "_b"))
    early = j[j.week_a < 14]  # earlier weeks cannot see week 14 (neither via mu nor via the pool)
    assert len(early) and np.allclose(early.p_a[early.k != "int80"], early.p_b[early.k != "int80"])
    # tampered test-season y changes `hit` only
    assert (j.hit_a != j.hit_b).any()


def test_conditional_pool_falls_back_when_small_and_probabilities_valid():
    rng = np.random.default_rng(1)
    tr = pd.DataFrame({"y": rng.gamma(4, 10, 3000), "mu": 40.0, "wx": rng.choice(["a", "b"], 3000)})
    tr.loc[:4, "wx"] = "rare"
    pool = P.RatioPool(tr, "wx", min_n=200)
    assert "rare" not in pool.pools
    te = pd.DataFrame({"mu": [40.0] * 3, "wx": ["a", "rare", "unknown"]})
    p = pool.sf(te, np.array([0.5, 1.0, 1.5]))
    assert ((p >= 0) & (p <= 1)).all() and p[1] == pytest.approx(pool.sf(te.iloc[[1]], np.array([1.0]))[0])
    assert np.all(np.diff(pool.sf(te.assign(wx="a"), np.array([0.2, 0.8, 1.5]))) <= 0)


def test_joint_prob_independence_and_dependence():
    pa = np.array([0.5, 0.3]); pb = np.array([0.4, 0.6])
    assert np.allclose(P.joint_prob(pa, pb, 0.0, 60000), pa * pb, atol=0.01)
    assert (P.joint_prob(pa, pb, 0.6, 60000) > pa * pb).all()
    assert (P.joint_prob(pa, pb, -0.4, 60000) < pa * pb).all()
    assert (P.joint_prob(pa, pb, 0.6, 60000) <= np.minimum(pa, pb) + 0.01).all()


def test_weather_bucket_rules():
    assert P.weather_bucket("dome", np.nan, np.nan) == "indoor"
    assert P.weather_bucket("outdoors", 70, 20) == "windy"
    assert P.weather_bucket("outdoors", 30, 5) == "cold"
    assert P.weather_bucket("outdoors", 60, 5) == "mild"
    assert P.weather_bucket("outdoors", np.nan, np.nan) == "unknown"


def test_excluded_live_file_does_not_weaken_the_rule(tmp_path):
    kw = dict(parlay_id="X", game="A@B", kickoff="2026-11-26T16:30", legs=[{"player": "p", "market": "m", "line": 1}],
              quoted_decimal_odds=3.0)
    main, exc = tmp_path / "main.csv", tmp_path / "exc.csv"
    with pytest.raises(L.LogError):
        L.add(main, built_at="2026-11-26T16:36", **kw)
    assert not main.exists()
    r = L.add_excluded(exc, reason="after kickoff", built_at="2026-11-26T16:36", **kw)
    assert "EXCLUDED_NOT_PROSPECTIVE" in r["flags"] and not main.exists()
    # a prospective-valid or time-less entry cannot be dumped into the excluded file
    with pytest.raises(L.LogError):
        L.add_excluded(exc, reason="x", built_at="2026-11-26T10:00", **{**kw, "parlay_id": "Y"})
    with pytest.raises(L.LogError):
        L.add_excluded(exc, reason="x", built_at=None, **{**kw, "parlay_id": "Z"})


def test_leg_sources_validated_and_committed_log_tagged():
    with pytest.raises(L.LogError):
        L.add(Path("/nonexistent/never_written.csv"), parlay_id="S", game="g", kickoff="2026-12-01T13:00",
              built_at="2026-12-01T10:00", quoted_decimal_odds=2.0,
              legs=[{"player": "p", "market": "m", "line": 1, "source": "vibes"}])
    rows = L._read(L.DEFAULT_LOG)
    ids = {r["parlay_id"] for r in rows}
    assert {"PD-2026-11-26-KCBUF-EJ-ATD", "PD-2026-11-26-SGPPLUS-KCBUF-PHIDAL"} <= ids
    import json
    for r in rows:
        for leg in json.loads(r["legs_json"]):
            assert leg.get("source") in L.SOURCES
    ex = L._read(L.DEFAULT_EXCLUDED)
    assert len(ex) == 1 and "EXCLUDED_NOT_PROSPECTIVE" in ex[0]["flags"]
    assert "PD-2026-11-26-PHIDAL-LIVE-01" not in ids
