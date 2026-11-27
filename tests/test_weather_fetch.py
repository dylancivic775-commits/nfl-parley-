"""WEATHER-2: fetch discipline, timestamp validation, schema rejection, leakage. Network is always mocked."""
import json
import urllib.error
from email.message import Message
from io import BytesIO

import pandas as pd
import pytest

from nflbet.research_data import fetch as F
from nflbet.research_data import registry as R
from nflbet.research_data import weather as W


class Clock:
    """Fake clock: sleep advances time, and records every sleep."""
    def __init__(self):
        self.t, self.sleeps = 1000.0, []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def http_error(code, body=b"", retry_after=None):
    h = Message()
    if retry_after is not None:
        h["Retry-After"] = str(retry_after)
    return urllib.error.HTTPError("http://x", code, "err", h, BytesIO(body))


class Script:
    """Opener returning/raising scripted outcomes in order (last one repeats)."""
    def __init__(self, *outcomes):
        self.outcomes, self.calls = list(outcomes), []

    def __call__(self, url):
        self.calls.append(url)
        o = self.outcomes[min(len(self.calls) - 1, len(self.outcomes) - 1)]
        if isinstance(o, Exception):
            raise o
        return o


def client(opener, clk, interval=2.0, **kw):
    return W.make_client(opener, interval, sleep=clk.sleep, clock=clk.now, rng=lambda: 0.5, **kw)


def api_payload(start="2024-09-07", end="2024-09-10", **over):
    hours = pd.date_range(start, end, freq="h")
    hourly = {"time": [h.strftime("%Y-%m-%dT%H:%M") for h in hours],
              "wind_speed_10m": [5.0] * len(hours), "wind_gusts_10m": [9.0] * len(hours),
              "precipitation": [0.0] * len(hours), "temperature_2m": [70.0] * len(hours)}
    hourly.update(over)
    return json.dumps({"utc_offset_seconds": 0, "hourly": hourly}).encode()


def sched(n=1, stadium="BUF00"):
    return pd.DataFrame({"game_id": [f"2024_0{i+1}_A_B" for i in range(n)], "season": [2024] * n,
                         "gameday": ["2024-09-08"] * n, "gametime": ["13:00"] * n, "roof": ["outdoors"] * n,
                         "stadium_id": [stadium] * n})


# ---- limiter
def test_token_bucket_spaces_requests_and_allows_idle_burst():
    c = Clock()
    b = F.TokenBucket(rate=0.5, capacity=1, clock=c.now, sleep=c.sleep)
    assert b.acquire() == 0                       # first token free
    assert b.acquire() == pytest.approx(2.0)      # then one per 2 s
    assert b.acquire() == pytest.approx(2.0)
    c.t += 100                                    # idle refills, but capacity 1 => no burst
    assert b.acquire() == 0 and b.acquire() == pytest.approx(2.0)


def test_client_rate_is_at_most_one_per_two_seconds():
    c = Clock()
    cl = client(Script(b"{}"), c)
    times = []
    op = cl.opener
    cl.opener = lambda u: (times.append(c.t), op(u))[1]
    for i in range(5):
        cl.get(f"u{i}")
    assert all(b - a >= 2.0 - 1e-6 for a, b in zip(times, times[1:]))


# ---- backoff / Retry-After
def test_backoff_exponential_with_jitter_and_cap():
    assert F.backoff_delay(0, 4, 120, rng=lambda: 0.0) == 2.0 and F.backoff_delay(0, 4, 120, rng=lambda: 1.0) == 4.0
    assert F.backoff_delay(2, 4, 120, rng=lambda: 1.0) == 16.0
    assert F.backoff_delay(10, 4, 120, rng=lambda: 1.0) == 120.0
    jit = {F.backoff_delay(3, 4, 120, rng=r) for r in (lambda: 0.1, lambda: 0.9)}
    assert len(jit) == 2


def test_retries_429_5xx_and_connection_then_succeeds():
    c = Clock()
    op = Script(http_error(429), http_error(503), ConnectionResetError("reset"), b"ok")
    data, attempts = client(op, c).get("u")
    assert data == b"ok" and attempts == 4 and len(op.calls) == 4
    backoffs = [s for s in c.sleeps]
    assert len(backoffs) >= 3 and backoffs[0] < backoffs[2]       # growing waits


