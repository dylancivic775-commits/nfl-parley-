"""STAGE3-FIX: identical row sets, paired-difference math, Holm, no-new-look guard, addendum isolation."""
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nflbet.research_models import corrected as C
from nflbet.research_prospective import a4_addendum as A4
from nflbet.research_prospective import core, store

ROOT = Path(__file__).resolve().parents[1]


class FakeEv:
    def __init__(self, P, n):
        self.P = P
        self.meta = pd.DataFrame({"game_id": ["g"] * n})


def test_identical_row_sets_enforced():
    ok = FakeEv({"M1_trailing6": np.full(6, .5), "x": np.full(6, .4)}, 6)
    C.assert_identical_rows(ok, ["M1_trailing6", "x"])
    short = FakeEv({"M1_trailing6": np.full(6, .5), "x": np.full(5, .4)}, 6)
    with pytest.raises(ValueError, match="scored 5 lines"):
        C.assert_identical_rows(short, ["M1_trailing6", "x"])
    nan = FakeEv({"M1_trailing6": np.full(6, .5), "x": np.array([.4] * 5 + [np.nan])}, 6)
    with pytest.raises(ValueError, match="non-finite"):
        C.assert_identical_rows(nan, ["M1_trailing6", "x"])
    with pytest.raises(ValueError):
        C.assert_identical_rows(ok, ["M1_trailing6", "missing"])


def test_paired_cluster_math_hand_computed():
    # game A: 2 lines, d = 1, 3 (sum 4, n 2); game B: 1 line, d = -1 (sum -1, n 1); game C: 1 line, d = 0
    d = [1, 3, -1, 0]; g = ["A", "A", "B", "C"]
    r = C.paired_cluster_test(d, g)
    mean = 3 / 4
    assert r["mean"] == pytest.approx(mean) and r["clusters"] == 3 and r["n"] == 4
    resid = np.array([4 - mean * 2, -1 - mean * 1, 0 - mean * 1])
    se = math.sqrt(3 / 2 * (resid ** 2).sum() / 16)
    assert r["se"] == pytest.approx(se)
    z = mean / se
    assert r["z"] == pytest.approx(z) and r["p"] == pytest.approx(math.erfc(abs(z) / math.sqrt(2)))


def test_paired_difference_sign_and_zero_for_identical_models():
    rng = np.random.default_rng(0)
    h = rng.integers(0, 2, 400).astype(float); games = np.repeat(np.arange(100), 4)
    p_base = np.full(400, .5)
    ev = FakeEv({"M1_trailing6": p_base, "same": p_base.copy(), "better": np.where(h == 1, .7, .3)}, 400)
    ev.meta = pd.DataFrame({"game_id": games, "hit": h})
    z = C._block(ev, "same", np.ones(400, bool), with_boot=False)
    assert z["dBrier"] == 0 and z["dLogloss"] == 0 and z["p"] == 1.0
    b = C._block(ev, "better", np.ones(400, bool), with_boot=False)
    assert b["dBrier"] == pytest.approx(0.09 - 0.25) and b["dLogloss"] < 0 and b["p"] < 1e-6


def test_holm_known_values_and_monotone():
    adj = C.holm({"a": 0.01, "b": 0.04, "c": 0.03, "d": 0.5})
    assert adj["a"] == pytest.approx(0.04) and adj["c"] == pytest.approx(0.09)
    assert adj["b"] == pytest.approx(0.09) and adj["d"] == pytest.approx(0.5)       # monotone: b >= c
    assert all(0 <= v <= 1 for v in adj.values())
    assert C.holm({"x": 0.9})["x"] == 0.9 and C.holm({"x": 0.5, "y": 0.6})["y"] == 1.0


def _res(db, p, dll, dev):
    return {"primary": {c: {"dBrier": db[c], "p_holm": p[c], "dLogloss": dll[c]} for c in C.CANDS}}, \
           {"primary": {c: {"dBrier": dev[c]} for c in C.CANDS}}


