"""Local agent queue (scripts/agent_queue.py): lock/stale lock, duplicates, owner-only, result schema, secret scan,
API-key guard, resume, status generation, workflow lockdown, production isolation. `gh` is stubbed; no network."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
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
def names(i): return {l["name"] for l in i["labels"]}
if a[:2] == ["repo", "view"]:
    out = json.dumps({"owner": {"login": "owner"}})
elif a[:2] == ["issue", "view"]:
    out = json.dumps(s["issues"][a[2]])
elif a[:2] == ["issue", "edit"]:
    if os.environ.get("GH_FAIL_EDIT"):
        sys.stderr.write("boom\n"); json.dump(s, open(st, "w")); sys.exit(1)
    i = s["issues"][a[2]]; n = names(i)
    for k, v in zip(a[3::2], a[4::2]):
        (n.add if k == "--add-label" else n.discard)(v)
    i["labels"] = [{"name": x} for x in sorted(n)]
elif a[:2] == ["issue", "comment"]:
    s["issues"][a[2]]["comments"].append({"body": a[a.index("--body") + 1]})
elif a[:2] == ["issue", "list"]:
    lab = a[a.index("--label") + 1] if "--label" in a else None
    st_ = a[a.index("--state") + 1]
    out = json.dumps([dict(v) for v in s["issues"].values()
                      if (lab is None or lab in names(v)) and (st_ == "all" or v["state"].lower() == st_)])
elif a[:2] == ["issue", "create"]:
    k = str(max(map(int, s["issues"])) + 1)
    body = open(a[a.index("--body-file") + 1]).read()
    s["issues"][k] = {"number": int(k), "title": a[a.index("--title") + 1], "body": body, "state": "OPEN",
                      "author": {"login": "owner"}, "labels": [{"name": "agent-task"}], "comments": [], "url": "u/" + k}
    out = "https://github.com/o/r/issues/" + k
json.dump(s, open(st, "w"))
print(out)
'''
HOST = re.sub(r"\s", "_", socket.gethostname())


def iso(delta=timedelta(0)):
    return (datetime.now(timezone.utc) - delta).strftime("%Y-%m-%dT%H:%M:%SZ")


def issue(n, author="owner", labels=("agent-task",), state="OPEN", comments=(), title="t", body="b", closed=None):
    return {"number": n, "title": title, "body": body, "state": state, "author": {"login": author},
            "labels": [{"name": x} for x in labels], "comments": list(comments), "url": f"https://x/{n}",
            "closedAt": closed}


@pytest.fixture
def q(tmp_path):
    work = tmp_path / "work"
    (work / "scripts").mkdir(parents=True)
    for f in ("agent_queue.py", "agent_ci.py", "review_workflow.py"):
        shutil.copy(ROOT / "scripts" / f, work / "scripts" / f)
    (work / ".claude/review").mkdir(parents=True)
    bin_ = tmp_path / "bin"; bin_.mkdir()
    (bin_ / "gh").write_text(STUB); (bin_ / "gh").chmod(0o755)
    state = tmp_path / "gh.json"
    state.write_text(json.dumps({"issues": {"1": issue(1, title="Add stamp", body="Show time.")}, "calls": []}))
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", GH_STATE=str(state), OWNER="owner",
               AGENT_SESSION_ID="sess-A", SECRET_VALUES="sk-ant-SECRETVALUE42\n")
    for k in ("ANTHROPIC_API_KEY", "REVIEW_WORKFLOW_STATE", "GITHUB_OUTPUT"):
        env.pop(k, None)
    return dict(work=work, env=env, state=state)


def run(q, *args, check=True, env=None):
    r = subprocess.run([sys.executable, "scripts/agent_queue.py", *args], cwd=q["work"], env=env or q["env"],
                       capture_output=True, text=True)
    if check:
        assert r.returncode == 0, r.stdout + r.stderr
    return r


def st(q):
    return json.loads(q["state"].read_text())


def put(q, n, **kw):
    s = st(q); s["issues"][str(n)] = issue(n, **kw); q["state"].write_text(json.dumps(s))


def labels(q, n):
    return {l["name"] for l in st(q)["issues"][str(n)]["labels"]}


def claim_comment(sess, host, at):
    return {"body": f"x\n<!-- agent-claim session={sess} host={host} at={at} -->"}


def test_claim_locks_and_refuses_second_claim(q):
    run(q, "claim", "1")
    assert "agent-running" in labels(q, 1)
    assert any("sess-A" in c["body"] and "UTC" in c["body"] for c in st(q)["issues"]["1"]["comments"])
    r = run(q, "claim", "1", check=False)
    assert r.returncode != 0 and "already locked" in r.stderr + r.stdout
    assert "#1" not in run(q, "list").stdout            # locked issues are not listed


def test_stale_lock_needs_force_stale(q):
    put(q, 1, labels=("agent-task", "agent-running"), comments=[claim_comment("old", "other", iso(timedelta(hours=9)))])
    r = run(q, "claim", "1", check=False)
    assert r.returncode != 0 and "--force-stale" in r.stderr + r.stdout
    run(q, "claim", "1", "--force-stale")
    assert "sess-A" in st(q)["issues"]["1"]["comments"][-1]["body"]
    # a fresh lock is never taken over, even with --force-stale
    put(q, 1, labels=("agent-task", "agent-running"), comments=[claim_comment("old", "other", iso())])
    assert run(q, "claim", "1", "--force-stale", check=False).returncode != 0


def test_owner_only_and_finished_refused(q):
    put(q, 2, author="stranger")
    assert run(q, "claim", "2", check=False).returncode != 0 and "owner" in run(q, "claim", "2", check=False).stderr
    assert run(q, "register", "2", check=False).returncode != 0
    assert "#2" not in run(q, "list").stdout
    put(q, 3, labels=("agent-task", "agent-done"))
    assert run(q, "claim", "3", check=False).returncode != 0


def test_api_key_guard_aborts_everything(q):
    env = dict(q["env"], ANTHROPIC_API_KEY="sk-ant-whatever")
    for cmd in (["list"], ["status"], ["claim", "1"]):
        r = run(q, *cmd, check=False, env=env)
        assert r.returncode != 0 and "bill" in r.stderr
    assert st(q)["calls"] == []
    assert not re.search(r"\bclaude\b\s*(-p|--)|subprocess.*claude", (ROOT / "scripts/agent_queue.py").read_text())


def test_register_is_idempotent_and_verbatim(q):
    run(q, "register", "1"); run(q, "register", "1")
    req = (q["work"] / "review_requests/ISSUE-1.md").read_text()
    assert "Show time." in req and "# Add stamp" in req
    t = json.loads((q["work"] / ".claude/review/tasks/ISSUE-1.json").read_text())
    assert t["id"] == "ISSUE-1" and t["state"] == "implementing" and "Show time." in t["requirements"]


def finish(q, n=1, state="passed", findings=(), **kw):
    run(q, "register", str(n))
    p = q["work"] / f".claude/review/tasks/ISSUE-{n}.json"
    t = json.loads(p.read_text())
    t.update(state=state, cycle=1, findings=list(findings), branch="agent/issue-1",
             handoffs=[{"head": "a" * 40, "text": "## Requirements addressed\nx\n## Results\n12 passed\n## Known\nnone"}],
             reviews=[{"verdict": "PASS"}], **kw)
    p.write_text(json.dumps(t))


def test_publish_writes_valid_schema_and_labels(q):
    run(q, "claim", "1")
    finish(q, findings=[{"id": "F1", "severity": "low", "status": "open", "location": "a:1", "explanation": "e"}])
    run(q, "publish", "1")
    r = json.loads((q["work"] / "results/tasks/ISSUE-1.json").read_text())
    sys.path.insert(0, str(ROOT / "scripts"))
    import agent_queue
    assert agent_queue.validate_result(r) == []
    assert r["schema_version"] == 1 and r["task_id"] == "ISSUE-1" and r["verdict"] == "PASS"
    assert r["findings"] == [{"id": "F1", "severity": "low", "status": "open"}]
    assert r["commit"] == "a" * 40 and "12 passed" in r["tests_summary"] and r["links"]["issue"] == "https://x/1"
    assert labels(q, 1) >= {"agent-needs-approval"} and not labels(q, 1) & {"agent-running", "agent-task"}
    assert "results/tasks/ISSUE-1.json" in st(q)["issues"]["1"]["comments"][-1]["body"]
    bad = dict(r); del bad["commit"]; bad["findings"] = [{"id": "F1"}]
    assert agent_queue.validate_result(bad)


def test_publish_blocked_states_and_unfinished_refused(q):
    run(q, "register", "1")
    assert run(q, "publish", "1", check=False).returncode != 0          # still implementing
    finish(q, state="escalated", escalation="3 cycles used")
    run(q, "publish", "1")
    assert "agent-blocked" in labels(q, 1)
    assert "3 cycles used" in json.loads((q["work"] / "results/tasks/ISSUE-1.json").read_text())["blockers"]


def test_secret_scan_blocks_publish(q):
    finish(q, findings=[{"id": "F1", "severity": "low", "status": "open", "location": "a", "explanation": "e"}])
    p = q["work"] / ".claude/review/tasks/ISSUE-1.json"
    t = json.loads(p.read_text()); t["handoffs"][0]["text"] += "\n## Results\nkey sk-ant-SECRETVALUE42"
    p.write_text(json.dumps(t))
    r = run(q, "publish", "1", check=False)
    assert r.returncode != 0 and "secret" in r.stderr
    assert not (q["work"] / "results").exists()
    assert not any(c[:2] == ["issue", "comment"] for c in st(q)["calls"])


def test_resume_lists_only_my_unfinished_claims(q):
    put(q, 1, labels=("agent-task", "agent-running"), comments=[claim_comment("s", HOST, iso())])
    put(q, 2, labels=("agent-task", "agent-running"), comments=[claim_comment("s", "other-box", iso())])
    out = run(q, "resume").stdout
    assert "#1" in out and "#2" not in out
    finish(q); run(q, "publish", "1")
    assert "nothing to resume" in run(q, "resume").stdout or "#1" not in run(q, "resume").stdout


def test_create_prevents_duplicates(q, tmp_path):
    body = tmp_path / "b.md"; body.write_text("do the thing")
    run(q, "create", "--title", "[agent] Add Weather!", "--body-file", str(body))
    key = re.search(r"agent-task-key: ([0-9a-f]{12})", st(q)["issues"]["2"]["body"]).group(1)
    r = run(q, "create", "--title", "add   weather", "--body-file", str(body), check=False)
    assert r.returncode != 0 and "duplicate" in r.stderr
    put(q, 2, state="CLOSED", closed=iso(timedelta(days=2)), body=f"x <!-- agent-task-key: {key} -->")
    assert run(q, "create", "--title", "Add weather", "--body-file", str(body), check=False).returncode != 0
    put(q, 2, state="CLOSED", closed=iso(timedelta(days=60)), body=f"x <!-- agent-task-key: {key} -->")
    run(q, "create", "--title", "Add weather", "--body-file", str(body))
    assert "agent-task" in labels(q, 3)


def test_status_generates_and_preserves_manual_section(q):
    finish(q)
    run(q, "status")
    p = q["work"] / "docs/PROJECT_STATUS.md"
    t = p.read_text()
    assert "| ISSUE-1 |" in t and "GENERATED:BEGIN" in t and "MANUAL:BEGIN" in t
    for s in ("bdd63277da74b033", "c76085ee4ff540a2", "914f7b9", "11cc149", "e8de39c", "226 of 892"):
        assert s in t
    p.write_text(t.replace("Stage 3: nothing promoted.", "Stage 3: nothing promoted. EDITED"))
    run(q, "status")
    assert "EDITED" in p.read_text()


def test_template_and_docs_exist():
    tpl = (ROOT / ".github/ISSUE_TEMPLATE/agent-task.yml").read_text()
    assert 'labels: ["agent-task"]' in tpl
    for f in ("goal", "acceptance", "scope", "restrictions", "priority"):
        assert f"id: {f}" in tpl
    assert "$0" in tpl or "Cost: $0" in tpl


def test_production_isolation():
    for p in (ROOT / "nflbet").rglob("*.py"):
        t = p.read_text(encoding="utf-8")
        assert not re.search(r"agent_queue|agent_ci|review_workflow", t), p


def test_claim_aborts_without_comment_when_label_edit_fails(q):
    r = run(q, "claim", "1", check=False, env=dict(q["env"], GH_FAIL_EDIT="1"))
    assert r.returncode != 0 and "claimed" not in r.stdout
    assert not any(c[:2] == ["issue", "comment"] for c in st(q)["calls"])
    assert "agent-running" not in labels(q, 1)


def test_publish_reports_relabel_failure(q):
    finish(q)
    r = run(q, "publish", "1", check=False, env=dict(q["env"], GH_FAIL_EDIT="1"))
    assert r.returncode != 0 and "published" not in r.stdout


def test_register_refuses_secret_in_issue_text(q):
    put(q, 1, body="token sk-ant-SECRETVALUE42 here")
    r = run(q, "register", "1", check=False)
    assert r.returncode != 0 and "secret" in r.stderr
    assert not (q["work"] / "review_requests").exists()
