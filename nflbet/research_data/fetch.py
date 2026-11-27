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