def test_retry_after_header_is_honoured_as_floor():
    c = Clock()
    op = Script(http_error(429, retry_after=45), b"ok")
    cl = client(op, c)
    cl.get("u")
    assert max(c.sleeps) >= 45 - 1e-6


def test_retry_after_beyond_max_wait_trips_breaker_without_sleeping_it():
    c = Clock()
    cl = client(Script(http_error(429, retry_after=7200)), c)
    with pytest.raises(F.FetchError):
        cl.get("u")
    assert cl.breaker.open and "retry_after" in cl.breaker.reason and max(c.sleeps or [0]) < 7200
    with pytest.raises(F.CircuitOpen):
        cl.get("u")


def test_fatal_4xx_not_retried():
    c = Clock()
    op = Script(http_error(400, b'{"error":true,"reason":"bad param"}'))
    with pytest.raises(F.FetchError):
        client(op, c).get("u")
    assert len(op.calls) == 1


# ---- circuit breaker
def test_breaker_opens_after_n_consecutive_failed_requests_and_success_resets():
    c = Clock()
    cl = client(Script(http_error(500)), c, max_failures=3, max_retries=0)
    for _ in range(2):
        with pytest.raises(F.FetchError):
            cl.get("u")
    assert not cl.breaker.open
    with pytest.raises(F.FetchError):
        cl.get("u")
    assert cl.breaker.open and "3_consecutive_failures" in cl.breaker.reason
    n = len(cl.opener.calls)
    with pytest.raises(F.CircuitOpen):
        cl.get("u")
    assert len(cl.opener.calls) == n                     # nothing sent while open
    b = F.CircuitBreaker(3)
    b.failure(F.FetchError("x", "retry")); b.failure(F.FetchError("x", "retry")); b.success()
    b.failure(F.FetchError("x", "retry"))
    assert not b.open


def test_daily_limit_message_trips_immediately():
    c = Clock()
    body = b'{"error":true,"reason":"Daily API request limit exceeded. Please try again tomorrow."}'
    cl = client(Script(http_error(429, body)), c)
    with pytest.raises(F.FetchError) as ei:
        cl.get("u")
    assert ei.value.kind == "daily_limit" and cl.breaker.open and cl.breaker.reason.startswith("daily_limit")
    assert len(cl.opener.calls) == 1                     # no retries against a daily limit


def test_backfill_stops_cleanly_and_records_reason(tmp_path):
    c = Clock()
    body = b'{"error":true,"reason":"Daily API request limit exceeded."}'
    s = pd.concat([sched(1, "BUF00"), sched(1, "BAL00").assign(game_id="2024_02_C_D")], ignore_index=True)
    op = Script(http_error(429, body))
    r = W.backfill_forecasts(s, tmp_path, client=client(op, c))
    cov = r["coverage"]
    assert cov["stopped_early"] and cov["stop_reason"].startswith("daily_limit")
    assert len(op.calls) == 1
    reasons = {m["reason"] for m in cov["missing"]}
    assert reasons <= {"request_failed", "not_attempted_run_stopped"} and len(cov["missing"]) == 2
    runs = [x for x in F.read_provenance(tmp_path) if x["dataset"] == "weather_run"]
    assert runs[-1]["status"] == "stopped" and runs[-1]["stop_reason"].startswith("daily_limit")


# ---- cache / provenance / resume
def test_resume_skips_cached_success_and_retries_failure(tmp_path):
    c = Clock()
    s = pd.concat([sched(1, "BUF00"), sched(1, "BAL00").assign(game_id="2024_02_C_D")], ignore_index=True)
    ok = api_payload()
    op1 = Script(ok, http_error(404, b"nope"))            # first stadium ok, second fatal
    r1 = W.backfill_forecasts(s, tmp_path, client=client(op1, c))
    assert r1["coverage"]["games_with_forecast"] == 1 and r1["coverage"]["failed_requests"] == 1
    op2 = Script(ok)
    r2 = W.backfill_forecasts(s, tmp_path, client=client(op2, c))
    assert len(op2.calls) == 1                            # only the failed one is re-requested
    assert r2["coverage"]["games_with_forecast"] == 2 and r2["coverage"]["cached_requests"] == 1
    op3 = Script(http_error(500))
    r3 = W.backfill_forecasts(s, tmp_path, client=client(op3, c))
    assert op3.calls == [] and r3["coverage"]["games_with_forecast"] == 2    # fully cached: zero network


