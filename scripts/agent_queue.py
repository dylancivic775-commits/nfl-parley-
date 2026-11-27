#!/usr/bin/env python3
"""Local, user-started agent task queue over GitHub issues (stdlib + the `gh` CLI only; no network code here).

The user opens Claude Code in this repo and asks it to "process the agent queue"; the session then runs these
subcommands. This script NEVER invokes `claude`, never runs on a schedule and never spends API credits. It aborts
if ANTHROPIC_API_KEY is set (that would bill the API instead of the user's own subscription login).

  list                       open `agent-task` issues by the owner that are not locked
  claim N [--force-stale]    lock: label agent-running + claim comment (session id, UTC time)
  register N                 write review_requests/ISSUE-N.md and `review_workflow start ISSUE-N` (idempotent)
  publish N [--done]         results/tasks/ISSUE-N.json (schema v1) + result comment + final label
  resume                     tasks claimed by this machine that are not published yet
  create --title T --body-file F   new issue, refused if the same task key is open or recently closed
  status                     regenerate the generated part of docs/PROJECT_STATUS.md

Environment: OWNER (default: the repository owner from `gh repo view`), AGENT_SESSION_ID, SECRET_VALUES.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_ci  # noqa: E402  (reuse label vocabulary, authorise(), leaked())

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = 1
QUEUED, RUNNING = agent_ci.QUEUED, agent_ci.RUNNING
NEEDS_APPROVAL, BLOCKED, DONE = "agent-needs-approval", "agent-blocked", "agent-done"
STALE_HOURS = 6
RECENT_DAYS = 14
CLAIM_RE = re.compile(r"<!-- agent-claim session=(\S+) host=(\S+) at=(\S+) -->")
KEY_RE = re.compile(r"<!-- agent-task-key: ([0-9a-f]{12}) -->")
TERMINAL = {"passed", "no_model_improvement", "blocked", "escalated"}
SECRET_PATTERNS = [re.compile(p) for p in (r"sk-ant-[A-Za-z0-9_-]{8,}", r"gh[pousr]_[A-Za-z0-9]{20,}",
                                           r"github_pat_[A-Za-z0-9_]{20,}", r"hooks\.slack\.com|discord(app)?\.com/api/webhooks/\d+")]
GEN_BEGIN, GEN_END = "<!-- GENERATED:BEGIN (scripts/agent_queue.py status; do not edit) -->", "<!-- GENERATED:END -->"
MAN_BEGIN, MAN_END = "<!-- MANUAL:BEGIN (hand-maintained; status never overwrites this) -->", "<!-- MANUAL:END -->"


def now() -> datetime:
    return datetime.now(timezone.utc)


def stamp(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def guard_env():
    if os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("ANTHROPIC_API_KEY is set in this environment: running agents with it would bill the API "
                         "(separately from your subscription). Unset it and use your normal Claude Code login.")


def gh(*a, check=True) -> str:
    return agent_ci.gh(*a, check=check)


def owner() -> str:
    o = os.environ.get("OWNER")
    if not o:
        o = json.loads(gh("repo", "view", "--json", "owner"))["owner"]["login"]
        os.environ["OWNER"] = o
    os.environ["OWNER"] = o
    return o


def session_id() -> str:
    return os.environ.get("AGENT_SESSION_ID") or f"{socket.gethostname()}-{os.getpid()}"


def host() -> str:
    return re.sub(r"\s", "_", socket.gethostname())


def view(n: int) -> dict:
    return json.loads(gh("issue", "view", str(n), "--json", "number,title,body,author,state,labels,comments,url"))


def claim_info(i: dict):
    """(session, host, datetime) of the newest claim comment, or None."""
    found = None
    for c in i.get("comments", []):
        m = CLAIM_RE.search(c.get("body", ""))
        if m:
            found = (m.group(1), m.group(2), parse_ts(m.group(3)))
    return found


def cmd_list() -> list:
    o = owner()
    raw = json.loads(gh("issue", "list", "--state", "open", "--label", QUEUED, "--json", "number,title,author,labels",
                        "--limit", "100") or "[]")
    rows = [i for i in sorted(raw, key=lambda x: x["number"]) if i["author"]["login"].lower() == o.lower()
            and not agent_ci.labels_of(i).intersection((RUNNING,) + agent_ci.FINISHED)]
    for i in rows:
        print(f"#{i['number']}  {i['title']}")
    if not rows:
        print("queue empty")
    return rows


def cmd_claim(n: int, force_stale: bool, stale_hours: float = STALE_HOURS):
    owner()
    i = view(n)
    why = agent_ci.authorise(i)
    if why:
        raise SystemExit(f"refusing to claim #{n}: {why}")
    if RUNNING in agent_ci.labels_of(i):
        info = claim_info(i)
        age = now() - info[2] if info else None
        if age is None or age < timedelta(hours=stale_hours):
            who = f"session {info[0]} on {info[1]} at {stamp(info[2])}" if info else "an unknown claimant"
            raise SystemExit(f"refusing to claim #{n}: already locked by {who} (stale after {stale_hours}h)")
        if not force_stale:
            raise SystemExit(f"#{n} has a stale lock ({info[0]} on {info[1]}, {age}); pass --force-stale to take it over")
    sid, t = session_id(), now()
    checked_relabel(n, add=[RUNNING])            # lock first; no claim comment if this fails
    gh("issue", "comment", str(n), "--body",
       f"Claimed by local session `{sid}` at {stamp(t)} UTC. A result comment follows when the review finishes.\n\n"
       f"<!-- agent-claim session={sid} host={host()} at={stamp(t)} -->")
    print(f"claimed #{n} as {sid}")
    return sid


def checked_relabel(n: int, add=(), remove=()):
    """Like agent_ci.relabel but a gh failure aborts, and the result is verified by re-viewing the issue."""
    for name in add:
        gh("label", "create", name, "--color", agent_ci.LABELS.get(name, "ededed"), "--force", check=False)
    args = ["issue", "edit", str(n)]
    for name in add:
        args += ["--add-label", name]
    for name in remove:
        args += ["--remove-label", name]
    gh(*args)                                   # check=True: a non-zero exit aborts with the gh error
    have = agent_ci.labels_of(view(n))
    bad = [x for x in add if x not in have] + [x for x in remove if x in have]
    if bad:
        raise SystemExit(f"label change on #{n} did not take effect ({', '.join(bad)}); aborting")


def request_text(i: dict) -> str:
    return f"# {i['title']}\n\n{i['body']}\n\n(GitHub issue #{i['number']}, opened by the repository owner)\n"


def cmd_register(n: int):
    owner()
    i = view(n)
    why = agent_ci.authorise(i)
    if why:
        raise SystemExit(f"refusing to register #{n}: {why}")
    req = ROOT / "review_requests" / f"ISSUE-{n}.md"
    if not req.exists():
        text = request_text(i)
        if secret_hit(text):
            raise SystemExit(f"refusing to register #{n}: secret-like value in the issue text; nothing written")
        req.parent.mkdir(exist_ok=True)
        req.write_text(text, encoding="utf-8")
    if (ROOT / ".claude/review/tasks" / f"ISSUE-{n}.json").exists():
        print(f"task ISSUE-{n} already registered")
        return
    subprocess.run([sys.executable, str(ROOT / "scripts/review_workflow.py"), "start", f"ISSUE-{n}", "--title",
                    i["title"][:120], "--requirements", str(req)], cwd=ROOT, check=True)


def task_path(n: int) -> Path:
    return ROOT / ".claude/review/tasks" / f"ISSUE-{n}.json"


def result_path(n: int) -> Path:
    return ROOT / "results/tasks" / f"ISSUE-{n}.json"


def section(text: str, key: str) -> str:
    m = re.search(rf"^#+\s*[^\n]*{key}[^\n]*\n(.*?)(?=^#+\s|\Z)", text, re.S | re.M | re.I)
    return m.group(1).strip() if m else ""


def build_result(n: int, t: dict, url: str, final_label: str) -> dict:
    last_h = t["handoffs"][-1] if t.get("handoffs") else {}
    last_r = t["reviews"][-1] if t.get("reviews") else {}
    findings = [{"id": f["id"], "severity": f["severity"], "status": f["status"]} for f in t.get("findings", [])]
    blockers = [f"{f['id']} ({f['severity']}): {f['location']}" for f in t.get("findings", [])
                if f["status"] == "open" and f["severity"] in ("critical", "high")]
    if t.get("escalation"):
        blockers.append(t["escalation"])
    return {"schema_version": SCHEMA_VERSION, "task_id": t["id"], "issue": n, "title": t["title"], "state": t["state"],
            "verdict": last_r.get("verdict"), "review_cycle": t.get("cycle", 0), "findings": findings,
            "blockers": blockers, "branch": t.get("branch", ""), "commit": last_h.get("head", ""),
            "tests_summary": section(last_h.get("text", ""), "results")[:600], "final_label": final_label,
            "created": t.get("created", ""), "published": stamp(now()),
            "links": {"issue": url, "task_record": f".claude/review/tasks/ISSUE-{n}.json",
                      "result": f"results/tasks/ISSUE-{n}.json"}}


def validate_result(r: dict) -> list:
    errs = []
    need = {"schema_version": int, "task_id": str, "issue": int, "title": str, "state": str, "review_cycle": int,
            "findings": list, "blockers": list, "branch": str, "commit": str, "tests_summary": str,
            "final_label": str, "created": str, "published": str, "links": dict}
    for k, ty in need.items():
        if k not in r:
            errs.append(f"missing {k}")
        elif not isinstance(r[k], ty):
            errs.append(f"{k} must be {ty.__name__}")
    if "verdict" not in r:
        errs.append("missing verdict")
    if r.get("schema_version") != SCHEMA_VERSION:
        errs.append(f"schema_version must be {SCHEMA_VERSION}")
    for f in r.get("findings", []) if isinstance(r.get("findings"), list) else []:
        if not isinstance(f, dict) or set(f) != {"id", "severity", "status"}:
            errs.append(f"bad finding {f!r}")
        elif f["severity"] not in ("critical", "high", "medium", "low") or f["status"] not in ("open", "resolved"):
            errs.append(f"bad finding values {f!r}")
    if r.get("final_label") not in (NEEDS_APPROVAL, BLOCKED, DONE):
        errs.append("final_label invalid")
    return errs


def secret_hit(text: str) -> bool:
    return agent_ci.leaked(text) or any(p.search(text) for p in SECRET_PATTERNS)


def cmd_publish(n: int, done: bool):
    owner()
    t = json.loads(task_path(n).read_text(encoding="utf-8")) if task_path(n).exists() else None
    if not t:
        raise SystemExit(f"no task record for ISSUE-{n}; run register first")
    if t["state"] not in TERMINAL:
        raise SystemExit(f"task ISSUE-{n} is {t['state']}, not finished: nothing to publish")
    if done and t["state"] != "passed":
        raise SystemExit("--done is only valid for a passed task")
    label = (DONE if done else NEEDS_APPROVAL) if t["state"] == "passed" else BLOCKED
    i = view(n)
    res = build_result(n, t, i.get("url", ""), label)
    errs = validate_result(res)
    if errs:
        raise SystemExit("invalid result: " + "; ".join(errs))
    open_f = [f for f in t["findings"] if f["status"] == "open"]
    body = (f"@{os.environ['OWNER']} Task ISSUE-{n}: **{t['state']}** (verdict {res['verdict']}, review cycle "
            f"{res['review_cycle']}). Branch `{res['branch']}` @ `{res['commit'][:10]}`. Open findings: "
            f"{', '.join(f['id'] + '/' + f['severity'] for f in open_f) or 'none'}. Result: `{res['links']['result']}`. "
            f"Not merged; labelled {label}.")
    blob = json.dumps(res) + body + json.dumps(t)      # the whole task record is published in the repo too
    if secret_hit(blob):
        raise SystemExit("secret-like value found in the result; nothing was written or posted")
    p = result_path(n)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(res, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    gh("issue", "comment", str(n), "--body", body)
    checked_relabel(n, add=[label], remove=[RUNNING, QUEUED])
    print(f"published {p.relative_to(ROOT)} -> {label}")


def cmd_resume() -> list:
    owner()
    raw = json.loads(gh("issue", "list", "--state", "open", "--label", RUNNING, "--json", "number", "--limit", "100")
                     or "[]")
    mine = []
    for r in sorted(raw, key=lambda x: x["number"]):
        i = view(r["number"])
        info = claim_info(i)
        if info and info[1] == host() and not result_path(i["number"]).exists():
            tp = task_path(i["number"])
            state = json.loads(tp.read_text())["state"] if tp.exists() else "not registered"
            mine.append((i["number"], state))
            print(f"#{i['number']}  {i['title']}  [{state}]  claimed {stamp(info[2])}")
    if not mine:
        print("nothing to resume")
    return mine


def task_key(title: str) -> str:
    norm = " ".join(re.sub(r"[^a-z0-9]+", " ", re.sub(r"^\s*\[agent\]\s*", "", title.lower())).split())
    return hashlib.sha256(norm.encode()).hexdigest()[:12]


def cmd_create(title: str, body_file: str, recent_days: int = RECENT_DAYS):
    guard_owner = owner()
    key = task_key(title)
    raw = json.loads(gh("issue", "list", "--state", "all", "--search", key, "--json", "number,state,body,closedAt",
                        "--limit", "100") or "[]")
    for i in raw:
        m = KEY_RE.search(i.get("body") or "")
        if not m or m.group(1) != key:
            continue
        if i["state"].upper() == "OPEN":
            raise SystemExit(f"duplicate: open issue #{i['number']} has task key {key}")
        closed = i.get("closedAt")
        if closed and now() - parse_ts(closed[:19] + "Z") < timedelta(days=recent_days):
            raise SystemExit(f"duplicate: #{i['number']} with task key {key} was closed within {recent_days} days")
    body = Path(body_file).read_text(encoding="utf-8")
    if secret_hit(body):
        raise SystemExit("secret-like value in the body; issue not created")
    body += f"\n\n<!-- agent-task-key: {key} -->\n"
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as fh:
        fh.write(body)
    try:
        out = gh("issue", "create", "--title", title, "--body-file", fh.name, "--label", QUEUED)
    finally:
        os.unlink(fh.name)
    print(f"created {out} (task key {key}) by {guard_owner}")


# ------------------------------------------------------------------------------------------ project status --

MANUAL_DEFAULT = f"""{MAN_BEGIN}
## Production version
- Champion `props-v1-raw-r7` (fingerprint `bdd63277da74b033`); challenger `props-v1-temp-e005v1-r7` (fingerprint `c76085ee4ff540a2`, tracked only, never used for picks). Source of truth: `nflbet/frozen_versions.json`.

