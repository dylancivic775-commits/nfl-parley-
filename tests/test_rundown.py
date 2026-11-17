"""On-demand rundown: credit plan and cap, drop rules, leans, pick file and grading."""
import pandas as pd

from nflbet import rundown as RD
from nflbet.decision.engine import Candidate
from tests.test_lineup_gate import CLEAN, EV, GID, KICK, NOW, gate, qb_lines, report


def ev(eid, home, away, start):
    return {"eventId": eid, "homeTeamName": home, "awayTeamName": away, "startTime": start}


SUNDAY = pd.Timestamp("2026-11-22T15:00:00Z")      # 10 AM ET
SLATE = [ev(f"e{i}", h, a, t) for i, (h, a, t) in enumerate([
    ("Baltimore Ravens", "Cleveland Browns", "2026-11-22T18:00:00Z"),        # 1 PM
    ("Buffalo Bills", "Miami Dolphins", "2026-11-22T18:00:00Z"),
    ("Detroit Lions", "Chicago Bears", "2026-11-22T18:00:00Z"),
    ("Green Bay Packers", "Minnesota Vikings", "2026-11-22T18:00:00Z"),
    ("Houston Texans", "Tennessee Titans", "2026-11-22T18:00:00Z"),
    ("Los Angeles Chargers", "New York Jets", "2026-11-22T21:05:00Z"),      # 4:05 PM
    ("San Francisco 49ers", "Seattle Seahawks", "2026-11-22T21:25:00Z"),    # 4:25 PM
    ("Kansas City Chiefs", "Denver Broncos", "2026-11-23T01:20:00Z"),       # SNF (8:20 PM ET, same ET day)
    ("Philadelphia Eagles", "Dallas Cowboys", "2026-11-24T01:15:00Z"),      # MNF: not today
])]


def test_plan_caps_credits_and_keeps_biggest_games():
    p = RD.plan(SLATE, SUNDAY, cap=60)
    assert p["credits"] == 1 + 5 * 10 and p["credits"] <= 60                  # 5 games fit in 60
    labels = [g["label"] for g in p["games"]]
    assert "DEN @ KC" in labels and "NYJ @ LAC" in labels and "SEA @ SF" in labels   # prime time + late first
    assert len(p["skipped"]) == 3 and all(g["kickoff"].hour == 18 for g in p["skipped"])
    assert "DAL @ PHI" not in labels + [g["label"] for g in p["skipped"]]             # Monday is not today


def test_plan_one_named_game():
    p = RD.plan(SLATE, SUNDAY, game="Eagles")
    assert [g["label"] for g in p["games"]] == ["DAL @ PHI"] and p["credits"] == 11
    assert RD.plan(SLATE, SUNDAY, game="BAL")["games"][0]["label"] == "CLE @ BAL"


def test_plan_nothing_left_today():
    assert RD.plan(SLATE, pd.Timestamp("2026-11-23T03:00:00Z"))["games"] == []


# ------------------------------------------------------------------------------------------ drop rules --

def test_drop_out_doubtful_questionable():
    rows = report("LAC", [("Ladd McConkey", "WR", "Out"), ("Quentin Johnston", "WR", "Doubtful"),
                          ("Omarion Hampton", "RB", "Questionable")]) + CLEAN[1:]
    g = gate(rows)
    for p, s in (("Ladd McConkey", "Out"), ("Quentin Johnston", "Doubtful"), ("Omarion Hampton", "Questionable")):
        assert RD.status_drop(g, EV, GID, p, ["LAC", "BAL"]) == f"{p} {s}"


def test_drop_unconfirmed_qb():
    g = gate(report("LAC") + report("BAL"))                                  # no passing lines
    assert RD.status_drop(g, EV, GID, "Quentin Johnston", ["LAC", "BAL"]) == "LAC starting QB unconfirmed"
    assert RD.status_drop(g, EV, GID, "", ["LAC", "BAL"]) == "LAC starting QB unconfirmed"   # game lines


def test_clean_passes_and_confirmed_qb_change_is_a_risk_not_a_drop():
    from tests.test_lineup_gate import games
    g = gate(CLEAN, g=games(bal_last_qb="Joe Fagnano"))
    assert RD.status_drop(g, EV, GID, "Zay Flowers", ["LAC", "BAL"]) is None
    assert RD.qb_change(g, EV, ["LAC", "BAL"]) == [
        "BAL QB change: Joe Fagnano (week 9) -> Jacoby Brissett; the model's history is from other QBs"]