def test_provenance_has_redacted_url_time_status_sha_and_meta(tmp_path):
    c = Clock()
    W.backfill_forecasts(sched(), tmp_path, client=client(Script(api_payload()), c))
    rec = [x for x in F.read_provenance(tmp_path) if x["dataset"] == "weather_forecast"][0]
    assert rec["status"] == "ok" and len(rec["sha256"]) == 64 and rec["fetched_at"].endswith("+00:00")
    assert rec["stadium_id"] == "BUF00" and rec["start_date"] < rec["end_date"] and rec["season"] == 2024
    assert F.redact_url("https://x/y?a=1&apikey=SECRET&hourly=a,b&token=t") == "https://x/y?a=1&hourly=a,b"
    assert "SECRET" not in json.dumps(rec)


def test_failed_request_logged_with_status_and_note(tmp_path):
    c = Clock()
    W.backfill_forecasts(sched(), tmp_path, client=client(Script(http_error(404, b"x")), c))
    rec = [x for x in F.read_provenance(tmp_path) if x["dataset"] == "weather_forecast"][0]
    assert rec["status"] == "error" and rec["http_status"] == 404 and rec["sha256"] is None


def test_non_gmt_or_error_payload_rejected(tmp_path):
    c = Clock()
    bad = json.dumps({"utc_offset_seconds": -14400, "hourly": {"time": []}}).encode()
    r = W.backfill_forecasts(sched(), tmp_path, client=client(Script(bad), c, max_retries=0))
    assert r["coverage"]["games_with_forecast"] == 0 and r["coverage"]["failed_requests"] == 1


# ---- timestamp validation
def test_forecast_hour_is_kickoff_hour_and_recorded(tmp_path):
    c = Clock()
    s = sched()
    s["gametime"] = "20:20"                               # 20:20 EDT = 00:20 UTC next day -> hour 00:00
    hours = pd.date_range("2024-09-07", "2024-09-10", freq="h")
    r = W.backfill_forecasts(s, tmp_path, client=client(Script(api_payload()), c))
    t = r["table"].iloc[0]
    assert t["kickoff_utc"].startswith("2024-09-09T00:20") and t["forecast_hour_utc"].startswith("2024-09-09T00:00")
    assert pd.Timestamp(t["forecast_hour_utc"]) == pd.Timestamp(t["kickoff_utc"]).floor("h")


def test_kickoff_hour_absent_reported_not_fabricated(tmp_path):
    c = Clock()
    short = api_payload("2024-09-07", "2024-09-08 12:00")        # ends before 17:00 kickoff
    r = W.backfill_forecasts(sched(), tmp_path, client=client(Script(short), c))
    assert r["coverage"]["games_with_forecast"] == 0
    assert r["coverage"]["missing"][0]["reason"] == "kickoff_hour_absent_in_response"


def _row(**o):
    r = {"game_id": "g", "kickoff_utc": "2024-09-08T17:00:00+00:00", "forecast_hour_utc": "2024-09-08T17:00:00+00:00",
         "source": W.SOURCE, "forecast_wind_speed_10m": 5.0, "forecast_wind_gusts_10m": 9.0,
         "forecast_precipitation": 0.0, "forecast_temperature_2m": 70.0}
    r.update(o)
    return r


# ---- schema rejection
@pytest.mark.parametrize("over,reason", [
    ({"forecast_wind_speed_10m": -1.0}, "out_of_range"), ({"forecast_wind_gusts_10m": 999.0}, "out_of_range"),
    ({"forecast_precipitation": 50.0}, "out_of_range"), ({"forecast_temperature_2m": 300.0}, "out_of_range"),
    ({"forecast_temperature_2m": None}, "null_or_non_numeric"),
    ({"forecast_hour_utc": "2024-09-08T16:00:00+00:00"}, "forecast_hour_not_kickoff_hour"),
    ({"kickoff_utc": "garbage"}, "unparseable_timestamp")])
