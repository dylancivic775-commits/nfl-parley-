from pathlib import Path

import pandas as pd

from nflbet.data.importers import import_csv
from nflbet.data.odds_api import normalise
from nflbet.storage import Store

FIX = Path(__file__).resolve().parent.parent / "fixtures" / "sample_odds.csv"


def kc_buf_games():
    ko = pd.Timestamp("2025-09-07T17:00Z")
    return pd.DataFrame([{"game_id": "2025_01_BUF_KC", "home_team": "KC", "away_team": "BUF", "kickoff": ko}])


def test_csv_import_keeps_good_rejects_bad(tmp_path):
    s = Store(str(tmp_path / "x.sqlite"))
    n, bad = import_csv(s, str(FIX), kc_buf_games())
    assert n == 5
    reasons = " | ".join(b["reason"] for b in bad)
    assert "invalid American price" in reasons
    assert "bad timestamp" in reasons
    assert "unknown team" in reasons
    assert "no scheduled game" in reasons
    snaps = s.snapshots()
    assert set(snaps["game_id"]) == {"2025_01_BUF_KC"}
    assert (snaps["is_demo"] == 0).all()
    log = s.df("SELECT * FROM ingestion_log")
    assert len(log) == 1 and log.iloc[0]["rows"] == 5


def test_reimport_appends_nothing_new(tmp_path):
    s = Store(str(tmp_path / "x.sqlite"))
    import_csv(s, str(FIX), kc_buf_games())
    n, _ = import_csv(s, str(FIX), kc_buf_games())
    assert n == 0 and len(s.snapshots()) == 5   # identical snapshots are not duplicated


def test_odds_api_normalise_keeps_three_times_separate():
    ev = {"id": "abc", "commence_time": "2025-09-07T17:00:00Z", "home_team": "Kansas City Chiefs",
          "away_team": "Buffalo Bills", "bookmakers": [{"key": "fanduel", "last_update": "2025-09-07T13:59:00Z",
          "markets": [{"key": "spreads", "last_update": "2025-09-07T13:58:00Z", "outcomes": [
              {"name": "Kansas City Chiefs", "price": -110, "point": -1.5},
              {"name": "Buffalo Bills", "price": -110, "point": 1.5}]},
              {"key": "player_reception_yds", "outcomes": [
              {"name": "Over", "description": "Travis Kelce", "price": -115, "point": 52.5}]},
              {"key": "alternate_spreads", "outcomes": []}]}]}
    rows = normalise([ev], ingested_at="2025-09-07T14:00:00Z", source="t")
    assert len(rows) == 3
    sp = [r for r in rows if r["market"] == "spread"]
    assert {r["outcome"] for r in sp} == {"home", "away"}
    assert sp[0]["published_at"] == "2025-09-07T13:58:00Z"   # market-level last_update wins
    assert sp[0]["commence_time"] != sp[0]["ingested_at"]
    prop = [r for r in rows if r["market"] == "player_reception_yds"][0]
    assert prop["player"] == "Travis Kelce" and prop["published_at"] == "2025-09-07T13:59:00Z"
