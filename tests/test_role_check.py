"""Pre-pick role validation (injury status, material teammates, starting QB) for model picks only."""
import json

import pandas as pd

from nflbet.config import load_config
from nflbet.data import moneyline
from nflbet.decision import role_check as RC
from nflbet.decision.engine import Candidate
from nflbet import paper
from nflbet.storage import Store

NOW = pd.Timestamp("2026-11-16T23:30:00Z")          # LAC @ BAL, kickoff 2026-11-17 01:15 UTC
EV, GID = "nfl-odds-35e3bdff558b5d1506251e814986f164", "2026_11_LAC_BAL"
FRESH, STALE = "2026-11-16T23:10:00Z", "2026-11-16T18:00:00Z"


def games():
    rows = [{"game_id": GID, "season": 2026, "week": 11, "home_team": "BAL", "away_team": "LAC",
             "kickoff": pd.Timestamp("2026-11-17T01:15:00Z")}]
    for w in (8, 9, 10):
        ko = pd.Timestamp("2026-10-26T17:00:00Z") + pd.Timedelta(days=7 * (w - 8))
        rows += [{"game_id": f"2026_{w:02d}_BAL", "season": 2026, "week": w, "home_team": "BAL", "away_team": "CLE", "kickoff": ko},
                 {"game_id": f"2026_{w:02d}_LAC", "season": 2026, "week": w, "home_team": "LAC", "away_team": "DEN", "kickoff": ko},
                 {"game_id": f"2026_{w:02d}_ARI", "season": 2026, "week": w, "home_team": "ARI", "away_team": "SEA", "kickoff": ko}]
    return pd.DataFrame(rows)


def stats():
    g = games().set_index("game_id")
    usage = {  # team: [(player, pos, attempts, targets, carries)]
        "BAL": [("Tyler Huntley", "QB", 30, 0, 3), ("Zay Flowers", "WR", 0, 8, 0), ("Mark Andrews", "TE", 0, 5, 0),
                ("Derrick Henry", "RB", 0, 1, 17)],
        "LAC": [("Justin Herbert", "QB", 35, 0, 2), ("Ladd McConkey", "WR", 0, 7, 0), ("Quentin Johnston", "WR", 0, 5, 0),
                ("Omarion Hampton", "RB", 0, 3, 15)],
        "ARI": [("Jacoby Brissett", "QB", 33, 0, 1)],     # nflverse still has him on Arizona
    }
    rows = []
    for w in (8, 9, 10):
        for team, ps in usage.items():
            gid = f"2026_{w:02d}_{team}"
            for name, pos, att, tg, car in ps:
                rows.append({"player_display_name": name, "position": pos, "team": team, "game_id": gid,
                             "kickoff": g.loc[gid, "kickoff"], "attempts": att, "targets": tg, "carries": car})
    return pd.DataFrame(rows)


def report(team, listed, at=FRESH):
    payload = {"success": True, "data": {"players": [
        {"name": n, "position": p, "status": s, "lastChangedAt": "2026-11-15T20:00:00Z"} for n, p, s in listed]}}
    return RC.rows_from_injuries(payload, team, EV, at)


def props(players, at=FRESH):
    """players: [(name, teamAbbr, availability, [markets])]"""
    ev = {"eventId": EV, "fetchedAt": at, "players": [
        {"playerName": n, "teamAbbr": t, "availability": a, "markets": [{"marketType": m} for m in mk]}
        for n, t, a, mk in players]}
    return RC.rows_from_props([ev], at)


TONIGHT_PROPS = [("Jacoby Brissett", "BAL", "active", ["player_pass_yds", "player_pass_tds"]),
                 ("Justin Herbert", "LAC", "active", ["player_pass_yds"]),
                 ("Zay Flowers", "BAL", "active", ["player_receptions"]),
                 ("Quentin Johnston", "LAC", "active", ["player_receptions"])]


def tonight(**kw):
    rows = (report("LAC", [("Ladd McConkey", "WR", "Out")]) +
            report("BAL", [("Lamar Jackson", "QB", "IR"), ("Tyler Huntley", "QB", "IR")]) + props(TONIGHT_PROPS))
    return checker(rows, **kw)


def checker(rows, now=NOW):
    return RC.RoleChecker(load_config(), pd.DataFrame(rows), stats(), games(), now)


def cand(player, market="player_receptions", status="watchlist", **kw):
    base = dict(game_id=GID, event_id=EV, commence_time="2026-11-17T01:15:00Z", matchup="LAC @ BAL", market=market,
                selection="over", label=f"{player} Over", player=player, point=4.5, book="fanduel",
                price_american=-110, price_published_at=None, price_ingested_at=FRESH, is_demo=False,
                model_prob=0.58, market_prob=0.52, final_prob=0.55, conservative_prob=0.53, ev=0.05,
                conservative_ev=0.01, prob_sd=0.02, status=status)
    base.update(kw)
    return Candidate(**base)


# ------------------------------------------------------------------------------------------------ scenarios --

