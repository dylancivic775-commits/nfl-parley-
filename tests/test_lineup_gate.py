"""Lineup / inactives gate: blocks picks and alerts on Out/Doubtful/Questionable players, unknown or changed QBs,
and stale lineup data; a clean card passes."""
import pandas as pd

from nflbet.config import load_config
from nflbet.data import moneyline
from nflbet.decision import lineup_gate as LG
from nflbet.decision import market_gap as MG
from nflbet.decision import role_check as RC
from nflbet.decision.engine import Candidate
from nflbet import paper
from nflbet.storage import Store

KICK = "2026-11-17T01:15:00Z"                         # LAC @ BAL
NOW = pd.Timestamp("2026-11-16T23:55:00Z")             # 80 min before kickoff
FRESH, STALE = "2026-11-16T23:50:00Z", "2026-11-16T23:30:00Z"   # 85 / 105 min before kickoff
EV, GID = "nfl-odds-35e3", "2026_10_LAC_BAL"


def games(bal_last_qb="Jacoby Brissett"):
    return pd.DataFrame([
        {"game_id": GID, "season": 2026, "week": 10, "home_team": "BAL", "away_team": "LAC",
         "kickoff": pd.Timestamp(KICK), "played": False, "home_qb_name": "Tyler Huntley", "away_qb_name": "Justin Herbert"},
        {"game_id": "2026_09_JAX_BAL", "season": 2026, "week": 9, "home_team": "BAL", "away_team": "JAX",
         "kickoff": pd.Timestamp("2026-11-06T01:15:00Z"), "played": True, "home_qb_name": bal_last_qb,
         "away_qb_name": "Trevor Lawrence"},
        {"game_id": "2026_09_HOU_LAC", "season": 2026, "week": 9, "home_team": "LAC", "away_team": "HOU",
         "kickoff": pd.Timestamp("2026-11-08T21:05:00Z"), "played": True, "home_qb_name": "Justin Herbert",
         "away_qb_name": "C.J. Stroud"},
    ])


def stats():
    rows = []
    for name, pos, team in (("Zay Flowers", "WR", "BAL"), ("Quentin Johnston", "WR", "LAC"),
                            ("Ladd McConkey", "WR", "LAC"), ("Omarion Hampton", "RB", "LAC")):
        gid = "2026_09_JAX_BAL" if team == "BAL" else "2026_09_HOU_LAC"
        rows.append({"player_display_name": name, "position": pos, "team": team, "game_id": gid,
                     "kickoff": pd.Timestamp("2026-11-06T01:15:00Z"), "attempts": 0, "targets": 6, "carries": 0})
    return pd.DataFrame(rows)


def report(team, listed=(), at=FRESH):
    payload = {"data": {"players": [{"name": n, "position": p, "status": s, "lastChangedAt": "2026-11-15T20:00:00Z"}
                                    for n, p, s in listed]}}
    return RC.rows_from_injuries(payload, team, EV, at)


def qb_lines(players, at=FRESH):
    ev = {"eventId": EV, "fetchedAt": at, "players": [
        {"playerName": n, "teamAbbr": t, "availability": "active", "markets": [{"marketType": "player_pass_yds"}]}
        for n, t in players]}
    return RC.rows_from_props([ev], at)


CLEAN = report("LAC") + report("BAL") + qb_lines([("Justin Herbert", "LAC"), ("Jacoby Brissett", "BAL")])


def gate(rows, g=None, now=NOW):
    return LG.LineupGate(load_config(), pd.DataFrame(rows), stats(), g if g is not None else games(), now)


# --------------------------------------------------------------------------------------- required scenarios --

def test_clean_card_passes():
    v = gate(CLEAN).check(EV, GID, KICK, "Quentin Johnston")
    assert not v.blocked and v.reasons == []
    assert "MoneyLine injury report (not official inactives) 6:50 PM ET" in v.source_text
    assert "LAC QB Justin Herbert (books' passing lines via MoneyLine 6:50 PM ET)" in v.source_text
    assert not gate(CLEAN).check(EV, GID, KICK).blocked                 # game line: both QBs verified


def test_player_listed_out_blocks():
    rows = report("LAC", [("Ladd McConkey", "WR", "Out")]) + report("BAL") + CLEAN[2:]
    v = gate(rows).check(EV, GID, KICK, "Ladd McConkey")
    assert v.blocked and v.reasons == ["Ladd McConkey listed Out"]


