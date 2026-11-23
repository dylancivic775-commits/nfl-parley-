"""Phase 2.0 research evaluation framework: registry, pre-registration and holdout guard, metrics, predictors,
leakage, read-only data access, dataset builders, the CLV audit reconstruction, and isolation from production."""
import json
import re
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nflbet import odds as O
from nflbet.config import load_config
from nflbet.research import data_access as DA
from nflbet.research import datasets as DS
from nflbet.research import evaluate as EV
from nflbet.research import metrics as RM
from nflbet.research import predictors as PR
from nflbet.research import prereg as PG
from nflbet.research import registry as RG

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------------------------------- registry --

def test_registry_counts_each_variant_once_and_includes_prior_variants(tmp_path):
    reg = tmp_path / "v.jsonl"
    a = RG.record({"name": "x", "w": 0.1}, "run1", reg)
    assert a["new"] and a["total"] == 1 + RG.PRIOR_VARIANTS
    again = RG.record({"w": 0.1, "name": "x"}, "run2", reg)            # same spec, other key order
    assert not again["new"] and again["total"] == a["total"] and len(RG.entries(reg)) == 1
    b = RG.record({"name": "x", "w": 0.25}, "run2", reg)
    assert b["new"] and b["total"] == a["total"] + 1 and RG.verify(reg) == []


def test_registry_detects_tampering(tmp_path):
    reg = tmp_path / "v.jsonl"
    for w in (0.1, 0.2, 0.3):
        RG.record({"w": w}, "r", reg)
    lines = reg.read_text().splitlines()
    reg.write_text("\n".join([lines[0], lines[2]]) + "\n")              # delete a variant
    assert RG.verify(reg)
    with pytest.raises(RuntimeError, match="corrupted"):
        RG.record({"w": 0.4}, "r", reg)


# ----------------------------------------------------------------------- pre-registration + holdout guard --

def good_prereg(**kw):
    p = PG.template()
    p.update({"id": "PR-2026-001", "title": "t", "author": "a", "frozen_at": "2026-11-24T00:00:00Z",
              "hypothesis": "h", "change": "c", "variants": [{"name": "blend_w0.10", "spec": {"w": 0.1}}],
              "evaluation_period": {"start": "2026-11-26T00:00:00Z", "end": "2027-01-10T00:00:00Z"},
              "dataset": "d", "success_criteria": "s", "failure_criteria": "f", "multiple_testing": "m",
              "leakage_controls": "l", "decision_if_inconclusive": "keep champion"})
    p.update(kw)
    return p


def test_prereg_template_is_not_valid_until_filled_in():
    assert PG.validate(PG.template())
    assert PG.validate(good_prereg()) == []


@pytest.mark.parametrize("change,msg", [
    ({"frozen_at": "2026-11-27T00:00:00Z"}, "before evaluation_period.start"),
    ({"min_games": 20}, "min_games"),
    ({"min_lines": 100}, "min_lines"),
    ({"primary_metric": "roi"}, "ROI cannot be the primary metric"),
    ({"primary_metric": "accuracy"}, "primary_metric"),
    ({"baseline": "my gut"}, "baseline"),
    ({"frozen_at": "2026-11-24T00:00:00"}, "UTC"),
    ({"hypothesis": ""}, "missing field: hypothesis")])
def test_prereg_rejects_bad_registrations(change, msg):
    assert any(msg in e for e in PG.validate(good_prereg(**change)))


def binding(when="2026-11-24T01:00:00Z", unchanged=True):
    return {"committed_at": pd.Timestamp(when), "commit": "c" * 40, "blob": "b" * 40, "unchanged": unchanged}


def test_holdout_guard():
    start = pd.Timestamp("2026-11-26T18:00:00Z")
    impl = ["naive", "market", "model", "blend_w0.50", "blend_w0.10"]
    assert PG.holdout_allowed(None, start, impl, binding())
    assert PG.holdout_allowed(good_prereg(), start, impl, binding()) == []
    assert "no predictor implementation" in PG.holdout_allowed(good_prereg(), start, ["naive"], binding())[0]
    early = pd.Timestamp("2026-11-23T18:00:00Z")                        # data began before the freeze
    assert PG.holdout_allowed(good_prereg(), early, impl, binding())
    assert "not committed" in PG.holdout_allowed(good_prereg(), start, impl, None)[0]
    late = binding("2026-11-27T00:00:00Z")                              # frozen_at claims early, git says late
    assert "committed after" in PG.holdout_allowed(good_prereg(), start, impl, late)[0]
    assert "edited after" in PG.holdout_allowed(good_prereg(), start, impl, binding(unchanged=False))[0]
    assert "empty" in PG.holdout_allowed(good_prereg(), None, impl, binding())[0]


