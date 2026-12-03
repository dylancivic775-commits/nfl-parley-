"""The paid side of the gateway: runs ONLY inside this repository's GitHub Actions workflow moneyline-gateway.yml.

Order for a live request (docs/MONEYLINE_GATEWAY.md): runtime check -> secret/data-key/limits checks -> ledger branch ->
apply the owner's attestation -> cache check -> budget preflight -> [dry run stops here] -> one gateway session where every
call is reserved and PUBLISHED to the ledger branch before the HTTP call (write-ahead) -> reconcile -> encrypt the pull
(AES-256-GCM, key DATA_KEY) -> publish ledger + ciphertext. The plaintext ledger holds credit accounting only.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import tempfile
from datetime import timedelta
from pathlib import Path
from typing import Callable, Optional

from . import budget as G
from . import crypt, fixtures
from .teams import ABBR_TO_FULL, ALIASES, FULL_TO_ABBR, to_abbr

# Patterns are used with re.fullmatch and contain no ^/$ anchors, so they cannot match across a newline.
TEAM_ALIASES = fixtures.team_aliases(FULL_TO_ABBR, ALIASES)
RID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{3,39}")
REASON_RE = re.compile(r"[a-z_]{0,40}")
EVENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{5,79}")
LEDGER_NAME = "moneyline_audit.jsonl"
POLICY = Path(__file__).resolve().parents[1] / "config" / "moneyline_authorization.toml"
# one single-game rundown: schedule 1 + lines 3 + props 4 + injuries 2 + history 1
PLAN_PATHS = ["/events", "/events/PLAN/odds", "/events/PLAN/player-props", "/teams/AWAY/injuries",
              "/teams/HOME/injuries", "/events/PLAN/odds-history"]


def _say(ok: bool, name: str, detail: str = "") -> None:
    print(f"CHECK {'ok  ' if ok else 'FAIL'} {name}" + (f": {detail}" if detail else ""))


def run(game: str, request_id: str, dry_run: bool, ledger_dir, mode: str = "rundown", expand_reason: str = "",
        event_id: str = "", env=None, publisher: Optional[Callable] = None, pull: Optional[Callable] = None,
        history: Optional[Callable] = None, policy_path=None, clock=None, precheck: bool = False) -> int:
    env = os.environ if env is None else env
    ledger_dir = Path(ledger_dir)
    try:
        return _run(game, request_id, dry_run, ledger_dir, mode, expand_reason, event_id, env, publisher, pull, history,
                    policy_path, clock, precheck)
    except (G.GatewayError, crypt.CryptError, fixtures.FixtureError) as e:
        print(f"REFUSED: {G.redact(str(e), env.get('MONEYLINE_API_KEY', ''), env.get('DATA_KEY', ''))}")
        return 1


def _skip(env, msg: str) -> int:
    """Nothing paid to do: tell the workflow to skip the heavy steps (exit 0, output skip=true)."""
    print(msg)
    out = env.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write("skip=true\n")
    return 0


def _run(game, rid, dry, ledger_dir, mode, reason, event_id, env, publisher, pull, history, policy_path, clock, precheck=False) -> int:
    if not (env.get("GITHUB_ACTIONS") == "true" and env.get("MONEYLINE_GATEWAY_RUNTIME") == "actions"):
        raise G.GatewayError("not running in the GitHub Actions gateway workflow")
    _say(True, "runtime is the Actions gateway workflow")
    if mode not in ("rundown", "history"):
        raise G.GatewayError("mode must be rundown or history")
    if not (game and game.isprintable() and len(game) <= 120 and RID_RE.fullmatch(rid or "") and REASON_RE.fullmatch(reason or "")):
        raise G.GatewayError("invalid game / request_id / expand_reason input")
    if event_id and not EVENT_RE.fullmatch(event_id) or (mode == "history" and not EVENT_RE.fullmatch(event_id or "")):
        raise G.GatewayError("invalid event_id input")
    workspace = env.get("GITHUB_WORKSPACE")
    if not workspace or Path(ledger_dir).resolve() != (Path(workspace) / "ledger").resolve():
        raise G.GatewayError("--ledger-dir must be the workflow's ledger checkout; refusing")
    _say(True, "inputs validated; ledger dir is the workflow checkout")
    data_key = env.get("DATA_KEY", "")
    if not precheck:
        if not env.get("MONEYLINE_API_KEY"):
            raise G.GatewayError("secret MONEYLINE_API_KEY is empty or not set")
        _say(True, "secret MONEYLINE_API_KEY present", "value not shown")
        fixture = b'{"fixture": true}'
        if crypt.decrypt(crypt.encrypt(fixture, data_key), data_key) != fixture:
            raise G.GatewayError("encryption round trip failed")
        _say(True, "DATA_KEY encryption round trip (AES-256-GCM)")
    lim = G.Limits.from_env(env)
    _say(True, "limits parsed", json.dumps(lim.as_dict()))
    if not (ledger_dir / ".git").exists() and publisher is None:
        raise G.GatewayError("ledger branch checkout missing (create branch ops/moneyline-ledger)")
    _say(True, "ledger branch checkout present")
    pub = publisher or G.GitPublisher(ledger_dir)
    gw = G.Gateway(policy_path or POLICY, ledger_dir / LEDGER_NAME, clock=clock or G._utcnow, publisher=None if (dry and not precheck) else pub, limits=lim)
    G.load_policy(gw.policy_path)
    _say(True, "policy enabled and not revoked")
    if env.get("ATTESTED_BALANCE") or env.get("ATTESTED_AT"):
        try:
            bal = int(str(env.get("ATTESTED_BALANCE", "")).strip())
        except ValueError:
            raise G.GatewayError("ATTESTED_BALANCE is not an integer") from None
        if gw.attest_balance(bal, env.get("ATTESTED_AT"), "env"):
            _say(True, "owner attestation recorded", f"balance {bal}")
    st = gw.status()
    _say(True, "ledger readable", f"balance {st['balance']}, spent today {st['spent_today']}")
    if gw.has_request(rid):
        return _skip(env, f"REQUEST {rid} ALREADY IN THE LEDGER: a re-run makes no paid call (0 credits).")
    if mode == "rundown":
        fixture = fixtures.resolve(game, gw.clock(), TEAM_ALIASES)
        key, team, paths = fixture.id, fixture.away, PLAN_PATHS
    else:
        key = history_fixture(ledger_dir, event_id)
        team, paths = "XX", [f"/events/{event_id}/odds-history"]
    reject_legacy_budget(gw)
    gw.check_run_rate(rid)
    _say(True, "dispatch-rate guard", f"fewer than {lim.max_runs_per_day} runs recorded today")
    cached = mode == "rundown" and gw.cache_fresh(key, ["/events"]) and not reason
    if cached:
        if not dry:
            return _skip(env, f"CACHE FRESH for {key}: no paid call needed (0 credits).")
        _say(True, "budget preflight", f"fresh cache for {key}; no paid call needed")
    else:
        gw.preflight(key, paths, expand_reason=reason or None)
        _say(True, "budget preflight", f"{sum(G.endpoint_cost(p) for p in paths)} credits planned for {key}")
    if precheck:
        gw.record_run(rid, key, dry)
        if env.get("GITHUB_OUTPUT"):
            with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                output.write(f"resolved_game={key if mode == 'rundown' else 'XX'}\n")
        print("PRECHECK passed: continuing to the paid steps." if not dry else "PRECHECK passed (dry run).")
        return 0
    if dry:
        print("DRY RUN complete: every check passed; no paid call was made (0 credits).")
        return 0
    date = gw.clock().strftime("%Y-%m-%d")
    out = ledger_dir / "pulls" / date
    out.mkdir(parents=True, exist_ok=True)
    name = f"{key}-{rid}.enc" if mode == "rundown" else f"HIST-{event_id}-{rid}.enc"
    plain = Path(tempfile.mkdtemp(prefix="mlgw-")) / "pull.json"      # private temp dir; deleted after encryption
    raw = {}
    try:
        with gw.session(key, reason or None, rid):
            from .client import MoneyLine
            api = MoneyLine()
            if mode == "rundown":
                raw = (pull or pull_rundown)(api, fixture, gw.clock())
                raw["request_id"], raw["team"], raw["fixture_id"] = rid, team, key
            else:
                raw = {"request_id": rid, "event_id": event_id,
                       "payload": (history or (lambda e: api.event_history(e)))(event_id)}
            plain.write_text(json.dumps(raw), encoding="utf-8")
    finally:
        try:
            if plain.exists():
                (out / name).write_bytes(crypt.encrypt(plain.read_bytes(), data_key))
                plain.unlink()
            (out / f"{name}.json").write_text(json.dumps({"request_id": rid, "game": key, "mode": mode,
                                                         "reason": reason, "finished": gw.clock().isoformat(),
                                                         "event_id": raw.get("event", {}).get("eventId")}), encoding="utf-8")
        finally:
            pub(gw.ledger, f"final {team} {rid}")
    print(f"pull stored encrypted at pulls/{date}/{name}; ledger published.")
    return 0


def reject_legacy_budget(gw):
    """An activated legacy ledger must be reconciled before it can spend under fixture keys."""
    with G.file_lock(gw.lock_path):
        try:
            rows = [json.loads(line) for line in gw._read() if line.strip()]
        except ValueError:
            raise G.GatewayError("could not verify legacy budget records") from None
    canceled = {row["id"] for row in rows if row.get("type") == "cancel"}
    if any(row.get("type") == "reserve" and row.get("id") not in canceled
           and not fixtures.FIXTURE_ID.fullmatch(row.get("game") or "") for row in rows):
        raise G.GatewayError("legacy reservations require owner reconciliation before fixture-budget spending")


def history_fixture(ledger_dir, event_id):
    """Only trust exact event mappings published with a resolved rundown by this workflow."""
    fixture_ids = set()
    for sidecar in (ledger_dir / "pulls").glob("*/*.enc.json"):
        try:
            data = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise G.GatewayError("could not verify the historical event's ledger mapping") from None
        if data.get("mode") == "rundown" and data.get("event_id") == event_id:
            fixture_ids.add(data.get("game"))
    if len(fixture_ids) != 1:
        raise G.GatewayError("historical event does not have one verified fixture mapping in the ledger")
    key = fixture_ids.pop()
    if not fixtures.FIXTURE_ID.fullmatch(key or ""):
        raise G.GatewayError("historical event has an invalid fixture mapping")
    return key


def team_id(abbr: str) -> str:
    full = ABBR_TO_FULL[to_abbr(abbr)]
    return "nfl-" + "".join(ch if ch.isalnum() else "-" for ch in full.lower())


def pull_rundown(api, fixture: fixtures.Fixture, now) -> dict:
    """Raw single-game research pull: schedule (probe) + lines + props + both injury reports + line history."""
    from .client import MoneyLineError
    start = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    end = (now + _dt.timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    events = api.events_between(start, end)
    cands = []
    for e in events:
        try:
            ko = _dt.datetime.fromisoformat(str(e["startTime"]).replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        if ko.tzinfo is None:
            ko = ko.replace(tzinfo=_dt.timezone.utc)
        if (ko > now and abs(ko - fixture.kickoff) <= timedelta(minutes=15)
                and fixture.home == to_abbr(e.get("homeTeamName"))
                and fixture.away == to_abbr(e.get("awayTeamName"))):
            cands.append(e)
    raw = {"fetched_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "skipped": []}
    if len(cands) != 1 or not EVENT_RE.fullmatch(str(cands[0].get("eventId", ""))):
        raw["no_game"] = True
        raw["skipped"].append("MoneyLine schedule did not identify exactly one matching fixture")
        return raw
    ev = cands[0]
    eid = ev["eventId"]
    raw["event"] = {k: ev.get(k) for k in ("eventId", "startTime", "homeTeamName", "awayTeamName")}
    steps = [("event_odds", lambda: api.event_odds(eid)), ("event_props", lambda: api.event_props(eid))]
    for abbr in (to_abbr(ev.get("awayTeamName")), to_abbr(ev.get("homeTeamName"))):
        if abbr:
            steps.append((f"injuries:{abbr}", (lambda a=abbr: api.team_injuries(team_id(a)))))
    steps.append(("history", lambda: api.event_history(eid)))
    raw["injuries"] = {}
    for name, fn in steps:
        try:
            val = fn()
        except MoneyLineError as e:
            raw["skipped"].append(f"{name}: {G.redact(str(e))[:120]}")
            continue
        if name.startswith("injuries:"):
            raw["injuries"][name.split(":", 1)[1]] = val
        else:
            raw[name] = val
    return raw
