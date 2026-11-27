#!/usr/bin/env python3
"""GitHub Actions orchestrator for the implementer / independent-reviewer agent (issue-driven task queue).

The Claude step itself runs with NO GitHub credentials: it can only edit and commit locally. This script runs before
and after it with the workflow token, and is the only code that touches GitHub:

prepare  --issue N  Authorise (issue author == repository owner, open, labelled ``agent-task``, not finished), enforce
                    the attempt limit, check out or create ``agent/issue-N`` (resume = existing branch), write the
                    issue text verbatim to ``review_requests/ISSUE-N.md`` and register task ``ISSUE-N``.
finalize --issue N  Commit leftovers, refuse to push if any secret value appears in the branch diff, push ONLY
                    ``agent/issue-N``, then act on the recorded task state:
                      passed                      -> open a PR (never merged here), label agent-needs-approval
                      escalated/blocked/no_model  -> label agent-blocked, comment with open findings
                      unfinished (budget, turns, timeout) -> re-dispatch once more up to the attempt limit, else block
                    Every outcome is an issue comment mentioning the owner (GitHub mobile push notification), then
                    the next queued issue is dispatched, so the queue drains one task at a time.
next                Dispatch the oldest queued owner issue, if any. Does nothing unless the repository variable
                    AGENT_ACTIONS_ENABLED (env AGENT_ACTIONS_ENABLED) is 'true'; it is NOT set (see docs/AGENT_QUEUE.md).

Environment: GH_TOKEN, GITHUB_REPOSITORY, OWNER, AGENT_MAX_ATTEMPTS (default 2), SECRET_VALUES (newline list).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUEUED, RUNNING = "agent-task", "agent-running"
FINISHED = ("agent-needs-approval", "agent-blocked", "agent-done")
LABELS = {QUEUED: "1d76db", RUNNING: "fbca04", "agent-needs-approval": "0e8a16", "agent-blocked": "d93f0b",
          "agent-done": "cccccc"}
WORKFLOW = "agent-task.yml"


def sh(*cmd, check=True, cwd=None, env=None) -> str:
    r = subprocess.run(list(cmd), cwd=cwd or ROOT, capture_output=True, text=True, env=env)
    if check and r.returncode:
        raise SystemExit(f"command failed ({r.returncode}): {' '.join(cmd[:3])} ...\n{r.stderr[-2000:]}")
    return r.stdout.strip()


def gh(*a, check=True) -> str:
    return sh("gh", *a, check=check)


def git(*a, check=True) -> str:
    return sh("git", *a, check=check)


def output(**kv):
    p = os.environ.get("GITHUB_OUTPUT")
    lines = "".join(f"{k}={v}\n" for k, v in kv.items())
    if p:
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(lines)
    print(lines, end="")


def issue(n: int) -> dict:
    return json.loads(gh("issue", "view", str(n), "--json", "number,title,body,author,state,labels"))


def labels_of(i: dict) -> set:
    return {l["name"] for l in i.get("labels", [])}


def comment(n: int, text: str):
    gh("issue", "comment", str(n), "--body", f"@{os.environ['OWNER']} {text}\n\n_agent run: {run_url()}_")


def run_url() -> str:
    return (f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{os.environ.get('GITHUB_REPOSITORY', '')}"
            f"/actions/runs/{os.environ.get('GITHUB_RUN_ID', 'local')}")


def relabel(n: int, add=(), remove=()):
    for name in add:
        gh("label", "create", name, "--color", LABELS.get(name, "ededed"), "--force", check=False)
    args = ["issue", "edit", str(n)]
    for name in add:
        args += ["--add-label", name]
    for name in remove:
        args += ["--remove-label", name]
    gh(*args, check=False)


def attempts_file(n: int) -> Path:
    return ROOT / "review_requests" / f"ISSUE-{n}.attempts"


def authorise(i: dict) -> str:
    """'' when the issue may run now, else the reason it may not."""
    if i["author"]["login"].lower() != os.environ["OWNER"].lower():
        return "issue author is not the repository owner"
    if i["state"].upper() != "OPEN":
        return "issue is closed"
    ls = labels_of(i)
    if QUEUED not in ls:
        return f"issue is not labelled {QUEUED}"
    done = ls.intersection(FINISHED)
    if done:
        return f"issue already finished ({', '.join(sorted(done))})"
    return ""


def cmd_prepare(n: int):
    i = issue(n)
    why = authorise(i)
    if why:
        print(f"skip #{n}: {why}")
        return output(proceed="false")
    branch = f"agent/issue-{n}"
    git("fetch", "origin", "main", check=False)
    if git("ls-remote", "--heads", "origin", branch):
        git("fetch", "origin", branch)
        git("checkout", "-B", branch, "FETCH_HEAD")                 # resume earlier progress
    else:
        git("checkout", "-B", branch, "origin/main")
    att = attempts_file(n)
    done = int(att.read_text()) if att.exists() else 0
    limit = int(os.environ.get("AGENT_MAX_ATTEMPTS", "2"))
    if done >= limit:
        relabel(n, add=["agent-blocked"], remove=[RUNNING, QUEUED])
        comment(n, f"Not started: the attempt limit ({limit}) is used up. Remove `agent-blocked` and the "
                   f"`{att.name}` file on `{branch}` to allow more.")
        return output(proceed="false")
    att.parent.mkdir(exist_ok=True)
    att.write_text(str(done + 1))
    req = att.parent / f"ISSUE-{n}.md"
    if not req.exists():
        req.write_text(f"# {i['title']}\n\n{i['body']}\n\n(GitHub issue #{n}, opened by the repository owner)\n",
                       encoding="utf-8")
    if not (ROOT / ".claude/review/tasks" / f"ISSUE-{n}.json").exists():
        sh(sys.executable, "scripts/review_workflow.py", "start", f"ISSUE-{n}", "--title", i["title"][:120],
           "--requirements", str(req))
    git("add", "-A", "review_requests", ".claude/review")
    git("commit", "-qm", f"Agent: register task ISSUE-{n} (attempt {done + 1}/{limit})", check=False)
    relabel(n, add=[RUNNING])
    if done == 0:
        comment(n, f"Started task ISSUE-{n} on branch `{branch}` (attempt 1/{limit}). I will comment again when it "
                   "is approved, blocked or needs you.")
    output(proceed="true", branch=branch, task=f"ISSUE-{n}", attempt=str(done + 1))


def task_state(n: int) -> dict:
    p = ROOT / ".claude/review/tasks" / f"ISSUE-{n}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"state": "missing", "findings": []}


def leaked(diff: str) -> bool:
    return any(s and len(s) >= 8 and s in diff for s in os.environ.get("SECRET_VALUES", "").splitlines())


def cmd_finalize(n: int, claude_exit: int):
    branch = f"agent/issue-{n}"
    if git("rev-parse", "--abbrev-ref", "HEAD") != branch:
        raise SystemExit(f"refusing to finalize: not on {branch}")
    git("add", "-A")
    git("commit", "-qm", f"Agent: save progress on ISSUE-{n}", check=False)
    if leaked(git("log", "-p", "origin/main..HEAD", check=False)):
        relabel(n, add=["agent-blocked"], remove=[RUNNING])
        comment(n, "Stopped: a secret value appeared in the agent's changes, so nothing was pushed. Please review.")
        raise SystemExit("secret detected in branch diff; push refused")
    token = os.environ["GH_TOKEN"]
    remote = f"https://x-access-token:{token}@github.com/{os.environ['GITHUB_REPOSITORY']}.git"
    git("push", remote, f"HEAD:refs/heads/{branch}")   # fast-forward only, and only ever the agent branch
    t = task_state(n)
    state = t["state"]
    open_f = [f for f in t.get("findings", []) if f.get("status") == "open"]
    fl = "\n".join(f"- {f['id']} ({f['severity']}) {f['location']}: {f['explanation'][:200]}" for f in open_f)
    refusal = ROOT / "review_requests" / f"ISSUE-{n}.refusal.md"
    limit = int(os.environ.get("AGENT_MAX_ATTEMPTS", "2"))
    attempt = int(attempts_file(n).read_text()) if attempts_file(n).exists() else 1
    if state == "passed":
        pr = gh("pr", "list", "--head", branch, "--json", "url", "--jq", ".[0].url", check=False)
        if not pr:
            pr = gh("pr", "create", "--base", "main", "--head", branch, "--title", f"Agent: {issue(n)['title']} (#{n})",
                    "--body", f"Closes #{n} once you merge it.\n\nImplemented and independently reviewed "
                    f"(task ISSUE-{n}, cycle {t['cycle']}/3). Review record: `.claude/review/tasks/ISSUE-{n}.json`."
                    f"\n\nNot merged: merging needs your approval.")
        relabel(n, add=["agent-needs-approval"], remove=[RUNNING, QUEUED])
        comment(n, f"APPROVED by the independent reviewer. Pull request ready for your merge decision: {pr}"
                   + (f"\n\nOpen low/medium findings (non-blocking):\n{fl}" if fl else ""))
    elif refusal.exists():
        relabel(n, add=["agent-blocked"], remove=[RUNNING, QUEUED])
        comment(n, "Not implemented. The agent declined this request:\n\n" + refusal.read_text()[:1500])
    elif state in ("escalated", "blocked", "no_model_improvement"):
        relabel(n, add=["agent-blocked"], remove=[RUNNING, QUEUED])
        comment(n, f"NOT APPROVED: task ended `{state}`. {t.get('escalation', '')}\n\nOpen findings:\n{fl or '- none'}"
                   f"\n\nBranch `{branch}` keeps the work. Reply with guidance and re-add `{QUEUED}` to retry.")
    elif attempt < limit:
        relabel(n, remove=[RUNNING])
        gh("workflow", "run", WORKFLOW, "-f", f"issue={n}")
        print(f"#{n} unfinished ({state}, claude exit {claude_exit}); resuming (attempt {attempt + 1}/{limit})")
        return
    else:
        relabel(n, add=["agent-blocked"], remove=[RUNNING, QUEUED])
        comment(n, f"Stopped unfinished after {attempt} attempt(s) (state `{state}`, budget/turn/time limit reached)."
                   f" Progress is saved on `{branch}`. Remove `agent-blocked` and re-add `{QUEUED}` to continue.")
    cmd_next()


def actions_enabled() -> bool:
    return os.environ.get("AGENT_ACTIONS_ENABLED", "").strip().lower() == "true"


def cmd_next():
    if not actions_enabled():
        print("queue dispatch disabled (AGENT_ACTIONS_ENABLED is not 'true'); use scripts/agent_queue.py locally")
        return
    raw = gh("issue", "list", "--state", "open", "--label", QUEUED, "--json", "number,author,labels",
             "--limit", "50", check=False) or "[]"
    owner = os.environ["OWNER"].lower()
    for i in sorted(json.loads(raw), key=lambda x: x["number"]):
        if i["author"]["login"].lower() == owner and not labels_of(i).intersection((RUNNING,) + FINISHED):
            gh("workflow", "run", WORKFLOW, "-f", f"issue={i['number']}")
            print(f"dispatched next queued issue #{i['number']}")
            return
    print("queue empty")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare"); p.add_argument("--issue", type=int, required=True)
    f = sub.add_parser("finalize"); f.add_argument("--issue", type=int, required=True)
    f.add_argument("--claude-exit", type=int, default=0)
    sub.add_parser("next")
    a = ap.parse_args(argv)
    if a.cmd == "prepare":
        cmd_prepare(a.issue)
    elif a.cmd == "finalize":
        cmd_finalize(a.issue, a.claude_exit)
    else:
        cmd_next()
    return 0


if __name__ == "__main__":
    sys.exit(main())