def synthetic_rows(n_games=6, per_game=10, seed=1, market=True, prices=True):
    rng = np.random.default_rng(seed)
    rows = []
    for g in range(n_games):
        for i in range(per_game):
            pm = rng.uniform(0.3, 0.7)
            y = float(rng.random() < pm)
            rows.append({"game_id": f"g{g}", "kickoff": pd.Timestamp("2026-11-01T18:00Z") + pd.Timedelta(days=g),
                         "market": "player_receptions" if i % 2 else "player_reception_yds", "player": f"p{i}",
                         "point": 3.5, "alternate": 0, "y": y, "p_model": float(np.clip(pm + rng.normal(0, .15), .02, .98)),
                         "p_naive": 0.45, "p_market": pm if market else np.nan,
                         "price_over": -110.0 if prices else np.nan, "price_under": -110.0 if prices else np.nan,
                         "close_over": pm + 0.01})
    return pd.DataFrame(rows)


def dataset(role="development", **kw):
    return DS.EvalDataset(name="syn", kind="real_close", role=role, rows=DS._std(synthetic_rows(**kw)),
                          training_cutoff="synthetic", leakage_notes=["synthetic"])


def test_holdout_dataset_is_refused_before_anything_is_registered(tmp_path):
    reg = tmp_path / "v.jsonl"
    with pytest.raises(PermissionError, match="pre-registration"):
        EV.run([dataset(role="holdout")], load_config(), tmp_path / "out", reps=50, registry_path=reg)
    assert not reg.exists() and not (tmp_path / "out").exists()


VERIFIED = {"champion": "c", "champion_verified": True, "champion_live_fingerprint": "f" * 16}


def holdout_prereg(**kw):
    return good_prereg(frozen_at="2026-10-01T00:00:00Z",
                       evaluation_period={"start": "2026-10-15T00:00:00Z", "end": "2027-01-10T00:00:00Z"}, **kw)


def test_holdout_scores_reference_predictors_plus_only_the_registered_variant(tmp_path, monkeypatch):
    cfg = load_config()
    monkeypatch.setattr(EV, "model_identity", lambda c, s: VERIFIED)
    r = EV.run([dataset(role="holdout")], cfg, tmp_path / "out", reps=50, prereg=holdout_prereg(),
               registry_path=tmp_path / "v.jsonl", prereg_binding=binding("2026-10-02T00:00:00Z"))
    scored = set(r["results"]["syn"]["by_market"]["ALL"]["predictors"])
    assert scored == {"naive", "market", "model", PR.production_name(cfg), "blend_w0.10"}   # w0.25/w0.75 not registered
    assert r["manifest"]["prereg"]["id"] == "PR-2026-001" and r["manifest"]["prereg"]["unchanged"] == "True"
    with pytest.raises(PermissionError, match="not committed"):
        EV.run([dataset(role="holdout")], cfg, tmp_path / "out2", reps=50, prereg=holdout_prereg(),
               registry_path=tmp_path / "w.jsonl")


def test_holdout_refused_without_a_verified_model(tmp_path, monkeypatch):
    monkeypatch.setattr(EV, "model_identity", lambda c, s: {"champion_verified": False})
    reg = tmp_path / "v.jsonl"
    with pytest.raises(PermissionError, match="not verified"):
        EV.run([dataset(role="holdout")], load_config(), tmp_path / "o", reps=50, prereg=holdout_prereg(),
               registry_path=reg, prereg_binding=binding("2026-10-02T00:00:00Z"))
    assert not reg.exists()
    with pytest.raises(PermissionError, match="not verified"):
        EV.run([dataset(role="holdout")], load_config(), tmp_path / "o", reps=50, prereg=holdout_prereg(),
               registry_path=reg, prereg_binding=binding("2026-10-02T00:00:00Z"), verify_model=False)


def test_holdout_refuses_a_registered_variant_with_no_implementation(tmp_path, monkeypatch):
    monkeypatch.setattr(EV, "model_identity", lambda c, s: VERIFIED)
    pre = holdout_prereg(variants=[{"name": "props-v2-posterior", "spec": {}}])
    with pytest.raises(PermissionError, match="no predictor implementation"):
        EV.run([dataset(role="holdout")], load_config(), tmp_path / "o", reps=50, prereg=pre,
               registry_path=tmp_path / "v.jsonl", prereg_binding=binding("2026-10-02T00:00:00Z"))


