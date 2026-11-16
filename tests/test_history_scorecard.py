import json

import numpy as np
import pandas as pd
import pytest

from nflbet.data import history as H
from nflbet.evaluation import clv, scorecard
from nflbet.storage import Store

KO = pd.Timestamp("2026-11-15T18:00Z")


def payload(snaps):
    return {"data": {"eventId": "e1", "snapshots": snaps}}


def snap(t, rows):
    return {"snapshotAt": t, "markets": rows}


def row(mt, out, player, point, fair, avg=-113):
    return {"marketType": mt, "outcome": out, "player": player, "playerId": "p1", "point": point,
            "avgPrice": avg, "bestPrice": -105, "bestBook": "fanduel", "fairOdds": fair, "bookCount": 5}


def test_close_is_last_snapshot_strictly_before_kickoff():
    p = payload([
        snap("2026-11-15T15:30:00Z", [row("player_reception_yds", "Over", "A", 40.5, 110)]),
        snap("2026-11-15T17:40:00Z", [row("player_reception_yds", "Over", "A", 40.5, -105)]),
        snap("2026-11-15T18:10:00Z", [row("player_reception_yds", "Over", "A", 40.5, -300)]),   # in-play: ignored
    ])
    c = H.closing_lines(H.rows_from_payload(p), KO)
    assert len(c) == 1 and c.iloc[0]["fair_odds"] == -105
    assert c.iloc[0]["fair_prob"] == pytest.approx(105 / 205)
    assert c.iloc[0]["minutes_before_kickoff"] == pytest.approx(20)


def test_stale_close_dropped_and_alternates_mapped():
    p = payload([snap("2026-11-15T12:00:00Z", [row("player_reception_yds_alternate", "Over", "A", 60.5, 200),
                                                row("player_anytime_td", "Yes", "A", None, None)])])
    rows = H.rows_from_payload(p)
    assert list(rows["market"]) == ["player_reception_yds"] and rows.iloc[0]["alternate"] == 1   # TD market ignored
    assert H.closing_lines(rows, KO, max_age_min=180).empty                                     # 6 h before kickoff


def test_ingest_and_clv(tmp_path):
    s = Store(str(tmp_path / "x.sqlite"))
    p = payload([snap("2026-11-15T17:40:00Z", [row("player_reception_yds", "Over", "Travis Kelce", 48.5, 100),
                                                row("player_reception_yds", "Under", "Travis Kelce", 48.5, 100),
                                                row("player_reception_yds_alternate", "Under", "Travis Kelce", 48.5, 120),
                                                row("spread", "Kansas City Chiefs", "", -3.5, -110)])])
    assert H.ingest(s, p, "e1", "2026_10_KC_ATL", KO, "2026-11-16T00:00:00Z") == 4
    s.insert("recommendations", {"run_id": "r", "created_at": "2026-11-15T17:00:00Z", "model_version": "v",
                                 "event_id": "e1", "game_id": "2026_10_KC_ATL", "matchup": "KC @ ATL",
                                 "market": "player_reception_yds", "selection": "under", "player": "Travis Kelce",
                                 "point": 48.5, "price_american": -113, "market_prob": 0.48, "status": "watchlist"})
    s.insert("recommendations", {"run_id": "r", "created_at": "2026-11-15T17:00:00Z", "model_version": "v",
                                 "event_id": "e1", "game_id": "2026_10_KC_ATL", "matchup": "KC @ ATL",
                                 "market": "spread", "selection": "away", "player": "", "point": -3.5,
                                 "price_american": 100, "market_prob": 0.5, "status": "pass"})
    out = clv.apply(s)
    assert out["recommendations"] == 2
    r = s.df("SELECT market, close_fair_prob, clv_price_pp, clv_move_pp FROM recommendations ORDER BY id")
    assert r.iloc[0]["close_fair_prob"] == pytest.approx(0.5)              # main line preferred over alternate
    assert r.iloc[0]["clv_price_pp"] == pytest.approx(0.5 - 113 / 213)    # -113 implied 53.05%: negative CLV
    assert r.iloc[0]["clv_move_pp"] == pytest.approx(0.02)
    assert r.iloc[1]["close_fair_prob"] == pytest.approx(110 / 210)        # away = Kansas City (matchup "KC @ ATL")


def test_events_due_window(tmp_path):
    s = Store(str(tmp_path / "y.sqlite"))
    base = {"source": "t", "is_demo": False, "book": "fanduel", "market": "moneyline", "outcome": "home",
            "player": "", "point": None, "price_american": -110, "price_decimal": 1.91, "published_at": None,
            "ingested_at": "2026-11-14T00:00:00Z", "home_team": "ATL", "away_team": "KC"}
    s.insert_snapshots([{**base, "event_id": "old", "game_id": "g0", "commence_time": "2026-11-12T01:00:00Z"},
                        {**base, "event_id": "due", "game_id": "g1", "commence_time": "2026-11-15T18:00:00Z"},
                        {**base, "event_id": "soon", "game_id": "g2", "commence_time": "2026-11-16T20:00:00Z"}])
    due = H.events_due(s, pd.Timestamp("2026-11-16T12:00Z"))
    assert list(due["event_id"]) == ["due"]          # 'old' is past deletion risk, 'soon' has not finished


def test_scorecard_scores_and_handles_zero_and_dnp():
    games = pd.DataFrame([{"game_id": "g1", "home_team": "ATL", "away_team": "KC", "kickoff": KO, "season": 2026,
                           "week": 10, "played": True}])
    hist = []
    for i in range(8):
        k = KO - pd.Timedelta(days=7 * (i + 1))
        hist.append({"player_id": "a", "player_display_name": "Al Pha", "position": "WR", "season": 2026, "week": 9 - i,
                     "game_id": f"x{i}", "team": "KC", "opponent_team": "DEN", "kickoff": k,
                     "result_available_at": k + pd.Timedelta(hours=4), "targets": 7, "receptions": 5,
                     "receiving_yards": 60, "carries": 0, "rushing_yards": 0, "attempts": 0, "passing_yards": 0,
                     "passing_tds": 0, "completions": 0})
    stats = pd.DataFrame(hist + [{**hist[0], "game_id": "g1", "week": 10, "kickoff": KO, "receiving_yards": 75,
                                  "result_available_at": KO + pd.Timedelta(hours=4)}])
    stats = pd.concat([stats.assign(season=2025, game_id=stats.game_id + "p", kickoff=stats.kickoff - pd.Timedelta(days=365),
                                    result_available_at=stats.result_available_at - pd.Timedelta(days=365)), stats])
    closes = pd.DataFrame([
        {"game_id": "g1", "market": "player_reception_yds", "alternate": 0, "player": "Al Pha", "point": 55.5,
         "outcome": "Over", "fair_prob": 0.55, "book_count": 6, "minutes_before_kickoff": 20},
        {"game_id": "g1", "market": "player_reception_yds", "alternate": 0, "player": "No Show", "point": 20.5,
         "outcome": "Over", "fair_prob": 0.5, "book_count": 6, "minutes_before_kickoff": 20}])
    df = scorecard.build_lines(closes, games, stats, None)
    assert len(df) == 1 and df.iloc[0]["y"] == 1.0          # 75 > 55.5; the DNP player is excluded (void)
    assert 0 < df.iloc[0]["p_model"] < 1
    s = scorecard._score(pd.concat([df] * 3, ignore_index=True), reps=200)
    assert s["lines"] == 3 and s["ll_market"] == pytest.approx(-np.log(0.55))
