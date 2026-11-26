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


def _git(repo, *a):
    import subprocess
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], cwd=repo, check=True,
                   capture_output=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"; r.mkdir()
    _git(r, "init", "-q", "-b", "main"); (r / "a.py").write_text("x = 1\n")
    _git(r, "add", "."); _git(r, "commit", "-qm", "base")
    return r


@pytest.fixture
def ws(tmp_path, monkeypatch, repo):
    monkeypatch.setattr(W, "STATE", tmp_path / "review")
    monkeypatch.setattr(W, "ROOT", repo)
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


def test_routing_uses_one_command_spelling(ws):
    """The Stop hook's routed commands use `python3`, so one permission rule covers every step
    (QDEMO-1 stalled when the hook said `python` and only `python3` was allowed)."""
    handoff(ws)
    msgs = [hook(ws)[1]]
    review(ws, "CHANGES REQUIRED", [FINDING])
    msgs.append(hook(ws)[1])
    for m in msgs:
        assert W.WF + " " in m and "python3 scripts/" not in m and "python scripts/" not in m, m


# ---- regression: PASS must account for findings recorded in earlier reviews (independently reproduced defect)
def test_pass_rejected_while_earlier_high_finding_open(ws):
    handoff(ws)
    review(ws, "CHANGES REQUIRED", [FINDING])
    handoff(ws, HANDOFF + "## Finding responses\nF1 fixed\n")
    with pytest.raises(SystemExit, match=r"PASS while critical/high findings \['F1'\] remain open"):
        review(ws, "PASS")                                   # findings=[], resolved=[]
    t = state(ws)
    assert t["state"] == "awaiting_review" and t["findings"][0]["status"] == "open" and len(t["reviews"]) == 1
    assert hook(ws)[0] == 2                                  # still blocks completion


def test_pass_allowed_once_blocking_finding_explicitly_resolved(ws):
    handoff(ws)
    review(ws, "CHANGES REQUIRED", [FINDING, dict(FINDING, id="F2", severity="low")])
    handoff(ws, HANDOFF + "## Finding responses\nF1 fixed\nF2 disputed\n")
    review(ws, "PASS", resolved=["F1"])                      # an open LOW finding does not block PASS
    t = state(ws)
    assert t["state"] == "passed" and [f["status"] for f in t["findings"]] == ["resolved", "open"]


def test_resolving_unknown_finding_rejected(ws):
    handoff(ws)
    with pytest.raises(SystemExit, match="not open findings"):
        review(ws, "PASS", resolved=["F9"])
    assert state(ws)["state"] == "awaiting_review"


# ---- automatic registration of unregistered work
def test_unregistered_change_blocks_stop_until_registered_and_reviewed(tmp_path, monkeypatch, repo):
    monkeypatch.setattr(W, "STATE", tmp_path / "review"); monkeypatch.setattr(W, "ROOT", repo)
    assert W.stop_check("{}")[0] == 0                        # clean main: nothing to do
    _git(repo, "checkout", "-qb", "feature"); (repo / "a.py").write_text("x = 2\n")
    code, msg = W.stop_check("{}")
    assert code == 2 and "Unregistered substantive changes" in msg and "a.py" in msg
    _git(repo, "commit", "-qam", "change")
    assert W.stop_check("{}")[0] == 2                        # committed but unreviewed: still blocked
    req = tmp_path / "req.md"; req.write_text("change x")
    W.main(["start", "T9", "--title", "x", "--requirements", str(req)])
    code, msg = W.stop_check("{}")
    assert code == 2 and "handoff T9" in msg                 # registered but not handed off
    f = tmp_path / "h.md"; f.write_text(HANDOFF); W.main(["handoff", "T9", "--file", str(f)])
    assert "independent-reviewer" in W.stop_check("{}")[1]
    r = tmp_path / "r.json"; r.write_text(json.dumps({"findings": [], "resolved": [], "evidence_checked": ["d"],
                                                       "commands_run": ["pytest"]}))
    W.main(["review", "T9", "--verdict", "PASS", "--file", str(r)])
    assert W.stop_check("{}")[0] == 0                        # reviewed at HEAD
    (repo / ".claude/review").mkdir(parents=True); (repo / ".claude/review/log.jsonl").write_text("{}")
    _git(repo, "add", "."); _git(repo, "commit", "-qm", "record review")
    assert W.stop_check("{}")[0] == 0                        # committing review state alone keeps coverage
    (repo / "a.py").write_text("x = 3\n")
    assert W.stop_check("{}")[0] == 2                        # new edit after the review is unregistered again


def test_unregistered_prompt_escalates_after_two(tmp_path, monkeypatch, repo):
    monkeypatch.setattr(W, "STATE", tmp_path / "review"); monkeypatch.setattr(W, "ROOT", repo)
    _git(repo, "checkout", "-qb", "f"); (repo / "b.py").write_text("y = 1\n")
    assert [W.stop_check("{}")[0] for _ in range(3)] == [2, 2, 0]
    assert "unregistered_escalated" in (tmp_path / "review" / "log.jsonl").read_text()