def test_git_binding_detects_edits_after_the_first_commit(tmp_path):
    import subprocess
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True,
                       env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
                            "GIT_COMMITTER_EMAIL": "t@x", "PATH": "/usr/bin:/bin", "HOME": str(tmp_path)})
    git("init", "-q")
    f = tmp_path / "PR-1.json"
    assert PG.git_binding(f, tmp_path)["committed_at"] is None             # not committed
    f.write_text(json.dumps(good_prereg()))
    git("add", "PR-1.json"); git("commit", "-q", "-m", "prereg")
    b = PG.git_binding(f, tmp_path)
    assert b["committed_at"] is not None and b["unchanged"] and len(b["blob"]) == 40
    f.write_text(json.dumps(good_prereg(success_criteria="moved goalposts")))
    assert not PG.git_binding(f, tmp_path)["unchanged"]                    # uncommitted edit
    git("commit", "-q", "-am", "edit")
    later = PG.git_binding(f, tmp_path)
    assert not later["unchanged"] and later["commit"] == b["commit"]       # committed edit: still the FIRST commit


# ------------------------------------------------------------------------------------------- metrics --

def test_log_loss_brier_and_calibration_fit():
    assert RM.line_ll([0.5], [1])[0] == pytest.approx(np.log(2))
    rng = np.random.default_rng(0)
    p = rng.uniform(0.05, 0.95, 20000)
    y = (rng.random(20000) < p).astype(float)
    good = RM.calibration_fit(p, y)
    assert abs(good["slope"] - 1) < 0.08 and abs(good["intercept"]) < 0.05
    over = 1 / (1 + np.exp(-2.5 * np.log(p / (1 - p))))                 # same ranking, too extreme
    assert RM.calibration_fit(over, y)["slope"] < 0.6
    s = RM.score(p, y)
    assert s["ece"] < 0.02 and s["brier"] == pytest.approx(np.mean((p - y) ** 2))


def test_clustered_intervals():
    y = np.array([1, 0, 1, 0.])
    same = RM.diff_ci([.6, .4, .6, .4], [.6, .4, .6, .4], y, ["a", "a", "b", "b"], 200)
    assert same["mean"] == 0 and same["lo"] == 0 and same["hi"] == 0
    one = RM.cluster_mean_ci([1.0, 2.0], ["g", "g"], 200)
    assert one["mean"] == 1.5 and np.isnan(one["lo"])                   # one game: no interval, never false certainty
    many = RM.cluster_mean_ci(np.r_[np.zeros(50), np.ones(50)], np.repeat(np.arange(10), 10), 500)
    assert many["clusters"] == 10 and many["lo"] < 0.5 < many["hi"]


def test_bet_selection_ev_profit_and_clv():
    rows = pd.DataFrame([
        {"game_id": "g", "market": "m", "y": 1.0, "price_over": 100.0, "price_under": -120.0, "close_over": 0.55},
        {"game_id": "g", "market": "m", "y": 1.0, "price_over": 100.0, "price_under": 100.0, "close_over": np.nan},
        {"game_id": "h", "market": "m", "y": 0.0, "price_over": -110.0, "price_under": np.nan, "close_over": 0.5}])
    b = RM.select_bets(rows, np.array([0.60, 0.40, 0.51]), min_ev=0.0)
    assert list(b["side"]) == ["over", "under"]                         # 3rd: EV at -110 is negative -> no bet
    assert b.iloc[0]["pred_ev"] == pytest.approx(0.6 * 2 - 1) and b.iloc[0]["profit"] == pytest.approx(1.0)
    assert b.iloc[0]["clv_pp"] == pytest.approx(100 * (0.55 - 0.5))
    assert b.iloc[1]["profit"] == -1.0 and np.isnan(b.iloc[1]["clv_pp"])   # under lost; no close
    assert RM.select_bets(rows, np.array([0.60, 0.40, 0.51]), min_ev=0.25).empty


# ----------------------------------------------------------------------------------------- predictors --

