"""Agent side of the gateway (research repo): a pure CLIENT of the private gateway repo. It holds NO MoneyLine key.

It uses a fine-grained token (GATEWAY_DISPATCH_TOKEN, scoped to the gateway repo only: Actions read/write, Contents read,
Metadata read; no Contents write) to: dispatch the gateway workflow, poll the run, read the credit ledger and the encrypted
pull through the contents API, then decrypt with MONEYLINE_DATA_KEY (odds data only; cannot spend credits), import into the
local rundown scratch DB and render with --no-pull. The token is only ever placed in the Authorization header: never in argv,
logs, exceptions or files. All HTTP goes through ``GitHub`` so tests mock it.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import List, Optional, Tuple

from . import crypt, fixtures
from ..teams import ALIASES, FULL_TO_ABBR
from . import gateway as G

API = "https://api.github.com"
WORKFLOW = "moneyline-gateway.yml"
LEDGER_BRANCH = "ops/moneyline-ledger"
LEDGER_FILE = "moneyline_audit.jsonl"
POLICY_FILE = "config/moneyline_authorization.toml"
MAX_ATTEMPTS = 3
PLAN_PATHS = ["/events"]
TEAM_ALIASES = fixtures.team_aliases(FULL_TO_ABBR, ALIASES)
REPO_RE = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RATE_FILE = ROOT / "data" / "gateway_dispatches.json"
RATE_MIN_INTERVAL_S = 20
RATE_MAX_PER_HOUR = 6
REQUEST_TIMEOUT_S = 900          # same as the workflow's job timeout
PROXY_HINT = ("The cloud session's GitHub proxy may override the Authorization header for api.github.com; "
              "if so the fine-grained token is not the credential in use. Run the dry run from a local machine, "
              "or ask the owner to exempt api.github.com from credential substitution.")


class GitHub:
    """Tiny GitHub REST client. The token lives only in this object and the Authorization header."""

    def __init__(self, repo: str, token: str, opener=None):
        if not REPO_RE.fullmatch(repo or ""):
            raise G.GatewayError("GATEWAY_REPO must look like owner/name")
        if not token:
            raise G.GatewayError("GATEWAY_DISPATCH_TOKEN is not set")
        self.repo, self._token = repo, token
        self._open = opener or urllib.request.urlopen

    def __repr__(self) -> str:                      # never show the token
        return f"GitHub({self.repo!r}, token=<hidden>)"

    def call(self, method: str, path: str, body: Optional[dict] = None, raw: bool = False,
             params: Optional[dict] = None) -> Tuple[int, object, dict]:
        base = f"{API}{path}" if path.startswith("/") else (f"{API}/repos/{self.repo}/{path}" if path else f"{API}/repos/{self.repo}")
        url = base + (f"?{urllib.parse.urlencode(params)}" if params else "")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {self._token}", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "nflbet-gateway-client",
            "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
            **({"Content-Type": "application/json"} if data is not None else {})})
        try:
            with self._open(req, timeout=60) as r:
                payload = r.read()
                hdrs = {k.lower(): v for k, v in dict(r.headers).items()}
                status = getattr(r, "status", 200)
        except urllib.error.HTTPError as e:
            text = G.redact(e.read().decode(errors="replace")[:200], self._token)
            raise G.GatewayError(f"GitHub API {e.code} on {method} {path}: {text}") from None
        except Exception as e:                       # network error: type only (never the URL/headers)
            raise G.GatewayError(f"GitHub API unreachable on {method} {path} ({type(e).__name__})") from None
        if raw:
            return status, payload, hdrs
        try:
            return status, (json.loads(payload) if payload else None), hdrs
        except ValueError:
            raise G.GatewayError(f"GitHub API returned invalid JSON on {method} {path}") from None


class DispatchLimiter:
    """The client's own dispatch rate limit (defence against loops that would burn Actions minutes)."""

    def __init__(self, path=None, now=time.time, min_interval=None, per_hour=None):
        self.path, self.now = Path(path or DEFAULT_RATE_FILE), now
        self.min_interval = RATE_MIN_INTERVAL_S if min_interval is None else min_interval
        self.per_hour = RATE_MAX_PER_HOUR if per_hour is None else per_hour

    def _load(self) -> List[float]:
        try:
            return [float(x) for x in json.loads(self.path.read_text())][-100:]
        except Exception:
            return []

    def check_and_record(self) -> None:
        t, times = self.now(), self._load()
        recent = [x for x in times if t - x < 3600]
        if recent and t - recent[-1] < self.min_interval:
            raise G.GatewayError(f"client dispatch rate limit: wait {int(self.min_interval - (t - recent[-1]))}s between dispatches")
        if len(recent) >= self.per_hour:
            raise G.GatewayError(f"client dispatch rate limit: {self.per_hour} dispatches per hour reached")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(recent + [t]))
        except OSError:
            pass


