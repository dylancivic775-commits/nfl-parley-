"""PROSPECTIVE-1: hash chain, tamper detection, kickoff refusal, settle immutability, freshness snapshot, isolation.
Synthetic data only; no network (the downloader is mocked) and no files under data/."""
import ast
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nflbet.research_prospective import core, power, settle as S, store

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "nflbet" / "research_prospective"
NOW = datetime(2026, 11, 27, 18, 0, tzinfo=timezone.utc)


def _imports(path):
    out = []
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Import):
            out += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            out.append(("." * n.level) + (n.module or ""))
            out += [(n.module or "") + "." + a.name for a in n.names]
    return out


def _rec(i, kick="2026-11-29T18:00:00+00:00", created="2026-11-27T18:00:00+00:00", pid="p1", kind="stat_dist"):
    return {"kind": kind, "market": "WR/TE rec yds", "created_at": created, "run_id": "r",
            "game": {"game_id": f"2026_12_A{i}_B{i}", "season": 2026, "week": 12, "kickoff_utc": kick},
            "player": {"player_id": pid, "team": "A"}, "outputs": {"p": 0.1 * i},
            "qualification": {"blocked": False}}


# ------------------------------------------------------------ isolation
def test_production_never_imports_research_prospective():
    files = [f for f in (ROOT / "nflbet").rglob("*.py") if "research_prospective" not in f.parts]
    files += list(ROOT.glob("*.py")) + list((ROOT / "dashboard").rglob("*.py")) + list((ROOT / "scripts").glob("*.py"))
    assert files
    for f in files:
        assert not any("research_prospective" in n for n in _imports(f)), f


def test_prospective_allowlist_no_network_gates_failed_sim_or_production():
    for f in PKG.glob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert not any(w in text for w in ("requests", "urllib", "socket", "http.client", "THE_ODDS_API_KEY",
                                           "frozen_versions", "DISCORD", "rundown", "moneyline"))
        for n in _imports(f):
            if n.startswith("nflbet") and n != "nflbet.research_data":   # its names are checked as ...data.<name>
                assert n.startswith(("nflbet.research_data.fetch", "nflbet.research_data.registry",
                                     "nflbet.research_models", "nflbet.research_td",
                                     "nflbet.research_prospective")), (f, n)
            assert "sgp_track" not in n and "research_sim" not in n and "nflbet.sim" not in n, (f, n)


# ------------------------------------------------------------ chain
def test_chain_verify_and_append_only(tmp_path):
    p = tmp_path / "predictions.jsonl"
    store.append(p, [_rec(1), _rec(2)])
    store.append(p, [_rec(3)])
    r = store.verify(p)
    assert r["n"] == 3
    recs = store.read(p)
    assert recs[0]["prev_hash"] == store.GENESIS and recs[1]["prev_hash"] == recs[0]["hash"]
    first_bytes = p.read_bytes()
    store.append(p, [_rec(4)])
    assert p.read_bytes().startswith(first_bytes)          # earlier lines are byte-identical after another append


def test_tamper_detection_modify_delete_insert_reorder(tmp_path):
    p = tmp_path / "predictions.jsonl"
    store.append(p, [_rec(1), _rec(2), _rec(3)])
    good = p.read_text().splitlines()
    # modify a field without fixing the hash
    d = json.loads(good[0]); d["outputs"]["p"] = 0.99
    p.write_text("\n".join([store.canon(d)] + good[1:]) + "\n")
    with pytest.raises(store.ChainError, match="hash mismatch"):
        store.verify(p)
    # modify AND recompute that line's hash: the next line's prev_hash link breaks
    d["hash"] = store.rec_hash(d)
    p.write_text("\n".join([store.canon(d)] + good[1:]) + "\n")
    with pytest.raises(store.ChainError, match="prev_hash"):
        store.verify(p)
    # delete a middle line
    p.write_text("\n".join([good[0], good[2]]) + "\n")
    with pytest.raises(store.ChainError):
        store.verify(p)
    # reorder
    p.write_text("\n".join([good[1], good[0], good[2]]) + "\n")
    with pytest.raises(store.ChainError):
        store.verify(p)
    # a broken chain refuses further appends
    p.write_text("\n".join([good[0], good[2]]) + "\n")
    with pytest.raises(store.ChainError):
        store.append(p, [_rec(9)])


def test_truncation_caught_by_manifest(tmp_path):
    p = tmp_path / "predictions.jsonl"
    w = store.append(p, [_rec(1), _rec(2), _rec(3)])
    md = tmp_path / "manifests"; md.mkdir()
    (md / "r.json").write_text(json.dumps({"store": "predictions.jsonl", "n_records": 3, "first_index": 0,
                                           "last_index": 2, "first_hash": w[0]["hash"], "last_hash": w[-1]["hash"]}))
    assert store.verify(p, md)["n"] == 3
    p.write_text("\n".join(p.read_text().splitlines()[:2]) + "\n")      # chain itself still valid
    assert store.verify(p)["n"] == 2
    with pytest.raises(store.ChainError, match="manifest"):
        store.verify(p, md)


