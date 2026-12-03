#!/usr/bin/env python3
"""MoneyLine gateway CLIENT (docs/MONEYLINE_GATEWAY.md). Agents never hold the MoneyLine key and never call MoneyLine: paid pulls are
made only by the owner's PRIVATE gateway repo (its GitHub Actions workflow), which agents can trigger but not modify.

  status                              ledger of the gateway repo: balance, spend by game and today (0 credits)
  request --game KC [--dry-run]       cache first; else dispatch the gateway workflow, poll, decrypt + import the pull, render
          [--reason injury_update]    optional expansion reason (allowlisted by the owner's EXPANSION_REASONS variable)
Environment: GATEWAY_REPO (owner/name), GATEWAY_DISPATCH_TOKEN (fine-grained, gateway repo only), MONEYLINE_DATA_KEY.
Revocation and limits are owner actions in the gateway repo (see docs).
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nflbet.budget import agent_request as AR  # noqa: E402
from nflbet.budget import gateway as G  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("request"); p.add_argument("--game", required=True); p.add_argument("--dry-run", action="store_true")
    p.add_argument("--reason", default="")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "status":
            print(json.dumps(AR.status(), indent=2))
            return 0
        return AR.request(a.game, a.dry_run, a.reason)
    except G.GatewayError as e:
        print(f"unavailable: {G.redact(str(e))}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
