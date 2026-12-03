"""The paid side of the gateway: runs ONLY inside the GitHub Actions workflow moneyline-gateway.yml.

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
from pathlib import Path
from typing import Callable, Optional

from . import crypt
from . import gateway as G

# Patterns are used with re.fullmatch and contain no ^/$ anchors, so they cannot match across a newline.
GAME_RE = re.compile(r"[A-Z]{2,3}")
RID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{3,39}")
REASON_RE = re.compile(r"[a-z_]{0,40}")
EVENT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{5,79}")
LEDGER_NAME = "moneyline_audit.jsonl"
# one single-game rundown: schedule 1 + lines 3 + props 4 + injuries 2 + history 1
PLAN_PATHS = ["/events", "/events/PLAN/odds", "/events/PLAN/player-props", "/teams/AWAY/injuries",
              "/teams/HOME/injuries", "/events/PLAN/odds-history"]


def _say(ok: bool, name: str, detail: str = "") -> None:
    print(f"CHECK {'ok  ' if ok else 'FAIL'} {name}" + (f": {detail}" if detail else ""))


def run(game: str, request_id: str, dry_run: bool, ledger_dir, mode: str = "rundown", expand_reason: str = "",
        event_id: str = "", env=None, publisher: Optional[Callable] = None, rundown: Optional[Callable] = None,
        history: Optional[Callable] = None, policy_path=None, clock=None) -> int:
    env = os.environ if env is None else env
    ledger_dir = Path(ledger_dir)
    try:
        return _run(game, request_id, dry_run, ledger_dir, mode, expand_reason, event_id, env, publisher, rundown, history,
                    policy_path, clock)
    except (G.GatewayError, crypt.CryptError) as e:
        print(f"REFUSED: {G.redact(str(e), env.get('MONEYLINE_API_KEY', ''), env.get('DATA_KEY', ''))}")
        return 1


def _run(game, rid, dry, ledger_dir, mode, reason, event_id, env, publisher, rundown, history, policy_path, clock) -> int:
    if not (env.get("GITHUB_ACTIONS") == "true" and env.get("MONEYLINE_GATEWAY_RUNTIME") == "actions"):
        raise G.GatewayError("not running in the GitHub Actions gateway workflow")
    _say(True, "runtime is the Actions gateway workflow")
    if mode not in ("rundown", "history"):
        raise G.GatewayError("mode must be rundown or history")
    if not (GAME_RE.fullmatch(game or "") and RID_RE.fullmatch(rid or "") and REASON_RE.fullmatch(reason or "")):
        raise G.GatewayError("invalid game / request_id / expand_reason input")
    if event_id and not EVENT_RE.fullmatch(event_id) or (mode == "history" and not EVENT_RE.fullmatch(event_id or "")):
        raise G.GatewayError("invalid event_id input")
    workspace = env.get("GITHUB_WORKSPACE")
    if not workspace or Path(ledger_dir).resolve() != (Path(workspace) / "ledger").resolve():
        raise G.GatewayError("--ledger-dir must be the workflow's ledger checkout; refusing")
    _say(True, "inputs validated; ledger dir is the workflow checkout")
    if not env.get("MONEYLINE_API_KEY"):
        raise G.GatewayError("secret MONEYLINE_API_KEY is empty or not set")
    _say(True, "secret MONEYLINE_API_KEY present", "value not shown")
    data_key = env.get("DATA_KEY", "")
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
    gw = G.Gateway(policy_path, ledger_dir / LEDGER_NAME, clock=clock or G._utcnow, publisher=None if dry else pub, limits=lim)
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
    team = game
    key = G.game_key(team, gw.clock()) if mode == "rundown" else f"HIST-{event_id[:40]}"
    paths = PLAN_PATHS if mode == "rundown" else ["/events/PLAN/odds-history"]
    if mode == "rundown" and gw.cache_fresh(key, ["/events"]) and not reason:
        print(f"CACHE FRESH for {key}: no paid call needed (0 credits).")
        return 0
    gw.preflight(key, paths, expand_reason=reason or None)
    _say(True, "budget preflight", f"{sum(G.endpoint_cost(p) for p in paths)} credits planned for {key}")
    if dry:
        print("DRY RUN complete: every check passed; no paid call was made (0 credits).")
        return 0
    date = gw.clock().strftime("%Y-%m-%d")
    out = ledger_dir / "pulls" / date
    out.mkdir(parents=True, exist_ok=True)
    name = f"{team}-{rid}.enc" if mode == "rundown" else f"HIST-{event_id}-{rid}.enc"
    tmp = Path(tempfile.mkdtemp(prefix="mlgw-"))
    plain = tmp / "pull.json"
    env_keep = {k: os.environ.get(k) for k in ("MONEYLINE_EXPORT_FILE", "MONEYLINE_REQUEST_ID")}
    os.environ["MONEYLINE_EXPORT_FILE"], os.environ["MONEYLINE_REQUEST_ID"] = str(plain), rid
    rc = 0
    try:
        with gw.session(key, reason or None, rid):
            if mode == "rundown":
                run_rd = rundown or _default_rundown
                rc = run_rd(["rundown", "--game", team, "--cap", "11", "--no-save", "--db", str(tmp / "rundown.sqlite")]) or 0
            else:
                from ..data.moneyline import MoneyLine
                payload = (history or (lambda e: MoneyLine().event_history(e)))(event_id)
                plain.write_text(json.dumps({"request_id": rid, "event_id": event_id, "payload": payload}), encoding="utf-8")
    finally:
        try:
            if plain.exists():
                (out / name).write_bytes(crypt.encrypt(plain.read_bytes(), data_key))
                plain.unlink()
            (out / f"{name}.json").write_text(json.dumps({"request_id": rid, "game": key, "mode": mode,
                                                         "reason": reason, "finished": gw.clock().isoformat()}), encoding="utf-8")
        finally:
            for k, v in env_keep.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            pub(gw.ledger, f"final {team} {rid}")
    print(f"pull stored encrypted at pulls/{date}/{name}; ledger published.")
    return rc


def _default_rundown(argv):
    from .. import cli
    return cli.main(argv)
