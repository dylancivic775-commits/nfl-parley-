"""STAGE2-DATA research data infrastructure tests (no network)."""
import json
import re
from pathlib import Path

import pandas as pd
import pytest

from nflbet.research_data import fetch as F
from nflbet.research_data import registry as R
from nflbet.research_data import validate as V
from nflbet.research_data import weather as W
from nflbet.research_data.manifest import MANIFEST

ROOT = Path(__file__).resolve().parents[1]


def _ds(name="schedules"):
    return MANIFEST[name]


# ---- schema validation
def test_schema_ok_and_missing_and_bad_dtype():
    ds = _ds("snap_counts")
    good = pd.DataFrame({"game_id": ["a"], "pfr_player_id": ["p"], "offense_snaps": [3.0], "season": [2024],
                         "week": [1]})
    assert V.validate_schema(good, ds)["ok"]
    bad = good.drop(columns=["week"]).assign(offense_snaps=["x"])
    rep = V.validate_schema(bad, ds)
    assert not rep["ok"] and rep["missing_columns"] == ["week"] and "offense_snaps" in rep["bad_dtypes"]
    num_str = good.assign(game_id=[5])
    assert "game_id" in V.validate_schema(num_str, ds)["bad_dtypes"]


# ---- dedup
def test_dedup_reports_duplicates_and_keeps_null_keys():
    df = pd.DataFrame({"game_id": ["g", "g", "g", None, None], "play_id": [1, 1, 2, 1, 1], "x": range(5)})
    out, rep = V.dedup(df, ("game_id", "play_id"))
    assert rep["duplicate_rows"] == 1 and rep["null_key_rows"] == 2 and rep["rows_out"] == 4
    assert len(out) == 4 and out["x"].tolist() == [0, 2, 3, 4]


def test_dedup_missing_key_column_is_noop():
    out, rep = V.dedup(pd.DataFrame({"a": [1, 1]}), ("zz",))
    assert len(out) == 2 and not rep["key_available"]


# ---- leakage guard
def test_guard_refuses_postgame_fields():
    df = pd.DataFrame({"epa": [0.1], "game_id": ["g"]})
    with pytest.raises(R.LeakageError, match="pbp.epa"):
        R.assert_pregame_features(df, dataset="pbp")


@pytest.mark.parametrize("ds,col", [("ftn_charting", "is_play_action"), ("pbp_participation", "offense_players"),
                                    ("weather", "actual_wind_speed_10m"), ("snap_counts", "offense_snaps"),
                                    ("schedules", "wind"), ("schedules", "home_score"),
                                    ("depth_charts", "depth_position"), ("nonsense", "col")])
def test_registry_marks_postgame_or_unknown(ds, col):
    assert not R.lookup(ds, col).pregame_available


def test_guard_allows_pregame_and_mixed_sources():
    df = pd.DataFrame({"report_status": ["Out"], "forecast_wind_speed_10m": [12.0], "roof": ["outdoors"]})
    smap = {"report_status": "injuries", "forecast_wind_speed_10m": "weather", "roof": "schedules"}
    R.assert_pregame_features(df, source_map=smap)
    df["actual_precipitation"] = 0.0
    with pytest.raises(R.LeakageError):
        R.assert_pregame_features(df, source_map=dict(smap, actual_precipitation="weather"))


def test_guard_needs_declared_source():
    with pytest.raises(R.LeakageError):
        R.assert_pregame_features(pd.DataFrame({"a": [1]}))


def test_every_registry_entry_has_reason():
    assert all(r.reason for r in R.REGISTRY.values())


def test_depth_chart_dated_before_kickoff_only():
    d = pd.DataFrame({"dt": ["2024-09-01", "2024-09-08T20:00:00Z", None]})
    k = pd.Series(["2024-09-08T17:00:00Z"] * 3)
    assert R.depth_chart_pregame_ok(d, k).index.tolist() == [0]


# ---- provenance / freshness with mocked network
class Opener:
    def __init__(self, payload=b"a,b\n1,2\n", exc=None):
        self.calls, self.payload, self.exc = [], payload, exc

    def __call__(self, url):
        self.calls.append(url)
        if self.exc:
            raise self.exc
        return self.payload


