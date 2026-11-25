import json

import pandas as pd
import pytest

from nflbet import odds as O
from nflbet import paper
from nflbet.decision.engine import Engine, latest_offers
from nflbet.storage import Store


def offers_for(game, now, minutes_old=5, books=("fanduel", "draftkings", "betmgm", "pinnacle"),
               fd_home=-105, other_home=-115, demo=False):
    ing = (now - pd.Timedelta(minutes=minutes_old)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []
    for b in books:
        h = fd_home if b == "fanduel" else other_home
        a = -105 if b == "fanduel" else -105
        for out, price in (("home", h), ("away", a)):
            rows.append({"event_id": "e1", "game_id": game.game_id,
                         "commence_time": game.kickoff.strftime("%Y-%m-%dT%H:%M:%SZ"), "book": b,
                         "market": "moneyline", "outcome": out, "player": "", "point": None,
                         "price_american": price, "price_decimal": O.american_to_decimal(price),
                         "published_at": ing, "ingested_at": ing, "is_demo": int(demo)})
    return pd.DataFrame(rows)


def upcoming(games):
    return games[~games["played"]].iloc[0]


def run_engine(cfg, games, offers, now, artifacts=None):
    eng = Engine(cfg, {"games": games}, artifacts or {}, now)
    return eng.run(latest_offers(offers, now))


def test_fresh_unvalidated_game_market_never_eligible(cfg, games):
    g = upcoming(games)
    now = g.kickoff - pd.Timedelta(hours=3)
    cands = run_engine(cfg, games, offers_for(g, now), now)
    assert len(cands) == 2
    assert all(c.status != "eligible" for c in cands)
    home = [c for c in cands if c.selection == "home"][0]
    assert home.market_books == 3 and home.ev_vs_market is not None
    assert all(0 <= c.final_prob <= 1 for c in cands)
    # without a backtest artifact the market consensus is used and the market is unvalidated
    assert any("UNVALIDATED" in r for r in home.reasons)


def test_stale_price_is_pass(cfg, games):
    g = upcoming(games)
    now = g.kickoff - pd.Timedelta(hours=3)
    cands = run_engine(cfg, games, offers_for(g, now, minutes_old=600), now)
    assert all(c.status == "pass" and any(r.startswith("STALE") for r in c.reasons) for c in cands)


def test_started_game_is_pass(cfg, games):
    g = upcoming(games)
    now = g.kickoff + pd.Timedelta(minutes=10)
    off = offers_for(g, now, minutes_old=20)
    cands = run_engine(cfg, games, off, now)
    assert all(c.status == "pass" and any(r.startswith("STARTED") for r in c.reasons) for c in cands)


def test_allow_unvalidated_can_reach_eligible_only_with_edge(cfg, games):
    cfg["decision"]["allow_unvalidated"] = True
    g = upcoming(games)
    now = g.kickoff - pd.Timedelta(hours=3)
    # FanDuel pays +115 on the home side while the consensus is about 51%: a price discrepancy
    cands = run_engine(cfg, games, offers_for(g, now, fd_home=115), now)
    home = [c for c in cands if c.selection == "home"][0]
    assert home.status == "eligible" and home.conservative_ev >= cfg["decision"]["min_ev"]
    away = [c for c in cands if c.selection == "away"][0]
    assert away.status == "pass"


def test_implausible_edge_is_treated_as_data_error(cfg, games):
    cfg["decision"]["allow_unvalidated"] = True
    g = upcoming(games)
    now = g.kickoff - pd.Timedelta(hours=3)
    cands = run_engine(cfg, games, offers_for(g, now, fd_home=130), now)
    home = [c for c in cands if c.selection == "home"][0]
    assert home.status == "pass" and any("implausibly large" in r for r in home.reasons)


def test_missing_benchmark_is_data_pass(cfg, games):
    g = upcoming(games)
    now = g.kickoff - pd.Timedelta(hours=3)
    off = offers_for(g, now, books=("fanduel",))
    off = off[off["outcome"] == "home"]  # one-sided market
    cands = run_engine(cfg, games, off, now)
    assert cands[0].status == "pass" and any(r.startswith("DATA") for r in cands[0].reasons)


def test_demo_rows_are_flagged(cfg, games):
    g = upcoming(games)
    now = g.kickoff - pd.Timedelta(hours=3)
    cands = run_engine(cfg, games, offers_for(g, now, demo=True), now)
    assert all(c.is_demo and any("DEMO" in r for r in c.risks) for c in cands)


def test_paper_record_and_settle(cfg, games):
    cfg["decision"]["allow_unvalidated"] = True
    store = Store(cfg["general"]["db_path"])
    g = upcoming(games)
    now = g.kickoff - pd.Timedelta(hours=3)
    cands = run_engine(cfg, games, offers_for(g, now, fd_home=115), now)
    counts = paper.record(store, cfg, cands, "test", now)
    assert counts["paper_bets"] == 1
    # re-running does not double the position
    counts2 = paper.record(store, cfg, cands, "test", now)
    assert counts2["paper_bets"] == 0
    # result: home wins by 3
    g2 = games.copy()
    i = g2.index[g2["game_id"] == g.game_id][0]
    g2.loc[i, ["home_score", "away_score", "margin", "total_pts", "played"]] = [24, 21, 3, 45, True]
    out = paper.settle(store, {"games": g2}, now + pd.Timedelta(days=1), cfg["paper"]["close_window_minutes"])
    assert out["settled"] == 1
    b = store.df("SELECT * FROM paper_bets").iloc[0]
    assert b["result"] == "win" and b["profit"] == pytest.approx(b["stake"] * 1.15)
    assert b["stake"] <= cfg["bankroll"]["bankroll"] * cfg["bankroll"]["max_bet_fraction"]


def test_grade_leg_pushes_and_review(games):
    g = games[games["played"]].iloc[0].copy()
    gg = games.copy()
    i = gg.index[gg["game_id"] == g.game_id][0]
    gg.loc[i, ["margin", "total_pts"]] = [0, 44]
    assert paper.grade_leg({"game_id": g.game_id, "market": "moneyline", "selection": "home"}, gg, None) == "push"
    assert paper.grade_leg({"game_id": g.game_id, "market": "total", "selection": "over", "point": 44}, gg, None) == "push"
    gg.loc[i, "margin"] = -3
    assert paper.grade_leg({"game_id": g.game_id, "market": "spread", "selection": "away", "point": -3}, gg, None) == "push"
    assert paper.grade_leg({"game_id": g.game_id, "market": "spread", "selection": "away", "point": -2.5}, gg, None) == "win"
    stats = pd.DataFrame({"game_id": ["x"], "player_display_name": ["Someone"], "receptions": [3]})
    leg = {"game_id": g.game_id, "market": "player_receptions", "selection": "over", "point": 2.5, "player": "Nobody"}
    assert paper.grade_leg(leg, gg, stats) == "review"   # no stat line: never silently voided
    unplayed = games[~games["played"]].iloc[0]
    assert paper.grade_leg({"game_id": unplayed.game_id, "market": "moneyline", "selection": "home"}, games, None) is None