## Research branches and commits
- stage1 `914f7b9`, stage2 `5fa815c`, stage3 `17cae41`, stage4 `e7ed9a1`, stage5 `11cc149`; postgame `e8de39c`; sgp-track (same-game parlays stay disabled).

## Acceptance decisions and failed experiments
- Stage 3: nothing promoted.
- Stage 4: TD model accepted as research-only.
- Stage 5: realism check failed.
- POSTGAME M2-M4: rejected.
- No model or prediction improvement is demonstrated; nothing here is a validated pick.

## Data coverage
- Weather: 226 of 892 games covered.

## Blockers
- Weather coverage gap above. Actions-minute billing for this private repo is unverified (see `docs/AGENT_QUEUE.md`).

## Financial restrictions
- $0 by default: no paid API calls, no MoneyLine/Odds credits beyond what the user asks for, no purchases, no `ANTHROPIC_API_KEY` use, no scheduled jobs. Actions agent execution is disabled (`AGENT_ACTIONS_ENABLED` unset).

## Agent workflow status
- Issue queue is local and user-started (`docs/AGENT_QUEUE.md`); implementer / independent-reviewer loop via `scripts/review_workflow.py`.

## Next authorized tasks
- None are pre-authorized beyond those the owner files as `agent-task` issues.
{MAN_END}"""


def load_json_dir(d: Path) -> list:
    out = []
    for p in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except ValueError:
            pass
    return out


def generated_block() -> str:
    tasks = load_json_dir(ROOT / ".claude/review/tasks")
    results = {r.get("task_id"): r for r in load_json_dir(ROOT / "results/tasks")}
    lines = [GEN_BEGIN, "## Agent tasks (generated)", "",
             "| Task | Title | State | Verdict | Cycle | Open findings | Published |", "|---|---|---|---|---|---|---|"]
    for t in tasks:
        v = t["reviews"][-1]["verdict"] if t.get("reviews") else "-"
        op = sum(1 for f in t.get("findings", []) if f["status"] == "open")
        r = results.get(t["id"])
        lines.append(f"| {t['id']} | {t['title'].replace('|', '/')} | {t['state']} | {v} | {t.get('cycle', 0)} | {op} | "
                     f"{r['published'] if r else 'no'} |")
    if not tasks:
        lines.append("| - | none | - | - | - | - | - |")
    lines += ["", f"Result files in `results/tasks/`: {len(results)}. Counts by state: " +
              (", ".join(f"{s}={sum(1 for t in tasks if t['state'] == s)}" for s in sorted({t['state'] for t in tasks})) or "none"),
              GEN_END]
    return "\n".join(lines)


def cmd_status():
    p = ROOT / "docs/PROJECT_STATUS.md"
    manual = MANUAL_DEFAULT
    if p.exists():
        m = re.search(re.escape(MAN_BEGIN[:20]) + r".*?" + re.escape(MAN_END), p.read_text(encoding="utf-8"), re.S)
        if m:
            manual = m.group(0)
    p.parent.mkdir(exist_ok=True)
    p.write_text("# Project status\n\nPaper analysis only. Nothing here is a validated pick or a proven edge.\n\n"
                 + manual + "\n\n" + generated_block() + "\n", encoding="utf-8")
    print(f"wrote {p.relative_to(ROOT)}")


def main(argv=None):
    guard_env()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    c = sub.add_parser("claim"); c.add_argument("n", type=int); c.add_argument("--force-stale", action="store_true")
    c.add_argument("--stale-hours", type=float, default=STALE_HOURS)
    r = sub.add_parser("register"); r.add_argument("n", type=int)
    p = sub.add_parser("publish"); p.add_argument("n", type=int); p.add_argument("--done", action="store_true")
    sub.add_parser("resume")
    cr = sub.add_parser("create"); cr.add_argument("--title", required=True); cr.add_argument("--body-file", required=True)
    sub.add_parser("status")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        cmd_list()
    elif a.cmd == "claim":
        cmd_claim(a.n, a.force_stale, a.stale_hours)
    elif a.cmd == "register":
        cmd_register(a.n)
    elif a.cmd == "publish":
        cmd_publish(a.n, a.done)
    elif a.cmd == "resume":
        cmd_resume()
    elif a.cmd == "create":
        cmd_create(a.title, a.body_file)
    else:
        cmd_status()
    return 0


if __name__ == "__main__":
    sys.exit(main())