# --------------------------------------------------------------------------------------------- leans --

def offers(rows):
    return pd.DataFrame([{"event_id": EV, "game_id": GID, "book": b, "market": m, "outcome": s, "player": p,
                          "point": pt, "price_american": pr} for b, m, s, p, pt, pr in rows])


def cand(player, model_p, market_p, side="over", point=1.5):
    return Candidate(game_id=GID, event_id=EV, commence_time=KICK, matchup="LAC @ BAL", market="player_receptions",
                     selection=side, label=f"{player} {side.title()} {point} receptions", player=player, point=point,
                     book="fanduel", price_american=-102, price_published_at=None, price_ingested_at=NOW.isoformat(),
                     is_demo=False, model_prob=model_p, market_prob=market_p, status="watchlist")


def test_leans_best_price_take_at_and_pass_reasons():
    off = offers([("fanduel", "player_receptions", "over", "KeAndre Lambert-Smith", 1.5, -102),
                  ("draftkings", "player_receptions", "over", "KeAndre Lambert-Smith", 1.5, 101),
                  ("fanduel", "player_receptions", "over", "Quentin Johnston", 1.5, -200),
                  ("fanduel", "player_receptions", "over", "Ladd McConkey", 1.5, 120)])
    rows = report("LAC", [("Ladd McConkey", "WR", "Out")]) + CLEAN[1:] + qb_lines([("Justin Herbert", "LAC")])
    rows += RD_props_team("KeAndre Lambert-Smith", "LAC") + RD_props_team("Quentin Johnston", "LAC")
    cands = [cand("KeAndre Lambert-Smith", 0.58, 0.47), cand("Quentin Johnston", 0.60, 0.55),
             cand("Ladd McConkey", 0.50, 0.45), cand("Zay Flowers", 0.40, 0.45)]          # last: model below market
    leans, passed = RD.build_leans(cands, off, gate(rows), None, ["LAC", "BAL"], EV, GID, {})
    assert [l.player for l in leans] == ["KeAndre Lambert-Smith"]
    l = leans[0]
    assert l.book == "draftkings" and l.price == 101 and l.take_at is not None and l.tag == "opinion, no proven edge"
    assert "model 58% vs market 47% (model = one input, no proven edge)" in l.support
    reasons = dict(passed)
    assert reasons["Ladd McConkey Over 1.5 receptions"] == "Ladd McConkey Out"
    assert reasons["Quentin Johnston Over 1.5 receptions"].startswith("best price -200 worse than take-it-at")


def RD_props_team(player, team):
    ev_ = {"eventId": EV, "fetchedAt": "2026-11-16T23:50:00Z", "players": [
        {"playerName": player, "teamAbbr": team, "availability": "active", "markets": [{"marketType": "player_receptions"}]}]}
    from nflbet.decision.role_check import rows_from_props
    return rows_from_props([ev_], "2026-11-16T23:50:00Z")


def test_nothing_qualifies_gives_empty_list_not_filler():
    leans, passed = RD.build_leans([], offers([]), gate(CLEAN), None, ["LAC", "BAL"], EV, GID, {})
    assert leans == [] and passed == []


# ----------------------------------------------------------------------------------- picks + grading --

def test_save_and_grade_picks(tmp_path):
    path = tmp_path / "picks.csv"
    g = {"label": "LAC @ BAL", "kickoff": pd.Timestamp(KICK), "eventId": EV}
    mk = lambda player, side, point, price: RD.Lean(f"{player} {side} {point}", "player_receptions", player, side, point,
                                                    "draftkings", price, -105, 0.58, 0.47, None)
    leans = [mk("KeAndre Lambert-Smith", "over", 1.5, 101), mk("Quentin Johnston", "over", 2.5, 110),
             mk("Ladd McConkey", "over", 1.5, 120), mk("Omarion Hampton", "under", 2.5, -110),
             mk("Zay Flowers", "over", 5.5, -115)]
    assert RD.save_picks([(g, GID, leans)], [], NOW, path) == 5
    picks = pd.read_csv(path)
    assert list(picks.columns) == RD.PICK_COLS and picks["date"].iloc[0] == "2026-11-16"
    games_ = pd.DataFrame([{"game_id": GID, "played": True, "margin": 7, "total_pts": 41}])
    stats = pd.DataFrame([{"game_id": GID, "player_display_name": "KeAndre Lambert-Smith", "receptions": 3},
                          {"game_id": GID, "player_display_name": "Quentin Johnston", "receptions": 1},
                          {"game_id": GID, "player_display_name": "Zay Flowers", "receptions": 6}])
    snaps = pd.DataFrame([{"game_id": GID, "player": "Omarion Hampton", "offense_snaps": 20}])
    out = RD.grade_picks(picks, games_, stats, snaps)
    assert list(out["result"]) == ["win", "loss", "void", "win", "win"]   # McConkey no snaps -> void; Hampton 0 -> under wins
    assert abs(out["profit"].sum() - (1.01 - 1 + 1 / 1.1 + 100 / 115)) < 1e-9
    txt = RD.record_text(out)
    assert txt.startswith("Record 3-1-0") and "1 void" in txt