def test_review_state_files_alone_are_not_substantive(tmp_path, monkeypatch, repo):
    monkeypatch.setattr(W, "STATE", tmp_path / "review"); monkeypatch.setattr(W, "ROOT", repo)
    _git(repo, "checkout", "-qb", "f"); (repo / ".claude/review/tasks").mkdir(parents=True)
    (repo / ".claude/review/tasks/x.json").write_text("{}")
    assert W.stop_check("{}")[0] == 0


# ---- review F1: severity case and downgrade bypasses
def test_uppercase_severity_still_blocks_pass(ws):
    handoff(ws)
    review(ws, "CHANGES REQUIRED", [dict(FINDING, severity=" HIGH ")])
    assert state(ws)["findings"][0]["severity"] == "high"           # stored normalised
    handoff(ws, HANDOFF + "## Finding responses\nF1 fixed\n")
    with pytest.raises(SystemExit, match="remain open"):
        review(ws, "PASS")


def test_reraise_cannot_downgrade_blocking_finding(ws):
    handoff(ws)
    review(ws, "CHANGES REQUIRED", [FINDING])
    handoff(ws, HANDOFF + "## Finding responses\nF1 fixed\n")
    with pytest.raises(SystemExit, match="remain open"):
        review(ws, "PASS", [dict(FINDING, severity="low")])
    assert state(ws)["findings"][0]["severity"] == "high"


def test_resolved_and_reraised_same_id_rejected(ws):
    handoff(ws)
    review(ws, "CHANGES REQUIRED", [FINDING])
    handoff(ws, HANDOFF + "## Finding responses\nF1 fixed\n")
    with pytest.raises(SystemExit, match="both resolved and re-raised"):
        review(ws, "CHANGES REQUIRED", [FINDING], resolved=["F1"])


def test_rejected_review_leaves_state_file_byte_identical(ws):
    handoff(ws)
    review(ws, "CHANGES REQUIRED", [FINDING])
    handoff(ws, HANDOFF + "## Finding responses\nF1 fixed\n")
    p = ws / "review" / "tasks" / "T1.json"
    before = p.read_bytes()
    with pytest.raises(SystemExit):
        review(ws, "PASS", [dict(FINDING, id="F2", severity="low")])
    assert p.read_bytes() == before


@pytest.mark.parametrize("verdict,st", [("BLOCKED", "blocked"), ("NO DEMONSTRATED MODEL IMPROVEMENT",
                                                                  "no_model_improvement")])
def test_non_pass_terminal_verdicts_allowed_with_open_high_and_reported(ws, verdict, st):
    handoff(ws)
    review(ws, "CHANGES REQUIRED", [FINDING])
    handoff(ws, HANDOFF + "## Finding responses\nF1 fixed\n")
    review(ws, verdict)
    t = state(ws)
    assert t["state"] == st and [f["status"] for f in t["findings"]] == ["open"]   # kept open for the user report


# ---- review F2: registration edge cases
def _env(tmp_path, monkeypatch, repo):
    monkeypatch.setattr(W, "STATE", tmp_path / "review"); monkeypatch.setattr(W, "ROOT", repo)


def test_no_main_ref_never_silently_passes(tmp_path, monkeypatch):
    r = tmp_path / "nomain"; r.mkdir()
    _git(r, "init", "-q", "-b", "trunk"); (r / "a.py").write_text("1"); _git(r, "add", "."); _git(r, "commit", "-qm", "x")
    _env(tmp_path, monkeypatch, r)
    code, msg = W.stop_check("{}")
    assert code == 2 and "no main/master ref" in msg


def test_paths_with_spaces_and_renames(tmp_path, monkeypatch, repo):
    _env(tmp_path, monkeypatch, repo)
    _git(repo, "checkout", "-qb", "f")
    (repo / ".claude/review/tasks").mkdir(parents=True); (repo / ".claude/review/tasks/a b.json").write_text("{}")
    assert W.stop_check("{}")[0] == 0                                # exempt even with a space
    (repo / "x y.py").write_text("1")
    _, changed, _ = W.changed_files(repo)
    assert changed == ["x y.py"]
    (repo / "x y.py").unlink(); _git(repo, "mv", "a.py", "b -> c.py")
    _, changed, _ = W.changed_files(repo)
    assert "b -> c.py" in changed and "a.py" in changed


def test_dirty_tree_defeats_coverage_and_escalated_task_covers(tmp_path, monkeypatch, repo):
    _env(tmp_path, monkeypatch, repo)
    _git(repo, "checkout", "-qb", "f"); (repo / "a.py").write_text("2"); _git(repo, "commit", "-qam", "c")
    req = tmp_path / "q.md"; req.write_text("r"); W.main(["start", "E", "--title", "e", "--requirements", str(req)])
    h = tmp_path / "h.md"; h.write_text(HANDOFF); W.main(["handoff", "E", "--file", str(h)])
    t = W.load("E"); t["state"] = "escalated"; W.save(t)            # escalated: reported to the user, covers HEAD
    assert W.stop_check("{}")[0] == 0
    (repo / "a.py").write_text("3")                                  # uncommitted edit after the handoff
    assert W.stop_check("{}")[0] == 2