def test_predictor_specs_and_blend():
    cfg = load_config()
    s = {x["name"]: x for x in PR.specs(cfg)}
    prod = PR.production_name(cfg)
    assert s[prod]["role"] == "production-blend" and s[prod]["w"] == cfg["decision"]["prop_model_weight"]
    assert s["market"]["w"] == 0.0 and s["model"]["w"] == 1.0 and s["naive"]["role"] == "baseline"
    assert {x["role"] for x in s.values()} >= {"baseline", "production-model", "production-blend", "research-challenger"}
    rows = pd.DataFrame({"p_model": [0.8, 0.6], "p_market": [0.5, np.nan], "p_naive": [0.4, 0.4]})
    assert PR.predict({"kind": "blend", "w": 0.25}, rows)[0] == pytest.approx(0.575)
    assert np.isnan(PR.predict({"kind": "blend", "w": 0.25}, rows)[1])
    assert list(PR.predict(s["model"], rows)) == [0.8, 0.6]              # model needs no market


# ---------------------------------------------------------------------------------- evaluate + manifest --

def test_evaluate_compares_on_common_rows_and_writes_a_complete_manifest(tmp_path):
    cfg = load_config()
    ds = dataset()
    ds.rows.loc[0, "p_market"] = np.nan                                 # one line lacks a market price
    r = EV.run([ds], cfg, tmp_path / "out", reps=100, registry_path=tmp_path / "v.jsonl", stats=None)
    res = r["results"]["syn"]
    assert res["compared_lines"] == len(ds.rows) - 1 and res["dropped_lines_missing_a_predictor"] == 1
    allm = res["by_market"]["ALL"]
    assert allm["sufficient_sample"] is False                           # 6 games < 50
    assert set(allm["predictors"]) == {s["name"] for s in PR.specs(cfg)}
    mk = allm["predictors"]["model"]
    assert "vs_market" in mk and f"vs_{PR.production_name(cfg)}" in mk and "vs_naive" in mk and "bets" in mk
    assert "vs_market" not in allm["predictors"]["market"]
    assert "winner" not in json.dumps(res) and "best" not in allm      # nothing selects a strategy
    man = json.loads((Path(r["dir"]) / "manifest.json").read_text())
    for k in ("run_id", "created_at", "git", "model", "feature_config", "predictors", "variants_registered_total",
              "registry_sha256", "registry_head", "research_source_sha256", "datasets", "champion_vs_challengers"):
        assert k in man
    assert "untracked_code_files" in man["git"] and "nflbet/research/metrics.py" in man["research_source_sha256"]
    assert man["registry_head"]["entries"] == len(PR.specs(cfg))
    d0 = man["datasets"][0]
    for k in ("rows_sha256", "training_cutoff", "eval_start", "eval_end", "games", "lines", "role", "leakage_notes"):
        assert d0[k] not in (None, "")
    assert man["model"]["active_versions"] and "champion:props-v1-raw-r6" in man["model"]["active_versions"]
    assert man["variants_registered_total"] == len(PR.specs(cfg)) + RG.PRIOR_VARIANTS
    assert (Path(r["dir"]) / "report.md").read_text().count("insufficient sample") >= 1


def test_pseudo_dataset_has_no_market_predictors(tmp_path):
    ds = dataset(market=False, prices=False)
    ds.rows["p_market"] = np.nan
    r = EV.run([ds], load_config(), tmp_path / "o", reps=50, registry_path=tmp_path / "v.jsonl")
    preds = r["results"]["syn"]["by_market"]["ALL"]["predictors"]
    assert set(preds) == {"naive", "model"} and "bets" not in preds["model"]


# ------------------------------------------------------------------------- synthetic nflverse for builders --

def syn_stats(seasons=(2024, 2025), weeks=12, seed=3):
    rng = np.random.default_rng(seed)
    people = [("Q1", "QB Guy", "QB"), ("R1", "RB Guy", "RB"), ("W1", "Wide One", "WR"), ("W2", "Wide Two", "WR"),
              ("T1", "Tight End", "TE")]
    rows, games = [], []
    for s in seasons:
        for w in range(1, weeks + 1):
            ko = pd.Timestamp(f"{s}-09-07T17:00Z") + pd.Timedelta(days=7 * (w - 1))
            gid = f"{s}_{w:02d}_BBB_AAA"
            games.append({"game_id": gid, "season": s, "week": w, "home_team": "AAA", "away_team": "BBB",
                          "kickoff": ko, "played": True, "margin": 3.0, "total_pts": 44.0})
            for pid, nm, pos in people:
                tg = rng.poisson(7 if pos in ("WR", "TE") else 3)
                rows.append({"player_id": pid, "player_display_name": nm, "position": pos, "season": s, "week": w,
                             "season_type": "REG", "game_id": gid, "team": "AAA", "opponent_team": "BBB",
                             "completions": 20 if pos == "QB" else 0, "attempts": rng.poisson(32) if pos == "QB" else 0,
                             "passing_yards": rng.normal(240, 50) if pos == "QB" else 0,
                             "passing_tds": rng.poisson(1.6) if pos == "QB" else 0,
                             "carries": rng.poisson(15) if pos == "RB" else rng.poisson(3) if pos == "QB" else 0,
                             "rushing_yards": rng.normal(60, 20) if pos == "RB" else 0, "targets": tg,
                             "receptions": rng.binomial(tg, 0.65), "receiving_yards": tg * rng.normal(8, 2),
                             "target_share": 0.2, "kickoff": ko, "result_available_at": ko + pd.Timedelta(hours=6)})
    return pd.DataFrame(rows), pd.DataFrame(games)


