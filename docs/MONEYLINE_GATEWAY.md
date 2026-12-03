# MoneyLine authorization gateway (INFRA-MLGW)

Standing, budget-controlled permission for routine paid MoneyLine pulls. Policy: `config/moneyline_authorization.toml`
(max 11 credits per game, 150-credit reserve, no purchases, 30-minute cache window). Paper analysis only; nothing
here changes models, gates (12-pt, lineup, role check), market-gap alerts or frozen versions.

## Why pulls were blocked (root cause)
1. Claude Code's auto-mode classifier denied `python -m nflbet.cli rundown --game KC --cap 11` as a costly action.
2. `scripts/guard_commands.py` (PreToolUse hook) blocks every `nflbet.cli ... rundown` without `--no-pull/--dry-run`, plus
   `ingest-odds`, `pull-history`, `autopilot` and any `mlapi.bet` mention; the only escape was a user-typed `REVIEW_BUDGET_OK=1`.
3. `.claude/settings.json` blanks `MONEYLINE_API_KEY` for agent sessions (in cloud sessions an egress proxy injects the
   key for mlapi.bet instead).
There is no Claude-Codex bridge in the repo (`grep -ri codex` finds nothing); the independent-reviewer subagent reviews instead.

## Design
* `nflbet/budget/gateway.py`: policy loader, endpoint cost table, JSONL ledger, cross-platform file lock (fcntl / msvcrt),
  atomic reserve/reconcile.
* `nflbet/data/moneyline.py` `_get`: every paid HTTP call requires an active `Gateway.session(game_key)` and a successful
  `authorize(path)`; otherwise it raises before any request. Outcome is reconciled from the response headers.
* `scripts/moneyline_gateway.py` (+ `.ps1`): `status`, `run --game TEAM`, `attest-balance N` (owner), `revoke`.
* No key in the environment: the client sends the non-secret placeholder `proxy-injected` (the cloud proxy replaces it).
  The key (env var or local config) is only read in-process; it is redacted from the ledger and error messages.

### Checks before every paid request (all under one exclusive lock; any error refuses)
policy present, `enabled` true, `revoked` false, `purchases_allowed` false; endpoint in the cost table (unknown refused);
a verified balance exists, is not stale and the last call was verified; `balance - (outstanding + cost) >= 150`;
per-game `reconciled + outstanding + cost <= 11`; same game+endpoint not fetched within the cache window and not in flight.
Max costs: /events 1, /odds 6, /player-props 8, event odds 3, event props 4, odds-history 1, team injuries 1.
One single-game rundown = 1 + 3 + 4 + 2 + 1 = 11.

### Reconciliation
Actual = `X-Credits-Cost`, else previous balance minus `X-Credits-Remaining`. If no balance header comes back (or the call
errors) the reserved maximum is booked as spent and the balance is marked unverified: all further requests are refused until a
verified balance is observed or the owner runs `attest-balance`. A reservation not reconciled within 15 minutes (crash) is
treated the same way.

### Decision logic (`run`)
cache fresh (ledger shows `/events` for this game key within 30 min) -> `rundown --no-pull` (0 credits); else preflight all 6
endpoints (budget, reserve, per-game) -> reserve/pull/reconcile inside the single-game rundown with `--cap 11` -> card.
Any refusal or failure prints a LIMITATION line and falls back to `--no-pull` (stored data, 0 credits). Game key =
`TEAM-<year>W<NFL week>` (weeks start Tuesday) so spending accumulates across sessions.

## Audit ledger and persistence
`results/credits/moneyline_audit.jsonl` (append-only; record types balance / reserve / reconcile / refuse, with policy hash).
Persistence across sessions and restarts: a new process reads the ledger and policy, so per-game totals and the balance
carry over. In cloud containers the filesystem is not durable: **commit the ledger after each run**
(`git add results/credits/moneyline_audit.jsonl && git commit -m "MoneyLine audit ledger"`); the CLI prints this reminder.
The first run needs a balance: the owner runs `... moneyline_gateway.py attest-balance N` once (N from the MoneyLine dashboard).

## Revocation
Set `enabled = false` or `revoked = true` in the policy (or `... moneyline_gateway.py revoke`), or delete the file.
Effective on the next request; everything fails closed.

## Limitations (be honest)
* Not a sandbox. Any process in the session can reach mlapi.bet (and the cloud proxy injects the key). In-process bypass is
  blocked by `_get`; shell-level bypass (curl, `python -c`, urllib) is blocked only by guard patterns that can be evaded.
  Real isolation needs the key available only to the gateway.
* Former direct callers are now gated: `nflbet/cli.py` `cmd_pull_history` fetches via `MoneyLine.event_history` (refuses without
  a gateway session; use `moneyline_gateway.py pull-history`) and `scripts/mnf_report.py --api` uses the gated client inside a
  gateway session. A test asserts no other `https://mlapi.bet` URL exists in the Python tree.
* The policy file and ledger are plain files. The deny rules and guard patterns proposed in
  `docs/MONEYLINE_GATEWAY_OWNER_CHANGES.md` are NOT active until the owner applies them, and even then they are defence in depth:
  deny rules bind only Claude Code tool calls and the regex guard is not a sandbox. Agent-proof protection needs OS read-only
  permissions / a separate OS user and GitHub CODEOWNERS plus branch protection (optional steps in that file).
* Per-game keys are team+week, not event ids; a rescheduled game or double-header shares a key.
* Balance freshness: a verified balance older than 24 h is refused, and the first paid call of every run must be a 1-credit probe
  whose response header verifies the balance before any further call. Residual risk: spending outside the gateway between runs is
  invisible until that probe, so the probe itself is checked against a balance up to 24 h old (worst case the reserve is breached by
  out-of-band spending made in that window).
* Concurrent response headers can make the balance-difference accounting approximate when `X-Credits-Cost` is absent.
* Windows locking is tested with a fake `msvcrt` only (no Windows host here).

## Windows / PowerShell
`.\scripts\moneyline_gateway.ps1 status` / `run --game KC` (uses `.venv\Scripts\python.exe`, else `py -3`). Git Bash:
`sh scripts/run_py.sh scripts/moneyline_gateway.py run --game KC`. Key from your environment variable or `config/local.toml`.
