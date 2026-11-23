import json
import sqlite3

import pandas as pd
import pytest

from nflbet.config import load_config
from nflbet.research.collection import collect, plan, plan_id
from nflbet.research.market_replay import replay
from nflbet.research.pregame import available

KICKOFF = "2026-11-29T18:00Z"
EVENT = "nfl-odds-test"
MARKET = "player_receptions"


def capture(stage, name=None):
    return plan(name or stage, stage, {EVENT: KICKOFF}, [MARKET], ["fanduel"], load_config(), 200, 4)


def body(poll, points, stale=False):
    lines = [{"point": point, "isAlternate": alt, "offers": [
        {"bookmakerId": "fanduel", "selection": "Over", "price": price, "isStale": stale},
    ]} for point, alt, price in points]
    return json.dumps({"data": {"eventId": EVENT, "startTime": KICKOFF, "fetchedAt": poll,
                                "players": [{"playerName": "Test Player", "playerId": "id01", "markets": [
                                    {"marketType": MARKET, "format": "over_under", "lines": lines}]}]}}).encode()


def save(p, path, when, raw):
    return collect(p, plan_id(p), path, clock=lambda: pd.Timestamp(when),
                   fetch=lambda *_: (200, {"X-Credits-Cost": "4", "X-Credits-Remaining": "196"}, raw))


def test_approval_budget_and_first_call_protection(tmp_path, monkeypatch):
    monkeypatch.setenv("MONEYLINE_API_KEY", "fake")
    archive = tmp_path / "archive.sqlite"
    proposal = capture("decision")
    with pytest.raises(ValueError, match="approval"):
        collect(proposal, "invalid", archive)
    assert not archive.exists()
    with pytest.raises(ValueError, match="reserve"):
        plan("test", "decision", {EVENT: KICKOFF}, [MARKET], ["fanduel"], load_config(), 153, 4)
    first = "2026-11-29T16:30Z"
    save(proposal, archive, first, body(first, [(4.5, False, -110)]))
    with pytest.raises(ValueError, match="already attempted"):
        save(proposal, archive, first, b"")
    with sqlite3.connect(archive) as db:
        db.execute("UPDATE attempts SET body=?", (b"altered",))
        with pytest.raises(ValueError, match="hash mismatch"):
            replay(db)


def test_close_requires_exact_key_and_uses_latest_book_response(tmp_path, monkeypatch):
    monkeypatch.setenv("MONEYLINE_API_KEY", "fake")
    archive = tmp_path / "archive.sqlite"
    decision, close, latest = "2026-11-29T16:30Z", "2026-11-29T17:30Z", "2026-11-29T17:50Z"
    points = [(4.5, False, -110), (4.5, False, -110), (3.5, True, -110), (5.5, False, -110)]
    save(capture("decision"), archive, decision, body(decision, points))
    save(capture("close"), archive, close, body(close, [(4.5, False, -120), (5.5, False, -120)]))
    save(capture("close", "latest"), archive, latest, body(latest, [(4.5, False, -125), (3.5, False, -120)]))
    with sqlite3.connect(archive) as db:
        result = replay(db)
    assert result["responses"][0]["issues"] == {"identical_duplicate": 1}
    assert [m["decision"]["point"] for m in result["matches"]] == ["4.5", "3.5", "5.5"]
    assert result["matches"][0]["close"]["price"] == -125
    assert result["missing_closes"] == 2


def test_missing_poll_and_conflicting_quote_are_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("MONEYLINE_API_KEY", "fake")
    archive = tmp_path / "archive.sqlite"
    now = "2026-11-29T16:30Z"
    save(capture("decision", "bad-poll"), archive, now, body(None, [(4.5, False, -110)]))
    save(capture("decision", "conflict"), archive, now, body(now, [(4.5, False, -110), (4.5, False, -112)]))
    with sqlite3.connect(archive) as db:
        result = replay(db)
    assert result["responses"][0]["issues"] == {"missing_or_invalid_timestamp": 1}
    assert result["responses"][1]["issues"] == {"conflicting_duplicate": 1}
    assert result["responses"][1]["missing_book_markets"] == [("fanduel", MARKET)]
    assert result["matches"] == []


def test_pregame_families_exclude_late_unstamped_and_conflicting_news():
    valid = {"family": "starting_qb", "event_id": EVENT, "subject_id": "TEAM", "source": "feed",
             "published_at": "2026-11-29T15:00Z", "observed_at": "2026-11-29T15:02Z", "value": "QB1"}
    late = dict(valid, value="QB2", published_at="2026-11-29T16:00Z", observed_at="2026-11-29T16:05Z")
    unknown = dict(valid, value="QB3", published_at=None)
    decision = "2026-11-29T16:01Z"
    assert available([valid, late, unknown], EVENT, decision, KICKOFF, "starting_qb") == {"TEAM": valid}
    assert available([valid, late], EVENT, decision, KICKOFF, "teammate_absence") == {}
    assert available([valid, dict(valid, value="QB4")], EVENT, decision, KICKOFF, "starting_qb") == {}


def test_consensus_archive_keeps_exact_pre_kickoff_line(tmp_path, monkeypatch):
    monkeypatch.setenv("MONEYLINE_API_KEY", "fake")
    path = tmp_path / "archive.sqlite"
    proposal = capture("history")
    now = pd.Timestamp("2026-11-30T00:00Z")
    market = {"marketType": MARKET, "playerId": "id01", "point": 4.5, "outcome": "Over",
              "fairOdds": -115, "bestBook": "draftkings", "bestPrice": -105}
    payload = {"data": {"eventId": EVENT, "snapshots": [
        {"snapshotAt": "2026-11-29T17:45Z", "markets": [market]},
        {"snapshotAt": "2026-11-29T18:00Z", "markets": [dict(market, fairOdds=-150)]},
    ]}}
    collect(proposal, plan_id(proposal), path, clock=lambda: now,
            fetch=lambda *_: (200, {"X-Credits-Cost": "1", "X-Credits-Remaining": "199"}, json.dumps(payload).encode()))
    with sqlite3.connect(path) as db:
        result = replay(db)
    assert result["consensus_closes"][0]["fair_odds"] == -115
    assert result["quotes"] == [] and result["matches"] == []