def from_env(env=None, opener=None) -> GitHub:
    env = os.environ if env is None else env
    return GitHub(env.get("GATEWAY_REPO", ""), env.get("GATEWAY_DISPATCH_TOKEN", ""), opener)


def verify_access(gh: GitHub) -> dict:
    """Zero-credit access check used by dry runs and before every dispatch. Fails closed when the credential in use is not the
    scoped token (a write-capable credential means the proxy substituted another identity: the isolation does not hold)."""
    try:
        _, repo, hdrs = gh.call("GET", "")
    except G.GatewayError as e:
        raise G.GatewayError(f"the token cannot read the gateway repo ({e}). {PROXY_HINT}") from None
    perms = (repo or {}).get("permissions") or {}
    if perms.get("push") or perms.get("admin") or perms.get("maintain"):
        raise G.GatewayError("the credential in use can WRITE to the gateway repo, so it is not the scoped fine-grained token "
                             f"(isolation does not hold). {PROXY_HINT}")
    notes = []
    try:
        _, accessible, _ = gh.call("GET", "/user/repos", params={"per_page": 10})
        extra = sorted({str(r.get("full_name", "")).lower() for r in (accessible or [])} - {gh.repo.lower()})
        if extra:
            raise G.GatewayError(f"the credential in use can access other repositories ({', '.join(extra[:3])}); it is not the token "
                                 f"scoped to the gateway repo only. {PROXY_HINT}")
    except G.GatewayError as e:
        if "other repositories" in str(e):
            raise
        notes.append("could not list the repositories the token can access")
    warn = "; ".join(notes) or None
    if "github-authentication-token-expiration" not in hdrs or "x-oauth-scopes" in hdrs:
        warn = (warn + "; " if warn else "") + ("could not confirm that a fine-grained token with an expiry is the credential in use "
                                               f"(expiry header missing or classic-token header present). {PROXY_HINT}")
    return {"repo": gh.repo, "can_write": False, "other_repos": False, "warning": warn}


def dispatch(gh: GitHub, inputs: dict) -> None:
    status, _, _ = gh.call("POST", f"actions/workflows/{WORKFLOW}/dispatches", {"ref": "main", "inputs": inputs})
    if status != 204:
        raise G.GatewayError(f"dispatch returned HTTP {status}")


def _runs(gh: GitHub) -> list:
    try:
        _, data, _ = gh.call("GET", f"actions/workflows/{WORKFLOW}/runs", params={"event": "workflow_dispatch", "per_page": 20})
    except G.GatewayError:
        return []
    return (data or {}).get("workflow_runs", [])


def _title_rid(run: dict) -> str:
    return str(run.get("display_title", "")).strip().split(" ")[-1]


def find_active(gh: GitHub, team: str) -> Optional[dict]:
    """A queued/in-progress run for this game (dedup: reuse it instead of dispatching another)."""
    for r in _runs(gh):
        t = str(r.get("display_title", ""))
        if r.get("status") != "completed" and t.startswith(f"MoneyLine {team} ") and "(dry run)" not in t:
            return r
    return None


def wait_run(gh: GitHub, rid: str, sleep=time.sleep, polls: int = 120, find_polls: int = 12) -> Tuple[str, Optional[dict]]:
    """Read-only polling. Returns (conclusion, run); conclusion in success/failure/cancelled/not_found/timeout."""
    run = None
    for _ in range(find_polls):
        run = next((r for r in _runs(gh) if _title_rid(r) == rid), None)
        if run:
            break
        sleep(5)
    if not run:
        return "not_found", None
    for _ in range(polls):
        run = next((r for r in _runs(gh) if _title_rid(r) == rid), run)
        if run.get("status") == "completed":
            return str(run.get("conclusion") or "failure"), run
        sleep(15)
    return "timeout", run


def ledger_lines(gh: GitHub) -> List[str]:
    """Free: the authoritative credit ledger on the gateway repo's ledger branch."""
    try:
        _, blob, _ = gh.call("GET", f"contents/{LEDGER_FILE}", raw=True, params={"ref": LEDGER_BRANCH})
    except G.GatewayError as e:
        raise G.GatewayError(f"ledger unavailable ({e})") from None
    return blob.decode(errors="replace").splitlines()


def policy_path(gh: GitHub) -> Path:
    """The gateway repo's policy file (enabled/revoked/operational), fetched to a temp file for G.load_policy."""
    _, blob, _ = gh.call("GET", f"contents/{POLICY_FILE}", raw=True, params={"ref": "main"})
    p = Path(tempfile.mkdtemp(prefix="mlpol-")) / "policy.toml"
    p.write_bytes(blob)
    return p


