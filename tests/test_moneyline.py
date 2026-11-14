"""MoneyLine adapter: normalisation, filtering, timestamps (synthetic payloads shaped like the live API)."""
import pandas as pd

from nflbet.data.moneyline import normalise_games, normalise_props
from nflbet.decision.engine import latest_offers

GAME_EVENT = {
    "eventId": "nfl-odds-x", "homeTeamName": "Kansas City Chiefs", "awayTeamName": "Buffalo Bills",
    "startTime": "2025-09-07T17:00:00.000Z", "fetchedAt": "2025-09-07T13:50:00.000Z",
    "bookmakers": [
        {"bookmakerId": "fanduel", "lastUpdate": "2025-09-07T12:00:00.000Z", "markets": [
            {"marketType": "moneyline", "lastUpdate": "2025-09-07T12:00:00.000Z", "isAlternate": False, "isStale": False,
             "outcomes": [{"name": "Kansas City Chiefs", "price": -120}, {"name": "Buffalo Bills", "price": 100}]},
            {"marketType": "spread", "lastUpdate": "2025-09-07T12:00:00.000Z", "isAlternate": False, "isStale": True,
             "outcomes": [{"name": "Kansas City Chiefs", "price": -110, "point": -1.5}]},
            {"marketType": "total", "lastUpdate": "2025-09-07T12:00:00.000Z", "isAlternate": True,
             "outcomes": [{"name": "Over", "price": -110, "point": 50.5}]}]},
        {"bookmakerId": "prizepicks", "markets": [
            {"marketType": "moneyline", "outcomes": [{"name": "Kansas City Chiefs", "price": -120}]}]},
    ]}

PROP_EVENT = {
    "eventId": "nfl-odds-x", "homeTeamName": "Kansas City Chiefs", "awayTeamName": "Buffalo Bills",
    "startTime": "2025-09-07T17:00:00.000Z", "fetchedAt": "2025-09-07T13:50:00.000Z",
    "players": [
        {"playerName": "Travis Kelce", "resolutionStatus": "resolved", "markets": [
            {"marketType": "player_reception_yds", "format": "over_under", "isAlternate": False, "lines": [
                {"point": 52.5, "offers": [
                    {"bookmakerId": "fanduel", "sourceType": "sportsbook", "selection": "Over", "price": -115,
                     "lastUpdate": "2025-09-07T13:00:00.000Z"},
                    {"bookmakerId": "fanduel", "sourceType": "sportsbook", "selection": "Under", "price": -105,
                     "lastUpdate": "2025-09-07T13:00:00.000Z"},
                    {"bookmakerId": "underdog", "sourceType": "dfs", "selection": "Over", "price": -110}]},
                {"point": 60.5, "offers": [
                    {"bookmakerId": "fanduel", "sourceType": "sportsbook", "selection": "Over", "price": 140}]}]},
            {"marketType": "player_anytime_td", "format": "yes_no", "lines": [
                {"point": None, "offers": [{"bookmakerId": "fanduel", "selection": "Yes", "price": 120}]}]}]},
        {"playerName": "Unknown Guy", "resolutionStatus": "unresolved", "markets": []},
    ]}

BOOKS = {"fanduel", "draftkings"}


def test_games_keep_main_fresh_lines_for_selected_books():
    rows = normalise_games([GAME_EVENT], "2025-09-07T14:00:00Z", BOOKS)
    assert [(r["market"], r["outcome"], r["price_american"]) for r in rows] == [
        ("moneyline", "home", -120), ("moneyline", "away", 100)]   # stale spread, alt total, DFS book dropped
    r = rows[0]
    assert r["published_at"] == "2025-09-07T12:00:00.000Z"        # last price change
    assert r["provider_fetched_at"] == "2025-09-07T13:50:00.000Z"  # provider's last poll
    assert r["ingested_at"] == "2025-09-07T14:00:00Z"               # our receipt


def test_props_over_under_only_sportsbooks_only():
    rows = normalise_props([PROP_EVENT], "2025-09-07T14:00:00Z", BOOKS)
    assert {(r["outcome"], r["point"]) for r in rows} == {("over", 52.5), ("under", 52.5), ("over", 60.5)}
    assert all(r["player"] == "Travis Kelce" and r["market"] == "player_reception_yds" for r in rows)


def _snap(point, price, ing, outcome="over"):
    return {"event_id": "e", "book": "fanduel", "market": "player_reception_yds", "outcome": outcome,
            "player": "Travis Kelce", "point": point, "price_american": price, "ingested_at": ing}


def test_latest_offers_keeps_all_lines_of_latest_pull_only():
    df = pd.DataFrame([_snap(52.5, -115, "2025-09-07T12:00:00Z"), _snap(55.5, -110, "2025-09-07T12:00:00Z"),
                       _snap(53.5, -112, "2025-09-07T14:00:00Z"), _snap(60.5, 140, "2025-09-07T14:00:00Z")])
    off = latest_offers(df, pd.Timestamp("2025-09-07T15:00Z"))
    assert sorted(off["point"]) == [53.5, 60.5]   # lines withdrawn since the earlier pull are gone
    off = latest_offers(df, pd.Timestamp("2025-09-07T13:00Z"))
    assert sorted(off["point"]) == [52.5, 55.5]   # and nothing from the future


def test_provider_poll_time_drives_staleness(cfg, games):
    from nflbet.decision.engine import Engine
    from nflbet import odds as O
    g = games[~games["played"]].iloc[0]
    now = g.kickoff - pd.Timedelta(hours=2)
    ing = (now - pd.Timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    old_poll = (now - pd.Timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []
    for b in ("fanduel", "draftkings", "betmgm", "lowvig"):
        for out, price in (("home", -110), ("away", -110)):
            rows.append({"event_id": "e", "game_id": g.game_id, "commence_time": g.kickoff.strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "book": b, "market": "moneyline", "outcome": out, "player": "", "point": None,
                         "price_american": price, "price_decimal": O.american_to_decimal(price), "published_at": None,
                         "ingested_at": ing, "provider_fetched_at": old_poll, "is_demo": 0})
    eng = Engine(cfg, {"games": games}, {}, now)
    cands = eng.run(latest_offers(pd.DataFrame(rows), now))
    assert all(any(r.startswith("STALE") for r in c.reasons) for c in cands)