def test_doubtful_and_questionable_block():
    rows = report("LAC", [("Quentin Johnston", "WR", "Doubtful"), ("Omarion Hampton", "RB", "Questionable")]) \
        + report("BAL") + qb_lines([("Justin Herbert", "LAC"), ("Jacoby Brissett", "BAL")])
    g = gate(rows)
    assert g.check(EV, GID, KICK, "Quentin Johnston").reasons == ["Quentin Johnston listed Doubtful"]
    assert g.check(EV, GID, KICK, "Omarion Hampton").reasons == ["Omarion Hampton listed Questionable"]


def test_unknown_qb_blocks():
    rows = report("LAC") + report("BAL")                                  # no passing lines posted
    v = gate(rows).check(EV, GID, KICK, "Quentin Johnston")
    assert v.blocked and v.reasons == ["LAC: starting QB unknown (no passing line posted)"]


def test_two_qbs_priced_is_unknown():
    rows = report("LAC") + qb_lines([("Justin Herbert", "LAC"), ("Trey Lance", "LAC")])
    v = gate(rows).check(EV, GID, KICK, "Quentin Johnston")
    assert v.blocked and "starting QB unknown (lines for Justin Herbert, Trey Lance)" in v.reasons[0]


def test_qb_change_blocks_brissett_case():
    v = gate(CLEAN, g=games(bal_last_qb="Joe Fagnano")).check(EV, GID, KICK, "Zay Flowers")
    assert v.blocked and v.reasons == ["BAL: starting QB changed (Joe Fagnano week 9 -> Jacoby Brissett today)"]


def test_qb_change_blocks_game_lines_too():
    v = gate(CLEAN, g=games(bal_last_qb="Joe Fagnano")).check(EV, GID, KICK)
    assert v.blocked and any("BAL: starting QB changed" in r for r in v.reasons)


def test_stale_data_blocks():
    rows = report("LAC", at=STALE) + qb_lines([("Justin Herbert", "LAC")], at=STALE)
    v = gate(rows).check(EV, GID, KICK, "Quentin Johnston")
    assert v.blocked
    assert "LAC: lineup data from 6:30 PM ET is more than 90 min before kickoff" in v.reasons
    assert "LAC: QB data from 6:30 PM ET is more than 90 min before kickoff" in v.reasons


def test_missing_injury_report_blocks():
    v = gate(qb_lines([("Justin Herbert", "LAC")])).check(EV, GID, KICK, "Quentin Johnston")
    assert v.blocked and v.reasons == ["LAC: no injury report fetched"]


def test_starting_qb_on_injury_report_blocks():
    rows = report("LAC", [("Justin Herbert", "QB", "Questionable")]) + qb_lines([("Justin Herbert", "LAC")])
    v = gate(rows).check(EV, GID, KICK, "Quentin Johnston")
    assert v.blocked and v.reasons == ["LAC: starting QB Justin Herbert listed Questionable"]


def test_last_week_qb_unknown_blocks():
    g = games()
    g.loc[g["game_id"] == "2026_09_HOU_LAC", "home_qb_name"] = None      # and no box-score attempts either
    v = gate(CLEAN, g=g).check(EV, GID, KICK, "Quentin Johnston")
    assert v.blocked and v.reasons == ["LAC: last week's starting QB unknown"]


def test_data_after_decision_time_is_ignored():
    rows = report("LAC", at="2026-11-17T00:10:00Z") + qb_lines([("Justin Herbert", "LAC")])
    assert gate(rows).check(EV, GID, KICK, "Quentin Johnston").reasons == ["LAC: no injury report fetched"]


# ------------------------------------------------------------------------------------- alerts + Discord lines --

def flag(player="Quentin Johnston"):
    return MG.GapFlag(EV, GID, KICK, "LAC @ BAL", "player_receptions", "over", player, 2.5, "fanduel", "FanDuel",
                      -105, 0.512, 0.54, 4, 0.028, FRESH)


def test_market_gap_alert_blocked_with_one_line_reason():
    rows = report("LAC", [("Ladd McConkey", "WR", "Out")]) + report("BAL") + CLEAN[2:]
    ok, blocked = LG.gate_flags([flag("Ladd McConkey"), flag("Quentin Johnston")], gate(rows))
    assert [f.player for f, _ in ok] == ["Quentin Johnston"] and len(blocked) == 1
    f, v = blocked[0]
    line = LG.block_line(LG.flag_desc(f, {}, 0.02), v)
    assert line.startswith("BLOCKED FanDuel: Ladd McConkey, receptions, Over, 2.5 @ -105 | Ladd McConkey listed Out | ")
    assert "not official inactives" in line and "\n" not in line


def test_passing_alert_carries_source_label():
    ok, _ = LG.gate_flags([flag()], gate(CLEAN))
    f, v = ok[0]
    line = LG.alert_with_source(MG.alert_line(f, 0.02, {}), v)
    assert line.startswith("BET FanDuel: Quentin Johnston, receptions, Over, 2.5 @ -105 | take it at")
    assert line.endswith("(books' passing lines via MoneyLine 6:50 PM ET)") and "not official inactives" in line