def test_pseudo_builder_uses_only_prior_information():
    """Changing stats AFTER a game must not change any prediction made for that game or earlier ones."""
    stats, _ = syn_stats()
    a = DS.pseudo_lines(stats, [2025], 4).rows
    later = stats.copy()
    cut = (later["season"] == 2025) & (later["week"] >= 9)
    later.loc[cut, ["targets", "receptions", "receiving_yards", "rushing_yards", "passing_yards"]] *= 3
    b = DS.pseudo_lines(later, [2025], 4).rows
    early_a = a[a["kickoff"] < pd.Timestamp("2025-11-02T00:00Z")].reset_index(drop=True)      # weeks 1-8
    early_b = b[b["kickoff"] < pd.Timestamp("2025-11-02T00:00Z")].reset_index(drop=True)
    assert len(early_a) > 20
    pd.testing.assert_frame_equal(early_a[["p_model", "p_naive", "point"]], early_b[["p_model", "p_naive", "point"]])
    assert a["p_market"].isna().all() and a["game_id"].notna().all()


def test_naive_probability_formula():
    assert DS.naive_prob(np.array([5, 6, 2, 9]), 4.5) == pytest.approx((3 + 0.5) / 5)
    assert DS.naive_prob(np.arange(20), 100) == pytest.approx(0.5 / 9)  # only the last 8 games count


def test_read_only_connection_cannot_write(tmp_path):
    db = tmp_path / "x.sqlite"
    sqlite3.connect(db).execute("CREATE TABLE t (a)").connection.commit()
    con = DA.ro_connect(db)
    with pytest.raises(sqlite3.OperationalError):
        con.execute("INSERT INTO t VALUES (1)")


def test_real_close_builder_prices_market_naive_and_leaves_the_db_untouched(tmp_path):
    from nflbet.storage import Store
    stats, games = syn_stats()
    db = tmp_path / "nflbet.sqlite"
    st = Store(str(db))
    gid = "2025_12_BBB_AAA"
    ko = games.set_index("game_id").loc[gid, "kickoff"]
    actual = float(stats[(stats.game_id == gid) & (stats.player_id == "W1")]["receptions"].iloc[0])
    for outcome, price, fair in (("Over", 105, 0.47), ("Under", -125, 0.53)):
        st.conn.execute("INSERT INTO closing_lines (event_id, game_id, kickoff, snapshot_at, minutes_before_kickoff, market, "
                        "alternate, player, point, outcome, avg_price, best_price, best_book, fair_odds, fair_prob, book_count) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        ("e1", gid, str(ko), str(ko), 10, "player_receptions", 0, "Wide One", 4.5, outcome, price, price,
                         "fanduel", None, fair, 6))
    st.conn.commit(); st.conn.close()
    before = DA.file_sha256(db)
    ds = DS.real_closing_lines(db, games, stats, None)
    assert DA.file_sha256(db) == before                                 # read-only
    r = ds.rows.iloc[0]
    assert len(ds.rows) == 1 and r["p_market"] == pytest.approx(0.47)
    assert r["price_over"] == 105 and r["price_under"] == -125 and np.isnan(r["close_over"])
    assert r["y"] == float(actual > 4.5)
    prior = stats[(stats.player_id == "W1") & (stats.kickoff < ko)]["receptions"].to_numpy()
    assert r["p_naive"] == pytest.approx(DS.naive_prob(prior, 4.5))
    assert ds.role == "development" and "CONTAMINATED" in " ".join(ds.notes)


