import sqlite3

import pandas as pd

from nflbet.storage import SCHEMA
from v2.gateway_lines import export


def test_export_filters_to_current_gateway_fixture(tmp_path):
    now = pd.Timestamp("2026-12-03T18:00:00Z")
    db = tmp_path / "rundown.sqlite"
    player_games = tmp_path / "player_games.parquet"
    pd.DataFrame([
        (2026, 12, "Player A", "KC", "played_with_stats"),
        (2026, 13, "Player A", "LA", "played_with_stats"),
    ], columns=["season", "week", "name", "team", "status"]).to_parquet(player_games)
    with sqlite3.connect(db) as connection:
        connection.executescript(SCHEMA)
        connection.executemany("INSERT INTO ingestion_log VALUES (?, 'moneyline', ?, ?, 1, NULL, 0, NULL)", [
            (1, "gateway", "2026-12-03T17:55:00Z"), (2, "other", "2026-12-03T17:58:00Z"),
        ])
        query = """INSERT INTO odds_snapshots
            (ingestion_id, source, is_demo, event_id, game_id, commence_time, home_team, away_team,
            book, market, outcome, player, point, price_american, price_decimal, ingested_at, provider_fetched_at)
            VALUES (?, 'moneyline', 0, 'event', ?, '2026-12-04T01:15:00Z', 'LA', 'KC',
            'fanduel', 'player_receptions', ?, 'Player A', ?, -113, 1.885, ?, ?)"""
        connection.executemany(query, [
            (1, "2026_13_KC_LA", "over", 2.5, "2026-12-03T17:55:00Z", "2026-12-03T17:54:00Z"),
            (1, "2026_13_KC_LA", "under", 2.5, "2026-12-03T17:55:00Z", "2026-12-03T16:30:00Z"),
            (1, "2026_13_KC_LA", "over", 3.5, "2026-12-03T17:40:00Z", "2026-12-03T17:39:00Z"),
            (2, "2026_13_KC_LA", "over", 4.5, "2026-12-03T17:58:00Z", "2026-12-03T17:58:00Z"),
            (1, "2026_13_KC_DEN", "over", 6.5, "2026-12-03T17:58:00Z", "2026-12-03T17:58:00Z"),
        ])
    rows = export("2026_13_KC_LA", db, player_games, now)
    assert rows[["team", "market", "side", "line", "odds"]].values.tolist() == [["KC", "receptions", "over", 2.5, -113]]
    assert export("2026_13_KC_LA", db, player_games, pd.Timestamp("2026-12-04T01:15:01Z")).empty
