"""SGP research track: log rules, isolation from production, leak-free analysis."""
import ast
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nflbet.sgp_track import analysis as A
from nflbet.sgp_track import log as L

ROOT = Path(__file__).resolve().parents[1]
LEGS = [{"player": "A", "market": "pass yds", "line": 249.5, "price": "+150"},
        {"player": "B", "market": "rec yds", "line": 39.5}]


def _add(p, **kw):
    base = dict(parlay_id="P1", game="X@Y", kickoff="2026-12-06T13:00", built_at="2026-12-06T10:00", legs=LEGS,
                quoted_decimal_odds=6.0, stake=5, pregame_info="inj report", pregame_info_ts="2026-12-06T09:00")
    base.update(kw)
    return L.add(p, **base)


def test_rejects_built_after_kickoff(tmp_path):
    p = tmp_path / "l.csv"
    with pytest.raises(L.LogError):
        _add(p, built_at="2026-12-06T13:00")
    with pytest.raises(L.LogError):
        _add(p, built_at="2026-12-06T14:00")
    assert not p.exists()


def test_rejects_missing_built_time_and_mixed_tz(tmp_path):
    with pytest.raises(L.LogError):
        _add(tmp_path / "l.csv", built_at=None)
    with pytest.raises(L.LogError):
        _add(tmp_path / "l.csv", built_at="2026-12-06T10:00-05:00")


def test_flags_missing_odds_and_prices(tmp_path):
    r = _add(tmp_path / "l.csv", quoted_decimal_odds=None, pregame_info_ts="")
    assert "NO_QUOTED_ODDS" in r["flags"] and "leg_prices_unknown" in r["flags"]
    assert "pregame_info_timestamp_missing" in r["flags"]


def test_duplicate_id_rejected(tmp_path):
    _add(tmp_path / "l.csv")
    with pytest.raises(L.LogError):
        _add(tmp_path / "l.csv")


def test_settle_loss_void_and_win(tmp_path):
    p = tmp_path / "l.csv"
    _add(p)
    assert L.settle(p, "P1", {1: "win"})["parlay_result"] == "pending"
    assert L.settle(p, "P1", {2: "loss"}, {2: "12"})["parlay_result"] == "loss"
    assert L.settle(p, "P1", {1: "void", 2: "void"})["parlay_result"] == "void"
    r = L.settle(p, "P1", {1: "win", 2: "void"}, settled_at="2026-12-07")
    assert r["parlay_result"] == "win" and r["settled_at"] == "2026-12-07"
    with pytest.raises(L.LogError):
        L.settle(p, "NOPE", {1: "win"})


def test_seed_observation_1_leaves_legacy_csv_untouched(tmp_path):
    legacy = ROOT / "research" / "manual_parlays" / "manual_parlays.csv"
    before = hashlib.sha256(legacy.read_bytes()).hexdigest()
    r = L.seed_observation_1(tmp_path / "l.csv")
    assert hashlib.sha256(legacy.read_bytes()).hexdigest() == before
    assert r["parlay_result"] == "win" and len(json.loads(r["legs_json"])) == 7
    assert "built_time_unknown" in r["flags"] and r["source_ref"].endswith("manual_parlays.csv")


def test_committed_log_has_observation_1():
    rows = L._read(L.DEFAULT_LOG)
    assert rows and rows[0]["parlay_id"] == "MP-2026-11-26-CHIDET-01"