def test_fetch_records_sha_and_time_and_is_idempotent(tmp_path):
    ds, op = _ds("injuries"), Opener()
    r1 = F.fetch_one(ds, 2024, tmp_path, 24, op, now=1000.0)
    assert r1["status"] == "ok" and len(r1["sha256"]) == 64 and r1["fetched_at"].startswith("1970")
    r2 = F.fetch_one(ds, 2024, tmp_path, 24, op, now=1000.0 + 3600)
    assert r2["action"] == "cached" and len(op.calls) == 1
    assert len(F.read_provenance(tmp_path)) == 1


def test_refetch_after_max_age_and_force(tmp_path):
    ds, op = _ds("injuries"), Opener()
    F.fetch_one(ds, 2024, tmp_path, 1, op, now=0.0)
    F.fetch_one(ds, 2024, tmp_path, 1, op, now=2 * 3600)
    assert len(op.calls) == 2
    F.fetch_one(ds, 2024, tmp_path, 100, op, now=2 * 3600 + 1, force=True)
    assert len(op.calls) == 3


def test_missing_cache_file_forces_refetch(tmp_path):
    ds, op = _ds("injuries"), Opener()
    F.fetch_one(ds, 2024, tmp_path, 24, op, now=0.0)
    F.cache_path(tmp_path, ds, 2024).unlink()
    F.fetch_one(ds, 2024, tmp_path, 24, op, now=1.0)
    assert len(op.calls) == 2


def test_404_is_recorded_not_fatal_and_cached(tmp_path):
    ds = _ds("pbp_participation")
    op = Opener(exc=F.NotFound("u"))
    r = F.fetch_one(ds, 2025, tmp_path, 24, op, now=0.0)
    assert r["status"] == "missing" and not F.cache_path(tmp_path, ds, 2025).exists()
    F.fetch_one(ds, 2025, tmp_path, 24, op, now=10.0)
    assert len(op.calls) == 1


def test_network_error_recorded_and_retried(tmp_path):
    ds, op = _ds("injuries"), Opener(exc=OSError("boom"))
    r = F.fetch_one(ds, 2024, tmp_path, 24, op, now=0.0)
    assert r["status"] == "error"
    F.fetch_one(ds, 2024, tmp_path, 24, Opener(), now=1.0)   # error records are never "fresh"-ok
    assert F.latest_record(tmp_path, ds.url_for(2024))["status"] == "ok"


def test_fetch_all_handles_each_season_separately(tmp_path):
    seen = []

    def op(url):
        seen.append(url)
        if "2025" in url:
            raise F.NotFound(url)
        return b"x\n1\n"
    out = F.fetch_all(["pbp_participation", "players"], first=2023, last=2025, root=tmp_path, opener=op)
    st = {(r["dataset"], r["season"]): r["status"] for r in out}
    assert st[("pbp_participation", 2023)] == "ok" and st[("pbp_participation", 2025)] == "missing"
    assert st[("players", None)] == "ok" and len(out) == 4


def test_ftn_starts_2022():
    assert MANIFEST["ftn_charting"].seasons(last=2024) == [2022, 2023, 2024]


# ---- weather
def test_forecast_never_written_as_actual_and_failure_not_fabricated(tmp_path):
    sched = pd.DataFrame({"game_id": ["2024_01_A_B"], "season": [2024], "gameday": ["2024-09-08"],
                          "gametime": ["13:00"], "roof": ["outdoors"], "stadium_id": ["BUF00"]})
    r = W.backfill_forecasts(sched, tmp_path, opener=Opener(exc=OSError("boom")), sleep=0)
    assert r["coverage"]["games_with_forecast"] == 0 and len(r["table"]) == 0
    assert not [c for c in r["table"].columns if c.startswith("actual_")]