def test_validation_rejects_bad_rows(over, reason):
    clean, rej = W.validate_weather_table(pd.DataFrame([_row(**over), _row(game_id="ok")]))
    assert clean["game_id"].tolist() == ["ok"] and rej[0]["reason"].startswith(reason)
    with pytest.raises(W.WeatherValidationError):
        W.validate_weather_table(pd.DataFrame([_row(**over)]), strict=True)


def test_validation_missing_column_and_duplicates():
    with pytest.raises(W.WeatherValidationError):
        W.validate_weather_table(pd.DataFrame([_row()]).drop(columns=["kickoff_utc"]))
    _, rej = W.validate_weather_table(pd.DataFrame([_row(), _row()]))
    assert len(rej) == 2 and rej[0]["reason"] == "duplicate_game_id"


def test_out_of_range_api_value_is_dropped_in_backfill(tmp_path):
    c = Clock()
    hours = pd.date_range("2024-09-07", "2024-09-10", freq="h")
    p = api_payload(wind_speed_10m=[400.0] * len(hours))
    r = W.backfill_forecasts(sched(), tmp_path, client=client(Script(p), c))
    assert r["coverage"]["games_with_forecast"] == 0
    assert r["coverage"]["missing"][0]["reason"] == "out_of_range:forecast_wind_speed_10m"


# ---- leakage
@pytest.mark.parametrize("col", ["actual_wind_speed_10m", "actual_temperature_2m", "observed_wind", "era5_temp",
                                 "archive_precipitation"])
def test_observed_weather_fields_cannot_enter_pregame_features(col):
    df = pd.DataFrame({"forecast_wind_speed_10m": [1.0], col: [2.0]})
    with pytest.raises(R.LeakageError):
        R.assert_pregame_features(df, dataset="weather")


def test_schedule_observed_weather_blocked_but_forecast_table_allowed():
    with pytest.raises(R.LeakageError):
        R.assert_pregame_features(pd.DataFrame({"temp": [50], "wind": [3]}), dataset="schedules")
    t, _ = W.validate_weather_table(pd.DataFrame([_row()]))
    R.assert_pregame_features(t.drop(columns=["game_id"]), dataset="weather")     # full output schema is pregame


def test_backfill_output_has_no_actual_columns(tmp_path):
    c = Clock()
    r = W.backfill_forecasts(sched(), tmp_path, client=client(Script(api_payload()), c))
    assert not [x for x in r["table"].columns if x.startswith(R.POSTGAME_WEATHER_PREFIXES)]
    assert not any("archive-api" in u for u in [x["url"] or "" for x in F.read_provenance(tmp_path)])


# ---- status
def test_status_report_by_season_and_last_stop(tmp_path):
    c = Clock()
    s = sched()
    body = b'{"error":true,"reason":"Daily API request limit exceeded."}'
    r = W.backfill_forecasts(s, tmp_path, client=client(Script(http_error(429, body)), c))
    r["table"].to_csv(tmp_path / "weather_forecast.csv", index=False)
    (tmp_path / "weather_coverage.json").write_text(json.dumps(r["coverage"]))
    rep = W.status_report(s, tmp_path)
    assert rep["games_with_forecast"] == 0 and rep["by_season"][0]["outdoor_games"] == 1
    assert rep["missing"][0]["reason"] == "request_failed"
    assert rep["last_stop_reason"][0].startswith("daily_limit")
    assert "Last stop reason: daily_limit" in W.format_status(rep) or "Last stop reason: ('daily_limit" in W.format_status(rep)


def test_cached_ranges_still_used_after_breaker_opens(tmp_path):
    c = Clock()
    s = pd.concat([sched(1, "BUF00"), sched(1, "BAL00").assign(game_id="2024_02_C_D"),
                   sched(1, "ATL97").assign(game_id="2024_03_E_F")], ignore_index=True)
    W.backfill_forecasts(s.iloc[[2]], tmp_path, client=client(Script(api_payload()), c))      # cache ATL97 only
    body = b'{"error":true,"reason":"Daily API request limit exceeded."}'
    op = Script(http_error(429, body))
    r = W.backfill_forecasts(s, tmp_path, client=client(op, c))
    assert r["coverage"]["stopped_early"] and r["coverage"]["games_with_forecast"] == 1
    assert len(op.calls) == 1