def test_refuses_game_at_or_after_kickoff_and_writes_nothing(tmp_path):
    p = tmp_path / "predictions.jsonl"
    store.append(p, [_rec(1)])
    before = p.read_bytes()
    for kick in ("2026-11-27T18:00:00+00:00", "2026-11-27T17:59:59+00:00"):
        with pytest.raises(store.KickoffError):
            store.append(p, [_rec(2), _rec(3, kick=kick)])
    assert p.read_bytes() == before                                     # batch is all-or-nothing


def test_kickoff_eastern_to_utc_and_upcoming_is_strict():
    assert core.kickoff_utc("2026-11-29", "13:00") == datetime(2026, 11, 29, 18, 0, tzinfo=timezone.utc)
    assert core.kickoff_utc("2026-09-13", "13:00") == datetime(2026, 9, 13, 17, 0, tzinfo=timezone.utc)   # EDT
    s = pd.DataFrame({"game_id": ["g1", "g2"], "season": 2026, "week": 12, "game_type": "REG",
                      "gameday": ["2026-11-29", "2026-11-29"], "gametime": ["13:00", "16:25"]})
    up = core.upcoming_games(s, 2026, 12, datetime(2026, 11, 29, 18, 0, tzinfo=timezone.utc))
    assert list(up.game_id) == ["g2"]                                    # kickoff == as-of is not "after"


# ------------------------------------------------------------ settle
def _pred_file(tmp_path):
    p = tmp_path / "predictions.jsonl"
    r1 = _rec(1, pid="p1"); r1["game"]["game_id"] = "G1"; r1["game"]["week"] = 12; r1["player"]["team"] = "A"
    r2 = _rec(2, pid="p2", kind="td_anytime"); r2["game"]["game_id"] = "G1"; r2["market"] = None
    r3 = _rec(3, pid="p3"); r3["game"]["game_id"] = "G2"; r3["player"]["team"] = "C"
    store.append(p, [r1, r2, r3])
    return p


def _actuals():
    stats = pd.DataFrame({"player_id": ["p1"], "season": 2026, "week": 12, "season_type": "REG", "team": "A",
                          "passing_yards": 0.0, "receiving_yards": 77.0, "rushing_yards": 0.0})
    pl = pd.DataFrame({"game_id": ["G1"], "player_id": ["p2"], "td": [1.0], "pass_td": [0.0]})
    return stats, pl, {"G1"}


def test_settle_appends_outcomes_and_never_modifies_predictions(tmp_path):
    p = _pred_file(tmp_path); o = tmp_path / "outcomes.jsonl"
    before = p.read_bytes()
    sched = pd.DataFrame({"game_id": ["G1", "G2"], "home_score": [20.0, np.nan], "away_score": [10.0, np.nan]})
    after_kick = datetime(2026, 12, 1, tzinfo=timezone.utc)
    r = S.settle(p, o, after_kick, sched=sched, actuals=_actuals())
    assert r == {"settled": 2, "pending": 1}                            # G2 is not complete: left pending
    assert p.read_bytes() == before
    outs = store.read(o)
    preds = {x["hash"]: x for x in store.read(p)}
    assert all(x["prediction_hash"] in preds for x in outs)
    by = {x["player_id"]: x for x in outs}
    assert by["p1"]["actual"]["y"] == 77.0 and by["p2"]["actual"]["rush_rec_td"] == 1.0
    assert S.settle(p, o, after_kick, sched=sched, actuals=_actuals())["settled"] == 0   # idempotent
    assert p.read_bytes() == before and store.verify(o)["n"] == 2


def test_settle_does_not_settle_before_kickoff_or_on_broken_chain(tmp_path):
    p = _pred_file(tmp_path); o = tmp_path / "outcomes.jsonl"
    sched = pd.DataFrame({"game_id": ["G1", "G2"], "home_score": [20.0, 1.0], "away_score": [10.0, 1.0]})
    assert S.settle(p, o, datetime(2026, 11, 28, tzinfo=timezone.utc), sched=sched, actuals=_actuals()) == \
        {"settled": 0, "pending": 0}
    lines = p.read_text().splitlines(); p.write_text("\n".join(lines[1:]) + "\n")
    with pytest.raises(store.ChainError):
        S.settle(p, o, datetime(2026, 12, 1, tzinfo=timezone.utc), sched=sched, actuals=_actuals())


# ------------------------------------------------------------ freshness + failure recovery (mocked network)
def _raw(tmp_path):
    raw = tmp_path / "raw"
    (raw / "schedules").mkdir(parents=True); (raw / "player_stats").mkdir(); (raw / "injuries").mkdir()
    pd.DataFrame({"game_id": ["g1", "g2"], "season": 2026, "game_type": "REG", "week": [11, 12],
                  "gameday": ["2026-11-22", "2026-11-29"], "gametime": ["13:00", "13:00"], "home_team": "A",
                  "away_team": "B", "home_score": [20.0, np.nan], "away_score": [10.0, np.nan],
                  "spread_line": 3.0, "total_line": 44.0}).to_csv(raw / "schedules" / "schedules.csv", index=False)
    pd.DataFrame({"season_type": ["REG"], "week": [11]}).to_csv(raw / "player_stats" / "player_stats_2026.csv", index=False)
    pd.DataFrame({"week": [11, 12, 12], "report_status": ["Out", "", "Questionable"]}).to_csv(
        raw / "injuries" / "injuries_2026.csv", index=False)
    return raw


