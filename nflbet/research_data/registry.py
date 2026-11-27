"""Leakage guard: field registry (pregame_available true/false + reason) and a feature-frame guard."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List


@dataclass(frozen=True)
class FieldRule:
    pregame_available: bool
    reason: str


class LeakageError(ValueError):
    pass


def _r(ok: bool, why: str) -> FieldRule:
    return FieldRule(ok, why)


# Keyed "<dataset>.<field>"; "<dataset>.*" is the dataset default. Exact match beats wildcard.
REGISTRY: Dict[str, FieldRule] = {
    "pbp.*": _r(False, "play outcomes exist only after the play; use only aggregates of earlier games"),
    "pbp.game_id": _r(True, "identifier"),
    "pbp.season": _r(True, "calendar"), "pbp.week": _r(True, "calendar"),
    "pbp.home_team": _r(True, "schedule"), "pbp.away_team": _r(True, "schedule"),
    "pbp.yardline_100": _r(False, "play state; only usable as a historical aggregate (e.g. prior red-zone share)"),
    "player_stats.*": _r(False, "week stats are postgame for that week; only prior-week rolling values are pregame"),
    "player_stats.player_id": _r(True, "identifier"), "player_stats.season": _r(True, "calendar"),
    "player_stats.week": _r(True, "calendar"),
    "snap_counts.*": _r(False, "snap counts are recorded after the game"),
    "snap_counts.game_id": _r(True, "identifier"),
    "ftn_charting.*": _r(False, "charted by FTN up to ~48h after the game"),
    "pbp_participation.*": _r(False, "who was on the field per play is known only after the game"),
    "injuries.report_status": _r(True, "status on the last report before kickoff (no publication timestamp in file; "
                                       "treat as the final pre-game report, never a later status)"),
    "injuries.practice_status": _r(True, "practice report precedes the game"),
    "injuries.*": _r(False, "free-text/other injury fields default to unavailable until audited"),
    "depth_charts.*": _r(False, "depth chart is pregame only when dated before kickoff; filter with "
                                "depth_chart_pregame_ok first"),
    "depth_charts.pregame_dated": _r(True, "derived flag: chart dt < kickoff"),
    "weekly_rosters.*": _r(False, "snapshot time unknown; unusable unless joined from a prior week"),
    "players.*": _r(True, "identity table (names, ids, birth date, position)"),
    "schedules.*": _r(True, "schedule fields (teams, date, time, stadium, roof, rest) are set before kickoff"),
    "schedules.home_score": _r(False, "result"), "schedules.away_score": _r(False, "result"),
    "schedules.result": _r(False, "result"), "schedules.total": _r(False, "result"),
    "schedules.overtime": _r(False, "result"),
    "schedules.temp": _r(False, "observed game-time weather (postgame)"),
    "schedules.wind": _r(False, "observed game-time weather (postgame)"),
    "weather.forecast_wind_speed_10m": _r(True, "Open-Meteo historical-FORECAST (archived model run before kickoff)"),
    "weather.forecast_wind_gusts_10m": _r(True, "Open-Meteo historical-forecast"),
    "weather.forecast_precipitation": _r(True, "Open-Meteo historical-forecast"),
    "weather.forecast_temperature_2m": _r(True, "Open-Meteo historical-forecast"),
    "weather.game_id": _r(True, "identifier"),
    "weather.kickoff_utc": _r(True, "scheduled kickoff (schedule field, known before the game)"),
    "weather.forecast_hour_utc": _r(True, "timestamp of the forecast hour used (= kickoff hour)"),
    "weather.source": _r(True, "provenance label"),
    "weather.actual_*": _r(False, "archive/observed weather is postgame truth"),
    "weather.*": _r(False, "unknown weather field: default unavailable"),
    "stadiums.*": _r(True, "static venue attributes"),
}


POSTGAME_WEATHER_PREFIXES = ("actual_", "observed_", "obs_", "era5_", "archive_", "reanalysis_")


def lookup(dataset: str, column: str) -> FieldRule:
    if f"{dataset}.{column}" in REGISTRY:
        return REGISTRY[f"{dataset}.{column}"]
    if dataset == "weather" and column.startswith(POSTGAME_WEATHER_PREFIXES):
        return REGISTRY["weather.actual_*"]
    if f"{dataset}.*" in REGISTRY:
        return REGISTRY[f"{dataset}.*"]
    return FieldRule(False, "unregistered field: default unavailable")


def check_features(dataset_columns: Dict[str, Iterable[str]]) -> List[str]:
    """Return violation strings for postgame/unregistered fields in {dataset: [columns]}."""
    bad = []
    for ds, cols in dataset_columns.items():
        for c in cols:
            rule = lookup(ds, c)
            if not rule.pregame_available:
                bad.append(f"{ds}.{c}: {rule.reason}")
    return bad


def assert_pregame_features(df, dataset: str = None, source_map: Dict[str, str] = None, allow: Iterable[str] = ()):
    """Refuse a feature frame containing postgame fields. Columns are looked up as ``dataset.column`` using
    ``source_map[column]`` (column -> dataset) or the single ``dataset``. Raises LeakageError listing violations."""
    allow = set(allow)
    groups: Dict[str, List[str]] = {}
    for c in df.columns:
        if c in allow:
            continue
        ds = (source_map or {}).get(c, dataset)
        if ds is None:
            raise LeakageError(f"column {c!r} has no declared source dataset")
        groups.setdefault(ds, []).append(c)
    bad = check_features(groups)
    if bad:
        raise LeakageError("postgame/unregistered fields in feature frame: " + "; ".join(bad))
    return df


def depth_chart_pregame_ok(depth_df, kickoff_by_game, date_col: str = "dt"):
    """Placeholder-free helper: keep only depth-chart rows whose date is strictly before the given kickoff
    (a pandas Series of kickoff timestamps aligned to the rows). Rows with no date are dropped."""
    import pandas as pd
    d = pd.to_datetime(depth_df[date_col], errors="coerce", utc=True)
    k = pd.to_datetime(kickoff_by_game, errors="coerce", utc=True)
    return depth_df[(d < k) & d.notna()]
