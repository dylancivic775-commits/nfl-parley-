"""Resolve requests against the free nflverse schedule before authorizing MoneyLine calls."""
from __future__ import annotations

import csv
import io
import re
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

SCHEDULE = "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv"
FIXTURE_ID = re.compile(r"(\d{4})_(\d{2})_([A-Z]{2,3})_([A-Z]{2,3})")
MATCHUP = re.compile(r"\s*@\s*|\s+(?:at|vs\.?|versus)\s+|\s*-\s*", re.IGNORECASE)


class FixtureError(ValueError):
    pass


@dataclass(frozen=True)
class Fixture:
    id: str
    away: str
    home: str
    kickoff: datetime


def load_schedule():
    try:
        with urllib.request.urlopen(SCHEDULE, timeout=20) as response:
            data = response.read(12_000_001)
        if len(data) > 12_000_000:
            raise FixtureError("free NFL schedule exceeds its size limit")
        return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
    except (OSError, UnicodeError, csv.Error):
        raise FixtureError("free NFL schedule unavailable or unreadable") from None


def parse_selector(selector, aliases):
    if not selector or len(selector) > 120 or any(not char.isprintable() for char in selector):
        raise FixtureError("invalid fixture selector")
    query = " ".join(selector.strip().split())
    match = FIXTURE_ID.fullmatch(query.upper())
    if match:
        year, week, away, home = match.groups()
        if away in aliases.values() and home in aliases.values() and away != home:
            return f"{year}_{week}_{away}_{home}", ()
        raise FixtureError("invalid fixture ID")
    teams = tuple(aliases.get(part.strip().casefold()) for part in (MATCHUP.split(query) if query.casefold() not in aliases else (query,)))
    if len(teams) not in (1, 2) or not all(teams) or len(set(teams)) != len(teams):
        raise FixtureError("unknown team or matchup; use a full team name, abbreviation or fixture ID")
    return None, teams


def resolve(selector, now, aliases):
    requested, teams = parse_selector(selector, aliases)
    end = now + timedelta(days=7)
    matching = {}
    for row in load_schedule():
        code = row.get("game_id") or ""
        if not FIXTURE_ID.fullmatch(code):
            continue
        if requested and code != requested:
            continue
        away, home = row.get("away_team"), row.get("home_team")
        if teams and not set(teams).issubset((away, home)):
            continue
        # The budget key must agree with the schedule's season, week and teams.
        try:
            expected = f"{int(row['season']):04d}_{int(row['week']):02d}_{away}_{home}"
            if code != expected or away == home or not all(t in aliases.values() for t in (away, home)):
                continue
            if row.get("home_score") or row.get("away_score"):
                continue
            kickoff = datetime.fromisoformat(f"{row['gameday']}T{row['gametime']}")
            if kickoff.tzinfo is not None:
                continue
            kickoff = kickoff.replace(tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)
        except (KeyError, TypeError, ValueError):
            continue
        if now < kickoff <= end:
            fixture = Fixture(code, away, home, kickoff)
            if code in matching and matching[code] != fixture:
                raise FixtureError("free NFL schedule has conflicting kickoff times")
            matching[code] = fixture
    ordered = sorted(matching.values(), key=lambda fixture: fixture.kickoff)
    if not ordered:
        raise FixtureError("no matching NFL fixture within the next seven days")
    if len(ordered) > 1 and (len(teams) == 2 or ordered[0].kickoff == ordered[1].kickoff):
        raise FixtureError("selector matches multiple NFL fixtures; specify a fixture ID")
    return ordered[0]


def team_aliases(full_names, aliases):
    names = {**{code: code for code in full_names.values()}, **full_names, **aliases}
    names.update({name.rsplit(" ", 1)[-1]: code for name, code in full_names.items()})
    names.update({"K.C.": "KC", "L.A. Rams": "LA", "L.A. Chargers": "LAC", "Kansas City": "KC"})
    return {name.casefold(): code for name, code in names.items()}