def test_freshness_snapshot_contents(tmp_path):
    raw = _raw(tmp_path)
    sched = core.load_schedule_full(raw)
    f = core.freshness_snapshot(raw, 2026, 12, sched, NOW, [{"dataset": "x", "status": "ok"}])
    assert f["latest_completed_week_schedule"] == 11 and f["latest_week_in_player_stats"] == 11
    assert f["files"]["schedules"]["sha256"] and f["files"]["schedules"]["mtime_utc"]
    assert f["files"]["pbp"]["missing"] is True                          # absent file is recorded, not invented
    assert f["injury_report"] == {**f["injury_report"], "has_publication_timestamp": False, "rows_target_week": 2}
    assert f["refresh"][0]["dataset"] == "x" and f["target_week_games"] == 1


def test_refresh_failure_is_recorded_not_fatal_and_uses_mock_network(tmp_path):
    calls = []

    def boom(url):
        calls.append(url); raise ConnectionError("offline (mock)")
    res = core.refresh(2026, opener=boom, data_root=tmp_path / "dr")
    assert calls and all(r["status"] == "error" for r in res)
    assert all("github.com/nflverse" in u for u in calls)                # free nflverse only


def test_predict_with_no_upcoming_games_writes_nothing(tmp_path):
    raw = _raw(tmp_path)
    m = core.run_predict(2026, 12, datetime(2026, 12, 1, tzinfo=timezone.utc), raw_root=raw, out_dir=tmp_path / "out",
                         do_refresh=True, opener=lambda u: (_ for _ in ()).throw(ConnectionError("mock")),
                         data_root=tmp_path / "dr")
    assert m["n_records"] == 0 and "skipped" in m and not (tmp_path / "out" / "predictions.jsonl").exists()
    assert m["freshness"]["refresh"] and m["freshness"]["files"]["schedules"]["sha256"]


# ------------------------------------------------------------ leakage / features
def _panel():
    rows = []
    for w in range(1, 11):
        for pid, team in (("w1", "A"), ("w2", "B")):
            rows.append(dict(player_id=pid, position="WR", season=2026, week=w, season_type="REG",
                             game_id=f"2026_{w:02d}_{team}", team=team, opponent_team="Z", attempts=0.0,
                             passing_yards=0.0, carries=0.0, rushing_yards=0.0, targets=6.0 + w % 3,
                             receiving_yards=40.0 + 5 * w))
    return pd.DataFrame(rows)


def test_target_rows_use_only_earlier_games_and_ignore_placeholder_outcome(tmp_path, monkeypatch):
    panel = _panel()
    inj = pd.DataFrame({"season": [], "week": [], "player_id": [], "report_status": []})
    up = pd.DataFrame({"game_id": ["2026_11_B_A"], "home_team": ["A"], "away_team": ["B"]})
    out = core.stat_rows(panel, inj, up, 2026, 11)["WR/TE rec yds"][1]
    assert set(out.player_id) == {"w1", "w2"}
    w1 = out[out.player_id == "w1"].iloc[0]
    assert w1.mu == pytest.approx(np.mean([40 + 5 * w for w in range(5, 11)]))     # weeks 5..10 only
    orig = core._placeholders

    def poisoned(*a, **k):
        d = orig(*a, **k); d["receiving_yards"] = 9999.0; d["targets"] = 99.0; return d
    monkeypatch.setattr(core, "_placeholders", poisoned)
    out2 = core.stat_rows(panel, inj, up, 2026, 11)["WR/TE rec yds"][1]
    assert out2[["mu", "vol_prior", "n6"]].equals(out[["mu", "vol_prior", "n6"]])
    assert "y" not in core.MD.feature_frame(out2).columns


def test_blocking_and_status_labels():
    q = core._qual(True, "Out")
    assert q["blocked"] and q["status"] == "research-only, not a production selection"
    assert not core._qual(False, "Questionable")["blocked"]
    assert core.BLOCKING == ("Out", "Doubtful")
    assert all(k in core.MODEL_STATUS for k in ("M1_trailing6", "e_quantile_reg", "research_td"))


def test_ladders_predeclared_and_power_reproduces_plan():
    assert core.LADDERS["QB pass yds"] == (150, 175, 200, 225, 250, 275, 300)
    assert core.QS == (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95)
    t = power.table()
    assert t["e_vs_M1"]["games_fixed_single_look"] == 211 and t["e_vs_M1"]["games_final_look_bonferroni"] == 300
    assert t["td_vs_B3"]["games_final_look_bonferroni"] == 1026


def test_model_fingerprint_changes_with_params():
    a = core.code_fingerprint([PKG / "store.py"], {"x": 1}); b = core.code_fingerprint([PKG / "store.py"], {"x": 2})
    assert a != b and a == core.code_fingerprint([PKG / "store.py"], {"x": 1})