def test_implementing_task_is_told_to_hand_off(tmp_path, monkeypatch, repo):
    _env(tmp_path, monkeypatch, repo)
    _git(repo, "checkout", "-qb", "f")
    req = tmp_path / "q.md"; req.write_text("r"); W.main(["start", "I", "--title", "i", "--requirements", str(req)])
    (repo / "a.py").write_text("9")
    code, msg = W.stop_check("{}")
    assert code == 2 and "Task I has unreviewed changes" in msg and "handoff I" in msg


def test_task_reviewed_on_unrelated_commit_does_not_cover(tmp_path, monkeypatch, repo):
    """A passed task whose reviewed head is not in this history (e.g. a record copied from another clone)
    must not cover new work: git diff against an unknown commit prints nothing."""
    _env(tmp_path, monkeypatch, repo)
    req = tmp_path / "q.md"; req.write_text("r"); W.main(["start", "P", "--title", "p", "--requirements", str(req)])
    t = W.load("P"); t.update(state="passed", handoffs=[{"head": "e2cd129691c7c1214320c5901cd199bd9fa5e11f"}]); W.save(t)
    _git(repo, "checkout", "-qb", "f"); (repo / "a.py").write_text("5"); _git(repo, "commit", "-qam", "c")
    assert W.stop_check("{}")[0] == 2


def test_request_files_are_exempt(tmp_path, monkeypatch, repo):
    """Requests live outside .claude/ (Claude Code refuses unattended edits there) and are not code changes."""
    _env(tmp_path, monkeypatch, repo)
    _git(repo, "checkout", "-qb", "f"); (repo / "review_requests").mkdir(); (repo / "review_requests/X.md").write_text("r")
    assert W.stop_check("{}")[0] == 0


def test_unregistered_prompts_again_in_a_new_session(tmp_path, monkeypatch, repo):
    """Escalation silences one session only; a fresh session is reminded, so the work never looks approved."""
    _env(tmp_path, monkeypatch, repo)
    _git(repo, "checkout", "-qb", "f"); (repo / "b.py").write_text("1")
    s1 = json.dumps({"session_id": "s1"}); s2 = json.dumps({"session_id": "s2"})
    assert [W.stop_check(s1)[0] for _ in range(3)] == [2, 2, 0]
    assert W.stop_check(s2)[0] == 2


def test_status_labels_only_passed_as_approved(ws, capsys):
    handoff(ws); review(ws, "BLOCKED")
    W.main(["status"])
    out = capsys.readouterr().out
    assert "[NOT APPROVED - needs your decision]" in out and "APPROVED]" not in out.replace("NOT APPROVED", "")


def test_hook_commands_from_settings_actually_run(tmp_path):
    """Run the exact Stop and PreToolUse commands from .claude/settings.json through sh, as Claude Code does."""
    import os
    import subprocess
    root = Path(__file__).resolve().parents[1]
    hooks = json.loads((root / ".claude/settings.json").read_text())["hooks"]
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(root), REVIEW_WORKFLOW_STATE=str(tmp_path / "state"))
    stop = hooks["Stop"][0]["hooks"][0]["command"]
    r = subprocess.run(["sh", "-c", stop], input='{"session_id": "settings-test"}', text=True, env=env,
                       capture_output=True, cwd=tmp_path)
    assert r.returncode in (0, 2), r.stderr                  # ran the script (2 = work due on this branch)
    guard = hooks["PreToolUse"][0]["hooks"][0]["command"]
    blocked = subprocess.run(["sh", "-c", guard], input=json.dumps({"tool_input": {"command": "gh pr merge 1"}}),
                             text=True, env=env, capture_output=True, cwd=root)
    allowed = subprocess.run(["sh", "-c", guard], input=json.dumps({"tool_input": {"command": "ls"}}),
                             text=True, env=env, capture_output=True, cwd=root)
    assert blocked.returncode == 2 and allowed.returncode == 0


def test_launcher_prefers_repo_venv_in_path_with_spaces(tmp_path):
    import shutil
    import subprocess
    import venv
    root = tmp_path / "My Projects" / "repo"
    shutil.copytree(Path(__file__).resolve().parents[1] / "scripts", root / "scripts")
    venv.create(root / ".venv", with_pip=False)
    out = subprocess.run(["sh", str(root / "scripts/run_py.sh"), "-c", "import sys; print(sys.prefix)"],
                         capture_output=True, text=True, check=True).stdout.strip()
    assert Path(out).resolve() == (root / ".venv").resolve()
