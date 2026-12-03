"""Tests for research/v2/predict.py.  No network, no paid calls: --no-refresh equivalents only (refresh() is never invoked)."""
import json, os
from datetime import datetime, timezone, timedelta
import numpy as np
import pandas as pd
import pytest

from v2 import predict as PR, paths as P, ledger as L

GAME = "2026_12_CAR_TB"
needs_data = pytest.mark.skipif(not (P.data_present() and os.path.exists(P.PLAYER_GAMES)), reason="local research data not present")


def fixture_games():
    rows = [("2026_13_KC_LA", "2026-12-03", "20:15", "KC", "LA"), ("2026_13_DET_ATL", "2026-12-06", "13:00", "DET", "ATL"), ("2026_13_CAR_MIN", "2026-12-06", "16:25", "CAR", "MIN"),
            ("2026_12_CAR_TB", "2026-11-30", "20:15", "CAR", "TB"), ("2026_14_TB_BAL", "2026-12-13", "13:00", "TB", "BAL"), ("2026_14_NO_CAR", "2026-12-13", "13:00", "NO", "CAR")]
    d = pd.DataFrame(rows, columns=["game_id", "gameday", "gametime", "away_team", "home_team"])
    d["season"] = 2026; d["week"] = d.game_id.str[5:7].astype(int); d["game_type"] = "REG"
    d["home_score"] = np.where(d.gameday < "2026-12-01", 20.0, np.nan); d["away_score"] = d.home_score
    return d


NOW = datetime(2026, 12, 3, 16, 0, tzinfo=timezone.utc)     # 11:00 ET on the day of KC@LA (20:15 ET)


def test_resolve_tonight_today_date():
    g = fixture_games()
    t = PR.resolve("tonight", g, NOW)
    assert [x["game_id"] for x in t] == ["2026_13_KC_LA"]
    assert t[0]["kickoff_et"].startswith("2026-12-03T20:15:00-05:00") and t[0]["kickoff_utc"] == "2026-12-04T01:15:00Z" and not t[0]["started"]
    assert [x["game_id"] for x in PR.resolve("today", g, NOW)] == ["2026_13_KC_LA"]
    assert [x["game_id"] for x in PR.resolve("2026-12-06", g, NOW)] == ["2026_13_DET_ATL", "2026_13_CAR_MIN"]
    assert PR.resolve("2026-12-01", g, NOW) == []


def test_resolve_team_and_matchup():
    g = fixture_games()
    assert PR.resolve("panthers", g, NOW)[0]["game_id"] == "2026_13_CAR_MIN"            # next upcoming CAR game
    assert PR.resolve("CAR", g, NOW)[0]["game_id"] == "2026_13_CAR_MIN"
    assert PR.resolve("chiefs", g, NOW)[0]["game_id"] == "2026_13_KC_LA"
    assert PR.resolve("KC at LA", g, NOW)[0]["game_id"] == "2026_13_KC_LA"
    assert PR.resolve("rams vs chiefs", g, NOW)[0]["game_id"] == "2026_13_KC_LA"
    assert PR.resolve("CAR@TB", g, NOW)[0]["game_id"] == "2026_12_CAR_TB"                # only meeting; already final
    assert PR.resolve("CAR@TB", g, NOW)[0]["final"]
    assert PR.resolve("nonsense words", g, NOW) == []
    late = datetime(2026, 12, 4, 3, 0, tzinfo=timezone.utc)
    assert PR.resolve("KC", g, late)[0]["started"] or PR.resolve("KC", g, late)[0]["game_id"] == "2026_13_KC_LA"


@needs_data
def test_analog_game_model_is_coherent():
    games = PR.load_games(); g = games[games.game_id == GAME].iloc[0]
    s = PR.analog_samples(games, g, 4000)
    assert len(s["home"]) == 4000 and s["n_train"] > 1000
    go = PR.game_outputs(s, g.away_team, g.home_team)
    assert abs(sum(go["win"].values()) - 1) < 1e-9
    ov = [r["p_over"] for r in go["total"]]; assert all(a >= b - 1e-12 for a, b in zip(ov, ov[1:]))       # alt totals monotone
    hc = [r["p_home_cover"] for r in go["spread"]]; assert all(a >= b - 1e-12 for a, b in zip(hc, hc[1:]))
    assert PR.analog_samples(games, g.copy().rename({"spread_line": "spread_line"}), 10, spread=float("nan")) is None


@needs_data
def test_record_ledger_refuses_after_kickoff(tmp_path):
    games = PR.load_games(); g = games[games.game_id == GAME].iloc[0]
    s = PR.analog_samples(games, g, 2000); go = PR.game_outputs(s, g.away_team, g.home_team); cons = PR.consensus_lines(g)
    ko = PR.ko_utc(g)
    r = PR.record_ledger(str(tmp_path / "l.jsonl"), g, go, cons, pd.DataFrame(), pd.DataFrame(), ko + timedelta(minutes=1))
    assert r["recorded"] == 0 and "kickoff lock" in r["refused"]
    r = PR.record_ledger(str(tmp_path / "l.jsonl"), g, go, cons, pd.DataFrame(), pd.DataFrame(), ko - timedelta(days=1))
    assert r["recorded"] == 6 and r["chain_ok"]
    r2 = PR.record_ledger(str(tmp_path / "l.jsonl"), g, go, cons, pd.DataFrame(), pd.DataFrame(), ko - timedelta(hours=5))
    assert r2["recorded"] == 0 and r2["skipped_duplicates"] == 6                           # predictions are never edited or duplicated


