"""Agent side of the gateway: NEVER holds the MoneyLine key and never calls MoneyLine.

``request`` checks the cache, then asks the owner's GitHub Actions workflow to make the paid pull (``gh api`` dispatch),
polls the run read-only, fetches the encrypted pull from the ledger branch, decrypts it with MONEYLINE_DATA_KEY (which can
decrypt odds data only, not spend credits), imports it into the local rundown scratch DB and renders with --no-pull.
All subprocess access goes through ``sh`` so tests mock it.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from . import crypt
from . import gateway as G

WORKFLOW = "moneyline-gateway.yml"
BRANCH = "ops/moneyline-ledger"
REMOTE_BRANCH = f"origin/{BRANCH}"
LEDGER_FILE = "moneyline_audit.jsonl"
MAX_ATTEMPTS = 3
PLAN_PATHS = ["/events"]


def sh(args: List[str], timeout: int = 120) -> Tuple[int, bytes]:
    try:
        p = subprocess.run(args, capture_output=True, timeout=timeout)
        return p.returncode, p.stdout
    except Exception:
        return 1, b""


def repo_slug(shell=sh) -> str:
    rc, out = shell(["git", "remote", "get-url", "origin"])
    m = re.search(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$", out.decode(errors="replace").strip()) if rc == 0 else None
    if not m:
        raise G.GatewayError("cannot determine the GitHub repository from `git remote get-url origin`")
    return f"{m.group(1)}/{m.group(2)}"


def fetch_ledger(shell=sh) -> List[str]:
    """Free: read the authoritative credit ledger from origin/ops/moneyline-ledger."""
    shell(["git", "fetch", "-q", "origin", BRANCH])
    rc, out = shell(["git", "show", f"{REMOTE_BRANCH}:{LEDGER_FILE}"])
    if rc != 0:
        raise G.GatewayError(f"ledger unavailable: branch {BRANCH} or {LEDGER_FILE} missing (the owner creates it)")
    return out.decode(errors="replace").splitlines()


def dispatch_cmd(slug: str, inputs: dict) -> List[str]:
    cmd = ["gh", "api", "-X", "POST", f"repos/{slug}/actions/workflows/{WORKFLOW}/dispatches", "-f", "ref=main"]
    for k, v in inputs.items():
        cmd += ["-f", f"inputs[{k}]={v}"]
    return cmd


def _runs(slug: str, shell) -> list:
    rc, out = shell(["gh", "api", f"repos/{slug}/actions/workflows/{WORKFLOW}/runs?event=workflow_dispatch&per_page=20"])
    if rc != 0:
        return []
    try:
        return json.loads(out).get("workflow_runs", [])
    except ValueError:
        return []


def _title_rid(run: dict) -> str:
    return str(run.get("display_title", "")).strip().split(" ")[-1]


def find_active(slug: str, team: str, shell=sh) -> Optional[dict]:
    """A queued/in-progress run for this game (dedup: reuse it instead of dispatching another)."""
    for r in _runs(slug, shell):
        t = str(r.get("display_title", ""))
        if r.get("status") != "completed" and t.startswith(f"MoneyLine {team} ") and "(dry run)" not in t:
            return r
    return None


def wait_run(slug: str, rid: str, shell=sh, sleep=time.sleep, polls: int = 120, find_polls: int = 12) -> Tuple[str, Optional[dict]]:
    """Read-only polling. Returns (conclusion, run); conclusion in success/failure/cancelled/not_found/timeout."""
    run = None
    for _ in range(find_polls):
        run = next((r for r in _runs(slug, shell) if _title_rid(r) == rid), None)
        if run:
            break
        sleep(5)
    if not run:
        return "not_found", None
    for _ in range(polls):
        run = next((r for r in _runs(slug, shell) if _title_rid(r) == rid), run)
        if run.get("status") == "completed":
            return str(run.get("conclusion") or "failure"), run
        sleep(15)
    return "timeout", run


def _pull_path(team_or_hist: str, rid: str, shell) -> Optional[str]:
    rc, out = shell(["git", "ls-tree", "-r", "--name-only", REMOTE_BRANCH, "pulls/"])
    names = out.decode(errors="replace").split() if rc == 0 else []
    hits = sorted(n for n in names if n.endswith(".enc") and f"/{team_or_hist}-{rid}.enc" in n.replace("\\", "/"))
    return hits[-1] if hits else None


def _latest_for(team: str, shell) -> Optional[str]:
    rc, out = shell(["git", "ls-tree", "-r", "--name-only", REMOTE_BRANCH, "pulls/"])
    names = out.decode(errors="replace").split() if rc == 0 else []
    hits = sorted(n for n in names if n.endswith(".enc") and f"/{team}-" in n)
    return hits[-1] if hits else None


def _decrypt_path(path: str, shell, env) -> bytes:
    rc, blob = shell(["git", "show", f"{REMOTE_BRANCH}:{path}"])
    if rc != 0:
        raise G.GatewayError("pull data not found on the ledger branch")
    return crypt.decrypt(blob, env.get("MONEYLINE_DATA_KEY", ""))


def _import_and_render(team: str, path: str, shell, env, render) -> int:
    plain = _decrypt_path(path, shell, env)
    tmp = Path(tempfile.mkdtemp(prefix="mlimp-")) / "pull.json"
    try:
        tmp.write_bytes(plain)
        return render(["rundown", "--game", team, "--no-pull", "--import-pull", str(tmp)]) or 0
    finally:
        tmp.unlink(missing_ok=True)


def _render_default(argv):
    from .. import cli
    return cli.main(argv)


def status(shell=sh, policy_path=None) -> dict:
    return G.Gateway(policy_path).status(lines=fetch_ledger(shell))


def request(game: str, dry_run: bool = False, reason: str = "", shell=sh, sleep=time.sleep, render=None, env=None,
            policy_path=None, clock=None) -> int:
    env = os.environ if env is None else env
    render = render or _render_default
    from ..teams import to_abbr
    team = (to_abbr(game) or game).upper()
    if not re.fullmatch(r"[A-Z]{2,3}", team) or not re.fullmatch(r"[a-z_]{0,40}", reason or ""):
        print("[gateway] invalid game or reason")
        return 2
    gw = G.Gateway(policy_path, clock=clock or G._utcnow)
    key = G.game_key(team, gw.clock())

    def cached(why: str) -> int:
        print(f"[gateway] LIMITATION: {why} Using cached data only (0 credits).")
        return render(["rundown", "--game", team, "--no-pull"]) or 0
    try:
        G.load_policy(gw.policy_path)
        lines = fetch_ledger(shell)
        fresh = gw.cache_fresh(key, PLAN_PATHS, lines=lines)
        slug = repo_slug(shell)
    except G.GatewayError as e:
        return cached(f"cannot verify the gateway state ({e}).")
    if fresh and not dry_run and not reason:
        print(f"[gateway] cache is fresh for {key}: no dispatch, 0 credits.")
        path = _latest_for(team, shell)
        if path:
            try:
                return _import_and_render(team, path, shell, env, render)
            except (G.GatewayError, crypt.CryptError) as e:
                return cached(f"the stored pull could not be decrypted ({e}).")
        return render(["rundown", "--game", team, "--no-pull"]) or 0
    if not dry_run:
        active = find_active(slug, team, shell)
        if active:                                   # dedup: reuse the run already queued/in progress for this game
            rid = _title_rid(active)
            print(f"[gateway] a run for {team} is already {active.get('status')}: waiting for it ({rid}).")
            outcome, _ = wait_run(slug, rid, shell, sleep)
            if outcome == "success":
                path = _pull_path(team, rid, shell)
                if path:
                    try:
                        return _import_and_render(team, path, shell, env, render)
                    except (G.GatewayError, crypt.CryptError) as e:
                        return cached(f"the stored pull could not be decrypted ({e}).")
            return cached(f"the shared run ended as {outcome}.")
    last = "no attempt"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        rid = uuid.uuid4().hex[:12]
        inputs = {"game": team, "request_id": rid, "dry_run": "true" if dry_run else "false",
                  "expand_reason": reason or "", "mode": "rundown", "event_id": ""}
        rc, _ = shell(dispatch_cmd(slug, inputs))
        if rc != 0:
            return cached("dispatching the gateway workflow failed (gh/permissions).")
        print(f"[gateway] dispatched run {rid} (attempt {attempt}); polling read-only.")
        outcome, _ = wait_run(slug, rid, shell, sleep)
        if outcome == "success":
            if dry_run:
                print("[gateway] dry run succeeded: workflow checks passed, 0 credits.")
                return 0
            try:
                fetch_ledger(shell)
                path = _pull_path(team, rid, shell)
                if not path:                          # success with no pull (cache fresh in Actions, or refused)
                    return cached("the run made no new pull.")
                return _import_and_render(team, path, shell, env, render)
            except (G.GatewayError, crypt.CryptError) as e:
                return cached(f"the pull could not be imported ({e}).")
        last = outcome
        if outcome == "cancelled" or outcome == "not_found":
            try:
                reserved = gw.has_request(rid, lines=fetch_ledger(shell))
            except G.GatewayError:
                reserved = True                       # cannot tell: do not retry blindly
            if reserved:
                break                                 # the ledger shows spend for it; it is accounted there
            sleep(30 * attempt)                       # superseded while pending (GitHub keeps one pending run per group)
            continue
        break
    return cached(f"the gateway run ended as {last}; the ledger is the only record of spending.")


def request_history(event_id: str, shell=sh, sleep=time.sleep, env=None, policy_path=None) -> dict:
    """Historical odds for a finished event, through the same workflow, limits and ledger. Raises on any failure."""
    env = os.environ if env is None else env
    slug = repo_slug(shell)
    last = "no attempt"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        rid = uuid.uuid4().hex[:12]
        inputs = {"game": "XX", "request_id": rid, "dry_run": "false", "expand_reason": "", "mode": "history",
                  "event_id": event_id}
        rc, _ = shell(dispatch_cmd(slug, inputs))
        if rc != 0:
            raise G.GatewayError("dispatching the gateway workflow failed")
        outcome, _ = wait_run(slug, rid, shell, sleep)
        if outcome == "success":
            fetch_ledger(shell)
            path = _pull_path(f"HIST-{event_id}", rid, shell)
            if not path:
                raise G.GatewayError("the run produced no history pull")
            return json.loads(_decrypt_path(path, shell, env))["payload"]
        last = outcome
        if outcome in ("cancelled", "not_found") and attempt < MAX_ATTEMPTS:
            sleep(30 * attempt)
            continue
        break
    raise G.GatewayError(f"history request ended as {last}")