def test_ungraded_game_stays_pending(tmp_path):
    path = tmp_path / "p.csv"
    g = {"label": "LAC @ BAL", "kickoff": pd.Timestamp(KICK), "eventId": EV}
    RD.save_picks([(g, GID, [RD.Lean("x", "player_receptions", "X", "over", 1.5, "fanduel", -110, -105, .5, .5, None)])], [], NOW, path)
    out = RD.grade_picks(pd.read_csv(path), pd.DataFrame([{"game_id": GID, "played": False}]), None, None)
    assert list(out["result"]) == ["pending"]


# --------------------------------------------------------------------------- command end to end (fake API) --

def test_rundown_command_end_to_end(monkeypatch, tmp_path, capsys):
    import nflbet.cli as cli
    import nflbet.decision.engine as E
    from nflbet.data import moneyline
    from tests.test_lineup_gate import games, stats
    now = pd.Timestamp.now(tz="UTC")
    kick = (now + pd.Timedelta(minutes=50)).strftime("%Y-%m-%dT%H:%M:%SZ")

    class FakeAPI:
        def __init__(self, reserve=150):
            self.spent, self.remaining = 0, 700

        def events_between(self, a, b):
            self.spent += 1
            return [{"eventId": EV, "homeTeamName": "Baltimore Ravens", "awayTeamName": "Los Angeles Chargers", "startTime": kick}]

        def event_history(self, eid):
            self.spent += 1
            return {"data": {"eventId": eid, "snapshots": []}}

    def fake_fetch_events(ids, markets, books, reserve, props=True, injuries=False):
        at = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
        base = {"source": "moneyline", "is_demo": False, "event_id": EV, "commence_time": kick, "home_team": "Baltimore Ravens",
                "away_team": "Los Angeles Chargers", "player": "", "ingested_at": at, "provider_fetched_at": at, "published_at": at}
        rows = [{**base, "book": "fanduel", "market": "spread", "outcome": "home", "point": -4.5, "price_american": -110},
                {**base, "book": "fanduel", "market": "spread", "outcome": "away", "point": 4.5, "price_american": -110}]
        roles = report("LAC", at=at) + report("BAL", at=at) + qb_lines([("Justin Herbert", "LAC"), ("Jacoby Brissett", "BAL")], at=at)
        return {"rows": rows, "roles": roles, "skipped": [], "credits_spent": 9, "credits_remaining": 690}

    g = games(bal_last_qb="Joe Fagnano")
    g.loc[g.game_id == GID, "kickoff"] = pd.Timestamp(kick)
    monkeypatch.setattr(moneyline, "MoneyLine", FakeAPI)
    monkeypatch.setattr(moneyline, "fetch_events", fake_fetch_events)
    monkeypatch.setattr(cli, "_data", lambda *a, **k: {"games": g, "stats": stats()})

    class FakeEngine:
        def __init__(self, *a, **k): pass
        def run(self, offers): return []
    monkeypatch.setattr(E, "Engine", FakeEngine)
    monkeypatch.setattr(RD, "PICKS_FILE", tmp_path / "picks.csv")
    cli.main(["rundown", "--db", str(tmp_path / "r.sqlite")])
    out = capsys.readouterr().out
    assert "PLAN: 1 game(s), about 11 credits" in out
    assert "=== LAC @ BAL" in out and "MoneyLine injury report, unofficial" in out
    assert "BAL QB Jacoby Brissett confirmed by books' passing lines" in out and "(CHANGE)" in out
    assert "PRICE-GAP BETS:\n  none" in out and "LEANS (up to 5):\n  none qualify" in out
    assert "Flat small stakes, singles only, no parlays." in out
    assert "saved 0 pick(s)" in out