@pytest.fixture(scope="module")
def e2e(tmp_path_factory):
    if not (P.data_present() and os.path.exists(P.PLAYER_GAMES)):
        pytest.skip("local research data not present")
    tmp = tmp_path_factory.mktemp("pred"); led = str(tmp / "ledger.jsonl")
    games = PR.load_games(); g = games[games.game_id == GAME].iloc[0]
    now = PR.ko_utc(g) - timedelta(days=1)
    out, aud = PR.run(GAME, None, sims=2000, do_refresh=False, out_root=str(tmp / "out"), ledger_path=led, now=now)
    return dict(out=out, aud=aud, led=led, tmp=tmp)


@needs_data
def test_end_to_end_outputs(e2e):
    out = e2e["out"]
    for f in ("report.md", "projections.csv", "curves.csv", "game.json", "team_metrics.csv", "audit.json"):
        assert os.path.exists(os.path.join(out, f)), f
    rep = open(os.path.join(out, "report.md"), encoding="utf-8").read()
    for h in ("## 1. Executive summary", "## 2. Comprehensive matchup breakdown", "## 3. Player projections", "## 4. Ranked market analysis", "## 5. Strongest overall findings", "## 6. Risk analysis", "## 7. Research audit"):
        assert h in rep, h
    assert "NO demonstrated improvement" in rep and "Same-game parlays stay disabled" in rep
    aud = json.load(open(os.path.join(out, "audit.json")))
    assert aud["credits_consumed"] == 0 and aud["gateway_used"] is False and aud["sims"] == 2000 and aud["refresh"] == {"skipped": True}
    assert "data_max_weeks" in aud and aud["generated_utc"]
    assert os.path.basename(out) == "2026-11-30_CAR-at-TB"


@needs_data
def test_curves_monotone_and_projection_sanity(e2e):
    c = pd.read_csv(os.path.join(e2e["out"], "curves.csv")); p = pd.read_csv(os.path.join(e2e["out"], "projections.csv"))
    assert len(c) > 100 and len(p) > 10
    for _, grp in c.groupby(["gsis_id", "market"]):
        grp = grp.sort_values("line")
        assert (grp.p_compound.diff().dropna() <= 1e-12).all()
        assert (grp.p_champion.dropna().diff().dropna() <= 1e-12).all()
    assert (p.compound_p10 <= p.compound_median).all() and (p.compound_median <= p.compound_p90).all()
    assert set(p.team) == {"CAR", "TB"} and (p.games >= 4).all()


@needs_data
def test_ledger_and_review_settlement(e2e):
    led = e2e["led"]
    ok, bad = L.verify(led); assert ok, bad
    before = L.read(led); preds = [e for e in before if e["type"] == "prediction"]
    assert len(preds) > 100 and e2e["aud"]["ledger"]["recorded"] == len(preds)
    first_hash = before[0]["hash"]
    rep = PR.settle_and_review(led, game=GAME, out_dir=str(e2e["tmp"] / "rev"))
    assert rep["newly_settled"] > 0 and rep["scored_binary"] > 0
    o = rep["overall"]; assert 0 <= o["brier"] <= 1 and o["log_loss"] > 0
    assert "moneyline" in rep["by_market"] and rep["calibration"] and rep["projection_mae"]
    ok, bad = L.verify(led); assert ok, bad
    after = L.read(led)
    assert after[0]["hash"] == first_hash and after[: len(before)] == before            # past entries untouched; settlements only appended
    assert all(e["type"] == "settlement" for e in after[len(before):])
    rep2 = PR.settle_and_review(led, game=GAME, out_dir=str(e2e["tmp"] / "rev"))
    assert rep2["newly_settled"] == 0 and len(L.read(led)) == len(after)                  # idempotent
    assert os.path.exists(rep["written"])


def test_gateway_absent_not_configured_and_mocked(monkeypatch):
    calls = []
    def boom(*a, **k): raise AssertionError("real subprocess must never run in tests")
    monkeypatch.setattr(PR.subprocess, "run", boom)
    monkeypatch.setattr(PR, "gateway_detect", lambda: {"script_present": False, "env_present": {k: False for k in PR.GATEWAY_ENV}})
    r = PR.gateway_request("LA", runner=lambda a: calls.append(a))
    assert not r["requested"] and r["credits_consumed"] == 0 and "not present" in r["message"] and not calls
    monkeypatch.setattr(PR, "gateway_detect", lambda: {"script_present": True, "env_present": {"GATEWAY_REPO": True, "GATEWAY_DISPATCH_TOKEN": False, "MONEYLINE_DATA_KEY": True}})
    r = PR.gateway_request("LA", runner=lambda a: calls.append(a))
    assert not r["requested"] and "GATEWAY_DISPATCH_TOKEN" in r["message"] and not calls
    monkeypatch.setattr(PR, "gateway_detect", lambda: {"script_present": True, "env_present": {k: True for k in PR.GATEWAY_ENV}})
    r = PR.gateway_request("LA", runner=lambda a: (calls.append(a) or (0, "gateway NOT activated")))
    assert not r["requested"] and calls == [["status"]]
    calls.clear()
    def ok(a):
        calls.append(a)
        return (0, "gateway activated; access check ok") if a[0] == "status" else (0, "imported. credits used: 11\n")
    r = PR.gateway_request("LA", reason="near_kickoff_refresh", runner=ok)
    assert r["requested"] and r["credits_consumed"] == 11 and calls == [["status"], ["request", "--game", "LA", "--reason", "near_kickoff_refresh"]]
    r = PR.gateway_request("LA", runner=lambda a: (0, "ok access check ok activated") if a[0] == "status" else (2, "refused: policy cap"))
    assert r["requested"] and "refused" in r["message"]
