import json
from datetime import datetime, timezone, timedelta
import pytest
from v2 import ledger as L

KO = "2026-12-01T01:15:00Z"
T0 = datetime(2026, 11, 30, 16, 0, tzinfo=timezone.utc)


def rec(sel="O24.5", **k):
    d = dict(game_id="G1", kickoff_utc=KO, player="P", team="TB", market="receiving_yards", selection=sel, model_version="v", data_cutoff="wk<=11", p_model=0.5, policy_tags=["paper_only"])
    d.update(k); return d


def test_chain_and_verify(tmp_path):
    p = str(tmp_path / "l.jsonl")
    a = L.add_prediction(p, rec("a"), now=T0); b = L.add_prediction(p, rec("b"), now=T0 + timedelta(minutes=1))
    assert b["prev_hash"] == a["hash"] and a["prev_hash"] == L.GENESIS
    assert L.verify(p) == (True, [])


def test_tamper_detected(tmp_path):
    p = str(tmp_path / "l.jsonl"); L.add_prediction(p, rec("a"), now=T0); L.add_prediction(p, rec("b"), now=T0)
    lines = open(p).read().splitlines(); e = json.loads(lines[0]); e["p_model"] = 0.99; lines[0] = json.dumps(e)
    open(p, "w").write("\n".join(lines) + "\n"); ok, bad = L.verify(p); assert not ok and any("altered" in x for x in bad)
    # deletion of the first entry also breaks the chain
    p2 = str(tmp_path / "m.jsonl"); L.add_prediction(p2, rec("a"), now=T0); L.add_prediction(p2, rec("b"), now=T0)
    second = open(p2).read().splitlines()[1]; open(p2, "w").write(second + "\n"); assert not L.verify(p2)[0]


def test_post_kickoff_refused(tmp_path):
    p = str(tmp_path / "l.jsonl")
    with pytest.raises(L.LedgerError, match="kickoff lock"): L.add_prediction(p, rec(), now=datetime(2026, 12, 1, 1, 15, tzinfo=timezone.utc))
    with pytest.raises(L.LedgerError): L.add_prediction(p, rec(), now=datetime(2026, 12, 2, tzinfo=timezone.utc))
    assert L.read(p) == []


def test_no_edit_duplicate_and_settlement_append_only(tmp_path):
    p = str(tmp_path / "l.jsonl"); e = L.add_prediction(p, rec("a"), now=T0)
    with pytest.raises(L.LedgerError, match="duplicate"): L.add_prediction(p, rec("a", p_model=0.7), now=T0)
    after = datetime(2026, 12, 1, 5, tzinfo=timezone.utc)
    with pytest.raises(L.LedgerError, match="before kickoff"): L.add_settlement(p, e["entry_id"], 20, "win", now=T0)
    s = L.add_settlement(p, e["entry_id"], 20, "win", now=after)
    with pytest.raises(L.LedgerError, match="already settled"): L.add_settlement(p, e["entry_id"], 21, "loss", now=after)
    c = L.add_correction(p, e["entry_id"], "stat correction by nflverse", {"actual": 21}, now=after)
    es = L.read(p); assert [x["type"] for x in es] == ["prediction", "settlement", "correction"] and es[0]["p_model"] == 0.5 and c["label"] == "CORRECTION"
    assert L.verify(p)[0]
    with pytest.raises(L.LedgerError): L.add_correction(p, e["entry_id"], "", {})