def test_selection_rule_and_carry_limit():
    db = {c: -0.001 * (i + 1) for i, c in enumerate(C.CANDS)}
    p = {c: 0.01 for c in C.CANDS}; dll = {c: -0.1 for c in C.CANDS}; dev = {c: -0.001 for c in C.CANDS}
    v, d = _res(db, p, dll, dev)
    out, carried, passed = C.select(v, d)
    assert len(passed) == 9 and len(carried) == C.MAX_CARRIED
    assert carried[0] == C.CANDS[-1]                       # most negative dBrier first
    p[C.CANDS[-1]] = 0.2; dll[C.CANDS[-2]] = 0.1; dev[C.CANDS[-3]] = 0.1
    out, carried, passed = C.select(*_res(db, p, dll, dev))
    assert not out[C.CANDS[-1]]["selected"] and not out[C.CANDS[-2]]["selected"] and not out[C.CANDS[-3]]["selected"]
    assert len(passed) == 6


def test_no_new_2024_or_2025_selection_look_possible(monkeypatch):
    for s in ([2024], [2023, 2024], [2025], [2026], [2020, 2025]):
        with pytest.raises(ValueError, match="REFUSED"):
            C.assert_selection_window(s)
    C.assert_selection_window([2020, 2021, 2022, 2023])
    loaded = []
    monkeypatch.setattr(C.D, "build", lambda **k: loaded.append(k))
    with pytest.raises(ValueError):
        C.evaluate([2024])
    assert loaded == []                                    # refused before any data was touched
    assert C.MAX_SELECTION_SEASON == 2023


def test_look_log_and_results_only_cover_seasons_up_to_2023():
    log = ROOT / "docs" / "research" / "stage3_corrected_look_log.jsonl"
    for line in log.read_text().splitlines():
        assert max(json.loads(line)["seasons_scored"]) <= 2023
    # main() only ever evaluates the pre-registered windows
    src = (ROOT / "nflbet" / "research_models" / "corrected.py").read_text()
    assert "evaluate([2020, 2021, 2022])" in src and "evaluate([2023])" in src


def test_a4_addendum_does_not_change_existing_fingerprints_or_records():
    existing = sorted((ROOT / "research" / "prospective" / "manifests").glob("*2026w12.json"))
    assert existing
    man = json.loads(existing[0].read_text())
    now = core.model_versions(core.td_cfg())
    for k in ("M1_trailing6", "e_quantile_reg", "research_td"):
        assert man["model_versions"][k] == now[k]["version"]     # core.py untouched: fingerprints identical
    assert A4.a4_version() not in {v["version"] for v in now.values()}
    store.verify(ROOT / "research" / "prospective" / "predictions.jsonl", ROOT / "research" / "prospective" / "manifests")
    assert "a4_eb_mse_tier" not in (ROOT / "research" / "prospective" / "predictions.jsonl").read_text()


def test_a4_records_same_rows_and_ladder_as_standard(monkeypatch):
    from nflbet.research_models import models as MM
    assert MM.Shrink(True, "mse").name == A4.A4
    import inspect
    assert "LADDERS" in inspect.getsource(A4.a4_predictions) and "stat_rows" in inspect.getsource(A4.a4_predictions)
    assert A4.A4_STATUS.startswith("stage-3 candidate a4") and "no proven edge" in A4.A4_STATUS


def test_a4_append_end_to_end_tmp_store_verifies_and_leaves_main_store_alone(tmp_path):
    from datetime import datetime, timezone
    before = (ROOT / "research" / "prospective" / "predictions.jsonl").read_bytes()
    m = A4.append_a4(2026, 12, datetime(2026, 11, 20, tzinfo=timezone.utc), out_dir=tmp_path)
    assert m["n_records"] > 0 and m["model_versions"][A4.A4] == A4.a4_version()
    recs = store.read(tmp_path / "predictions.jsonl")
    assert {r["model_id"] for r in recs} == {A4.A4}
    live = [r for r in recs if not r["qualification"]["blocked"]]
    assert live and all(set(r["outputs"]) == {A4.A4} for r in live)
    std = [json.loads(l) for l in (ROOT / "research" / "prospective" / "predictions.jsonl").read_text().splitlines()]
    std_lad = {(r["market"]): r["config"]["ladder"] for r in std if r["kind"] == "stat_dist"}
    assert all(r["config"]["ladder"] == std_lad[r["market"]] for r in recs)
    store.verify(tmp_path / "predictions.jsonl", tmp_path / "manifests")
    assert (ROOT / "research" / "prospective" / "predictions.jsonl").read_bytes() == before
