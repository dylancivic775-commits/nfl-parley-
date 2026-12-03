#!/usr/bin/env python3
"""MoneyLine gateway CLI (docs/MONEYLINE_GATEWAY.md). Agents never hold the key and never call MoneyLine: paid pulls are made
only by the owner's GitHub Actions workflow moneyline-gateway.yml.

  status                              ledger on origin/ops/moneyline-ledger: balance, spend by game and today (free)
  request --game KC [--dry-run]       cache first; else dispatch the workflow, poll, import the encrypted pull, render
          [--reason injury_update]    optional expansion reason (allowlisted by the owner's EXPANSION_REASONS variable)
  revoke                              write revoked = true into the policy (takes effect when it reaches main)
  code-hash                           sha256 over the gateway code; the owner pins it as GATEWAY_CODE_SHA256
  actions-run ...                     WORKFLOW ONLY (refuses outside GitHub Actions)
"""
import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nflbet.budget import gateway as G  # noqa: E402

HASH_FILES = ["config/moneyline_authorization.toml", "nflbet/data/moneyline.py", "scripts/moneyline_gateway.py",
              ".github/workflows/moneyline-gateway.yml"]
HASH_DIRS = ["nflbet/budget"]


def code_files(root: Path = ROOT):
    files = [root / f for f in HASH_FILES]
    for d in HASH_DIRS:
        files += [p for p in (root / d).rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())


def code_hash(root: Path = ROOT) -> str:
    """Deterministic sha256 over the sorted file list (CRLF normalised so Windows checkouts hash the same)."""
    h = hashlib.sha256()
    for p in code_files(root):
        data = p.read_bytes().replace(b"\r\n", b"\n")        # a missing file raises: fail closed
        h.update(p.relative_to(root).as_posix().encode() + b"\0" + str(len(data)).encode() + b"\0" + data + b"\0")
    return h.hexdigest()


def revoke(policy: Path) -> None:
    text = policy.read_text(encoding="utf-8")
    new, n = re.subn(r"(?m)^revoked\s*=.*$", "revoked = true", text)
    if not n:
        new = text.rstrip("\n") + "\nrevoked = true\n"
    policy.write_text(new, encoding="utf-8")
    print(f"revoked: {policy} now has revoked = true. It takes effect when this change reaches main. "
          "Immediate kill switch: delete the GitHub environment secret MONEYLINE_API_KEY or disable the workflow.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--policy")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("request"); p.add_argument("--game", required=True); p.add_argument("--dry-run", action="store_true")
    p.add_argument("--reason", default="")
    sub.add_parser("revoke")
    sub.add_parser("code-hash")
    p = sub.add_parser("actions-run")
    p.add_argument("--game", required=True); p.add_argument("--request-id", required=True)
    p.add_argument("--dry-run", action="store_true"); p.add_argument("--expand-reason", default="")
    p.add_argument("--mode", default="rundown"); p.add_argument("--event-id", default="")
    p.add_argument("--ledger-dir", default="ledger")
    a = ap.parse_args(argv)
    if a.cmd == "code-hash":
        print(code_hash())
        return 0
    if a.cmd == "revoke":
        revoke(Path(a.policy or G.DEFAULT_POLICY))
        return 0
    if a.cmd == "status":
        from nflbet.budget import agent_request as AR
        try:
            print(json.dumps(AR.status(policy_path=a.policy), indent=2))
            return 0
        except G.GatewayError as e:
            print(f"status unavailable: {e}")
            return 1
    if a.cmd == "request":
        from nflbet.budget import agent_request as AR
        return AR.request(a.game, a.dry_run, a.reason, policy_path=a.policy)
    from nflbet.budget import actions_run as AX
    return AX.run(a.game, a.request_id, a.dry_run, a.ledger_dir, a.mode, a.expand_reason, a.event_id, policy_path=a.policy)


if __name__ == "__main__":
    sys.exit(main())
