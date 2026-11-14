"""Time handling. Everything stored is timezone-aware UTC ISO-8601.

Three times are kept separate everywhere:
* event time      - kickoff (from the schedule, converted from US/Eastern)
* publication time - when the provider says the data was produced (e.g. a bookmaker's last_update)
* ingestion time  - when this system received it
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

import pandas as pd

ET = ZoneInfo("America/New_York")
# Assumed time after kickoff at which a game's final stats are public.
RESULT_DELAY = timedelta(hours=4)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_utc(value) -> Optional[datetime]:
    """Parse to aware UTC. Naive inputs are rejected (ambiguous) rather than guessed."""
    if value is None or (isinstance(value, float) and pd.isna(value)) or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        s = str(value).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        raise ValueError(f"naive timestamp (no time zone): {value!r}")
    return dt.astimezone(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def kickoff_utc(gameday: str, gametime: Optional[str]) -> datetime:
    """nflverse gameday/gametime are US/Eastern local."""
    t = (gametime or "13:00").strip() if isinstance(gametime, str) else "13:00"
    local = datetime.strptime(f"{gameday} {t}", "%Y-%m-%d %H:%M").replace(tzinfo=ET)
    return local.astimezone(timezone.utc)