def pull_names(gh: GitHub) -> List[str]:
    _, tree, _ = gh.call("GET", f"git/trees/{urllib.parse.quote(LEDGER_BRANCH, safe='')}", params={"recursive": "1"})
    return [t["path"] for t in (tree or {}).get("tree", []) if t.get("type") == "blob" and t["path"].startswith("pulls/")]


def _pull_path(gh: GitHub, stem: str, rid: str) -> Optional[str]:
    hits = sorted(n for n in pull_names(gh) if n.endswith(f"/{stem}-{rid}.enc"))
    return hits[-1] if hits else None


def _latest_for(gh: GitHub, fixture_id: str, lines) -> Optional[str]:
    # Ledger order is chronological. Request IDs are random, so sorting filenames is incorrect.
    paths = {n.rsplit("/", 1)[-1]: n for n in pull_names(gh)
             if n.endswith(".enc") and f"/{fixture_id}-" in n}
    for line in reversed(lines):
        row = json.loads(line)
        if row.get("type") != "reserve" or row.get("game") != fixture_id or row.get("path") != "/events":
            continue
        path = paths.get(f"{fixture_id}-{row.get('request_id')}.enc")
        if path:
            return path
    return None


def _decrypt(gh: GitHub, path: str, env) -> bytes:
    _, blob, _ = gh.call("GET", f"contents/{urllib.parse.quote(path)}", raw=True, params={"ref": LEDGER_BRANCH})
    return crypt.decrypt(blob, env.get("MONEYLINE_DATA_KEY", ""))


def _import_and_render(gh: GitHub, team: str, path: str, env, render) -> int:
    plain = _decrypt(gh, path, env)
    tmp = Path(tempfile.mkdtemp(prefix="mlimp-")) / "pull.json"
    try:
        tmp.write_bytes(plain)
        return render(["rundown", "--game", team, "--no-pull", "--import-pull", str(tmp)]) or 0
    finally:
        tmp.unlink(missing_ok=True)


def _summary(gw: G.Gateway, gh: GitHub, rid: str, game: str) -> None:
    """One-line completion summary from the authoritative ledger (best effort)."""
    try:
        lines = ledger_lines(gh)
        calls, credits = G.request_spend(lines, rid)
        st = gw.status(lines=lines)
        print(f"[gateway] completed {game} run {rid}: {calls} paid call(s), {credits} credit(s); balance {st['balance']}; "
              f"spent today {st['spent_today']}. Importing the pull and rendering.")
    except G.GatewayError:
        print(f"[gateway] completed {game} run {rid}. Importing the pull and rendering.")


def _render_default(argv):
    from .. import cli
    return cli.main(argv)


def status(gh: Optional[GitHub] = None, env=None) -> dict:
    gh = gh or from_env(env)
    return G.Gateway(policy_path(gh)).status(lines=ledger_lines(gh))


