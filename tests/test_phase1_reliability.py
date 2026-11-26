"""Phase 1 reliability patch regressions:
1. engine hard blockers can never reach the rundown's best-5 opinion list, price-gap bets or saved picks;
2. legacy same-game parlays are disabled in the bot and its workflow;
3. the paper closing-price window comes from the config, never a hard-coded default;
4. the paper bootstrap resamples games, and a degenerate (single-cluster) bootstrap is never read as certainty;
5. retiring a frozen version keeps its historical evidence while a new version is frozen."""
import json
import random
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import nfl_parlay_bot as BOT
from nflbet import paper, predlog as PL, rundown as RD
from nflbet.config import load_config
from nflbet.decision.engine import Candidate
from nflbet.evaluation.metrics import cluster_bootstrap_roi
from nflbet.storage import Store
from tests.test_lineup_gate import EV, GID, KICK, NOW, gate, qb_lines, report
from tests.test_rundown import RD_props_team, cand, offers

ROOT = Path(__file__).resolve().parents[1]
HARD = ["STALE: price is 60 min old (max 45)", "STARTED: game has kicked off",
        "DATA: model and market disagree by 15%; treating as missing information, not edge",
        "DATA: implausibly large edge (EV +20.0%); usually a stale or mismatched line",
        "INJURY: listed Out", "INJURY: Questionable and EV is not positive in the reduced-role scenario",
        "INJURY/ROLE: role change: targets 4.2 -> 2.0 per game",
        "INJURY/ROLE: teammate(s) out, role may change: Will Mallory (TE Out)"]
SOFT = ["UNVALIDATED: player_receptions not in supported prop markets from the predictive evaluation",
        "PAPER-ONLY: no evidence yet of an edge vs sportsbook prices (0/200 settled forward paper bets)",
        "conservative EV +0.2% below threshold 2.0%"]
PLAYERS = ["KeAndre Lambert-Smith", "Quentin Johnston", "Ladd McConkey"]


def clean_rows():
    rows = report("LAC") + report("BAL") + qb_lines([("Justin Herbert", "LAC"), ("Jacoby Brissett", "BAL")])
    for p in PLAYERS:
        rows += RD_props_team(p, "LAC")
    return rows


def blocked(c, reason):
    c.reasons = [reason]
    c.status = "pass"
    return c


def two_analysts(player):
    return pd.DataFrame([{"market": "player_receptions", "nm": player.lower().replace("-", " "), "player": player,
                          "side": "over", "point": 1.5, "n": 2, "sources": ["A (Nov 16)", "B (Nov 16)"]}])


# ------------------------------------------------------------------------- 1. blockers in the rundown --

@pytest.mark.parametrize("reason", HARD)
def test_hard_blocked_prop_never_in_best5(reason):
    off = offers([("draftkings", "player_receptions", "over", "KeAndre Lambert-Smith", 1.5, 101)])
    c = blocked(cand("KeAndre Lambert-Smith", 0.58, 0.47), reason)
    leans, passed = RD.build_leans([c], off, gate(clean_rows()), None, ["LAC", "BAL"], EV, GID, {})
    assert leans == []
    assert passed == [(c.label, f"engine blocker: {reason}")]


@pytest.mark.parametrize("reason", HARD)
def test_analyst_support_cannot_override_a_blocker(reason):
    off = offers([("draftkings", "player_receptions", "over", "KeAndre Lambert-Smith", 1.5, 101)])
    c = blocked(cand("KeAndre Lambert-Smith", 0.70, 0.47), reason)          # analyst-named lines skip the gap filter
    leans, passed = RD.build_leans([c], off, gate(clean_rows()), None, ["LAC", "BAL"], EV, GID, {},
                                   two_analysts("KeAndre Lambert-Smith"))
    assert leans == [] and dict(passed)[c.label].startswith("engine blocker:")


def test_blocker_on_a_duplicate_candidate_blocks_the_line():
    """Fail closed: a clean copy of the same line does not let a blocked copy through."""
    off = offers([("draftkings", "player_receptions", "over", "KeAndre Lambert-Smith", 1.5, 101)])
    clean = cand("KeAndre Lambert-Smith", 0.58, 0.47)
    dirty = blocked(cand("KeAndre Lambert-Smith", 0.58, 0.47), "INJURY/ROLE: role change")
    leans, _ = RD.build_leans([clean, dirty], off, gate(clean_rows()), None, ["LAC", "BAL"], EV, GID, {})
    assert leans == []


def test_blocked_game_line_never_in_best5():
    off = offers([("fanduel", "spread", "home", "", -4.5, 100)])
    c = Candidate(game_id=GID, event_id=EV, commence_time=KICK, matchup="LAC @ BAL", market="spread",
                  selection="home", label="BAL -4.5", player="", point=-4.5, book="fanduel", price_american=100,
                  price_published_at=None, price_ingested_at=NOW.isoformat(), is_demo=False, model_prob=0.56,
                  market_prob=0.50, reasons=["INJURY: BAL QB Out: team model cannot price a QB change"])
    leans, passed = RD.build_leans([c], off, gate(clean_rows()), None, ["LAC", "BAL"], EV, GID, {})
    assert leans == [] and dict(passed)["BAL -4.5"].startswith("engine blocker: INJURY")