def test_prospective_builder_flips_under_rows_and_matches_closes(tmp_path, monkeypatch):
    from nflbet import predlog as PL
    stats, games = syn_stats()
    gid = "2025_12_BBB_AAA"
    ko = games.set_index("game_id").loc[gid, "kickoff"]
    logged = pd.DataFrame([
        {"version": "v", "event_id": "e1", "game_id": gid, "kickoff": str(ko), "market": "player_receptions",
         "player": "Wide One", "side": "under", "point": 4.5, "model_p": 0.30, "market_p": 0.55, "best_price": 110.0,
         "result": O.WIN},
        {"version": "v", "event_id": "e1", "game_id": gid, "kickoff": str(ko), "market": "player_receptions",
         "player": "Wide Two", "side": "over", "point": 3.5, "model_p": 0.62, "market_p": 0.50, "best_price": -105.0,
         "result": O.LOSS}])
    logged["created_at"] = str(ko - pd.Timedelta(minutes=30))
    logged["odds_seen_at"] = str(ko - pd.Timedelta(minutes=40))
    monkeypatch.setattr(PL, "prospective", lambda raw, max_age: logged.drop(columns="result"))
    monkeypatch.setattr(PL, "grade", lambda d, g, s, sn: logged)
    pred = tmp_path / "p.csv"; logged.to_csv(pred, index=False)
    hist = pd.DataFrame([{"market": "player_receptions", "alternate": 0, "outcome": "Over", "player": "Wide One",
                          "point": 4.5, "fair_odds": 120.0, "snapshot_ts": (ko - pd.Timedelta(minutes=20)).isoformat()},
                         {"market": "player_receptions", "alternate": 0, "outcome": "Over", "player": "Wide One",
                          "point": 4.5, "fair_odds": 400.0, "snapshot_ts": (ko + pd.Timedelta(minutes=20)).isoformat()}])
    rdb = tmp_path / "r.sqlite"
    c = sqlite3.connect(rdb)
    c.execute("CREATE TABLE rundown_history (event_id TEXT, payload TEXT)")
    c.execute("INSERT INTO rundown_history VALUES (?, ?)", ("e1", hist.to_json(date_format="iso")))
    c.commit(); c.close()
    ds = DS.prospective_log(pred, ["v"], games, stats, None, rdb, 45)
    one = ds.rows.set_index("player").loc["Wide One"]
    assert one["y"] == 0.0 and one["p_model"] == pytest.approx(0.70) and one["p_market"] == pytest.approx(0.45)
    assert one["price_under"] == 110.0 and np.isnan(one["price_over"])
    assert one["close_over"] == pytest.approx(1 / O.american_to_decimal(120.0))      # pre-kick close, not in-play
    two = ds.rows.set_index("player").loc["Wide Two"]
    assert two["y"] == 0.0 and two["p_model"] == pytest.approx(0.62) and np.isnan(two["close_over"])
    assert "closing line observed for 1 of 1 games" in " ".join(ds.notes)
    # history pulled BEFORE kickoff (no snapshot at/after kickoff): its last snapshot is not a close -> no CLV
    c = sqlite3.connect(rdb)
    c.execute("UPDATE rundown_history SET payload = ?", (hist.iloc[:1].to_json(date_format="iso"),))
    c.commit(); c.close()
    early = DS.prospective_log(pred, ["v"], games, stats, None, rdb, 45)
    assert early.rows["close_over"].isna().all() and "observed for 0 of 1" in " ".join(early.notes)
    # a close snapshot earlier than the decision is not a close for that decision either
    logged["created_at"] = str(ko - pd.Timedelta(minutes=5))
    c = sqlite3.connect(rdb)
    c.execute("UPDATE rundown_history SET payload = ?", (hist.to_json(date_format="iso"),))
    c.commit(); c.close()
    late = DS.prospective_log(pred, ["v"], games, stats, None, rdb, 45)
    assert late.rows["close_over"].isna().all()


# ------------------------------------------------------------------------------------------- CLV audit --

def snap(ts, markets):
    return {"snapshotAt": ts, "markets": markets}


def mk(outcome, point, best, fair, player="X Player", market="player_receptions"):
    return {"marketType": market, "outcome": outcome, "player": player, "point": point, "avgPrice": -110,
            "bestPrice": best, "bestBook": "ballybet", "fairOdds": fair, "bookCount": 6}


