import pandas as pd
import pytest

from nflbet.data.validate import match_games, validate_row, validate_rows

GOOD = {"event_id": "e1", "commence_time": "2025-09-07T17:00:00Z", "home_team": "Kansas City Chiefs",
        "away_team": "BUF", "book": "FanDuel", "market": "spread", "outcome": "home", "player": "",
        "point": -2.5, "price_american": -110, "published_at": "2025-09-07T15:00:00Z",
        "ingested_at": "2025-09-07T15:01:00Z"}


def test_good_row_normalised():
    r, why = validate_row(GOOD)
    assert why == "" and r["home_team"] == "KC" and r["book"] == "fanduel"
    assert r["price_decimal"] == pytest.approx(1 + 100 / 110)


@pytest.mark.parametrize("change,reason", [
    ({"price_american": -50}, "invalid American price"),
    ({"price_american": "abc"}, "invalid American price"),
    ({"commence_time": "2025-09-07 17:00:00"}, "bad timestamp"),       # naive: no time zone
    ({"home_team": "Springfield Atoms"}, "unknown team"),
    ({"away_team": "KC"}, "same team"),
    ({"point": None}, "requires a point"),
    ({"market": "player_receptions", "outcome": "over", "point": 4.5}, "prop without player"),
    ({"published_at": "2025-09-07T16:00:00Z"}, "after ingested_at"),
    ({"market": "first_td"}, "unsupported market"),
    ({"outcome": "over"}, "not valid"),
    ({"ingested_at": ""}, "missing ingested_at"),
    ({"market": "total", "outcome": "over", "point": 400}, "implausible total"),
])
def test_bad_rows_rejected(change, reason):
    r, why = validate_row({**GOOD, **change})
    assert r is None and reason in why


def test_duplicates_rejected():
    good, bad = validate_rows([GOOD, dict(GOOD)])
    assert len(good) == 1 and bad[0]["reason"] == "duplicate"


def test_match_games_by_teams_and_time(games):
    g = games.iloc[0]
    row = {**GOOD, "home_team": g.home_team, "away_team": g.away_team,
           "commence_time": (g.kickoff + pd.Timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    v, _ = validate_row(row)
    assert match_games([v], games)[0]["game_id"] == g.game_id
    far = dict(v, commence_time=(g.kickoff + pd.Timedelta(days=4)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert match_games([far], games)[0]["game_id"] is None