@pytest.mark.parametrize("note", SOFT)
def test_validation_notes_keep_the_line_as_a_labelled_opinion(note):
    off = offers([("draftkings", "player_receptions", "over", "KeAndre Lambert-Smith", 1.5, 101)])
    c = cand("KeAndre Lambert-Smith", 0.58, 0.47)
    c.reasons = [note]
    leans, _ = RD.build_leans([c], off, gate(clean_rows()), None, ["LAC", "BAL"], EV, GID, {})
    assert len(leans) == 1 and leans[0].tag == "opinion, no proven edge"
    assert any("no proven edge" in s for s in leans[0].support)
    g = {"label": "LAC @ BAL", "kickoff": pd.Timestamp(KICK), "eventId": EV, "home": "BAL", "away": "LAC"}
    txt = RD.card(g, gate(clean_rows()), off, [], leans, [], None, load_config())
    assert "OPINION LIST - best 5 ranked (NOT qualifying bets" in txt and "| opinion, no proven edge" in txt


def gap_offers(player="KeAndre Lambert-Smith", fd_over=115):
    ing = (NOW - pd.Timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = [(b, "over", o) for b, o, _ in (("betmgm", -110, -110), ("bovada", -112, -108), ("williamhill_us", -110, -110))]
    rows += [(b, "under", u) for b, _, u in (("betmgm", -110, -110), ("bovada", -112, -108), ("williamhill_us", -110, -110))]
    rows += [("fanduel", "over", fd_over)]
    return pd.DataFrame([{"event_id": EV, "game_id": GID, "commence_time": KICK, "home_team": "BAL",
                          "away_team": "LAC", "book": b, "market": "player_receptions", "outcome": s, "player": player,
                          "point": 1.5, "price_american": pr, "ingested_at": ing, "provider_fetched_at": ing,
                          "is_demo": 0} for b, s, pr in rows])


def test_price_gap_flag_shown_when_clean_and_passed_when_blocked():
    cfg, off, g = load_config(), gap_offers(), gate(clean_rows())
    flags, passed = RD.gap_bets(off, cfg, NOW, g, ["LAC", "BAL"], EV, GID, [cand("KeAndre Lambert-Smith", 0.5, 0.5)])
    assert [f.player for f in flags] == ["KeAndre Lambert-Smith"] and passed == []
    for reason in HARD:
        c = blocked(cand("KeAndre Lambert-Smith", 0.5, 0.5), reason)
        flags, passed = RD.gap_bets(off, cfg, NOW, g, ["LAC", "BAL"], EV, GID, [c])
        assert flags == [] and passed[0][1] == f"engine blocker: {reason}"


def test_price_gap_requires_the_engine_candidates():
    with pytest.raises(TypeError):
        RD.gap_bets(gap_offers(), load_config(), NOW, gate(clean_rows()), ["LAC", "BAL"], EV, GID)


def test_saved_picks_never_include_a_blocked_line(tmp_path):
    cfg, g = load_config(), gate(clean_rows())
    off = pd.concat([gap_offers(), offers([("draftkings", "player_receptions", "over", "Quentin Johnston", 1.5, 101)])])
    off["commence_time"], off["home_team"], off["away_team"] = KICK, "BAL", "LAC"
    cands = [blocked(cand("KeAndre Lambert-Smith", 0.58, 0.47), "INJURY/ROLE: role change"),
             blocked(cand("Quentin Johnston", 0.58, 0.47), "DATA: model and market disagree by 15%")]
    flags, _ = RD.gap_bets(off, cfg, NOW, g, ["LAC", "BAL"], EV, GID, cands)
    leans, _ = RD.build_leans(cands, off, g, None, ["LAC", "BAL"], EV, GID, {})
    gm = {"label": "LAC @ BAL", "kickoff": pd.Timestamp(KICK), "eventId": EV}
    path = tmp_path / "picks.csv"
    assert RD.save_picks([(gm, GID, leans)], [(gm, flags)], NOW, path) == 0
    assert pd.read_csv(path).empty


def test_randomised_candidates_never_leak_a_blocker():
    rng = random.Random(7)
    g = gate(clean_rows())
    off = offers([(b, "player_receptions", s, p, 1.5, pr) for p in PLAYERS for s in ("over", "under")
                  for b, pr in (("fanduel", -110), ("draftkings", 105))])
    for _ in range(200):
        cands = []
        for p in PLAYERS:
            for s in ("over", "under"):
                c = cand(p, rng.uniform(0.3, 0.7), rng.uniform(0.4, 0.6), side=s)
                c.reasons = rng.sample(HARD + SOFT, rng.randint(0, 2))
                cands.append(c)
        av = two_analysts(rng.choice(PLAYERS)) if rng.random() < 0.5 else None
        leans, _ = RD.build_leans(cands, off, g, None, ["LAC", "BAL"], EV, GID, {}, av)
        bad = RD.blocked_lines(cands, EV)
        assert all(RD._line_key(EV, l.market, l.player, l.side, l.point) not in bad for l in leans)


def test_one_blocker_list_shared_by_card_and_prediction_log():
    assert PL.BLOCKER_PREFIXES is RD.HARD_BLOCKERS
    c = cand("X", 0.5, 0.5)
    c.reasons = HARD + SOFT
    assert PL._blockers(c) == RD.engine_blockers(c) == HARD


# ------------------------------------------------------------------- 2. legacy same-game parlays off --

def leg(event, label, prob=0.7):
    return BOT.Leg(event_id=event, game="A @ B", kickoff=pd.Timestamp(KICK).to_pydatetime(), label=label,
                   book="fanduel", price=-150, prob=prob, source="test", market="player_receptions", player=label)


def test_legacy_combinations_are_one_leg_per_game():
    assert BOT.compatible((leg("e1", "a"), leg("e2", "b")))
    assert not BOT.compatible((leg("e1", "a"), leg("e1", "b")))
    with pytest.raises(ValueError, match="Same-game parlays are disabled"):
        BOT.compatible((leg("e1", "a"), leg("e1", "b")), same_game=True)


def test_legacy_build_safe_never_returns_same_game_and_refuses_the_flag():
    legs = [leg(e, f"{e}-{i}", 0.8) for e in ("e1", "e2", "e3") for i in range(3)]
    bets = BOT.build_safe(legs, 1.5, 3, -1.0, 0.0, min_legs=2)
    assert bets and all(len({l.event_id for l in b.legs}) == len(b.legs) for b in bets)
    with pytest.raises(ValueError, match="Same-game parlays are disabled"):
        BOT.build_safe(legs, 1.5, 3, -1.0, 0.0, same_game=True)


@pytest.mark.parametrize("flag", ["--same-game", "--same"])            # argparse also accepts the abbreviation
def test_legacy_cli_exits_before_any_call(flag, tmp_path):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}              # no API key, no webhook
    r = subprocess.run([sys.executable, str(ROOT / "nfl_parlay_bot.py"), flag, "--from-file", str(tmp_path / "none.json"),
                        "--webhook", "http://127.0.0.1:9/never"], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert r.returncode != 0 and "Same-game parlays are disabled" in r.stderr
    assert not (tmp_path / "reports").exists()


def workflow_guard() -> str:
    """The guard step's shell script, read as plain text (CI installs no YAML parser)."""
    lines = (ROOT / ".github/workflows/nfl-bot.yml").read_text().splitlines()
    live = [l for l in lines if not l.lstrip().startswith("#")]
    names = [l.split("name:", 1)[1].strip() for l in live if l.lstrip().startswith("- name:")]
    assert names.index("Refuse same-game parlays and Discord posting") < names.index("Find parlays (log only; Discord disabled)")
    assert not any(l.strip().startswith("schedule:") for l in live)                  # manual only
    desc = next(l for l in live if "description:" in l and "Extra options" in l)
    assert "--same-game" not in desc
    i = next(k for k, l in enumerate(lines) if l.strip() == "- name: Refuse same-game parlays and Discord posting")
    j = next(k for k in range(i, len(lines)) if lines[k].strip() == "run: |")
    ind = len(lines[j]) - len(lines[j].lstrip())
    body = []
    for l in lines[j + 1:]:
        if l.strip() and len(l) - len(l.lstrip()) <= ind:
            break
        body.append(l)
    return "\n".join(body)


@pytest.mark.parametrize("extra,ok", [("--same-game", False), ("--game Bills --SAME-GAME", False), ("--same", False),
                                      ("--game Bills", True), ("", True), ("--max-legs 2", True)])
def test_workflow_refuses_same_game_before_running(extra, ok):
    r = subprocess.run(["bash", "-c", workflow_guard()], env={"PATH": "/usr/bin:/bin", "EXTRA": extra},
                       capture_output=True, text=True)
    assert (r.returncode == 0) == ok


# --------------------------------------------------------------------- 3. closing-price window from config --

GAME = pd.DataFrame([{"game_id": "g1", "kickoff": pd.Timestamp("2026-11-22T18:00:00Z"), "home_team": "BAL",
                      "away_team": "LAC", "home_score": 24, "away_score": 21, "margin": 3, "total_pts": 45,
                      "played": True}])
LEG = {"game_id": "g1", "event_id": "e1", "market": "moneyline", "selection": "home", "player": "", "point": None,
       "price_american": 110, "label": "BAL ML", "final_prob": 0.5, "model_push": 0.0}


def snaps(minutes_before):
    t = (pd.Timestamp("2026-11-22T18:00:00Z") - pd.Timedelta(minutes=minutes_before)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [{"source": "test", "is_demo": 0, "event_id": "e1", "game_id": "g1", "commence_time": "2026-11-22T18:00:00Z",
             "home_team": "BAL", "away_team": "LAC", "book": "fanduel", "market": "moneyline", "outcome": "home",
             "player": "", "point": None, "price_american": 100, "price_decimal": 2.0, "published_at": t,
             "ingested_at": t, "provider_fetched_at": t, "size_available": None}]


def test_closing_price_uses_the_window_it_is_given():
    s = pd.DataFrame(snaps(40))
    assert paper.closing_price(s, LEG, "fanduel", GAME, 45) == 100
    assert paper.closing_price(s, LEG, "fanduel", GAME, 30) is None     # the old hard-coded window missed it


def test_closing_price_has_no_silent_default():
    with pytest.raises(TypeError):
        paper.closing_price(pd.DataFrame(snaps(40)), LEG, "fanduel", GAME)
    for bad in (0, -5, None):
        with pytest.raises(ValueError):
            paper.closing_price(pd.DataFrame(snaps(40)), LEG, "fanduel", GAME, bad)


def settle_once(tmp_path, window):
    store = Store(str(tmp_path / f"w{window}.sqlite"))
    store.insert_snapshots(snaps(40))
    store.insert("paper_bets", {"run_id": "t", "created_at": "2026-11-22T15:00:00Z", "model_version": "t", "is_demo": 0,
                                "kind": "single", "game_id": "g1", "commence_time": "2026-11-22T18:00:00Z",
                                "description": "BAL ML", "legs": json.dumps([LEG]), "book": "fanduel",
                                "price_american": 110, "stake": 10})
    assert paper.settle(store, {"games": GAME}, pd.Timestamp("2026-11-23T12:00:00Z"), window)["settled"] == 1
    return store.df("SELECT closing_price_american FROM paper_bets").iloc[0, 0]


def test_settle_records_clv_with_the_configured_window(tmp_path):
    assert load_config()["paper"]["close_window_minutes"] == 45
    assert settle_once(tmp_path, 45) == 100
    assert pd.isna(settle_once(tmp_path, 30))


def test_cli_settle_passes_the_config_window(monkeypatch):
    from nflbet import cli
    seen = {}
    monkeypatch.setattr(cli, "_data", lambda *a, **k: {"games": GAME})
    monkeypatch.setattr(paper, "settle", lambda store, d, now, window: seen.setdefault("w", window) and {})
    cfg = load_config()
    cfg["paper"]["close_window_minutes"] = 52
    cli.cmd_settle(type("A", (), {"offline": True})(), cfg, None)
    assert seen["w"] == 52


# ----------------------------------------------------------------------- 4. game-clustered bootstrap --

def ledger(tmp_path, bets):
    store = Store(str(tmp_path / "ledger.sqlite"))
    for gid, kick, res in bets:
        store.insert("paper_bets", {"run_id": "t", "created_at": "2026-11-22T15:00:00Z", "model_version": "t",
                                    "is_demo": 0, "kind": "single", "game_id": gid, "commence_time": kick,
                                    "description": "x", "legs": json.dumps([{**LEG, "game_id": gid,
                                                                             "market": "player_receptions"}]),
                                    "book": "fanduel", "price_american": 100, "stake": 1, "status": "settled",
                                    "result": res, "profit": 1.0 if res == "win" else -1.0})
    return store


def test_cluster_is_the_game_with_fallbacks():
    b = pd.DataFrame([
        {"game_id": "g1", "legs": "[]", "commence_time": "2026-11-22T18:00:00Z"},
        {"game_id": "g1", "legs": "[]", "commence_time": "2026-11-22T18:00:00Z"},
        {"game_id": "g2", "legs": "[]", "commence_time": "2026-11-22T18:00:00Z"},           # same date, other game
        {"game_id": None, "legs": json.dumps([{"game_id": "g3"}]), "commence_time": "2026-11-22T21:00:00Z"},
        {"game_id": "", "legs": json.dumps([{"event_id": "e9"}]), "commence_time": "2026-11-22T21:00:00Z"},
        {"game_id": None, "legs": "not json", "commence_time": "2026-11-23T01:00:00Z"}])
    assert list(paper.game_cluster(b)) == ["g:g1", "g:g1", "g:g2", "g:g3", "e:e9", "d:2026-11-23"]


def test_one_sunday_slate_is_many_clusters_not_one(tmp_path):
    """10 games on one date, 4 bets each. By date this was ONE cluster: P(ROI <= 0) came out as exactly 0."""
    wins = [4, 3, 3, 2, 2, 1, 4, 0, 3, 2]                               # 24-16: winning, but some games lose
    bets = [(f"g{i}", "2026-11-22T18:00:00Z", "win" if j < w else "loss") for i, w in enumerate(wins) for j in range(4)]
    fe = paper.forward_evidence(ledger(tmp_path, bets), bootstrap_reps=2000)["player_receptions"]
    assert fe["clusters"] == 10 and fe["bets"] == 40
    assert 0 < fe["p_roi_le_0"] < 1 and fe["roi_lo"] < fe["roi"] < fe["roi_hi"]
    by_date = pd.DataFrame({"profit": [1.0 if r == "win" else -1.0 for *_, r in bets], "stake": 1.0,
                            "cluster": "2026-11-22"})
    old = cluster_bootstrap_roi(by_date, 2000)
    assert old["clusters"] == 1 and np.isnan(old["p_roi_le_0"])      # degenerate: no longer a false 0


def test_single_cluster_bootstrap_cannot_pass_the_forward_gate(tmp_path):
    fe = paper.forward_evidence(ledger(tmp_path, [("g1", "2026-11-22T18:00:00Z", "win")] * 250))["player_receptions"]
    assert fe["bets"] == 250 and fe["clusters"] == 1 and np.isnan(fe["p_roi_le_0"])
    from nflbet.decision.engine import forward_ok
    assert not forward_ok({**fe, "games": 99}, load_config()["decision"])   # NaN evidence fails even with games


def test_breakdown_uses_game_clusters(tmp_path):
    bets = [(f"g{i}", "2026-11-22T18:00:00Z", "win" if i % 2 else "loss") for i in range(6)]
    df = paper.paper_breakdown(ledger(tmp_path, bets), bootstrap_reps=500, min_bets=1)
    assert 0 < df.iloc[0]["p_losing"] < 1


# --------------------------------------------------------------------------- 5. version retirement --

def test_repository_versions_retire_r5_and_freeze_r6():
    v = json.loads((ROOT / "nflbet/frozen_versions.json").read_text())
    r5c, r5x = v["champion:props-v1-raw-r5"], v["challenger:props-v1-temp-e005v1-r5"]
    assert (r5c["fingerprint"], r5x["fingerprint"]) == ("dd7ec8b88d3eb41d", "9a08b618d3b66424")   # history unchanged
    assert r5c["freeze"] == r5x["freeze"] == "2026-11-19T19:55:00Z" and r5c["retired"] and r5x["retired"]
    r6c, r6x = v["champion:props-v1-raw-r6"], v["challenger:props-v1-temp-e005v1-r6"]
    assert r6c["role"] == "champion" and r6x["role"] == "challenger"
    assert r6c["retired"] and r6x["retired"] and r6c["fingerprint"] == "c09953e4ac79a887"   # R7 retired r6, history kept
    assert r6c["temp_a"] is None and r6x["temp_a"] == r5x["temp_a"]                           # same model inputs
    assert pd.Timestamp(r6c["freeze"]) > pd.Timestamp(r5c["freeze"])
    assert sum(s["role"] == "champion" and not s.get("retired") for s in v.values()) == 1
    assert not v["champion:props-v1-raw-r7"].get("retired")                                  # the single active champion


def test_retired_version_does_not_log_but_its_history_still_counts(tmp_path, monkeypatch):
    @__import__("dataclasses").dataclass
    class Params:
        nb_k: dict
    cfg, arts, params = load_config(), {"props": {"x": 1}}, Params({"targets": 3.0})
    old = {"role": "champion", "temp_a": None, "freeze": "2026-11-19T19:30:00Z", "fingerprint": "0123456789abcdef",
           "retired": "superseded"}
    new = {"role": "champion", "temp_a": None, "freeze": "2026-11-23T20:00:00Z"}
    new["fingerprint"] = PL.fingerprint(cfg, arts, params, new)
    vf = tmp_path / "v.json"
    vf.write_text(json.dumps({"old": old, "new": new}))
    monkeypatch.setattr(PL, "VERSIONS_FILE", vf)
    ok, bad = PL.live_versions(cfg, arts, params)
    assert ok == {"new": new["fingerprint"]} and bad == []           # retired: silent, never logged
    assert PL.fingerprint(cfg, arts, params, {**new, "retired": "x"}) == new["fingerprint"]
    row = {"version": "old", "fingerprint": "0123456789abcdef", "odds_seen_at": "2026-11-19T22:00:00Z",
           "kickoff": "2026-11-20T01:15:00Z", "created_at": "2026-11-19T22:05:00Z", "odds_age_min": 5,
           "analysts_checked": "True", "event_id": "e", "market": "player_receptions", "player": "p", "side": "over",
           "point": 1.5}
    kept = PL.prospective(pd.DataFrame([row]))
    assert len(kept) == 1 and kept.iloc[0]["evidence_now"] == "clean"


# ------------------------------------------------------------------- review round 1 regressions --

def test_price_gap_at_a_point_the_engine_did_not_price_is_still_blocked():
    """FanDuel's 1.5 line carries a player-level blocker; DraftKings alone posts 2.5. No exact candidate exists."""
    cfg, g = load_config(), gate(clean_rows())
    off = gap_offers()
    off["point"] = 2.5
    off.loc[off["book"] == "fanduel", "book"] = "draftkings"
    for reason in ["INJURY/ROLE: teammate(s) out, role may change: X (WR Out)", "INJURY: listed Out",
                   "DATA: only 2 recent games"]:
        c = blocked(cand("KeAndre Lambert-Smith", 0.5, 0.5, point=1.5), reason)
        flags, passed = RD.gap_bets(off, cfg, NOW, g, ["LAC", "BAL"], EV, GID, [c])
        assert flags == [] and passed == [(passed[0][0], f"engine blocker (player): {reason}")]
    clean = cand("KeAndre Lambert-Smith", 0.5, 0.5, point=1.5)
    flags, _ = RD.gap_bets(off, cfg, NOW, g, ["LAC", "BAL"], EV, GID, [clean])
    assert [f.point for f in flags] == [2.5]                             # the check only removes blocked players
    stale = blocked(cand("KeAndre Lambert-Smith", 0.5, 0.5, point=1.5), "STALE: price is 60 min old (max 45)")
    flags, _ = RD.gap_bets(off, cfg, NOW, g, ["LAC", "BAL"], EV, GID, [stale])
    assert len(flags) == 1                                               # staleness is per price; find() checks its own


def test_price_gap_for_a_player_the_engine_never_saw_fails_closed():
    flags, passed = RD.gap_bets(gap_offers(), load_config(), NOW, gate(clean_rows()), ["LAC", "BAL"], EV, GID,
                                [cand("Quentin Johnston", 0.5, 0.5)])
    assert flags == [] and passed[0][1] == "no engine candidate for this player: injury/role not checked"


def test_game_level_injury_blocks_every_game_line_of_the_event():
    ing = (NOW - pd.Timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []
    for b, h, a in (("betmgm", -110, -110), ("bovada", -112, -108), ("williamhill_us", -110, -110)):
        rows += [(b, "home", -3.5, h), (b, "away", 3.5, a)]
    rows += [("draftkings", "home", -3.5, 115)]
    off = pd.DataFrame([{"event_id": EV, "game_id": GID, "commence_time": KICK, "home_team": "BAL", "away_team": "LAC",
                         "book": b, "market": "spread", "outcome": s, "player": "", "point": pt, "price_american": pr,
                         "ingested_at": ing, "provider_fetched_at": ing, "is_demo": 0} for b, s, pt, pr in rows])
    cfg, g = load_config(), gate(clean_rows())
    flags, passed = RD.gap_bets(off, cfg, NOW, g, ["LAC", "BAL"], EV, GID, [])
    assert flags == [] and passed[0][1] == BK.NO_GAME                                      # fail closed
    ml_only = Candidate(game_id=GID, event_id=EV, commence_time=KICK, matchup="LAC @ BAL", market="moneyline",
                        selection="home", label="BAL ML", player="", point=None, book="fanduel", price_american=-200,
                        price_published_at=None, price_ingested_at=NOW.isoformat(), is_demo=False)
    flags, passed = RD.gap_bets(off, cfg, NOW, g, ["LAC", "BAL"], EV, GID, [ml_only])
    assert flags == [] and passed[0][1] == BK.NO_GAME                  # a moneyline candidate does not validate a spread
    ok_game = Candidate(game_id=GID, event_id=EV, commence_time=KICK, matchup="LAC @ BAL", market="spread",
                        selection="home", label="BAL -4.5", player="", point=-4.5, book="fanduel", price_american=-110,
                        price_published_at=None, price_ingested_at=NOW.isoformat(), is_demo=False)
    flags, _ = RD.gap_bets(off, cfg, NOW, g, ["LAC", "BAL"], EV, GID, [ok_game])
    assert len(flags) == 1                                               # validated clean game: the price-gap is shown
    qb = Candidate(game_id=GID, event_id=EV, commence_time=KICK, matchup="LAC @ BAL", market="spread",
                   selection="home", label="BAL -4.5", player="", point=-4.5, book="fanduel", price_american=100,
                   price_published_at=None, price_ingested_at=NOW.isoformat(), is_demo=False,
                   reasons=["INJURY: BAL QB Out: team model cannot price a QB change"])
    flags, passed = RD.gap_bets(off, cfg, NOW, g, ["LAC", "BAL"], EV, GID, [qb])
    assert flags == [] and passed[0][1].startswith("engine blocker (game): INJURY")


def test_breakdown_flags_a_single_game_group_and_prints_na(tmp_path):
    df = paper.paper_breakdown(ledger(tmp_path, [("g1", "2026-11-22T18:00:00Z", "loss")] * 25), bootstrap_reps=200)
    assert df.iloc[0]["flag"].startswith("too few games to assess")
    assert "P(losing) n/a" in paper.breakdown_text(df)


def test_retired_champion_is_not_a_champion(tmp_path, monkeypatch):
    vf = tmp_path / "v.json"
    vf.write_text(json.dumps({"old": {"role": "champion", "retired": "x"}, "new": {"role": "champion"}}))
    monkeypatch.setattr(PL, "VERSIONS_FILE", vf)
    row = {"version": "old", "qualifies": True, "evidence": "clean", "player": "P", "side": "over", "point": 1.5,
           "market": "player_receptions", "best_book": "fanduel", "best_price": 100, "model_ev": 0.1,
           "market_ev": -0.02, "sources": "A"}
    assert PL.qualifying_lines([row])[1] == "  none"
    assert "P over 1.5" in PL.qualifying_lines([{**row, "version": "new"}])[1]


# ---------------------------------------------------- decision 1: forward evidence needs 200 bets AND 50 games --

from nflbet.decision.engine import forward_ok   # noqa: E402

DC = load_config()["decision"]


@pytest.mark.parametrize("fe,ok", [
    ({"bets": 250, "games": 60, "p_roi_le_0": 0.05}, True),
    ({"bets": 200, "games": 50, "p_roi_le_0": 0.0999}, True),             # exactly at both minimums
    ({"bets": 199, "games": 60, "p_roi_le_0": 0.01}, False),              # too few bets
    ({"bets": 400, "games": 49, "p_roi_le_0": 0.01}, False),              # too few games
    ({"bets": 400, "games": 80, "p_roi_le_0": 0.10}, False),              # sample size alone never qualifies
    ({"bets": 400, "games": 80, "p_roi_le_0": 0.60}, False),              # losing strategy with a big sample
    ({"bets": 400, "games": 80, "p_roi_le_0": float("nan")}, False),      # no valid bootstrap
    ({"bets": 400, "games": 80}, False),                                  # missing evidence
    ({"bets": 400, "p_roi_le_0": 0.01}, False),                           # games not counted -> fail
    ({}, False)])
def test_forward_gate_requires_bets_games_and_evidence(fe, ok):
    assert DC["prop_forward_min_bets"] == 200 and DC["prop_forward_min_games"] == 50
    assert DC["prop_forward_max_p_loss"] == 0.10                         # existing statistical rule unchanged
    assert forward_ok(fe, DC) is ok


def test_forward_gate_defaults_fail_closed_without_config():
    assert not forward_ok({"bets": 400, "games": 49, "p_roi_le_0": 0.01}, {})
    assert forward_ok({"bets": 400, "games": 50, "p_roi_le_0": 0.01}, {})


def test_forward_evidence_counts_distinct_games_not_dates(tmp_path):
    wins = [1, 1, 0, 1, 0]
    bets = [(f"2026_{i:02d}_AAA_BBB", "2026-11-22T18:00:00Z", "win" if wins[(i + j) % 5] else "loss")
            for i in range(40) for j in range(6)]                         # 240 bets, 40 games, ONE date
    fe = paper.forward_evidence(ledger(tmp_path, bets))["player_receptions"]
    assert fe["bets"] == 240 and fe["games"] == 40 and fe["clusters"] == 40
    assert not forward_ok(fe, DC)                                         # 240 bets but only 40 games


def test_dated_only_bets_are_not_counted_as_games():
    c = paper.game_cluster(pd.DataFrame([
        {"game_id": "g1", "legs": "[]", "commence_time": "2026-11-22T18:00:00Z"},
        {"game_id": "g1", "legs": "[]", "commence_time": "2026-11-22T18:00:00Z"},
        {"game_id": None, "legs": json.dumps([{"event_id": "e2"}]), "commence_time": "2026-11-22T18:00:00Z"},
        {"game_id": None, "legs": "[]", "commence_time": "2026-11-22T21:00:00Z"},
        {"game_id": None, "legs": "[]", "commence_time": "2026-11-23T01:00:00Z"}]))
    assert paper.distinct_games(c) == 1                    # only g1: event-only and date-only bets never count


# ------------------------------------------------------- decision 2: Discord alerts obey the engine blockers --

from nflbet.decision import blockers as BK   # noqa: E402


def flag(event="e1", market="player_receptions", player="Tony Pollard", side="over", point=1.5):
    from nflbet.decision.market_gap import GapFlag
    return GapFlag(event_id=event, game_id="g1", commence_time=KICK, matchup="KC @ ATL", market=market,
                   selection=side, player=player, point=point, app="draftkings", app_name="DraftKings",
                   price_american=115, effective_implied=0.46, fair_prob=0.5, fair_books=3, edge_pp=0.04,
                   price_seen_at=KICK, label=f"{player or market} {side} {point}")


def gc(event="e1", market="player_receptions", player="Tony Pollard", side="over", point=1.5, reasons=()):
    c = Candidate(game_id="g1", event_id=event, commence_time=KICK, matchup="KC @ ATL", market=market,
                  selection=side, label="x", player=player, point=point, book="fanduel", price_american=-110,
                  price_published_at=None, price_ingested_at=KICK, is_demo=False)
    c.reasons = list(reasons)
    return c


def test_screen_flags_fail_closed_across_events():
    flags = [flag(), flag(player="Other Guy"), flag(event="e2"), flag(market="spread", player="", side="home", point=-3.5),
             flag(event="e3", market="spread", player="", side="home", point=-3.5)]
    cands = [gc(reasons=["INJURY/ROLE: role change"]), gc(player="Other Guy", point=2.5),
             gc(market="spread", player="", side="home", point=-3.0), gc(event="e2", player="Someone Else"),
             gc(event="e3", market="moneyline", player="", side="home", point=None)]
    ok, rej = BK.screen_flags(flags, cands)
    why = {(f.event_id, f.player, f.market): r for f, r in rej}
    assert [(f.event_id, f.player) for f in ok] == [("e1", "Other Guy"), ("e1", "")]     # clean player, validated game
    assert why[("e1", "Tony Pollard", "player_receptions")] == "engine blocker: INJURY/ROLE: role change"
    assert why[("e2", "Tony Pollard", "player_receptions")] == BK.NO_PLAYER
    assert why[("e3", "", "spread")] == BK.NO_GAME
    stale_side = gc(market="spread", player="", side="home", point=-3.0, reasons=["STALE: price is 60 min old (max 45)"])
    ok2, rej2 = BK.screen_flags([flag(market="spread", player="", side="home", point=-3.5)], [stale_side])
    assert ok2 == [] and rej2[0][1] == "engine blocker (game line): STALE: price is 60 min old (max 45)"
    assert all("REJECTED" in l and ":" in l for l in BK.diagnostic_lines(rej))


@pytest.mark.parametrize("reason", HARD)
def test_model_pick_with_any_blocker_is_never_posted(reason):
    from nflbet.cli import summary_lines
    c = gc(reasons=[reason])
    c.status, c.conservative_ev, c.ev, c.final_prob, c.market_prob, c.min_american = "watchlist", 0.01, 0.03, .55, .5, -115
    c.commence_time = "2099-01-01T00:00:00Z"
    lines, n = summary_lines([c], {"pass": 0}, pd.Timestamp("2026-11-22T00:00:00Z"))
    assert n == 0 and "Nothing to take right now." in lines


class FakeEngine:
    """Stands in for the model: the test decides the candidates and their reasons."""
    cands = []

    def __init__(self, cfg, d, arts, now, forward=None):
        self.model_version, self.game_threshold, self.supported_props = "fake", None, set()

    def run(self, offers):
        return list(FakeEngine.cands)


def test_slate_posts_only_engine_validated_market_gap_alerts(cfg, monkeypatch, capsys):
    """End to end through cmd_slate: a blocked player and an unknown player never reach Discord or the paper
    ledger; their rejections are in the run log with the reason."""
    import nfl_parlay_bot
    from nflbet import cli
    from nflbet.decision import engine as E
    now = pd.Timestamp("2026-11-15T17:00:00Z")
    ing = (now - pd.Timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    kick = "2026-11-15T18:00:00Z"
    rows = []
    for player in ("Tony Pollard", "Clean Guy", "Ghost Guy"):
        for b, o, u in (("betmgm", -110, -110), ("bovada", -112, -108), ("williamhill_us", -110, -110)):
            rows += [(b, "over", o, player), (b, "under", u, player)]
        rows.append(("draftkings", "over", 115, player))
    store = Store(cfg["general"]["db_path"])
    store.insert_snapshots([{"source": "test", "is_demo": 0, "event_id": "e1", "game_id": "g1", "commence_time": kick,
                             "home_team": "ATL", "away_team": "KC", "book": b, "market": "player_receptions",
                             "outcome": s, "player": p, "point": 1.5, "price_american": pr,
                             "price_decimal": O_dec(pr), "published_at": ing, "ingested_at": ing,
                             "provider_fetched_at": ing, "size_available": None} for b, s, pr, p in rows])
    games = pd.DataFrame([{"game_id": "g1", "season": 2026, "week": 11, "home_team": "ATL", "away_team": "KC",
                           "kickoff": pd.Timestamp(kick), "played": False}])
    FakeEngine.cands = [gc(player="Tony Pollard", reasons=["INJURY/ROLE: teammate(s) out, role may change: X (WR Out)"]),
                        gc(player="Clean Guy")]
    for c in FakeEngine.cands:
        c.commence_time, c.status = kick, "pass"
    sent = []
    monkeypatch.setattr(cli, "_data", lambda *a, **k: {"games": games})
    monkeypatch.setattr(E, "Engine", FakeEngine)
    monkeypatch.setattr(nfl_parlay_bot, "send_webhook", lambda url, text: sent.append(text))
    cfg["lineup_gate"]["enabled"] = False                                  # isolate the engine screen
    args = type("A", (), dict(now=str(now), offline=True, hours=30, include_demo=False, demo_only=False,
                              verbose=False, webhook="http://hook", only_if_picks=False))()
    cli.cmd_slate(args, cfg, store)
    out = capsys.readouterr().out
    assert len(sent) == 1 and "Clean Guy" in sent[0]
    assert "Tony Pollard" not in sent[0] and "Ghost Guy" not in sent[0]
    assert "ENGINE BLOCKERS: 2 market-gap flag(s) rejected" in out
    assert "Tony Pollard" in out and "engine blocker: INJURY/ROLE: teammate(s) out" in out
    assert "Ghost Guy" in out and BK.NO_PLAYER in out
    legs = [json.loads(x)[0]["player"] for x in
            store.df("SELECT legs FROM paper_bets WHERE notes LIKE 'strategy:market-gap%'")["legs"]]
    assert legs == ["Clean Guy"]


def O_dec(pr):
    from nflbet import odds as O
    return O.american_to_decimal(pr)


@pytest.mark.parametrize("wf", ["nfl-bot.yml", "fair-prices.yml", "first-td.yml"])
def test_legacy_betting_workflows_cannot_post_to_discord(wf):
    live = [l for l in (ROOT / ".github/workflows" / wf).read_text().splitlines() if not l.lstrip().startswith("#")]
    text = "\n".join(live)
    assert "--webhook" not in text and "DISCORD_WEBHOOK" not in text and "schedule:" not in text


@pytest.mark.parametrize("extra", ["--webhook https://discord.com/api/webhooks/1/x", "--web http://x", "--HOOK y",
                                   "--w http://x", "--we http://x", "--game Bills --w=http://x", "-w x"])
def test_workflow_refuses_a_webhook_in_extra_options(extra):
    r = subprocess.run(["bash", "-c", workflow_guard()], env={"PATH": "/usr/bin:/bin", "EXTRA": extra},
                       capture_output=True, text=True)
    assert r.returncode != 0 and "Discord posting is disabled" in r.stdout


@pytest.mark.parametrize("flag_", ["--webhook", "--webh", "--we", "--w"])
def test_legacy_bot_refuses_any_webhook_form_in_the_workflow(flag_, tmp_path):
    """Even if a form of --webhook got past the workflow guard, the script exits before any call or post."""
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "NFLBET_NO_LEGACY_DISCORD": "1"}
    r = subprocess.run([sys.executable, str(ROOT / "nfl_parlay_bot.py"), flag_, "http://127.0.0.1:9/never",
                        "--from-file", str(tmp_path / "none.json")], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert r.returncode != 0 and "Discord posting is disabled" in r.stderr
    assert not (tmp_path / "reports").exists()
    wf = (ROOT / ".github/workflows/nfl-bot.yml").read_text()
    assert 'NFLBET_NO_LEGACY_DISCORD: "1"' in wf