def test_clv_reconstruction_first_flag_close_match_and_identity():
    from nflbet.research import clv_audit as CA
    ko = "2026-11-15T18:00:00Z"
    events = [{"eventId": "nfl-odds-aaa", "startTime": ko, "awayTeamName": "Buffalo Bills", "homeTeamName": "Miami Dolphins"}]
    payload = {"data": {"eventId": "nfl-odds-aaa", "snapshots": [
        snap("2026-11-15T12:00:00Z", [mk("Over", 3.5, 130, 105), mk("Under", 3.5, -120, -105),
                                      mk("Over", 5.5, 200, 120)]),               # 3.5 Over flagged (gap > 2 pts)
        snap("2026-11-15T14:00:00Z", [mk("Over", 3.5, 140, 100)]),              # flagged again: ignored (first flag only)
        snap("2026-11-15T17:40:00Z", [mk("Over", 3.5, 110, -110), mk("Under", 3.5, -120, 110)]),   # the close
        snap("2026-11-15T18:30:00Z", [mk("Over", 3.5, 300, -400)]),             # in-play: never used
    ]}}
    F, notes = CA.reconstruct(events, {"hist_2026-11-15_nfl-odds-aaa.json.gz": payload})
    assert len(F) == 2 and set(F["point"]) == {3.5, 5.5}
    a = F[F["point"] == 3.5].iloc[0]
    assert a["best_price"] == 130 and a["snapshot_at"].startswith("2026-11-15T12")
    assert a["close_fair"] == pytest.approx(1 / O.american_to_decimal(-110))
    assert a["clv_pp"] == pytest.approx(100 * (a["close_fair"] - 1 / O.american_to_decimal(130)))
    assert a["clv_pp"] == pytest.approx(a["gap_pp"] + a["move_pp"])
    b = F[F["point"] == 5.5].iloc[0]
    assert np.isnan(b["close_fair"])                                    # line gone before the close: no CLV
    F["result"] = [O.WIN, O.VOID]
    s = CA.summarise(F, reps=100)
    assert s["flags"] == 2 and s["voids"] == 1 and s["bets"] == 1 and s["flags_with_close"] == 1
    empty, notes = CA.reconstruct(events, {"hist_2026-11-15_nfl-odds-aaa.json.gz": {"data": {"snapshots": []}}})
    assert empty.empty and "history empty" in notes[0]


# ------------------------------------------------------------------------------- isolation from production --

def test_production_never_imports_the_research_package():
    import ast
    for f in (ROOT / "nflbet").rglob("*.py"):
        if "research" in f.parts:
            continue
        for node in ast.walk(ast.parse(f.read_text())):
            if isinstance(node, ast.Import):
                assert not any("research" in a.name.split(".") for a in node.names), f
            elif isinstance(node, ast.ImportFrom):
                assert "research" not in (node.module or "").split("."), f
                assert not any(a.name == "research" for a in node.names), f


def test_research_files_are_not_part_of_any_model_fingerprint():
    from nflbet import predlog as PL
    assert not any("research" in f for f in PL.FINGERPRINT_FILES)


def test_prereg_doc_lists_every_required_field():
    doc = (ROOT / "docs" / "research" / "PREREGISTRATION_TEMPLATE.md").read_text()
    for k in PG.REQUIRED:
        assert f"`{k}`" in doc, k


def test_prereg_doc_example_is_valid_and_needs_its_predictor_before_holdout():
    doc = (ROOT / "docs" / "research" / "PREREGISTRATION_TEMPLATE.md").read_text()
    ex = json.loads(doc.split("```json", 1)[1].split("```", 1)[0])
    assert PG.validate(ex, pd.Timestamp("2026-11-25T13:00:00Z")) == []
    assert set(PG.REQUIRED) <= set(ex)
    impl = [s["name"] for s in PR.specs(load_config())]
    why = PG.holdout_allowed(ex, pd.Timestamp("2026-11-27T00:00:00Z"), impl, binding("2026-11-25T12:30:00Z"))
    assert "no predictor implementation for registered variant(s): props-v2-posterior" in why[0]
    assert PG.holdout_allowed(ex, pd.Timestamp("2026-11-27T00:00:00Z"), impl + ["props-v2-posterior"],
                              binding("2026-11-25T12:30:00Z")) == []
    assert "committed" in doc and "unchanged" in doc


def test_feature_config_hash_is_stable_across_processes():
    """Sets inside props.SPEC iterate in a different order per process (hash randomisation): the hash must not."""
    import os
    import subprocess
    import sys
    code = ("from nflbet.config import load_config; from nflbet.research.evaluate import feature_config; "
            "print(feature_config(load_config())['hash'])")
    out = {subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT,
                          env={**os.environ, "PYTHONHASHSEED": seed}).stdout.strip() for seed in ("1", "2", "3", "4")}
    assert len(out) == 1 and len(next(iter(out))) == 16



# ------------------------------------------------------------------------------ review round 1 regressions --