def test_mcconkey_out_is_blocked_even_when_nflverse_lists_him_active():
    r = tonight().check_prop("Ladd McConkey", EV, GID)
    assert r.status == RC.BLOCKED and "Ladd McConkey Out (team injury report)" in r.notes[0]


def test_johnston_flagged_for_material_teammate_absence():
    r = tonight().check_prop("Quentin Johnston", EV, GID)
    assert r.status == RC.FLAGGED
    assert any("material teammate out: Ladd McConkey (WR) Out" in n for n in r.notes)


def test_brissett_starting_qb_change_flags_ravens_receivers():
    r = tonight().check_prop("Zay Flowers", EV, GID)
    assert r.status == RC.FLAGGED
    assert any("BAL starting QB change: Tyler Huntley in recent games, books list Jacoby Brissett today" in n
               for n in r.notes)


def test_qb_change_flagged_from_injury_report_when_no_passing_line():
    rows = report("BAL", [("Tyler Huntley", "QB", "IR")]) + report("LAC", [])
    r = checker(rows).check_prop("Zay Flowers", EV, GID)
    assert r.status == RC.FLAGGED and any("Tyler Huntley Ir" in n and "replacement not confirmed" in n for n in r.notes)


def test_checked_only_when_everything_verified():
    rows = report("LAC", []) + props([("Justin Herbert", "LAC", "active", ["player_pass_yds"])])
    r = checker(rows).check_prop("Omarion Hampton", EV, GID)
    assert r.status == RC.CHECKED and r.notes == []


def test_starter_unconfirmed_is_unverified_not_checked():
    r = checker(report("LAC", [])).check_prop("Omarion Hampton", EV, GID)     # fresh report, no passing line
    assert r.status == RC.UNVERIFIED and any("starting QB not confirmed" in n for n in r.notes)


def test_stale_report_is_unverified():
    rows = report("LAC", [], at=STALE) + props([("Justin Herbert", "LAC", "active", ["player_pass_yds"])], at=STALE)
    r = checker(rows).check_prop("Omarion Hampton", EV, GID)
    assert r.status == RC.UNVERIFIED and any("status not verified" in n for n in r.notes)


def test_missing_data_is_unverified():
    r = checker([]).check_prop("Quentin Johnston", EV, GID)
    assert r.status == RC.UNVERIFIED
    assert any("status not verified" in n for n in r.notes)
    assert any("teammate status not verified: Ladd McConkey" in n for n in r.notes)


def test_unknown_availability_does_not_verify():
    rows = props([("Omarion Hampton", "LAC", "unknown", ["player_rush_yds"]),
                  ("Justin Herbert", "LAC", "unknown", ["player_pass_yds"])])
    r = checker(rows).check_prop("Omarion Hampton", EV, GID)
    assert r.status == RC.UNVERIFIED


def test_doubtful_blocked_questionable_flagged():
    rows = report("LAC", [("Quentin Johnston", "WR", "Doubtful"), ("Omarion Hampton", "RB", "Questionable")])
    rc = checker(rows)
    assert rc.check_prop("Quentin Johnston", EV, GID).status == RC.BLOCKED
    assert rc.check_prop("Omarion Hampton", EV, GID).status == RC.FLAGGED


def test_prop_availability_out_blocks_without_team_report():
    rows = props([("Ladd McConkey", "LAC", "out", ["player_receptions"])])
    assert checker(rows).check_prop("Ladd McConkey", EV, GID).status == RC.BLOCKED


def test_reports_observed_after_decision_time_are_ignored():
    rows = report("LAC", [("Ladd McConkey", "WR", "Out")], at="2026-11-17T00:30:00Z")
    assert checker(rows).check_prop("Ladd McConkey", EV, GID).status == RC.UNVERIFIED


def test_long_absent_teammate_is_not_material():
    # Lamar/Huntley-style: a player missing the whole lookback window is already in the history
    rows = report("BAL", [("Rashod Bateman", "WR", "IR")]) + props(TONIGHT_PROPS)
    rc = checker(rows)
    assert rc.material_teammates("BAL", "Zay Flowers", "WR") == [("Mark Andrews", "TE")]


def test_game_line_model_pick_gets_qb_check():
    c = cand("", market="spread", selection="home")
    counts = RC.apply([c], load_config(), pd.DataFrame(
        report("LAC", []) + report("BAL", [("Tyler Huntley", "QB", "IR")]) + props(TONIGHT_PROPS)), stats(), games(), NOW)
    assert c.role_status == RC.FLAGGED and counts[RC.FLAGGED] == 1


def test_apply_only_labels_and_skips_non_model_and_pass():
    rows = pd.DataFrame(report("LAC", [("Ladd McConkey", "WR", "Out")]) + props(TONIGHT_PROPS))
    picks = [cand("Ladd McConkey"), cand("Quentin Johnston", status="pass"),
             cand("", market="moneyline", selection="home", model_prob=None)]
    before = [(c.status, c.ev, c.final_prob, c.conservative_ev, c.prob_sd, list(c.reasons)) for c in picks]
    RC.apply(picks, load_config(), rows, stats(), games(), NOW)
    after = [(c.status, c.ev, c.final_prob, c.conservative_ev, c.prob_sd, list(c.reasons)) for c in picks]
    assert before == after                                       # no numbers, gates or reasons changed
    assert [c.role_status for c in picks] == [RC.BLOCKED, "", ""]


