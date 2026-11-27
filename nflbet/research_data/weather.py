"""Stadium table and Open-Meteo weather ingestion.

Coordinates: ``stadium_coords.csv`` (checked in, author-compiled from public venue locations, ~100 m, each row has
a confidence flag; low/medium rows are uncertain and not independently verified in this run). Roof comes from the
schedules file (per game: retractable stadiums vary between open and closed).

Leakage: the ``historical-forecast-api`` returns archived model forecasts made before the event, so its values are
registered as pregame-available (columns ``forecast_*``). Observed/ERA5 values (``archive-api``) are postgame and
only ever written to ``actual_*`` columns, which the registry rejects as features. Nothing is fabricated: games
without a successful fetch have empty forecast columns and are counted in the coverage record.

Lead time (documented limitation): the historical-forecast API stitches together the first hours of successive
archived model runs. The value for the kickoff hour therefore comes from a run initialised only a few hours
before it (short lead, close to an analysis), NOT a day-ahead forecast a bettor would have had the day before.
It is pregame in the strict timestamp sense (model run precedes the hour) but optimistic as a proxy for the
forecast available when a line is set; downstream users should treat it as a short-lead forecast.
Observed/ERA5 (archive-api) data is never requested here.

Fetching discipline: one request per (stadium, season) date range, at most one request per ``min_interval`` s
(default 2 s), exponential backoff with jitter on 429/5xx/connection errors honouring Retry-After, and a
circuit breaker that stops the run cleanly (recording the reason) after N consecutive failures or a
daily-limit message. Every request is cached on disk and logged to ``provenance.jsonl``; reruns resume.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import pandas as pd

from .fetch import (DEFAULT_ROOT, CircuitBreaker, CircuitOpen, FetchError, PoliteClient, TokenBucket,
                    default_opener, _log, _now, latest_record, read_provenance, redact_url)

COORDS = Path(__file__).with_name("stadium_coords.csv")
FORECAST_URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"
HOURLY = ["wind_speed_10m", "wind_gusts_10m", "precipitation", "temperature_2m"]
OUTDOOR_ROOFS = {"outdoors", "open"}
FORECAST_FIRST_SEASON = 2022   # per source notes: archived model forecasts ~2022+


def build_stadium_table(schedules: pd.DataFrame, first_season: int = 2018) -> pd.DataFrame:
    g = schedules[schedules["season"] >= first_season]
    rows = []
    for sid, grp in g.groupby("stadium_id"):
        roofs = grp["roof"].value_counts()
        rows.append({"stadium_id": sid, "latest_name": grp.sort_values("season")["stadium"].iloc[-1],
                     "location_type": grp["location"].mode().iloc[0], "games": len(grp),
                     "roof_modal": roofs.index[0], "roof_values": "|".join(f"{k}:{v}" for k, v in roofs.items())})
    t = pd.DataFrame(rows)
    c = pd.read_csv(COORDS)
    t = t.merge(c, on="stadium_id", how="left")
    t["coords_missing"] = t["lat"].isna()
    return t


def kickoff_utc(gameday: str, gametime: str) -> pd.Timestamp:
    """nflverse gametime is US Eastern local."""
    ts = pd.Timestamp(f"{gameday} {gametime}").tz_localize("America/New_York", ambiguous="NaT",
                                                          nonexistent="shift_forward")
    return ts.tz_convert("UTC")


def outdoor_games(schedules: pd.DataFrame, first_season: int = FORECAST_FIRST_SEASON, only_past: bool = True,
                  now: Optional[pd.Timestamp] = None) -> pd.DataFrame:
    g = schedules[(schedules["season"] >= first_season) & schedules["roof"].isin(OUTDOOR_ROOFS)].copy()
    g = g[g["gametime"].notna()]
    g["kickoff_utc"] = [kickoff_utc(d, t) for d, t in zip(g["gameday"], g["gametime"])]
    g = g[g["kickoff_utc"].notna()]
    if only_past:   # future games have no archived forecast (API rejects future end_date)
        g = g[g["kickoff_utc"] < (pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=6) if now is None else now)]
    return g


FORECAST_COLS = [f"forecast_{h}" for h in HOURLY]
TABLE_COLS = ["game_id", "kickoff_utc", "forecast_hour_utc", "source"] + FORECAST_COLS
SOURCE = "historical-forecast-api"
# Plausible physical ranges in the requested units (mph, inch/hour, deg F). Outside => row rejected.
RANGES = {"forecast_wind_speed_10m": (0.0, 150.0), "forecast_wind_gusts_10m": (0.0, 200.0),
          "forecast_precipitation": (0.0, 10.0), "forecast_temperature_2m": (-60.0, 130.0)}


class WeatherValidationError(ValueError):
    pass


def validate_weather_table(df: pd.DataFrame, strict: bool = False) -> Tuple[pd.DataFrame, List[dict]]:
    """Schema + range + timestamp validation. Returns (clean rows, rejects[{game_id, reason}]).
    Missing columns always raise. Per row: null values, out-of-range values, and a forecast hour that is not
    exactly the kickoff hour (``kickoff_utc`` floored to the hour) are rejected. ``strict`` raises on any reject."""
    missing = [c for c in TABLE_COLS if c not in df.columns]
    if missing:
        raise WeatherValidationError(f"weather table missing columns: {missing}")
    if not len(df):
        return df, []
    ko = pd.to_datetime(df["kickoff_utc"], utc=True, errors="coerce")
    fh = pd.to_datetime(df["forecast_hour_utc"], utc=True, errors="coerce")
    reason = pd.Series("", index=df.index)
    reason[ko.isna() | fh.isna()] = "unparseable_timestamp"
    reason[(reason == "") & (fh != ko.dt.floor("h"))] = "forecast_hour_not_kickoff_hour"
    for c, (lo, hi) in RANGES.items():
        v = pd.to_numeric(df[c], errors="coerce")
        reason[(reason == "") & v.isna()] = f"null_or_non_numeric:{c}"
        reason[(reason == "") & ((v < lo) | (v > hi))] = f"out_of_range:{c}"
    reason[(reason == "") & df["game_id"].duplicated(keep=False)] = "duplicate_game_id"
    bad = reason != ""
    rejects = [{"game_id": g, "reason": r} for g, r in zip(df.loc[bad, "game_id"], reason[bad])]
    if rejects and strict:
        raise WeatherValidationError(f"{len(rejects)} rows rejected, first: {rejects[0]}")
    return df[~bad].reset_index(drop=True), rejects


def request_url(lat: float, lon: float, start: str, end: str) -> str:
    return (f"{FORECAST_URL}?latitude={lat:.4f}&longitude={lon:.4f}&start_date={start}&end_date={end}"
            f"&hourly={','.join(HOURLY)}&timezone=GMT&wind_speed_unit=mph&temperature_unit=fahrenheit"
            f"&precipitation_unit=inch")


def _cache_file(root: Path, url: str) -> Path:
    return Path(root) / "raw" / "weather" / f"{hashlib.sha256(url.encode()).hexdigest()[:16]}.json"


def cached_request(url: str, root: Path, client: PoliteClient, meta: Optional[dict] = None,
                   now: Optional[float] = None) -> Tuple[Optional[dict], str]:
    """Returns (json, state) with state in cached|fetched|failed|skipped_breaker. A cached success is never
    refetched; a failed request is retried on the next call. Every network attempt-set logs one provenance record
    (redacted URL, time, status, sha256, attempts, stadium/date range)."""
    url = redact_url(url)
    path = _cache_file(root, url)
    rec = latest_record(root, url)
    if rec and rec["status"] == "ok" and path.exists():
        try:
            return json.loads(path.read_text()), "cached"
        except ValueError:
            pass    # corrupt cache file: refetch
    t = now if now is not None else _now()
    base = {"dataset": "weather_forecast", "season": (meta or {}).get("season"), "url": url, "fetched_at_epoch": t,
            "fetched_at": datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds"), "path": str(path),
            "source": SOURCE, **{k: v for k, v in (meta or {}).items() if k != "season"}}
    try:
        data, attempts = client.get(url)
    except CircuitOpen:
        return None, "skipped_breaker"
    except FetchError as e:
        _log(root, dict(base, status="error", sha256=None, bytes=0, http_status=e.status, error_kind=e.kind,
                        note=str(e)[:300]))
        return None, "failed"
    try:
        js = json.loads(data)
        if not isinstance(js, dict) or js.get("error") or "hourly" not in js:
            raise ValueError(f"no hourly block: {str(js)[:150]}")
        utc_off = js.get("utc_offset_seconds", 0)
        if utc_off != 0:
            raise ValueError(f"expected GMT, got utc_offset_seconds={utc_off}")
    except ValueError as e:
        client.breaker.failure(FetchError(str(e), "retry"))
        _log(root, dict(base, status="error", sha256=hashlib.sha256(data).hexdigest(), bytes=len(data),
                        attempts=attempts, error_kind="bad_payload", note=f"bad payload: {str(e)[:200]}"))
        return None, "failed"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.part")
    tmp.write_bytes(data)
    tmp.replace(path)
    _log(root, dict(base, status="ok", sha256=hashlib.sha256(data).hexdigest(), bytes=len(data), attempts=attempts))
    return js, "fetched"


def _extract(grp: pd.DataFrame, js: dict) -> Tuple[pd.DataFrame, List[dict]]:
    """Rows for the games in ``grp``: the forecast value at the kickoff hour only (floor of kickoff UTC to the hour).
    Returns (table rows, [{game_id, reason}] for games whose kickoff hour is absent from the response)."""
    h = pd.DataFrame(js["hourly"])
    h["time"] = pd.to_datetime(h["time"], utc=True)
    h = h.drop_duplicates("time").set_index("time")
    rows, absent = [], []
    for _, g in grp.iterrows():
        k = g["kickoff_utc"].floor("h")
        if k not in h.index or any(c not in h.columns for c in HOURLY):
            absent.append({"game_id": g["game_id"], "reason": "kickoff_hour_absent_in_response"})
            continue
        r = {"game_id": g["game_id"], "kickoff_utc": g["kickoff_utc"].isoformat(), "forecast_hour_utc": k.isoformat(),
             "source": SOURCE}
        for c in HOURLY:
            r[f"forecast_{c}"] = h.at[k, c]
        rows.append(r)
    return pd.DataFrame(rows, columns=TABLE_COLS), absent


def make_client(opener=default_opener, min_interval: float = 2.0, max_failures: int = 3, max_retries: int = 3,
                sleep: Callable[[float], None] = time.sleep, clock=time.monotonic, rng=None) -> PoliteClient:
    """Default policy: <=1 request per ``min_interval`` s (30/min vs the ~600/min published limit), backoff base
    scales with the interval (4 s at the default), breaker after ``max_failures`` consecutive failed requests."""
    import random
    bucket = TokenBucket(rate=(1.0 / min_interval) if min_interval > 0 else 1e9, capacity=1.0, clock=clock,
                         sleep=sleep)
    return PoliteClient(opener, bucket, CircuitBreaker(max_failures), max_retries=max_retries,
                        backoff_base=2.0 * min_interval, sleep=sleep, rng=rng or random.random)


def backfill_forecasts(schedules: pd.DataFrame, root: Path = DEFAULT_ROOT, opener=default_opener,
                       sleep: float = 2.0, max_requests: Optional[int] = None, client: Optional[PoliteClient] = None,
                       max_failures: int = 3, max_runtime_s: Optional[float] = None) -> Dict:
    """One request per (stadium, season) covering that season's date span. ``sleep`` is the minimum interval (s)
    between network requests. Cached successes are reused, failures retried; the run stops cleanly (breaker) and
    records ``stop_reason`` in the coverage and in provenance. ``max_requests`` counts network requests only."""
    games = outdoor_games(schedules)
    coords = pd.read_csv(COORDS).set_index("stadium_id")
    client = client or make_client(opener, sleep, max_failures)
    t0 = time.monotonic()
    frames, missing, state = [], {}, {}
    cov = {"requests": 0, "cached_requests": 0, "failed_requests": 0, "stopped_early": False, "stop_reason": None,
           "no_coords": []}
    net = 0
    stop = None
    for (sid, season), grp in games.groupby(["stadium_id", "season"]):
        gids = list(grp["game_id"])
        if sid not in coords.index:
            cov["no_coords"].append(sid)
            missing.update({g: "no_coords" for g in gids})
            continue
        # after a stop, cached ranges are still used (no network); only uncached ones are skipped
        if max_requests is not None and net >= max_requests and not _is_cached(root, coords, sid, grp):
            stop = f"max_requests_reached ({max_requests})"
            missing.update({g: "not_attempted_run_stopped" for g in gids})
            continue
        if max_runtime_s is not None and time.monotonic() - t0 > max_runtime_s and not _is_cached(root, coords, sid, grp):
            stop = f"max_runtime_reached ({max_runtime_s}s)"
            missing.update({g: "not_attempted_run_stopped" for g in gids})
            continue
        start = (grp["kickoff_utc"].min() - timedelta(days=1)).strftime("%Y-%m-%d")
        end = (grp["kickoff_utc"].max() + timedelta(days=1)).strftime("%Y-%m-%d")
        url = request_url(coords.loc[sid, "lat"], coords.loc[sid, "lon"], start, end)
        js, st = cached_request(url, root, client, {"stadium_id": sid, "season": int(season), "start_date": start,
                                                    "end_date": end})
        state[st] = state.get(st, 0) + 1
        if st == "cached":
            cov["cached_requests"] += 1
        elif st != "skipped_breaker":
            net += 1
        if js is None:
            if st == "failed":
                cov["failed_requests"] += 1
            missing.update({g: ("request_failed" if st == "failed" else "not_attempted_run_stopped") for g in gids})
            if client.breaker.open:
                stop = client.breaker.reason
            continue
        rows, absent = _extract(grp, js)
        frames.append(rows)
        missing.update({a["game_id"]: a["reason"] for a in absent})
    if client.breaker.open:
        stop = client.breaker.reason
    table = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=TABLE_COLS)
    table, rejects = validate_weather_table(table)
    missing.update({r["game_id"]: r["reason"] for r in rejects})
    cov["requests"] = net
    cov["network_requests_sent"] = client.requests_sent
    cov["stopped_early"] = stop is not None
    cov["stop_reason"] = stop
    cov["outdoor_games_2022plus"] = int(len(games))
    cov["games_with_forecast"] = int(table["game_id"].nunique()) if len(table) else 0
    have = set(table["game_id"])
    cov["missing"] = [{"game_id": g, "reason": missing.get(g, "unknown")} for g in games["game_id"] if g not in have]
    t = _now()
    _log(root, {"dataset": "weather_run", "url": None, "status": "stopped" if stop else "completed",
                "stop_reason": stop, "fetched_at_epoch": t,
                "fetched_at": datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds"),
                "games_with_forecast": cov["games_with_forecast"], "outdoor_games": cov["outdoor_games_2022plus"]})
    return {"table": table, "coverage": cov}


def _is_cached(root: Path, coords: pd.DataFrame, sid: str, grp: pd.DataFrame) -> bool:
    start = (grp["kickoff_utc"].min() - timedelta(days=1)).strftime("%Y-%m-%d")
    end = (grp["kickoff_utc"].max() + timedelta(days=1)).strftime("%Y-%m-%d")
    url = redact_url(request_url(coords.loc[sid, "lat"], coords.loc[sid, "lon"], start, end))
    rec = latest_record(root, url)
    return bool(rec and rec["status"] == "ok" and _cache_file(root, url).exists())


def status_report(schedules: pd.DataFrame, root: Path = DEFAULT_ROOT) -> Dict:
    """Coverage by season and stadium, missing games with reasons, last stop reason. Reads the saved table,
    coverage json and provenance; makes no network calls."""
    root = Path(root)
    games = outdoor_games(schedules)
    wf = root / "weather_forecast.csv"
    table = pd.read_csv(wf) if wf.exists() else pd.DataFrame(columns=TABLE_COLS)
    have = set(table["game_id"])
    cov_p = root / "weather_coverage.json"
    cov = json.loads(cov_p.read_text()) if cov_p.exists() else {}
    saved = {m["game_id"]: m["reason"] for m in cov.get("missing", [])}
    coords = pd.read_csv(COORDS).set_index("stadium_id")
    g = games.assign(has=games["game_id"].isin(have))
    by_season = g.groupby("season")["has"].agg(["sum", "count"]).rename(columns={"sum": "with_forecast",
                                                                                "count": "outdoor_games"})
    by_stadium = g.groupby("stadium_id")["has"].agg(["sum", "count"]).rename(columns={"sum": "with_forecast",
                                                                                     "count": "outdoor_games"})
    missing = []
    for _, r in g[~g["has"]].iterrows():
        reason = saved.get(r["game_id"])
        if reason is None:
            reason = "no_coords" if r["stadium_id"] not in coords.index else "not_attempted_or_failed (no saved run detail)"
        missing.append({"game_id": r["game_id"], "season": int(r["season"]), "stadium_id": r["stadium_id"],
                        "reason": reason})
    prov = [x for x in read_provenance(root) if x.get("dataset") in ("weather_forecast", "weather_run")]
    runs = [x for x in prov if x["dataset"] == "weather_run"]
    stops = [x for x in runs if x["status"] == "stopped"]
    reqs = [x for x in prov if x["dataset"] == "weather_forecast"]
    latest = {}
    for x in reqs:
        latest[x["url"]] = x
    return {"outdoor_games": int(len(g)), "games_with_forecast": int(g["has"].sum()),
            "by_season": by_season.reset_index().to_dict("records"),
            "by_stadium": by_stadium.reset_index().to_dict("records"), "missing": missing,
            "missing_reason_counts": pd.Series([m["reason"] for m in missing], dtype=object).value_counts().to_dict(),
            "requests_distinct": len(latest), "requests_ok": sum(x["status"] == "ok" for x in latest.values()),
            "requests_failed_latest": sum(x["status"] != "ok" for x in latest.values()),
            "last_run": runs[-1] if runs else None,
            "last_stop_reason": (stops[-1]["stop_reason"], stops[-1]["fetched_at"]) if stops else
            ((cov.get("stop_reason"), None) if cov.get("stop_reason") else None)}


def format_status(rep: Dict, max_missing: int = 25) -> str:
    L = [f"Weather forecast coverage: {rep['games_with_forecast']}/{rep['outdoor_games']} outdoor games 2022+ "
         f"({100 * rep['games_with_forecast'] / max(rep['outdoor_games'], 1):.1f}%)",
         f"Requests (distinct URLs): {rep['requests_ok']} ok, {rep['requests_failed_latest']} latest-failed",
         "", "By season:"]
    L += [f"  {r['season']}: {r['with_forecast']}/{r['outdoor_games']}" for r in rep["by_season"]]
    L += ["", "By stadium (incomplete only):"]
    L += [f"  {r['stadium_id']}: {r['with_forecast']}/{r['outdoor_games']}" for r in rep["by_stadium"]
          if r["with_forecast"] < r["outdoor_games"]] or ["  all complete"]
    L += ["", f"Missing games: {len(rep['missing'])}; reasons: {rep['missing_reason_counts']}"]
    L += [f"  {m['game_id']} ({m['stadium_id']}): {m['reason']}" for m in rep["missing"][:max_missing]]
    if len(rep["missing"]) > max_missing:
        L.append(f"  ... {len(rep['missing']) - max_missing} more (use --json)")
    lr = rep["last_run"]
    L += ["", f"Last run: {lr['status'] + ' at ' + lr['fetched_at'] if lr else 'none recorded'}",
          f"Last stop reason: {rep['last_stop_reason'] or 'none recorded'}"]
    return "\n".join(L)