def _imports_track(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for n in ast.walk(tree):
        if isinstance(n, ast.Import) and any("sgp_track" in a.name for a in n.names):
            return True
        if isinstance(n, ast.ImportFrom):
            mod = n.module or ""
            if "sgp_track" in mod or any(a.name == "sgp_track" for a in n.names):
                return True
    return False


def test_live_modules_never_import_sgp_track():
    files = [f for f in (ROOT / "nflbet").rglob("*.py") if f.relative_to(ROOT / "nflbet").parts[0] != "sgp_track"]
    files += list(ROOT.glob("*.py")) + list((ROOT / "dashboard").rglob("*.py")) + list((ROOT / "scripts").glob("*.py"))
    assert files
    for f in files:
        assert not _imports_track(f), f


@pytest.mark.parametrize("src", ["from nflbet import sgp_track", "import nflbet.sgp_track.log",
                                 "from nflbet.sgp_track import log", "from .sgp_track import log"])
def test_import_detector_catches_forms(tmp_path, src):
    f = tmp_path / "m.py"; f.write_text(src + "\n")
    assert _imports_track(f)


def test_track_has_no_network_imports():
    for f in (ROOT / "nflbet" / "sgp_track").glob("*.py"):
        t = f.read_text(encoding="utf-8")
        assert not any(w in t for w in ("requests", "urllib", "http.client", "socket", "THE_ODDS_API_KEY"))


def _synthetic(seed=0, seasons=(2020, 2021, 2022)):
    rng = np.random.default_rng(seed)
    rows = []
    for s in seasons:
        for w in range(1, 15):
            for pid in range(40):
                rows.append(dict(player_id=f"p{pid}", position="WR", season=s, week=w, team=f"T{pid % 8}",
                                 opponent_team="Z", targets=5, receiving_yards=max(0, rng.normal(30 + pid, 10)),
                                 attempts=0, passing_yards=0, carries=0, rushing_yards=0, season_type="REG"))
    return pd.DataFrame(rows)


def test_alt_line_is_walk_forward_no_leak():
    df = _synthetic()
    c1 = A.alt_line_calibration(df, test_seasons=(2022,))
    df2 = df.copy()
    late = (df2.season == 2022) & (df2.week == 14)
    df2.loc[late, "receiving_yards"] = 9999.0  # tamper with the LAST test week's outcomes
    c2 = A.alt_line_calibration(df2, test_seasons=(2022,))
    m = c1.merge(c2, on=["market", "week", "player_id", "k"], suffixes=("_1", "_2"))
    early = m[m.week < 14]
    assert len(early) and np.allclose(early.p_model_1, early.p_model_2) and np.allclose(early.p_base_1, early.p_base_2)
    assert (early.hit_1 == early.hit_2).all()
    assert c1.p_model.between(0, 1).all()


def test_alt_mu_excludes_current_game():
    d = pd.DataFrame({"player_id": "a", "position": "WR", "season": 2022, "week": range(1, 9), "targets": 5,
                      "receiving_yards": [10, 10, 10, 10, 10, 10, 10, 500.0]})
    r = A._alt_rows(d, ("WR",), "receiving_yards", 0.0, "targets", 3)
    assert r.mu.max() == 10.0  # the 500-yard game never feeds its own mu


def test_corr_helper_reports_n_and_interval():
    x = np.arange(50.0); r = A._corr(x, x + np.random.default_rng(1).normal(0, 5, 50))
    assert r["n"] == 50 and r["ci95"][0] < r["r"] < r["ci95"][1]
    assert A._corr([1, 2], [1, 2])["r"] is None


def test_alt_row_filter_uses_no_same_game_volume():
    base = {"player_id": "a", "position": "WR", "season": 2022, "week": range(1, 9), "targets": 6,
            "receiving_yards": 50.0}
    d1 = pd.DataFrame(base)
    d2 = d1.copy(); d2.loc[d2.week == 8, "targets"] = 0  # same-game volume collapses in the last game
    r1 = A._alt_rows(d1, ("WR",), "receiving_yards", 0.0, "targets", 3)
    r2 = A._alt_rows(d2, ("WR",), "receiving_yards", 0.0, "targets", 3)
    assert list(r1.week) == list(r2.week) and 8 in set(r2.week)
    d3 = d1.copy(); d3["targets"] = 1  # low trailing volume -> excluded regardless of same-game values
    d3.loc[d3.week == 8, "targets"] = 20
    assert 8 not in set(A._alt_rows(d3, ("WR",), "receiving_yards", 0.0, "targets", 3).week)