def test_disabled_does_nothing():
    cfg = load_config(); cfg["role_check"]["enabled"] = False
    c = cand("Ladd McConkey")
    RC.apply([c], cfg, pd.DataFrame(report("LAC", [("Ladd McConkey", "WR", "Out")])), stats(), games(), NOW)
    assert c.role_status == ""


# ----------------------------------------------------------------------------------------- paper + storage --

def test_blocked_pick_not_paper_tracked_but_audited(tmp_path):
    s = Store(str(tmp_path / "l.sqlite"))
    blocked, flagged = cand("Ladd McConkey"), cand("Quentin Johnston")
    rows = report("LAC", [("Ladd McConkey", "WR", "Out")]) + props(TONIGHT_PROPS)
    s.insert_role_rows(rows)
    RC.apply([blocked, flagged], load_config(), s.role_reports(), stats(), games(), NOW)
    counts = paper.record(s, load_config(), [blocked, flagged], "test", NOW)
    assert counts["role_blocked"] == 1 and counts["shadow_bets"] == 1
    recs = s.df("SELECT player, status, role_status, role_notes FROM recommendations ORDER BY id")
    assert list(recs.role_status) == [RC.BLOCKED, RC.FLAGGED] and list(recs.status) == ["watchlist", "watchlist"]
    assert "McConkey" in json.loads(recs.role_notes[0])[0]
    bets = s.df("SELECT description, role_status FROM paper_bets")
    assert len(bets) == 1 and "Johnston" in bets.description[0] and bets.role_status[0] == RC.FLAGGED


def test_role_reports_leakage_guard_in_store(tmp_path):
    s = Store(str(tmp_path / "l.sqlite"))
    s.insert_role_rows(report("LAC", [], at=FRESH) + report("BAL", [], at="2026-11-17T00:30:00Z"))
    assert set(s.role_reports(as_of="2026-11-16T23:30:00Z").team) == {"LAC"}


def test_team_id_slug():
    assert RC.team_id("BAL") == "nfl-baltimore-ravens" and RC.team_id("LAC") == "nfl-los-angeles-chargers"
    assert RC.team_id("SF") == "nfl-san-francisco-49ers"


# ---------------------------------------------------------------------------------------------- capture/API --

class FakeAPI:
    calls = []

    def __init__(self, reserve=150):
        self.spent, self.remaining = 0, 900

    def event_odds(self, eid):
        FakeAPI.calls.append(("odds", eid)); self.spent += 3
        return {"eventId": eid, "homeTeamName": "Baltimore Ravens", "awayTeamName": "Los Angeles Chargers",
                "startTime": "2026-11-17T01:15:00Z", "fetchedAt": "2026-11-16T23:40:00Z", "bookmakers": []}

    def event_props(self, eid):
        FakeAPI.calls.append(("props", eid)); self.spent += 4
        return {"players": [{"playerName": "Jacoby Brissett", "teamAbbr": "BAL", "availability": "active",
                             "resolutionStatus": "resolved", "markets": [{"marketType": "player_pass_yds"}]}]}

    def team_injuries(self, tid):
        FakeAPI.calls.append(("injuries", tid)); self.spent += 1
        return {"success": True, "data": {"players": [{"name": "Ladd McConkey", "position": "WR", "status": "Out",
                                                       "lastChangedAt": "2026-11-15T20:00:00Z"}]}}


def test_fetch_events_captures_roles_and_injury_reports(monkeypatch):
    monkeypatch.setattr(moneyline, "MoneyLine", FakeAPI)
    monkeypatch.setattr(moneyline.time, "sleep", lambda s: None)
    FakeAPI.calls = []
    res = moneyline.fetch_events(["e1"], ["player_receptions"], {"fanduel"}, injuries=True)
    assert FakeAPI.calls == [("odds", "e1"), ("props", "e1"), ("injuries", "nfl-los-angeles-chargers"),
                             ("injuries", "nfl-baltimore-ravens")]
    assert res["credits_spent"] == 9
    qb = [r for r in res["roles"] if r["source"] == "props"]
    assert qb[0]["player"] == "Jacoby Brissett" and qb[0]["markets"] == "player_pass_yds"   # starter kept even
    assert sum(r["player"] == RC.REPORT_ROW for r in res["roles"]) == 2                     # though pass yds isn't priced


def test_fetch_events_without_injuries_costs_seven(monkeypatch):
    monkeypatch.setattr(moneyline, "MoneyLine", FakeAPI)
    monkeypatch.setattr(moneyline.time, "sleep", lambda s: None)
    FakeAPI.calls = []
    res = moneyline.fetch_events(["e1"], ["player_receptions"], {"fanduel"})
    assert res["credits_spent"] == 7 and all(c[0] != "injuries" for c in FakeAPI.calls)
