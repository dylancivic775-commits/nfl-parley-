"""Coordinator state machine, Stop-hook routing and loop limits, review validation, and the command guard."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import guard_commands as G  # noqa: E402
import review_workflow as W  # noqa: E402

HANDOFF = """## Requirements addressed\nx\n## Changed files\nx\n## Commands actually run\nx\n## Test and experiment results\nx
## Known failures, limitations and unverified claims\nnone\n"""
FINDING = {"id": "F1", "severity": "high", "location": "a.py:3", "explanation": "wrong sign",
           "correction": "flip it", "verification": "pytest tests/test_a.py"}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(W, "STATE", tmp_path / "review")
    req = tmp_path / "req.md"; req.write_text("Implement X exactly.")
    W.main(["start", "T1", "--title", "demo", "--requirements", str(req)])
    return tmp_path


def handoff(ws, text=HANDOFF):
    f = ws / "h.md"; f.write_text(text)
    return W.main(["handoff", "T1", "--file", str(f)])


def review(ws, verdict, findings=(), resolved=()):
    f = ws / "r.json"
    f.write_text(json.dumps({"findings": list(findings), "resolved": list(resolved), "evidence_checked": ["git diff"],
                             "commands_run": ["pytest -q: 1 failed"]}))
    return W.main(["review", "T1", "--verdict", verdict, "--file", str(f)])


def hook(ws, active=False):
    return W.stop_check(json.dumps({"stop_hook_active": active}))


def state(ws):
    return W.load("T1")


def test_full_cycle_routes_findings_and_records_resolution(ws):
    assert hook(ws)[0] == 0                                  # implementing: no forced review of unfinished work
    handoff(ws)
    code, msg = hook(ws)
    assert code == 2 and "independent-reviewer" in msg and "T1" in msg
    review(ws, "CHANGES REQUIRED", [FINDING])
    code, msg = hook(ws)
    assert code == 2 and "implementer" in msg and "F1" in msg
    with pytest.raises(SystemExit, match="every open finding"):
        handoff(ws)                                          # correction must answer F1
    handoff(ws, HANDOFF + "## Finding responses\nF1 fixed: flipped sign; run pytest\n")
    review(ws, "PASS", resolved=["F1"])
    t = state(ws)
    assert t["state"] == "passed" and t["findings"][0]["status"] == "resolved" and len(t["reviews"]) == 2
    assert hook(ws)[0] == 0
    events = [json.loads(l)["event"] for l in (ws / "review" / "log.jsonl").read_text().splitlines()]
    assert events == ["start", "handoff", "review", "handoff", "review"]


def test_three_cycle_cap_escalates(ws):
    for i in range(3):
        handoff(ws, HANDOFF + ("## Finding responses\nF1 disputed\n" if i else ""))
        review(ws, "CHANGES REQUIRED", [FINDING])
    t = state(ws)
    assert t["state"] == "escalated" and t["cycle"] == 3 and "3 correction" in t["escalation"]
    assert hook(ws)[0] == 0                                  # escalated tasks are reported, not looped


def test_stalled_task_is_escalated_after_two_prompts(ws):
    handoff(ws)
    assert hook(ws)[0] == 2 and hook(ws, True)[0] == 2
    assert hook(ws, True)[0] == 0 and state(ws)["state"] == "escalated" and "stalled" in state(ws)["escalation"]


@pytest.mark.parametrize("verdict,findings,msg", [
    ("CHANGES REQUIRED", [], "at least one"),
    ("PASS", [FINDING], "critical/high"),
    ("MAYBE", [], "verdict"),
    ("CHANGES REQUIRED", [{"id": "F2", "severity": "high"}], "missing")])
def test_invalid_reviews_are_rejected(ws, verdict, findings, msg):
    handoff(ws)
    with pytest.raises(SystemExit, match=msg):
        review(ws, verdict, findings)
    assert state(ws)["state"] == "awaiting_review"


def test_other_verdicts_are_terminal(ws):
    handoff(ws)
    review(ws, "NO DEMONSTRATED MODEL IMPROVEMENT")
    assert state(ws)["state"] == "no_model_improvement" and hook(ws)[0] == 0


def test_incomplete_handoff_is_rejected(ws):
    with pytest.raises(SystemExit, match="sections"):
        handoff(ws, "## Changed files\nonly this\n")


@pytest.mark.parametrize("cmd,blocked", [
    ("python -m nflbet.cli rundown --game BAL", True),
    ("python -m nflbet.cli rundown --no-pull", False),
    ("python -m nflbet.cli --offline rundown --dry-run", False),
    ("python -m nflbet.cli ingest-odds --moneyline", True),
    ("curl https://mlapi.bet/v1/odds", True),
    ("git push -u origin claude/x", False),
    ("git push origin main", True),
    ("git push --force origin claude/x", True),
    ("gh pr merge 3", True),
    ("cat .env", True),
    ("python -m pytest -q", False),
    ("REVIEW_BUDGET_OK=1 python -m nflbet.cli rundown --game BAL", False)])
def test_command_guard(cmd, blocked):
    assert bool(G.check(cmd)) is blocked


def test_guard_blocks_merge_on_main():
    assert G.check("git merge feature", branch="main") and not G.check("git merge feature", branch="claude/x")