def cand(player, status="watchlist"):
    return Candidate(game_id=GID, event_id=EV, commence_time=KICK, matchup="LAC @ BAL", market="player_receptions",
                     selection="over", label=f"{player} Over 2.5 receptions", player=player, point=2.5, book="fanduel",
                     price_american=-110, price_published_at=None, price_ingested_at=FRESH, is_demo=False,
                     model_prob=0.6, market_prob=0.52, final_prob=0.56, conservative_prob=0.54, ev=0.05,
                     conservative_ev=0.01, prob_sd=0.02, status=status)


def test_model_pick_blocked_not_paper_tracked_numbers_unchanged(tmp_path):
    s = Store(str(tmp_path / "l.sqlite"))
    rows = report("LAC", [("Ladd McConkey", "WR", "Out")]) + report("BAL") + CLEAN[2:]
    picks = [cand("Ladd McConkey"), cand("Quentin Johnston")]
    before = [(c.status, c.ev, c.final_prob, c.conservative_ev, c.prob_sd) for c in picks]
    verdicts = LG.gate_model_picks(picks, gate(rows))
    assert [(c.status, c.ev, c.final_prob, c.conservative_ev, c.prob_sd) for c in picks] == before
    assert verdicts[0].blocked and not verdicts[1].blocked and picks[0].role_status == RC.BLOCKED
    counts = paper.record(s, load_config(), picks, "test", NOW)
    bets = s.df("SELECT description FROM paper_bets")
    assert counts["role_blocked"] == 1 and len(bets) == 1 and "Johnston" in bets.description[0]


# ------------------------------------------------------------------------------------------- the live pull --

class FakeAPI:
    calls = []

    def __init__(self, reserve=150):
        self.spent, self.remaining = 0, 900

    def game_odds(self):
        FakeAPI.calls.append(("odds",)); self.spent += 6
        soon = (pd.Timestamp.now(tz="UTC") + pd.Timedelta(minutes=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
        later = (pd.Timestamp.now(tz="UTC") + pd.Timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return [{"eventId": "soon", "startTime": soon, "homeTeamName": "Baltimore Ravens",
                 "awayTeamName": "Los Angeles Chargers", "bookmakers": []},
                {"eventId": "later", "startTime": later, "homeTeamName": "Houston Texans",
                 "awayTeamName": "Indianapolis Colts", "bookmakers": []}]

    def player_props(self, market):
        FakeAPI.calls.append(("props", market)); self.spent += 8
        return [{"eventId": "soon", "startTime": "2026-11-17T01:15:00Z", "players": [{"playerName": "Jacoby Brissett", "teamAbbr": "BAL",
                                                 "markets": [{"marketType": market}]}]}]

    def team_injuries(self, tid):
        FakeAPI.calls.append(("injuries", tid)); self.spent += 1
        return {"data": {"players": []}}


def test_bulk_pull_fetches_lineups_only_for_games_in_the_window(monkeypatch):
    monkeypatch.setattr(moneyline, "MoneyLine", FakeAPI)
    FakeAPI.calls = []
    res = moneyline.fetch(["player_receptions"], {"fanduel"}, lineup_within_min=100)
    assert FakeAPI.calls == [("odds",), ("injuries", "nfl-los-angeles-chargers"), ("injuries", "nfl-baltimore-ravens"),
                             ("props", "player_pass_yds"), ("props", "player_receptions")]
    assert res["credits_spent"] == 6 + 2 + 8 + 8
    qb = [r for r in res["roles"] if r["source"] == "props" and "player_pass_yds" in r["markets"]]
    assert qb[0]["player"] == "Jacoby Brissett"


def test_bulk_pull_without_gate_costs_nothing_extra(monkeypatch):
    monkeypatch.setattr(moneyline, "MoneyLine", FakeAPI)
    FakeAPI.calls = []
    res = moneyline.fetch(["player_receptions"], {"fanduel"})
    assert res["credits_spent"] == 14 and all(c[0] != "injuries" for c in FakeAPI.calls)


def test_later_games_are_held_in_one_summary_line():
    late = flag(); late.commence_time = "2026-11-20T01:15:00Z"
    soon, later = LG.split_by_window([(flag(), LG.Verdict(True, ["x"])), (late, LG.Verdict(True, ["y"]))], NOW, 100)
    assert len(soon) == 1 and len(later) == 1
    assert LG.held_line(len(later), 100).startswith("HELD 1 alert(s) for games more than 100 min away")