def request(game: str, dry_run: bool = False, reason: str = "", gh: Optional[GitHub] = None, sleep=time.sleep, render=None,
            env=None, clock=None, limiter: Optional[DispatchLimiter] = None, timeout_s: int = REQUEST_TIMEOUT_S) -> int:
    env = os.environ if env is None else env
    render = render or _render_default
    try:
        requested, teams = fixtures.parse_selector(game, TEAM_ALIASES)
    except fixtures.FixtureError as e:
        print(f"[gateway] {e}")
        return 2
    team = teams[0] if teams else requested.split("_")[2]
    if not re.fullmatch(r"[a-z_]{0,40}", reason or ""):
        print("[gateway] invalid expansion reason")
        return 2

    def cached(why: str) -> int:
        print(f"[gateway] LIMITATION: {G.redact(why, env.get('GATEWAY_DISPATCH_TOKEN', ''))} Using cached data only (0 credits).")
        if dry_run:
            return 1
        return render(["rundown", "--game", team, "--no-pull"]) or 0
    try:
        gh = gh or from_env(env)
        gw = G.Gateway(policy_path(gh), clock=clock or G._utcnow)
        fixture = fixtures.resolve(game, gw.clock(), TEAM_ALIASES)
        key, team = fixture.id, fixture.away
        lines = ledger_lines(gh)
        fresh = gw.cache_fresh(key, PLAN_PATHS, lines=lines)
    except (G.GatewayError, fixtures.FixtureError) as e:
        return cached(f"cannot verify the gateway state ({e}).")
    if fresh and not dry_run and not reason:
        print(f"[gateway] cache is fresh for {key}: no dispatch, 0 credits.")
        try:
            path = _latest_for(gh, key, lines)
            if path:
                return _import_and_render(gh, team, path, env, render)
        except (G.GatewayError, crypt.CryptError) as e:
            return cached(f"the stored pull could not be read ({e}).")
        return render(["rundown", "--game", team, "--no-pull"]) or 0
    try:
        access = verify_access(gh)
    except G.GatewayError as e:
        return cached(str(e))
    print(f"[gateway] access check ok: repo {gh.repo}, no write/admin permission, no other repositories reachable.")
    if access["warning"]:
        print(f"[gateway] WARNING: {access['warning']}")
    limiter = limiter or DispatchLimiter(env.get("GATEWAY_RATE_FILE") or None)
    if not dry_run:
        active = find_active(gh, key)
        if active:                                   # dedup: reuse the run already queued/in progress for this game
            rid = _title_rid(active)
            print(f"[gateway] a run for {team} is already {active.get('status')}: waiting for it ({rid}).")
            outcome, _ = wait_run(gh, rid, sleep, polls=max(timeout_s // 15, 1))
            if outcome == "success":
                try:
                    path = _pull_path(gh, key, rid)
                    if path:
                        _summary(gw, gh, rid, game=key)
                        return _import_and_render(gh, team, path, env, render)
                except (G.GatewayError, crypt.CryptError) as e:
                    return cached(f"the stored pull could not be read ({e}).")
            return cached(f"the shared run ended as {outcome}.")
    last = "no attempt"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        rid = uuid.uuid4().hex[:12]
        inputs = {"game": key, "request_id": rid, "dry_run": "true" if dry_run else "false",
                  "expand_reason": reason or "", "mode": "rundown", "event_id": ""}
        try:
            limiter.check_and_record()
            dispatch(gh, inputs)
        except G.GatewayError as e:
            return cached(f"dispatching the gateway workflow failed ({e}).")
        print(f"[gateway] dispatched run {rid} (attempt {attempt}); waiting up to {timeout_s // 60} min (read-only polling).")
        outcome, _ = wait_run(gh, rid, sleep, polls=max(timeout_s // 15, 1))
        if outcome == "success":
            if dry_run:
                print("[gateway] dry run succeeded: gateway checks passed, 0 credits.")
                return 0
            try:
                path = _pull_path(gh, key, rid)
                if not path:                          # success with no pull (cache fresh in the gateway, or no game)
                    path = _latest_for(gh, key, ledger_lines(gh))
                    if path:
                        return _import_and_render(gh, team, path, env, render)
                    return cached("the run made no new pull.")
                _summary(gw, gh, rid, game=key)
                return _import_and_render(gh, team, path, env, render)
            except (G.GatewayError, crypt.CryptError) as e:
                return cached(f"the pull could not be imported ({e}).")
        last = outcome
        if outcome in ("cancelled", "not_found"):
            try:
                reserved = gw.has_request(rid, lines=ledger_lines(gh))
            except G.GatewayError:
                reserved = True                       # cannot tell: do not retry blindly
            if reserved:
                break                                 # the ledger shows spend for it; it is accounted there
            sleep(30 * attempt)                       # superseded while pending (GitHub keeps one pending run per group)
            continue
        break
    if last == "timeout":
        return cached(f"timed out after {timeout_s // 60} min waiting for the gateway run; it may still finish: run `request` again later "
                      "(a finished pull is reused, nothing is paid twice).")
    return cached(f"the gateway run ended as {last}; the ledger is the only record of spending.")


def request_history(event_id: str, gh: Optional[GitHub] = None, sleep=time.sleep, env=None) -> dict:
    """Historical odds for a finished event, through the same gateway workflow, limits and ledger. Raises on any failure."""
    env = os.environ if env is None else env
    gh = gh or from_env(env)
    verify_access(gh)
    limiter = DispatchLimiter(env.get("GATEWAY_RATE_FILE") or None)
    last = "no attempt"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        rid = uuid.uuid4().hex[:12]
        limiter.check_and_record()
        dispatch(gh, {"game": "XX", "request_id": rid, "dry_run": "false", "expand_reason": "", "mode": "history",
                      "event_id": event_id})
        outcome, _ = wait_run(gh, rid, sleep)
        if outcome == "success":
            path = _pull_path(gh, f"HIST-{event_id}", rid)
            if not path:
                raise G.GatewayError("the run produced no history pull")
            return json.loads(_decrypt(gh, path, env))["payload"]
        last = outcome
        if outcome in ("cancelled", "not_found") and attempt < MAX_ATTEMPTS:
            sleep(30 * attempt)
            continue
        break
    raise G.GatewayError(f"history request ended as {last}")