def test_registry_head_reveals_truncation(tmp_path):
    reg = tmp_path / "v.jsonl"
    for w in (0.1, 0.2, 0.3):
        RG.record({"w": w}, "r", reg)
    before = RG.head(reg)
    reg.write_text("\n".join(reg.read_text().splitlines()[:2]) + "\n")   # drop the last entry: chain still valid
    assert RG.verify(reg) == [] and RG.head(reg) != before and RG.head(reg)["entries"] == 2


def test_model_variants_are_bound_to_the_model_fingerprint():
    cfg = load_config()
    a = {s["name"]: RG.spec_id(s) for s in PR.specs(cfg, "aaaa")}
    b = {s["name"]: RG.spec_id(s) for s in PR.specs(cfg, "bbbb")}
    assert a["naive"] == b["naive"] and a["market"] == b["market"]       # model-free baselines unchanged
    assert a["model"] != b["model"] and a[PR.production_name(cfg)] != b[PR.production_name(cfg)]


def test_invalid_american_prices_are_skipped_not_fatal():
    rows = pd.DataFrame([{"game_id": "g", "market": "m", "y": 1.0, "price_over": -1.5, "price_under": 50.0,
                          "close_over": np.nan}])
    assert RM.select_bets(rows, np.array([0.9]), 0.0).empty


def test_unknown_or_missing_datasets_are_rejected_before_anything_runs():
    from nflbet.research import __main__ as CLI
    before = DA.file_sha256(RG.REGISTRY)
    for argv in (["evaluate", "--datasets", "holdout"], ["evaluate", "--datasets", ""], ["evaluate", "--holdout"]):
        with pytest.raises(SystemExit):
            CLI.main(argv)
    assert DA.file_sha256(RG.REGISTRY) == before


def test_holdout_window_and_development_protection(tmp_path):
    ds = dataset()
    h = DS.as_holdout(ds, "2026-11-03T00:00:00Z", "2026-11-05T00:00:00Z")
    assert h.role == "holdout" and set(h.rows["kickoff"].dt.day) == {3, 4}
    folder = tmp_path / "pre"; folder.mkdir()
    (folder / "PR-1.json").write_text(json.dumps(good_prereg(evaluation_period={"start": "2026-11-04T00:00:00Z",
                                                                                  "end": "2026-12-01T00:00:00Z"},
                                                             frozen_at="2026-10-01T00:00:00Z")))
    (folder / "bad.json").write_text(json.dumps({"id": "x"}))           # invalid registrations reserve nothing
    start = PG.protected_start(folder)
    assert start == pd.Timestamp("2026-11-04T00:00:00Z")
    dev = DS.without_protected(dataset(), start)
    assert (dev.rows["kickoff"] < start).all() and "withheld" in dev.notes[-1]


def two_event_history(move_toward: bool):
    events, payloads = [], {}
    for i, eid in enumerate(("nfl-odds-aaa", "nfl-odds-bbb")):
        ko = f"2026-11-15T{18 + i}:00:00Z"
        events.append({"eventId": eid, "startTime": ko, "awayTeamName": "Buffalo Bills", "homeTeamName": "Miami Dolphins"})
        close_fair = 100 if move_toward else 120                         # P(over) 0.50 -> close 0.50 / 0.4545
        payloads[f"hist_x_{eid}.json.gz"] = {"data": {"eventId": eid, "snapshots": [
            snap(f"2026-11-15T{12 + i}:00:00Z", [mk("Over", 3.5, 130, 105, player=f"P{i}")]),
            snap(f"2026-11-15T{17 + i}:40:00Z", [mk("Over", 3.5, 110, close_fair if move_toward else 120, player=f"P{i}")]),
            snap(f"2026-11-15T{17 + i}:50:00Z", [mk("Over", 7.5, 160, 140, player=f"P{i}")])]}}  # flagged AT the close
    return events, payloads


@pytest.mark.parametrize("toward", [True, False])
def test_clv_audit_wording_follows_the_data_and_self_matched_closes_are_excluded(toward):
    from nflbet.research import clv_audit as CA
    F, _ = CA.reconstruct(*two_event_history(toward))
    selfm = F[F["point"] == 7.5]
    assert selfm["self_matched_close"].all() and selfm["close_fair"].isna().all()
    F["result"] = O.WIN
    s = CA.summarise(F, reps=200)
    assert s["self_matched_closes"] == 2 and s["flags_with_close"] == 2
    md = CA.report_md(s, {"commit": "0" * 40, "files": 2}, [], {})
    assert ("moved TOWARD" in md) == toward and ("moved AWAY" in md) == (not toward)
    assert "flagged AT the closing snapshot" in md and "Matching exactly" in md
