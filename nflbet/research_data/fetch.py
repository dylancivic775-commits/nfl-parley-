"""Manifest-driven fetcher: cache by URL, sha256 + fetch time in a provenance log, max-age idempotency.

Missing seasons (404) are recorded with status "missing" and are never fatal. ``opener`` is injectable so tests
can mock the network.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from .manifest import MANIFEST, Dataset

HEADERS = {"User-Agent": "nfl-research-data/0.1"}
DEFAULT_ROOT = Path("data/research")


class NotFound(Exception):
    pass


def default_opener(url: str) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            raise NotFound(url)
        raise


def _now() -> float:
    return time.time()


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def cache_path(root: Path, ds: Dataset, season: Optional[int]) -> Path:
    tag = f"_{season}" if season is not None else ""
    return Path(root) / "raw" / ds.name / f"{ds.name}{tag}.{ds.ext}"


def read_provenance(root: Path) -> List[dict]:
    p = Path(root) / "provenance.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def _log(root: Path, rec: dict) -> None:
    p = Path(root) / "provenance.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")


def latest_record(root: Path, url: str) -> Optional[dict]:
    recs = [r for r in read_provenance(root) if r["url"] == url]
    return recs[-1] if recs else None


def is_fresh(root: Path, url: str, path: Path, max_age_hours: float, now: Optional[float] = None) -> bool:
    """Fresh = last provenance record is ok (file present) or missing, and younger than max_age_hours."""
    rec = latest_record(root, url)
    if rec is None or rec["status"] not in ("ok", "missing"):
        return False    # errors are never fresh: always retried
    if rec["status"] == "ok" and not path.exists():
        return False
    age = (now if now is not None else _now()) - rec["fetched_at_epoch"]
    return age < max_age_hours * 3600


def fetch_one(ds: Dataset, season: Optional[int], root: Path = DEFAULT_ROOT, max_age_hours: float = 24,
              opener: Callable[[str], bytes] = default_opener, force: bool = False,
              now: Optional[float] = None) -> dict:
    url = ds.url_for(season)
    path = cache_path(root, ds, season)
    t = now if now is not None else _now()
    if not force and is_fresh(root, url, path, max_age_hours, t):
        rec = dict(latest_record(root, url))
        rec["action"] = "cached"
        return rec
    rec = {"dataset": ds.name, "season": season, "url": url, "fetched_at": _iso(t), "fetched_at_epoch": t,
           "path": str(path), "action": "fetched"}
    try:
        data = opener(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(path)
        rec.update(status="ok", sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
    except NotFound:
        rec.update(status="missing", sha256=None, bytes=0, note="HTTP 404/410: not published")
    except Exception as e:  # network error: record, keep any older cache, never fatal
        rec.update(status="error", sha256=None, bytes=0, note=f"{type(e).__name__}: {e}")
    _log(root, {k: v for k, v in rec.items() if k != "action"})
    return rec


def fetch_all(datasets: Optional[Iterable[str]] = None, first: int = 2018, last: int = 2026,
              root: Path = DEFAULT_ROOT, max_age_hours: float = 24, opener=default_opener,
              force: bool = False) -> List[dict]:
    out = []
    for name in (datasets or MANIFEST):
        ds = MANIFEST[name]
        for s in ds.seasons(last=last, first=first):
            out.append(fetch_one(ds, s, root, max_age_hours, opener, force))
    return out


# ---------------------------------------------------------------------------------------------------------------
# Polite fetching for rate-limited free APIs (used by the weather backfill). All timing is injectable for tests.
# Open-Meteo free non-commercial limits are about 600/min, 5,000/hour, 10,000/day; the defaults here (1 request
# per 2 s = 30/min, 1,800/hour) stay far below them. The API is free, so "pause" means protecting the shared
# service and our IP, not avoiding charges.
# ---------------------------------------------------------------------------------------------------------------
import random
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SECRET_PARAMS = {"apikey", "api_key", "key", "token", "access_token", "secret", "auth"}


def redact_url(url: str) -> str:
    """Drop secret-looking query parameters so a URL is safe to log."""
    p = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k.lower() not in SECRET_PARAMS]
    # keep commas readable (hourly=a,b) so the logged URL matches the historical records
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(q, safe=","), p.fragment))


class TokenBucket:
    """Token bucket: ``rate`` tokens/second, burst ``capacity`` (default 1 => strictly spaced requests)."""

    def __init__(self, rate: float = 0.5, capacity: float = 1.0, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.rate, self.capacity, self.clock, self.sleep = rate, capacity, clock, sleep
        self.tokens, self.last = capacity, clock()

    def acquire(self) -> float:
        """Block until one token is available; returns seconds waited."""
        waited = 0.0
        while True:
            now = self.clock()
            self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
            self.last = now
            if self.tokens >= 1.0 - 1e-9:
                self.tokens -= 1.0
                return waited
            need = (1.0 - self.tokens) / self.rate
            self.sleep(need)
            waited += need


class FetchError(Exception):
    """kind: retry | daily_limit | fatal ; retry_after seconds when the server supplied one."""

    def __init__(self, msg: str, kind: str, status: Optional[int] = None, retry_after: Optional[float] = None):
        super().__init__(msg)
        self.kind, self.status, self.retry_after = kind, status, retry_after


class CircuitOpen(Exception):
    pass


_DAILY_RE = re.compile(r"daily|per day|day limit", re.I)


def _retry_after(headers) -> Optional[float]:
    try:
        v = headers.get("Retry-After") if headers is not None else None
    except Exception:
        return None
    if v is None:
        return None
    try:
        return max(0.0, float(v))
    except ValueError:
        try:
            from email.utils import parsedate_to_datetime
            return max(0.0, parsedate_to_datetime(v).timestamp() - time.time())
        except Exception:
            return None


def classify_error(e: Exception) -> FetchError:
    """Map any opener exception to a FetchError. 429/5xx/connection problems retry; a 'daily limit' message in the
    body or text is a hard stop; other 4xx are fatal for that request."""
    if isinstance(e, FetchError):
        return e
    text = f"{type(e).__name__}: {e}"
    if isinstance(e, urllib.error.HTTPError):
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")[:400]
        except Exception:
            pass
        text += " " + body
        ra = _retry_after(e.headers)
        if _DAILY_RE.search(body):
            return FetchError(text, "daily_limit", e.code, ra)
        if e.code == 429 or e.code >= 500:
            return FetchError(text, "retry", e.code, ra)
        return FetchError(text, "fatal", e.code, ra)
    status = getattr(e, "status", None) or getattr(e, "code", None)
    ra = getattr(e, "retry_after", None)
    if _DAILY_RE.search(str(e)):
        return FetchError(text, "daily_limit", status, ra)
    if status == 429 or "429" in str(e) or (isinstance(status, int) and status >= 500):
        return FetchError(text, "retry", status, ra)
    if isinstance(status, int) and 400 <= status < 500:
        return FetchError(text, "fatal", status, ra)
    return FetchError(text, "retry", status, ra)     # connection reset, timeout, DNS, generic OSError


def backoff_delay(attempt: int, base: float = 4.0, cap: float = 120.0, rng: Callable[[], float] = random.random,
                  retry_after: Optional[float] = None) -> float:
    """Exponential backoff with equal jitter: half fixed, half random, doubling per attempt (attempt 0 first).
    A server Retry-After is a floor (we never retry sooner than asked)."""
    raw = min(cap, base * (2 ** attempt))
    d = raw / 2 + rng() * raw / 2
    if retry_after is not None:
        d = max(d, retry_after)
    return d


class CircuitBreaker:
    """Opens after ``max_failures`` consecutive failed requests, or immediately on a daily-limit message or a
    Retry-After longer than ``max_wait`` (not worth blocking on). Records the stop reason."""

    def __init__(self, max_failures: int = 3):
        self.max_failures, self.consecutive, self.reason = max_failures, 0, None

    @property
    def open(self) -> bool:
        return self.reason is not None

    def success(self) -> None:
        self.consecutive = 0

    def failure(self, err: FetchError) -> None:
        self.consecutive += 1
        if err.kind == "daily_limit":
            self.trip(f"daily_limit: {str(err)[:160]}")
        elif self.consecutive >= self.max_failures:
            self.trip(f"{self.consecutive}_consecutive_failures: last {str(err)[:160]}")

    def trip(self, reason: str) -> None:
        if self.reason is None:
            self.reason = reason


class PoliteClient:
    """bucket -> opener, with retry/backoff/Retry-After and a circuit breaker. ``get`` returns (bytes, attempts) or
    raises FetchError (request failed) / CircuitOpen (breaker open, nothing was sent)."""

    def __init__(self, opener: Callable[[str], bytes], bucket: Optional[TokenBucket] = None,
                 breaker: Optional[CircuitBreaker] = None, max_retries: int = 3, backoff_base: float = 4.0,
                 backoff_cap: float = 120.0, max_wait: float = 300.0, sleep: Callable[[float], None] = time.sleep,
                 rng: Callable[[], float] = random.random):
        self.opener, self.bucket = opener, bucket or TokenBucket()
        self.breaker = breaker or CircuitBreaker()
        self.max_retries, self.backoff_base, self.backoff_cap, self.max_wait = (max_retries, backoff_base,
                                                                                backoff_cap, max_wait)
        self.sleep, self.rng = sleep, rng
        self.requests_sent = 0

    def get(self, url: str):
        if self.breaker.open:
            raise CircuitOpen(self.breaker.reason)
        last: Optional[FetchError] = None
        for attempt in range(self.max_retries + 1):
            self.bucket.acquire()
            self.requests_sent += 1
            try:
                data = self.opener(url)
                self.breaker.success()
                return data, attempt + 1
            except Exception as e:
                last = classify_error(e)
            if last.kind != "retry":
                break
            if last.retry_after is not None and last.retry_after > self.max_wait:
                self.breaker.trip(f"retry_after_{int(last.retry_after)}s_exceeds_{int(self.max_wait)}s: "
                                  f"{str(last)[:120]}")
                break
            if attempt < self.max_retries:
                self.sleep(backoff_delay(attempt, self.backoff_base, self.backoff_cap, self.rng, last.retry_after))
        self.breaker.failure(last)
        raise last
