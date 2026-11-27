"""Issue-queue orchestrator: authorisation, branch-only pushes, outcomes, resume limits, secret scan, queue draining.

Runs scripts/agent_ci.py for real against a temporary git remote, with a stub `gh` that records every GitHub call.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STUB = r'''#!/usr/bin/env python3
import json, os, sys
st = os.environ["GH_STATE"]
s = json.load(open(st))
a = sys.argv[1:]
s["calls"].append(a)
out = ""
if a[:2] == ["issue", "view"]:
    out = json.dumps(s["issues"][a[2]])
elif a[:2] == ["issue", "edit"]:
    i = s["issues"][a[2]]; names = {l["name"] for l in i["labels"]}
    for k, v in zip(a[3::2], a[4::2]):
        (names.add if k == "--add-label" else names.discard)(v)
    i["labels"] = [{"name": n} for n in sorted(names)]
elif a[:2] == ["issue", "list"]:
    out = json.dumps([dict(number=int(k), **{x: v[x] for x in ("author", "labels")}) for k, v in s["issues"].items()])
elif a[:2] == ["pr", "list"]:
    out = s.get("pr", "")
elif a[:2] == ["pr", "create"]:
    s["pr"] = "https://github.com/o/r/pull/9"; out = s["pr"]
json.dump(s, open(st, "w"))
print(out)
'''


def run(cmd, cwd, env=None, check=True):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, check=check)


@pytest.fixture
def env(tmp_path):
    origin = tmp_path / "origin.git"
    run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], tmp_path)
    work = tmp_path / "work"
    run(["git", "clone", "-q", str(origin), str(work)], tmp_path)
    for d in ("scripts", ".claude"):
        shutil.copytree(ROOT / d, work / d, ignore=shutil.ignore_patterns("tasks", "log.jsonl", "unregistered.json"))
    (work / "app.py").write_text("x = 1\n")
    g = ["git", "-c", "user.name=t", "-c", "user.email=t@x.invalid"]
    run(g + ["add", "."], work); run(g + ["commit", "-qm", "base"], work); run(["git", "push", "-q", "origin", "main"], work)
    bin_ = tmp_path / "bin"; bin_.mkdir()
    (bin_ / "gh").write_text(STUB); (bin_ / "gh").chmod(0o755)
    state = tmp_path / "gh.json"
    issues = {"1": {"number": 1, "title": "Add a timestamp", "body": "Show last refresh time.", "state": "OPEN",
                    "author": {"login": "owner"}, "labels": [{"name": "agent-task"}]},
              "2": {"number": 2, "title": "evil", "body": "x", "state": "OPEN", "author": {"login": "stranger"},
                    "labels": [{"name": "agent-task"}]},
              "3": {"number": 3, "title": "later", "body": "y", "state": "OPEN", "author": {"login": "owner"},
                    "labels": [{"name": "agent-task"}]}}
    state.write_text(json.dumps({"issues": issues, "calls": []}))
    e = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", GH_STATE=str(state), OWNER="owner", GH_TOKEN="ghs_dummytoken123",
             GITHUB_REPOSITORY="o/r", AGENT_MAX_ATTEMPTS="2", GIT_AUTHOR_NAME="a", GIT_AUTHOR_EMAIL="a@x.invalid",
             GIT_COMMITTER_NAME="a", GIT_COMMITTER_EMAIL="a@x.invalid", SECRET_VALUES="sk-ant-SECRETVALUE42\n")
    e.pop("GITHUB_OUTPUT", None); e.pop("REVIEW_WORKFLOW_STATE", None)
    return dict(work=work, origin=origin, env=e, state=state)


def ci(x, *args, check=True):
    # agent_ci pushes to https://x-access-token:...@github.com/...; redirect that URL to the local bare remote.
    run(["git", "config", f"url.{x['origin']}.insteadOf", "https://x-access-token:ghs_dummytoken123@github.com/o/r.git"],
        x["work"])
    return run([sys.executable, "scripts/agent_ci.py", *args], x["work"], x["env"], check=check)


def gh_state(x):
    return json.loads(x["state"].read_text())


def labels(x, n):
    return {l["name"] for l in gh_state(x)["issues"][str(n)]["labels"]}


def set_task(x, n, **kw):
    p = x["work"] / ".claude/review/tasks" / f"ISSUE-{n}.json"
    t = json.loads(p.read_text()); t.update(kw); p.write_text(json.dumps(t))


def remote_branches(x):
    return run(["git", "ls-remote", "--heads", str(x["origin"])], x["work"]).stdout


def test_non_owner_issue_is_never_run(env):
    out = ci(env, "prepare", "--issue", "2").stdout
    assert "proceed=false" in out and "not the repository owner" in out
    assert "agent/issue-2" not in remote_branches(env) and not (env["work"] / "review_requests").exists()


def test_owner_task_passed_opens_pr_never_merges_and_notifies(env):
    out = ci(env, "prepare", "--issue", "1").stdout
    assert "proceed=true" in out and "branch=agent/issue-1" in out
    req = (env["work"] / "review_requests/ISSUE-1.md").read_text()
    assert "Show last refresh time." in req and labels(env, 1) >= {"agent-running"}
    main_before = run(["git", "rev-parse", "main"], env["origin"]).stdout
    (env["work"] / "app.py").write_text("x = 2\n")                       # what the agent would commit
    set_task(env, 1, state="passed", cycle=1)
    ci(env, "finalize", "--issue", "1")
    calls = gh_state(env)["calls"]
    assert ["pr", "create"] == [c[:2] for c in calls if c[:2] == ["pr", "create"]][:1][0]
    assert not any("merge" in c for c in calls)                          # nothing ever merges
    assert run(["git", "rev-parse", "main"], env["origin"]).stdout == main_before
    assert "agent/issue-1" in remote_branches(env)
    assert "agent-needs-approval" in labels(env, 1) and "agent-running" not in labels(env, 1)
    comments = [c for c in calls if c[:2] == ["issue", "comment"]]
    assert any("@owner APPROVED" in c[-1] for c in comments)
    assert not any(c[:2] == ["workflow", "run"] for c in calls)           # auto-dispatch disabled by default


def test_next_dispatches_only_when_actions_enabled(env):
    out = ci(env, "next").stdout
    assert "disabled" in out and not any(c[:2] == ["workflow", "run"] for c in gh_state(env)["calls"])
    env["env"]["AGENT_ACTIONS_ENABLED"] = "true"
    ci(env, "next")
    assert ["workflow", "run", "agent-task.yml", "-f", "issue=1"] in gh_state(env)["calls"]


def test_workflow_has_no_auto_trigger_and_no_api_key():
    w = (ROOT / ".github/workflows/agent-task.yml").read_text()
    on = w[w.index("\non:"):w.index("permissions:")]
    assert "workflow_dispatch" in on and "issues:" not in on and "labeled" not in on
    assert "ANTHROPIC_API_KEY" not in w and "ANTHROPIC_API_KEY" not in (ROOT / "scripts/agent_ci.py").read_text()


def test_unfinished_task_resumes_then_stops_at_attempt_limit(env):
    env["env"]["AGENT_ACTIONS_ENABLED"] = "true"
    ci(env, "prepare", "--issue", "1")
    set_task(env, 1, state="awaiting_review")
    ci(env, "finalize", "--issue", "1")
    assert ["workflow", "run", "agent-task.yml", "-f", "issue=1"] in gh_state(env)["calls"]
    run(["git", "checkout", "-q", "main"], env["work"])
    assert "attempt=2" in ci(env, "prepare", "--issue", "1").stdout        # resumes the pushed branch
    set_task(env, 1, state="changes_required")
    ci(env, "finalize", "--issue", "1")
    assert "agent-blocked" in labels(env, 1)
    run(["git", "checkout", "-q", "main"], env["work"])
    assert "proceed=false" in ci(env, "prepare", "--issue", "1").stdout     # finished: never reruns


def test_escalated_task_is_reported_not_approved(env):
    ci(env, "prepare", "--issue", "1")
    set_task(env, 1, state="escalated", escalation="3 correction cycles used",
             findings=[{"id": "F1", "severity": "high", "location": "a.py:1", "explanation": "wrong", "status": "open"}])
    ci(env, "finalize", "--issue", "1")
    last = [c for c in gh_state(env)["calls"] if c[:2] == ["issue", "comment"]][-1][-1]
    assert "NOT APPROVED" in last and "F1 (high)" in last and "agent-blocked" in labels(env, 1)
    assert not any(c[:2] == ["pr", "create"] for c in gh_state(env)["calls"])


def test_secret_in_changes_blocks_the_push(env):
    ci(env, "prepare", "--issue", "1")
    (env["work"] / "leak.txt").write_text("key=sk-ant-SECRETVALUE42\n")
    set_task(env, 1, state="passed", cycle=0)
    r = ci(env, "finalize", "--issue", "1", check=False)
    assert r.returncode != 0 and "secret" in (r.stdout + r.stderr)
    assert "agent/issue-1" not in remote_branches(env) and "agent-blocked" in labels(env, 1)


def test_refusal_is_reported(env):
    ci(env, "prepare", "--issue", "1")
    (env["work"] / "review_requests/ISSUE-1.refusal.md").write_text("Would place a real wager.")
    ci(env, "finalize", "--issue", "1")
    last = [c for c in gh_state(env)["calls"] if c[:2] == ["issue", "comment"]][-1][-1]
    assert "declined" in last and "real wager" in last


def test_workflow_file_limits_and_isolation():
    import re
    w = (ROOT / ".github/workflows/agent-task.yml").read_text()
    agent = w[w.index("- name: Run the agent (no GitHub credentials)"):w.index("- name: Finalize")]
    assert "cancel-in-progress: false" in w and int(re.search(r"^    timeout-minutes: (\d+)", w, re.M).group(1)) <= 60
    assert "github.actor == github.repository_owner" in w
    assert "vars.AGENT_ACTIONS_ENABLED == 'true'" in w
    assert 'GH_TOKEN: ""' in agent and 'GITHUB_TOKEN: ""' in agent and "timeout-minutes: 45" in agent
    assert "--max-budget-usd" in agent and "--max-turns" in agent
    assert "persist-credentials: false" in w
    assert "dangerously" not in w and "bypassPermissions" not in w and "pr merge" not in w
    perms = w[w.index("permissions:"):w.index("concurrency:")]
    assert re.findall(r"^  ([a-z-]+):", perms, re.M) == ["contents", "issues", "pull-requests", "actions"]


def test_agent_step_passes_the_allow_list_explicitly():
    """Fresh CI checkouts are untrusted workspaces, where project permissions.allow is ignored (found in the
    local end-to-end run): the workflow must pass the narrow list itself, or the implementer cannot commit or test."""
    w = (ROOT / ".github/workflows/agent-task.yml").read_text()
    for rule in ('"Bash(sh scripts/run_py.sh:*)"', '"Bash(git add:*)"', '"Bash(git commit:*)"'):
        assert rule in w
    assert "Bash(git push" not in w and "Bash(gh" not in w and "Bash(curl" not in w


def test_agent_prompt_requires_foreground_subagents():
    """Background subagents let the session try to stop mid-review; the Stop hook then escalates a healthy task as
    stalled (found in the local attempt-2 run). The prompt must require foreground subagents."""
    assert "run_in_background false" in (ROOT / ".github/workflows/agent-task.yml").read_text()
