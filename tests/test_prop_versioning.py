"""Every pick carries the model version that produced it; played-but-no-stat games become zero rows."""
import pandas as pd

from nflbet import paper
from nflbet.config import load_config
from nflbet.data.nflverse import zero_rows
from nflbet.decision.engine import Candidate
from nflbet.models import props as P
from nflbet.storage import Store


def cand(market, version, status="watchlist"):
    return Candidate(game_id="g", event_id="e", commence_time="2026-11-17T01:15:00Z", matchup="LAC @ BAL",
                     market=market, selection="over", label=f"{market} pick", player="X" if market.startswith("player_") else "",
                     point=2.5, book="fanduel", price_american=-110, price_published_at=None,
                     price_ingested_at="2026-11-16T23:50:00Z", is_demo=False, model_prob=0.6, market_prob=0.52,
                     final_prob=0.56, conservative_prob=0.54, ev=0.05, conservative_ev=0.01, prob_sd=0.02,
                     status=status, model_version=version)


def test_each_pick_stamped_with_its_own_model_version(tmp_path):
    s = Store(str(tmp_path / "l.sqlite"))
    pv = f"{P.PROP_MODEL_VERSION}|w=0.5|zero_fill=0|supported=receiving_yards"
    picks = [cand("player_receptions", pv), cand("spread", "team-ridge-v1|hl=150"), cand("total", "")]
    paper.record(s, load_config(), picks, "fallback-version", pd.Timestamp("2026-11-16T23:55:00Z"))
    recs = s.df("SELECT market, model_version FROM recommendations ORDER BY id")
    assert list(recs.model_version) == [pv, "team-ridge-v1|hl=150", "fallback-version"]
    bets = s.df("SELECT model_version FROM paper_bets ORDER BY id")
    assert bets.model_version[0] == pv and bets.model_version[1] == "team-ridge-v1|hl=150"


def test_engine_prop_version_names_settings():
    from nflbet.decision.engine import Engine
    from tests.conftest import make_games
    cfg = load_config()
    eng = Engine(cfg, {"games": make_games()}, {}, pd.Timestamp("2025-12-01", tz="UTC"))
    assert eng.prop_version.startswith("props-v1|w=0.5|zero_fill=0|supported=")


def test_zero_rows_fill_played_games_without_stats():
    games = pd.DataFrame({"game_id": ["2026_09_A", "2026_10_A"],
                          "kickoff": pd.to_datetime(["2026-11-08T18:00Z", "2026-11-15T18:00Z"]),
                          "result_available_at": pd.to_datetime(["2026-11-09T12:00Z", "2026-11-16T12:00Z"])})
    stats = pd.DataFrame([{"player_id": "p1", "player_display_name": "Quentin Johnston", "position": "WR",
                           "season": 2026, "week": 9, "team": "LAC", "game_id": "2026_09_A", "targets": 5.0}])
    snaps = pd.DataFrame([
        {"player": "Quentin Johnston", "team": "LAC", "season": 2026, "week": 9, "position": "WR", "game_type": "REG",
         "offense_snaps": 40, "game_id": "2026_09_A", "opponent": "HOU"},     # has a stat row: not added
        {"player": "Quentin Johnston", "team": "LAC", "season": 2026, "week": 10, "position": "WR", "game_type": "REG",
         "offense_snaps": 22, "game_id": "2026_10_A", "opponent": "BAL"},     # played, no stats -> zero row
        {"player": "Nobody Known", "team": "LAC", "season": 2026, "week": 10, "position": "WR", "game_type": "REG",
         "offense_snaps": 5, "game_id": "2026_10_A", "opponent": "BAL"}])     # no id to attach -> skipped
    z = zero_rows(stats, snaps, games)
    assert len(z) == 1 and z.iloc[0]["week"] == 10 and z.iloc[0]["player_id"] == "p1"
    assert z.iloc[0]["targets"] == 0 and z.iloc[0]["receiving_yards"] == 0
