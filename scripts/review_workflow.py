#!/usr/bin/env python3
"""Implementer -> independent reviewer -> implementer coordinator (durable state + Stop-hook enforcement).

State lives in versioned files under ``.claude/review/``:
  tasks/<id>.json   one record per task: requirements, every handoff, every review, findings and their resolution
  log.jsonl         append-only event log (never rewritten)

Task states
  implementing      work in progress (no review is forced: unfinished work is never reviewed)
  awaiting_review   implementer handed off -> the independent reviewer must run next
  changes_required  reviewer returned defects -> the implementer must correct them and hand off again
  passed | no_model_improvement | blocked | escalated   terminal (escalated = 3 cycles used or progress stalled)

Commands (run from the repository root)
  start ID --title T --requirements FILE      register a task (requirements copied verbatim into the record)
  handoff ID --file HANDOFF.md                implementer handoff; correction handoffs must answer every open finding
  review ID --verdict V --file REVIEW.json    record the reviewer's verdict and findings (validated)
  status [ID]                                 show state; what must happen next
  stop-check                                  Stop hook: blocks the session from ending while a review or a
                                              correction is due (exit 2 + instruction); never loops forever

Limits (enforced here, not just written down)
  * at most MAX_CYCLES (3) correction-and-review cycles per task, then the task is escalated to the user;
  * a task blocked twice by the Stop hook in the same state without progress is escalated as stalled;
  * the hook only routes work that already exists; it never creates tasks.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = Path(os.environ.get("REVIEW_WORKFLOW_STATE") or ROOT / ".claude" / "review")   # override for tests
MAX_CYCLES = 3
WF = "sh scripts/run_py.sh scripts/review_workflow.py"   # works on Windows Git Bash, Linux and macOS
VERDICTS = {"PASS", "CHANGES REQUIRED", "BLOCKED", "NO DEMONSTRATED MODEL IMPROVEMENT"}
SEVERITIES = {"critical", "high", "medium", "low"}
FINDING_FIELDS = ("id", "severity", "location", "explanation", "correction", "verification")
TERMINAL = {"passed", "no_model_improvement", "blocked", "escalated"}
HANDOFF_SECTIONS = ("requirements addressed", "changed files", "commands", "results", "known")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tasks_dir(root=None) -> Path:
    d = Path(root or STATE) / "tasks"
    d.mkdir(parents=True, exist_ok=True)
    return d


def log(event: dict, root=None):
    p = Path(root or STATE) / "log.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": now(), **event}, sort_keys=True) + "\n")


def load(tid: str, root=None) -> dict:
    p = tasks_dir(root) / f"{tid}.json"
    if not p.exists():
        raise SystemExit(f"unknown task {tid!r}")
    return json.loads(p.read_text(encoding="utf-8"))


def save(t: dict, root=None):
    p = tasks_dir(root) / f"{t['id']}.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(t, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(p)


def git(*a) -> str:
    try:
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, timeout=30).stdout.strip()
    except Exception:
        return ""


def open_findings(t: dict) -> list:
    return [f for f in t["findings"] if f["status"] == "open"]


# ------------------------------------------------------------------------------------------------ commands --

def cmd_start(a, root=None):
    p = tasks_dir(root) / f"{a.id}.json"
    if p.exists():
        raise SystemExit(f"task {a.id} already exists")
    req = Path(a.requirements).read_text(encoding="utf-8")
    t = {"id": a.id, "title": a.title, "state": "implementing", "cycle": 0, "created": now(),
         "branch": git("rev-parse", "--abbrev-ref", "HEAD"), "base": git("rev-parse", "HEAD"),
         "requirements": req, "handoffs": [], "reviews": [], "findings": [], "hook_blocks": {}}
    save(t, root)
    log({"task": a.id, "event": "start", "title": a.title}, root)
    print(f"task {a.id} started (state implementing)")


def cmd_handoff(a, root=None):
    t = load(a.id, root)
    if t["state"] not in ("implementing", "changes_required"):
        raise SystemExit(f"task {a.id} is {t['state']}: a handoff is not expected now")
    text = Path(a.file).read_text(encoding="utf-8")
    missing = [s for s in HANDOFF_SECTIONS if s not in text.lower()]
    if missing:
        raise SystemExit(f"handoff lacks required sections: {missing}")
    if t["state"] == "changes_required":
        unanswered = [f["id"] for f in open_findings(t) if f["id"] not in text]
        if unanswered:
            raise SystemExit(f"correction handoff must address every open finding; missing {unanswered}")
    head = git("rev-parse", "HEAD")
    diff = git("diff", t["base"], "--stat")
    t["handoffs"].append({"at": now(), "cycle": t["cycle"], "head": head, "text": text, "diffstat": diff,
                          "worktree_diff_sha": hashlib.sha256(git("diff", t["base"]).encode()).hexdigest()[:16]})
    t["state"] = "awaiting_review"
    t["hook_blocks"] = {}
    save(t, root)
    log({"task": a.id, "event": "handoff", "cycle": t["cycle"], "head": head}, root)
    print(f"task {a.id}: handoff recorded -> awaiting_review (cycle {t['cycle']})")


BLOCKING = ("critical", "high")
RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}


def sev(f: dict) -> str:
    return str(f.get("severity", "")).strip().lower()


def validate_review(verdict: str, review: dict) -> list:
    errs = []
    if verdict not in VERDICTS:
        errs.append(f"verdict must be one of {sorted(VERDICTS)}")
    findings = review.get("findings", [])
    for i, f in enumerate(findings):
        miss = [k for k in FINDING_FIELDS if not str(f.get(k, "")).strip()]
        if miss:
            errs.append(f"finding {i}: missing {miss}")
        if sev(f) not in SEVERITIES:
            errs.append(f"finding {i}: severity must be one of {sorted(SEVERITIES)}")
    if verdict == "CHANGES REQUIRED" and not findings:
        errs.append("CHANGES REQUIRED needs at least one actionable finding")
    if verdict == "PASS" and any(sev(f) in BLOCKING for f in findings):
        errs.append("PASS cannot carry an open critical/high finding")
    if not review.get("evidence_checked"):
        errs.append("review must list evidence_checked (what the reviewer actually examined)")
    if not review.get("commands_run") and not review.get("not_checked"):
        errs.append("review ran no commands: it must say why in not_checked")
    return errs


def cmd_review(a, root=None):
    t = load(a.id, root)
    if t["state"] != "awaiting_review":
        raise SystemExit(f"task {a.id} is {t['state']}: no review is due")
    review = json.loads(Path(a.file).read_text(encoding="utf-8"))
    errs = validate_review(a.verdict, review)
    if errs:
        raise SystemExit("invalid review: " + "; ".join(errs))
    resolved = review.get("resolved", [])
    open_ids = {f["id"] for f in open_findings(t)}
    unknown = [r for r in resolved if r not in open_ids]
    if unknown:
        raise SystemExit(f"invalid review: resolved ids {unknown} are not open findings of task {a.id}")
    t = copy.deepcopy(t)                                     # nothing is saved unless the whole review is valid
    for f in t["findings"]:
        if f["status"] == "open" and f["id"] in resolved:
            f.update(status="resolved", resolved_cycle=t["cycle"], resolved_at=now())
    both = sorted(set(resolved) & {f["id"] for f in review.get("findings", [])})
    if both:
        raise SystemExit(f"invalid review: {both} are both resolved and re-raised")
    known = {f["id"] for f in t["findings"]}
    for f in review.get("findings", []):
        stored = {**{k: f[k] for k in FINDING_FIELDS}, "severity": sev(f)}
        if f["id"] in known:
            for g in t["findings"]:
                if g["id"] == f["id"]:
                    old_sev = sev(g)
                    g.update(status="open", **stored)
                    if RANK.get(old_sev, 0) > RANK[stored["severity"]]:
                        g["severity"] = old_sev        # a re-raise never silently downgrades; resolve it instead
        else:
            t["findings"].append({**stored, "status": "open", "raised_cycle": t["cycle"]})
    if a.verdict == "PASS":
        blocking = [f["id"] for f in open_findings(t) if sev(f) in BLOCKING]
        if blocking:
            raise SystemExit(f"invalid review: PASS while critical/high findings {blocking} remain open; the "
                             f"reviewer must verify and list them in 'resolved', or return CHANGES REQUIRED")
    t["reviews"].append({"at": now(), "cycle": t["cycle"], "verdict": a.verdict, **review})
    if a.verdict == "CHANGES REQUIRED":
        t["cycle"] += 1
        t["state"] = "escalated" if t["cycle"] >= MAX_CYCLES else "changes_required"
        if t["state"] == "escalated":
            t["escalation"] = f"{MAX_CYCLES} correction-and-review cycles used; unresolved findings reported to the user"
    else:
        t["state"] = {"PASS": "passed", "BLOCKED": "blocked",
                      "NO DEMONSTRATED MODEL IMPROVEMENT": "no_model_improvement"}[a.verdict]
    t["hook_blocks"] = {}
    save(t, root)
    log({"task": a.id, "event": "review", "verdict": a.verdict, "cycle": t["cycle"], "state": t["state"],
         "open_findings": [f["id"] for f in open_findings(t)]}, root)
    print(f"task {a.id}: {a.verdict} -> {t['state']} (cycle {t['cycle']}/{MAX_CYCLES})")


def next_action(t: dict) -> str:
    s = t["state"]
    if s == "awaiting_review":
        return (f"Run the independent-reviewer subagent on task {t['id']} (cycle {t['cycle'] + 1}/{MAX_CYCLES}). Give it "
                f".claude/review/tasks/{t['id']}.json (requirements + latest handoff) and the actual diff against "
                f"{t['base'][:10]}; it must inspect code/results itself. Record its result with: {WF} review {t['id']} --verdict ... --file <review.json>")
    if s == "changes_required":
        ids = ", ".join(f["id"] for f in open_findings(t))
        return (f"Route the reviewer's findings ({ids}) for task {t['id']} to the implementer subagent. It must fix "
                f"them (or dispute with evidence), re-run checks, and hand off again with: {WF} handoff {t['id']} --file <handoff.md> (answer every finding id).")
    if s == "implementing":
        return f"Task {t['id']} is being implemented; hand off when the implementation task is complete."
    return f"Task {t['id']} is {s}; report it to the user (no further automatic action)."


def cmd_status(a, root=None):
    ts = [load(a.id, root)] if a.id else [json.loads(p.read_text()) for p in sorted(tasks_dir(root).glob("*.json"))]
    for t in ts:
        label = "APPROVED" if t["state"] == "passed" else ("NOT APPROVED - needs your decision"
                                                            if t["state"] in TERMINAL else "in progress")
        print(f"{t['id']}: {t['state']} [{label}] cycle {t['cycle']}/{MAX_CYCLES} open findings "
              f"{[f['id'] for f in open_findings(t)]}\n  next: {next_action(t)}")
    if not a.id:
        msg = unregistered_work(ts)
        if msg:
            print("UNREGISTERED WORK [NOT APPROVED]: " + msg)
    if not ts:
        print("no tasks")


EXEMPT = (".claude/review/", "review_requests/")  # workflow state and verbatim user requests


def _git_in(repo, *a, strip=True) -> str:
    try:
        out = subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True, timeout=30).stdout
        return out.strip() if strip else out
    except Exception:
        return ""


def changed_files(repo=None) -> tuple:
    """(head, committed-or-uncommitted substantive files on this branch vs main, uncommitted files)."""
    repo = repo or ROOT
    head = _git_in(repo, "rev-parse", "HEAD")
    base = ""
    for ref in ("origin/main", "main", "origin/master", "master"):
        base = _git_in(repo, "merge-base", "HEAD", ref)
        if base:
            break
    if base:
        committed = _git_in(repo, "-c", "core.quotepath=off", "diff", "--name-only", base, "HEAD").splitlines()
    else:                                                    # cannot compare with main: never silently pass
        committed = ["(no main/master ref found: branch changes cannot be checked; fetch main or register the work)"]
    dirty, parts = [], _git_in(repo, "status", "--porcelain", "-z", "--untracked-files=all", strip=False).split("\0")
    i = 0
    while i < len(parts):
        entry = parts[i]
        if len(entry) > 3:
            dirty.append(entry[3:])
            if entry[0] in "RC" and i + 1 < len(parts):    # rename/copy: next field is the original path
                i += 1
                dirty.append(parts[i])
        i += 1
    keep = lambda fs: sorted({f for f in fs if f and not f.startswith(EXEMPT)})
    return head, keep(committed + dirty), keep(dirty)


def unregistered_work(tasks: list, repo=None) -> str:
    """Instruction for substantive changes that no reviewed task covers, or "" when none."""
    head, changed, dirty = changed_files(repo)
    if not changed:
        return ""
    for t in tasks:
        if t["state"] in TERMINAL and t["handoffs"] and not dirty:
            reviewed = t["handoffs"][-1]["head"]
            if not reviewed or (reviewed != head and subprocess.run(
                    ["git", "merge-base", "--is-ancestor", reviewed, "HEAD"], cwd=repo or ROOT,
                    capture_output=True).returncode != 0):
                continue                                     # reviewed commit is not in this history: no cover
            since = _git_in(repo, "diff", "--name-only", reviewed, "HEAD").splitlines() if reviewed != head else []
            if not [f for f in since if f and not f.startswith(EXEMPT)]:
                return ""                                    # nothing substantive changed since the reviewed commit
    active = [t for t in tasks if t["state"] == "implementing"]
    files = ", ".join(changed[:8]) + (" ..." if len(changed) > 8 else "")
    if active:
        return (f"Task {active[0]['id']} has unreviewed changes ({files}). Commit them and hand off with: {WF} handoff {active[0]['id']} --file <handoff.md>")
    return ("Unregistered substantive changes on this branch with no reviewed task at HEAD "
            f"{head[:10]}: {files}. Register them: write the user's request verbatim to review_requests/<ID>.md, "
            f"run {WF} start <ID> --title <title> --requirements review_requests/<ID>.md, then use the "
            "implementer to commit and hand off.")


def stop_check(stdin_text: str, root=None, repo=None) -> tuple:
    """(exit_code, message). 2 = block ending the session and tell Claude what to do; 0 = allow."""
    try:
        data = json.loads(stdin_text or "{}")
    except ValueError:
        data = {}
    due, tasks = [], []
    for p in sorted(tasks_dir(root).glob("*.json")):
        t = json.loads(p.read_text(encoding="utf-8"))
        tasks.append(t)
        if t["state"] not in ("awaiting_review", "changes_required"):
            continue
        key = f"{data.get('session_id', '')}:{t['state']}:{t['cycle']}:{len(t['handoffs'])}:{len(t['reviews'])}"
        n = t.setdefault("hook_blocks", {}).get(key, 0)
        if n >= 2:                                         # asked twice, nothing moved: stalled -> escalate
            t["state"] = "escalated"
            t["escalation"] = f"stalled: no progress after two automatic prompts in state {key}"
            save(t, root)
            log({"task": t["id"], "event": "escalated_stalled", "key": key}, root)
            continue
        t["hook_blocks"][key] = n + 1
        save(t, root)
        due.append(next_action(t))
    if not due:
        msg = unregistered_work(tasks, repo)
        if msg:
            sp = Path(root or STATE) / "unregistered.json"
            st = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else {}
            key = hashlib.sha256((str(data.get("session_id", "")) + msg).encode()).hexdigest()[:16]
            if st.get(key, 0) >= 2:                        # same unregistered work, asked twice: report, stop
                if st.get(key) == 2:
                    log({"event": "unregistered_escalated", "detail": msg[:300]}, root)
                    st[key] = 3
                    sp.write_text(json.dumps(st), encoding="utf-8")
                return 0, ""
            st[key] = st.get(key, 0) + 1
            sp.parent.mkdir(parents=True, exist_ok=True)
            sp.write_text(json.dumps(st), encoding="utf-8")
            due.append(msg)
    if not due:
        return 0, ""
    return 2, "Review workflow: work is due before stopping.\n- " + "\n- ".join(due)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start"); s.add_argument("id"); s.add_argument("--title", required=True)
    s.add_argument("--requirements", required=True)
    h = sub.add_parser("handoff"); h.add_argument("id"); h.add_argument("--file", required=True)
    r = sub.add_parser("review"); r.add_argument("id"); r.add_argument("--verdict", required=True)
    r.add_argument("--file", required=True)
    st = sub.add_parser("status"); st.add_argument("id", nargs="?")
    sub.add_parser("stop-check")
    a = ap.parse_args(argv)
    if a.cmd == "stop-check":
        code, msg = stop_check(sys.stdin.read())
        if msg:
            print(msg, file=sys.stderr)
        return code
    {"start": cmd_start, "handoff": cmd_handoff, "review": cmd_review, "status": cmd_status}[a.cmd](a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
