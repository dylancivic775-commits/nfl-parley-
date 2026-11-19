"""Prospective prediction log: frozen versions, clean evaluation window, accuracy and returns kept separate."""
import pandas as pd

from nflbet import predlog as PL
from nflbet.decision.engine import Candidate
from tests.test_lineup_gate import CLEAN, EV, GID, KICK, gate, qb_lines, report
from tests.test_rundown import RD_props_team, offers

AFTER = pd.Timestamp("2026-11-19T20:00:00Z")      # after the freeze (19:30Z)


def cand(player, model_p, market_p, side="over", point=1.5, books=5):
    return Candidate(game_id=GID, event_id=EV, commence_time="2026-11-20T01:15:00Z", matchup="LAC @ BAL",
                     market="player_receptions", selection=side, label=f"{player} {side} {point}", player=player,
                     point=point, book="fanduel", price_american=-110, price_published_at=None,
                     price_ingested_at="2026-11-19T19:55:00Z", is_demo=False, model_prob=model_p, market_prob=market_p,
                     market_books=books, status="watchlist")


def test_versions_frozen_and_challenger_applies_only_its_calibration():
    assert set(PL.VERSIONS) == {"props-v1|w=0.5|raw", "props-v1|temp-e005v1"}
    assert PL.apply_version("props-v1|w=0.5|raw", "player_rush_yds", 0.549) == 0.549
    assert abs(PL.apply_version("props-v1|temp-e005v1", "player_rush_yds", 0.549) - 0.5226) < 1e-4
    assert PL.apply_version("props-v1|temp-e005v1", "player_pass_yds", 0.6) == 0.6       # no fitted scale -> unchanged


def test_rows_record_odds_benchmark_and_each_qualification_part():
    rows_ = report("LAC") + report("BAL") + qb_lines([("Justin Herbert", "LAC"), ("Jacoby Brissett", "BAL")]) + \
        RD_props_team("KeAndre Lambert-Smith", "LAC")
    off = offers([("draftkings", "player_receptions", "over", "KeAndre Lambert-Smith", 1.5, 101)])
    av = pd.DataFrame([{"market": "player_receptions", "nm": "keandre lambert smith", "player": "x", "side": "over",
                        "point": 1.5, "n": 1, "sources": ["ESPN (Nov 19)"]}])
    out = PL.rows_for_game([cand("KeAndre Lambert-Smith", 0.58, 0.47)], off, gate(rows_, now=AFTER), av, ["LAC", "BAL"],
                           EV, GID, AFTER, "additive")
    raw = [r for r in out if r["version"] == "props-v1|w=0.5|raw"][0]
    assert raw["best_book"] == "draftkings" and raw["best_price"] == 101 and raw["market_method"].startswith("median of 5")
    assert abs(raw["breakeven"] - 1 / 2.01) < 1e-6 and abs(raw["model_ev"] - (0.58 * 2.01 - 1)) < 1e-6
    assert raw["gate_ok"] and raw["status_ok"] and raw["n_sources"] == 1 and raw["qualifies"] and raw["validated"] is False
    # without a source it does not qualify; with a 13-pt gap it fails the gate
    out2 = PL.rows_for_game([cand("KeAndre Lambert-Smith", 0.60, 0.47)], off, gate(rows_, now=AFTER), None,
                            ["LAC", "BAL"], EV, GID, AFTER, "additive")
    r2 = [r for r in out2 if r["version"] == "props-v1|w=0.5|raw"][0]
    assert not r2["gate_ok"] and not r2["qualifies"] and r2["n_sources"] == 0


def test_only_post_freeze_pre_kickoff_rows_count_and_latest_wins():
    base = {"version": "props-v1|w=0.5|raw", "event_id": "e", "market": "player_receptions", "player": "X",
            "side": "over", "point": 1.5, "kickoff": "2026-11-20T01:15:00Z"}
    df = pd.DataFrame([{**base, "created_at": "2026-11-19T19:00:00Z", "model_p": 0.1},   # before freeze
                       {**base, "created_at": "2026-11-19T20:00:00Z", "model_p": 0.2},
                       {**base, "created_at": "2026-11-19T23:00:00Z", "model_p": 0.3},   # latest pre-kickoff
                       {**base, "created_at": "2026-11-20T02:00:00Z", "model_p": 0.4},   # after kickoff
                       {**base, "version": "unknown", "created_at": "2026-11-19T23:00:00Z", "model_p": 0.5}])
    p = PL.prospective(df)
    assert list(p["model_p"]) == [0.3]


def test_accuracy_and_returns_reported_separately_with_game_clusters():
    rows = []
    for gi in range(10):
        for j in range(40):
            win = (gi + j) % 2 == 0
            rows.append({"version": "props-v1|w=0.5|raw", "game_id": f"g{gi}", "market": "player_receptions",
                         "player": f"p{j}", "side": "over", "model_p": 0.6 if win else 0.4, "market_p": 0.5,
                         "best_price": 100, "qualifies": "True" if j < 2 else "False", "model_ev": 0.2 if win else -0.2,
                         "market_ev": 0.0, "result": "win" if win else "loss"})
    ev = PL.evaluate(pd.DataFrame(rows))
    acc = [r for r in ev["accuracy"] if r["market"] == "all"][0]
    assert acc["lines"] == 400 and acc["games"] == 10 and acc["enough"] and acc["diff"] < 0 and acc["hi"] < 0
    ret = {r["set"]: r for r in ev["returns"]}
    assert ret["qualifying picks (qual-v1)"]["bets"] == 20 and ret["qualifying picks (qual-v1)"]["games"] == 10
    txt = PL.report(ev, 0, 0)
    assert "Probability accuracy" in txt and "Betting returns" in txt and "No version is validated" in txt


def test_small_samples_are_flagged():
    rows = [{"version": "props-v1|w=0.5|raw", "game_id": "g1", "market": "player_receptions", "player": "p",
             "side": "over", "model_p": 0.6, "market_p": 0.5, "best_price": 100, "qualifies": "True",
             "model_ev": 0.2, "market_ev": 0.0, "result": "win"}]
    txt = PL.report(PL.evaluate(pd.DataFrame(rows)), 0, 0)
    assert txt.count("too little data") >= 2


def test_same_game_parlays_stay_disabled():
    from nflbet.config import load_config
    assert load_config()["parlay"]["allow_same_game"] is False
