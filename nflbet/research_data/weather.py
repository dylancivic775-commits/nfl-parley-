"""Stadium table and Open-Meteo weather ingestion.

Coordinates: ``stadium_coords.csv`` (checked in, author-compiled from public venue locations, ~100 m, each row has
a confidence flag; low/medium rows are uncertain and not independently verified in this run). Roof comes from the
schedules file (per game: retractable stadiums vary between open and closed).

Leakage: the ``historical-forecast-api`` returns archived model forecasts made before the event, so its values are
registered as pregame-available (columns ``forecast_*``). Observed/ERA5 values (``archive-api``) are postgame and
only ever written to ``actual_*`` columns, which the registry rejects as features. Nothing is fabricated: games
without a successful fetch have empty forecast columns and are counted in the coverage record.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

import pandas as pd

from .fetch import DEFAULT_ROOT, default_opener, NotFound, _log, _now, latest_record
import hashlib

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


def request_url(lat: float, lon: float, start: str, end: str) -> str:
    return (f"{FORECAST_URL}?latitude={lat:.4f}&longitude={lon:.4f}&start_date={start}&end_date={end}"
            f"&hourly={','.join(HOURLY)}&timezone=GMT&wind_speed_unit=mph&temperature_unit=fahrenheit"
            f"&precipitation_unit=inch")


def fetch_json_cached(url: str, root: Path, opener: Callable[[str], bytes], sleep: float = 1.5,
                      now: Optional[float] = None, retry_wait: float = 45.0) -> Optional[dict]:
    """Cache by URL under root/raw/weather; returns parsed JSON or None (failure is recorded in provenance)."""
    key = hashlib.sha256(url.encode()).hexdigest()[:16]
    path = Path(root) / "raw" / "weather" / f"{key}.json"
    rec = latest_record(root, url)
    if rec and rec["status"] == "ok" and path.exists():
        return json.loads(path.read_text())
    t = now if now is not None else _now()
    base = {"dataset": "weather_forecast", "season": None, "url": url, "fetched_at_epoch": t,
            "fetched_at": datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds"), "path": str(path)}
    try:
        time.sleep(sleep)
        try:
            data = opener(url)
        except Exception as e:
            if "429" not in str(e):
                raise
            time.sleep(retry_wait)   # rate limited: one polite retry
            data = opener(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        _log(root, dict(base, status="ok", sha256=hashlib.sha256(data).hexdigest(), bytes=len(data)))
        return json.loads(data)
    except Exception as e:
        _log(root, dict(base, status="error", sha256=None, bytes=0, note=f"{type(e).__name__}: {str(e)[:200]}"))
        return None


def backfill_forecasts(schedules: pd.DataFrame, root: Path = DEFAULT_ROOT, opener=default_opener,
                       sleep: float = 3.0, max_requests: Optional[int] = None) -> Dict:
    """One request per (stadium, season) covering that season's date span. Stops after 3 consecutive failures
    (e.g. rate limit) and returns coverage; completed requests stay cached so a rerun resumes."""
    games = outdoor_games(schedules)
    coords = pd.read_csv(COORDS).set_index("stadium_id")
    frames, n_req, fails = [], 0, 0
    cov = {"requests": 0, "failed_requests": 0, "stopped_early": False, "no_coords": []}
    for (sid, season), grp in games.groupby(["stadium_id", "season"]):
        if sid not in coords.index:
            cov["no_coords"].append(sid)
            continue
        if max_requests is not None and n_req >= max_requests:
            cov["stopped_early"] = True
            break
        start = (grp["kickoff_utc"].min() - timedelta(days=1)).strftime("%Y-%m-%d")
        end = (grp["kickoff_utc"].max() + timedelta(days=1)).strftime("%Y-%m-%d")
        url = request_url(coords.loc[sid, "lat"], coords.loc[sid, "lon"], start, end)
        cached = (latest_record(root, url) or {}).get("status") == "ok"
        js = fetch_json_cached(url, root, opener, 0 if cached else sleep)
        n_req += 1
        if js is None or "hourly" not in js:
            fails += 1
            cov["failed_requests"] += 1
            if fails >= 3:
                cov["stopped_early"] = True
                break
            continue
        fails = 0
        frames.append(_extract(grp, js))
    cov["requests"] = n_req
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(
        columns=["game_id", "forecast_hour_utc"] + [f"forecast_{h}" for h in HOURLY])
    cov["outdoor_games_2022plus"] = int(len(games))
    cov["games_with_forecast"] = int(out["game_id"].nunique()) if len(out) else 0
    return {"table": out, "coverage": cov}


def _extract(grp: pd.DataFrame, js: dict) -> pd.DataFrame:
    h = pd.DataFrame(js["hourly"])
    h["time"] = pd.to_datetime(h["time"], utc=True)
    h = h.set_index("time")
    rows = []
    for _, g in grp.iterrows():
        k = g["kickoff_utc"].floor("h")
        if k in h.index:
            r = {"game_id": g["game_id"], "forecast_hour_utc": k.isoformat()}
            for c in HOURLY:
                r[f"forecast_{c}"] = h.at[k, c]
            rows.append(r)
    return pd.DataFrame(rows)