def test_forecast_extraction_with_mock_api(tmp_path):
    sched = pd.DataFrame({"game_id": ["2024_01_A_B"], "season": [2024], "gameday": ["2024-09-08"],
                          "gametime": ["13:00"], "roof": ["outdoors"], "stadium_id": ["BUF00"]})
    hours = pd.date_range("2024-09-07", "2024-09-10", freq="h")
    js = {"hourly": {"time": [h.strftime("%Y-%m-%dT%H:%M") for h in hours],
                     "wind_speed_10m": [5.0] * len(hours), "wind_gusts_10m": [9.0] * len(hours),
                     "precipitation": [0.0] * len(hours), "temperature_2m": [70.0] * len(hours)}}
    r = W.backfill_forecasts(sched, tmp_path, opener=Opener(payload=json.dumps(js).encode()), sleep=0)
    t = r["table"]
    assert t["forecast_hour_utc"].iloc[0].startswith("2024-09-08T17:00")   # 13:00 EDT
    assert t["forecast_wind_gusts_10m"].iloc[0] == 9.0
    R.assert_pregame_features(t.drop(columns=["game_id", "forecast_hour_utc"]), dataset="weather")


def test_domes_excluded_from_weather():
    s = pd.DataFrame({"game_id": ["a", "b", "c"], "season": [2024] * 3, "gameday": ["2024-09-08"] * 3,
                      "gametime": ["13:00"] * 3, "roof": ["dome", "closed", "open"], "stadium_id": ["x"] * 3})
    assert W.outdoor_games(s)["game_id"].tolist() == ["c"]


def test_stadium_coords_csv_valid():
    c = pd.read_csv(W.COORDS)
    assert c["stadium_id"].is_unique and c["lat"].between(-90, 90).all() and c["lon"].between(-180, 180).all()
    assert set(c["confidence"]) <= {"high", "medium", "low"}


# ---- production isolation
# Rationale: research-only packages may import research_data (research_models builds on it; sgp_track and sim are
# research tracks that are not part of the production decision path). This is a fixed, explicit allow-list: anything
# else under nflbet/ is production and must not import research_data or research_models, so research code can never
# leak into the live pipeline. Do not extend the list without a reviewed decision.
RESEARCH_ONLY = ("research_data", "research_models", "research_td", "research_sim", "research_prospective", "sgp_track", "sim")


def _production_files():
    for p in (ROOT / "nflbet").rglob("*.py"):
        rel = p.relative_to(ROOT / "nflbet").parts
        if rel[0] in RESEARCH_ONLY:
            continue
        yield p
    yield from ROOT.glob("*.py")


def test_production_does_not_import_research_data():
    pat = re.compile(r"(from\s+\S*research_data|import\s+\S*research_data)")
    offenders = [str(p) for p in _production_files()
                 if pat.search(p.read_text(encoding="utf-8", errors="ignore"))]
    assert offenders == []


def test_production_does_not_import_research_models():
    pat = re.compile(r"(from\s+\S*research_models|import\s+\S*research_models)")
    offenders = [str(p) for p in _production_files()
                 if pat.search(p.read_text(encoding="utf-8", errors="ignore"))]
    assert offenders == []


def test_production_does_not_import_research_td():
    pat = re.compile(r"(from\s+\S*research_td|import\s+\S*research_td)")
    offenders = [str(p) for p in _production_files()
                 if pat.search(p.read_text(encoding="utf-8", errors="ignore"))]
    assert offenders == []


def test_production_does_not_import_research_sim():
    pat = re.compile(r"(from\s+\S*research_sim|import\s+\S*research_sim)")
    offenders = [str(p) for p in _production_files()
                 if pat.search(p.read_text(encoding="utf-8", errors="ignore"))]
    assert offenders == []


def test_research_package_does_not_import_production_nflverse():
    for p in (ROOT / "nflbet" / "research_data").glob("*.py"):
        assert not re.search(r"(from|import)\s+\S*nflverse", p.read_text(encoding="utf-8"))


def test_frozen_versions_untouched_by_package():
    # the package must not reference or write production artefacts
    for p in (ROOT / "nflbet" / "research_data").glob("*.py"):
        txt = p.read_text(encoding="utf-8")
        assert "frozen_versions" not in txt and "nflbet.sqlite" not in txt
