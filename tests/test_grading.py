"""Missing player stats stay pending/review unless non-participation is confirmed by snap counts."""
import pandas as pd

from nflbet.grading import resolve

GAMES = pd.DataFrame([{"game_id": "g1", "played": True, "margin": 3, "total_pts": 40},
                      {"game_id": "g0", "played": True, "margin": 1, "total_pts": 30},
                      {"game_id": "g2", "played": False, "margin": None, "total_pts": None}])
STATS = pd.DataFrame([{"game_id": "g1", "player_display_name": "Someone Else", "receptions": 4},
                      {"game_id": "g0", "player_display_name": "Ladd McConkey", "receptions": 5}])
LEG = {"game_id": "g1", "market": "player_receptions", "selection": "under", "point": 2.5, "player": "Ladd McConkey"}


def snaps(rows):
    return pd.DataFrame(rows, columns=["game_id", "player", "offense_snaps", "defense_snaps", "st_snaps"]).assign(team="LAC")


def test_game_not_played_is_pending():
    assert resolve({**LEG, "game_id": "g2"}, GAMES, STATS, None) == "pending"


def test_stats_not_posted_for_game_is_pending():
    assert resolve(LEG, GAMES, STATS[STATS.game_id == "g0"], snaps([])) == "pending"


def test_no_snap_counts_for_game_is_review_not_void():
    assert resolve(LEG, GAMES, STATS, None) == "review"
    assert resolve(LEG, GAMES, STATS, snaps([("g0", "Ladd McConkey", 50, 0, 0)])) == "review"


def test_played_with_no_stats_is_graded_zero():
    s = snaps([("g1", "Ladd McConkey", 0, 0, 6)])            # special-teams snaps only still counts as played
    assert resolve(LEG, GAMES, STATS, s) == "win"             # 0 receptions: under 2.5 wins
    assert resolve({**LEG, "selection": "over"}, GAMES, STATS, s) == "loss"


def test_absent_from_posted_snaps_with_known_name_is_void():
    s = snaps([("g1", "Someone Else", 40, 0, 0), ("g0", "Ladd McConkey", 50, 0, 0)])
    assert resolve(LEG, GAMES, STATS, s) == "void"


def test_unmatched_name_stays_review():
    s = snaps([("g1", "Someone Else", 40, 0, 0)])             # McConkey never appears: cannot rule out a name mismatch
    assert resolve(LEG, GAMES, STATS, s) == "review"


def test_blank_player_name_in_snaps_does_not_crash():
    s = snaps([("g1", float("nan"), 10, 0, 0), ("g1", "Ladd McConkey", 0, 0, 5)])
    assert resolve(LEG, GAMES, STATS, s) == "win"


def test_shared_name_two_players_goes_to_review():
    s = pd.concat([snaps([("g0", "Ladd McConkey", 50, 0, 0)]).assign(pfr_player_id="McCoLa00"),
                   snaps([("g1", "Ladd McConkey", 0, 30, 0)]).assign(team="BUF", pfr_player_id="McCoLa01")])
    assert resolve(LEG, GAMES, STATS, s) == "review"                  # a different player with the same name


def test_traded_player_same_id_is_not_ambiguous():
    s = pd.concat([snaps([("g0", "Ladd McConkey", 50, 0, 0)]).assign(team="ARI", pfr_player_id="McCoLa00"),
                   snaps([("g1", "Someone Else", 40, 0, 0)]).assign(pfr_player_id="ElseSo00")])
    assert resolve(LEG, GAMES, STATS, s) == "void"                    # one id on two teams: absent from g1 -> void
