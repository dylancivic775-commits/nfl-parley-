#!/usr/bin/env python3
"""MoneyLine gateway CLI: the only approved way to make paid MoneyLine pulls (see docs/MONEYLINE_GATEWAY.md).

  status                          policy state, verified balance, per-game usage (0 credits)
  run --game KC [--analysts CSV]  cache -> verify budget -> reserve -> one-game rundown -> reconcile -> card
  pull-history                    fetch finished-game line history through the gateway (1 credit per game)
  attest-balance N                OWNER ONLY: record the balance shown in the MoneyLine dashboard (needed once)
  revoke                          set revoked = true in the policy file (fails closed from then on)
"""
import argparse
import datetime as dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nflbet.budget import gateway as G  # noqa: E402

# endpoints one single-game rundown uses: schedule + lines 3 + props 4 + injuries 2 + history 1 = 11
PLAN_PATHS = ["/events", "/events/PLAN/odds", "/events/PLAN/player-props", "/teams/AWAY/injuries",
              "/teams/HOME/injuries", "/events/PLAN/odds-history"]


def game_key(team: str, now=None) -> str:
    """Team + NFL week (weeks start Tuesday), so the per-game budget accumulates across sessions."""
    now = now or dt.datetime.now(dt.timezone.utc)
    y, w, _ = (now - dt.timedelta(days=1)).isocalendar()
    return f"{team.upper()}-{y}W{w:02d}"


def _rundown(argv):
    from nflbet import cli
    return cli.main(["rundown"] + argv)


def run(gw: G.Gateway, game: str, analysts=None, now=None) -> int:
    from nflbet.teams import to_abbr
    team = (to_abbr(game) or game).upper()
    key = game_key(team, now)
    extra = ["--analysts", analysts] if analysts else []
    base = ["--game", team] + extra
    print(f"[gateway] game key {key}; policy: max 11 credits/game, 150 reserve")
    try:
        if gw.cache_fresh(key, ["/events"]):
            print("[gateway] cache is fresh: re-rendering from the stored pull, 0 credits.")
            return _rundown(base + ["--no-pull"]) or 0
        gw.preflight(key, PLAN_PATHS)
    except G.GatewayError as e:
        print(f"[gateway] LIMITATION: paid pull not authorized ({e}). Using cached data only (0 credits).")
        return _rundown(base + ["--no-pull"]) or 0
    try:
        with gw.session(key):
            rc = _rundown(base + ["--cap", "11"]) or 0
        print("[gateway] audit ledger updated. To persist it across cloud containers run:\n"
              f"  git add {G.DEFAULT_LEDGER.relative_to(ROOT).as_posix()} && git commit -m \"MoneyLine audit ledger\"")
        return rc
    except Exception as e:                       # MoneyLineError (no key, refusal, HTTP) or GatewayError
        print(f"[gateway] LIMITATION: live pull failed or was refused ({type(e).__name__}: {str(e)[:200]}). "
              "Falling back to cached data (0 credits).")
        return _rundown(base + ["--no-pull"]) or 0


def revoke(policy: Path) -> None:
    text = policy.read_text(encoding="utf-8")
    new, n = re.subn(r"(?m)^revoked\s*=.*$", "revoked = true", text)
    if not n:
        new = text.rstrip("\n") + "\nrevoked = true\n"
    policy.write_text(new, encoding="utf-8")
    print(f"revoked: {policy} now has revoked = true; all paid requests are refused.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--policy"); ap.add_argument("--ledger")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("run"); p.add_argument("--game", required=True); p.add_argument("--analysts")
    p = sub.add_parser("attest-balance"); p.add_argument("balance", type=int)
    sub.add_parser("revoke")
    sub.add_parser("pull-history")
    a = ap.parse_args(argv)
    gw = G.Gateway(a.policy, a.ledger)
    if a.cmd == "status":
        import json
        print(json.dumps(gw.status(), indent=2))
        return 0
    if a.cmd == "run":
        return run(gw, a.game, a.analysts)
    if a.cmd == "attest-balance":
        gw.attest_balance(a.balance)
        print(f"recorded attested balance {a.balance}")
        return 0
    if a.cmd == "pull-history":
        from nflbet import cli
        with gw.session("pull-history"):          # per-event sessions are opened inside cmd_pull_history
            cli.main(["pull-history"])
        return 0
    revoke(gw.policy_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
