import pandas as pd

from nflbet.data import importers, moneyline
from nflbet.storage import Store


class FakeAPI:
    calls = []

    def __init__(self, reserve=150):
        self.spent, self.remaining = 0, 900

    def event_odds(self, eid):
        FakeAPI.calls.append(("odds", eid)); self.spent += 3
        return {"eventId": eid, "homeTeamName": "Baltimore Ravens", "awayTeamName": "Los Angeles Chargers",
                "startTime": "2026-11-17T01:15:00Z", "fetchedAt": "2026-11-16T23:40:00Z",
                "bookmakers": [{"bookmakerId": "fanduel", "markets": [{"marketType": "moneyline", "isAlternate": False,
                                "outcomes": [{"name": "Baltimore Ravens", "price": -230}, {"name": "Los Angeles Chargers", "price": 190}]}]}]}

    def event_props(self, eid):
        FakeAPI.calls.append(("props", eid)); self.spent += 4
        return {"players": [{"playerName": "Zay Flowers", "resolutionStatus": "resolved", "markets": [
            {"marketType": "player_receptions", "format": "over_under", "isAlternate": False, "lines": [{"point": 5.5, "offers": [
                {"bookmakerId": "fanduel", "sourceType": "sportsbook", "selection": "Over", "price": -110}]}]},
            {"marketType": "player_pass_tds", "format": "over_under", "isAlternate": False, "lines": [{"point": 1.5, "offers": [
                {"bookmakerId": "fanduel", "sourceType": "sportsbook", "selection": "Over", "price": 120}]}]}]}]}


def test_fetch_events_lines_plus_configured_props_only(monkeypatch):
    monkeypatch.setattr(moneyline, "MoneyLine", FakeAPI)
    monkeypatch.setattr(moneyline.time, "sleep", lambda s: None)
    FakeAPI.calls = []
    res = moneyline.fetch_events(["e1"], ["player_receptions", "player_rush_yds"], {"fanduel"})
    assert FakeAPI.calls == [("odds", "e1"), ("props", "e1")] and res["credits_spent"] == 7
    markets = sorted({r["market"] for r in res["rows"]})
    assert markets == ["moneyline", "player_receptions"]          # pass TDs not configured -> dropped
    prop = [r for r in res["rows"] if r["market"] == "player_receptions"][0]
    assert prop["commence_time"] == "2026-11-17T01:15:00Z" and prop["provider_fetched_at"] == "2026-11-16T23:40:00Z"


def test_events_in_window(tmp_path):
    s = Store(str(tmp_path / "x.sqlite"))
    base = {"source": "t", "is_demo": False, "book": "fanduel", "market": "moneyline", "outcome": "home", "player": "",
            "point": None, "price_american": -110, "price_decimal": 1.91, "published_at": None,
            "ingested_at": "2026-11-16T12:00:00Z", "home_team": "BAL", "away_team": "LAC", "game_id": "g"}
    s.insert_snapshots([{**base, "event_id": "mnf", "commence_time": "2026-11-17T01:15:00Z"},
                        {**base, "event_id": "tnf", "commence_time": "2026-11-20T01:15:00Z"}])
    ev = importers.events_in_window(s, pd.Timestamp("2026-11-16T23:50Z"), 100)
    assert list(ev["event_id"]) == ["mnf"]
