from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from gateway import fixtures

FIXTURE_ID = "2026_13_KC_BUF"


def schedule_row(kickoff, fixture_id=FIXTURE_ID):
    season, week, away, home = fixture_id.split("_")
    local = kickoff.astimezone(ZoneInfo("America/New_York"))
    return {
        "game_id": fixture_id, "season": season, "week": week,
        "away_team": away, "home_team": home,
        "gameday": local.date().isoformat(), "gametime": local.strftime("%H:%M"),
    }


@pytest.fixture(autouse=True)
def offline_schedule(monkeypatch):
    kickoff = datetime.now(timezone.utc) + timedelta(days=2)
    monkeypatch.setattr(fixtures, "load_schedule", lambda: [
        schedule_row(kickoff), schedule_row(kickoff, "2026_13_DEN_NE"),
    ])
