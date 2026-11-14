"""Feature cutoff enforcement and timestamp joins."""
import numpy as np
import pandas as pd
import pytest

from nflbet.decision.engine import latest_offers
from nflbet.evaluation import backtest_games as B
from nflbet.models import team_strength as TS
from nflbet.storage import Store


def test_team_model_ignores_results_not_yet_available(games):
    as_of = games.loc[games["week"] == 10, "kickoff"].min() - pd.Timedelta(hours=1)
    m1 = TS.fit(games, as_of)
    g2 = games.copy()
    future = g2["result_available_at"] > as_of
    g2.loc[future, "home_score"] = 99  # corrupt everything in the future
    m2 = TS.fit(g2, as_of)
    assert np.allclose(m1.beta, m2.beta)


def test_same_day_results_not_visible_before_they_finish(games):
    """A 1pm game's result must not inform a 4pm game on the same day."""
    ko = games["kickoff"].iloc[200]
    as_of = ko + pd.Timedelta(hours=3)  # game still in progress (result available at +4h)
    m = TS.fit(games, as_of)
    used = games[games["played"] & (games["result_available_at"] <= as_of)]
    assert m.n_games == len(used)
    assert not (used["kickoff"] == ko).any()


def test_walk_forward_predictions_fit_before_kickoff(games):
    pred = B.predict_games(games, [2025], 300, 6)
    assert (pred["as_of"] < pred["kickoff"]).all()


def test_store_snapshots_as_of_excludes_later_ingestion(tmp_path):
    s = Store(str(tmp_path / "x.sqlite"))
    base = {"source": "t", "is_demo": False, "event_id": "e", "game_id": "g", "commence_time": "2025-09-07T17:00:00Z",
            "home_team": "KC", "away_team": "BUF", "book": "fanduel", "market": "moneyline", "outcome": "home",
            "player": "", "point": None, "price_decimal": 1.9, "published_at": None}
    s.insert_snapshots([{**base, "price_american": -110, "ingested_at": "2025-09-05T12:00:00Z"},
                        {**base, "price_american": -150, "ingested_at": "2025-09-07T16:30:00Z"}])
    early = s.snapshots(as_of="2025-09-06T00:00:00Z")
    assert list(early["price_american"]) == [-110]
    assert len(s.snapshots()) == 2  # history is kept, not overwritten


def test_latest_offer_uses_only_past_snapshots():
    df = pd.DataFrame([
        {"event_id": "e", "book": "fanduel", "market": "moneyline", "outcome": "home", "player": "", "point": None,
         "price_american": -110, "ingested_at": "2025-09-05T12:00:00Z"},
        {"event_id": "e", "book": "fanduel", "market": "moneyline", "outcome": "home", "player": "", "point": None,
         "price_american": -150, "ingested_at": "2025-09-07T16:30:00Z"},
    ])
    off = latest_offers(df, pd.Timestamp("2025-09-06T00:00Z"))
    assert list(off["price_american"]) == [-110]
    off = latest_offers(df, pd.Timestamp("2025-09-08T00:00Z"))
    assert list(off["price_american"]) == [-150]
