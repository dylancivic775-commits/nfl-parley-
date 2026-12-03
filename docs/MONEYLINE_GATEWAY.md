# MoneyLine gateway (INFRA-MLGW): design, guarantees and limits

Paper analysis only. Nothing here touches models, the 12-pt gate, the lineup gate, the role check, market-gap alerts or frozen
versions. Owner activation steps: `docs/MONEYLINE_GATEWAY_OWNER_CHANGES.md`.

## Why pulls were blocked originally
1. Claude Code's auto-mode classifier denied `python -m nflbet.cli rundown --game KC --cap 11` as a costly action.
2. `scripts/guard_commands.py` blocks `nflbet.cli ... rundown` without `--no-pull/--dry-run`, `ingest-odds`, `pull-history`,
   `autopilot` and any `mlapi.bet` mention (only escape: a user-typed `REVIEW_BUDGET_OK=1`).
3. `.claude/settings.json` blanks `MONEYLINE_API_KEY` in agent sessions; in cloud sessions a network secret injected the key at the proxy.
There is no Claude-Codex bridge in any branch of this repo (Codex work arrived as `codex/*` branches and the issue queue); it was not rebuilt.

## Architecture (owner decision: key and enforcement live in GitHub Actions, outside the agent runtime)
```
agent session (no key)                         GitHub Actions (environment moneyline-paid)
scripts/moneyline_gateway.py request  --gh-->  moneyline-gateway.yml  (workflow_dispatch only, concurrency moneyline-credits)
   cache fresh? -> render, 0 credits             main-only ref check -> pinned code hash -> ledger branch checkout
   else dispatch + poll (read-only)              -> limits from owner variables -> attestation -> preflight
   <- encrypted pull (ops/moneyline-ledger) <--  -> per call: reserve + PUSH reservation (write-ahead) -> HTTP -> reconcile
   decrypt with MONEYLINE_DATA_KEY, import,      -> encrypt pull (AES-256-GCM, DATA_KEY) -> push ledger + ciphertext
   render with --no-pull
```
* **The key** (`MONEYLINE_API_KEY`) is a secret of the GitHub environment `moneyline-paid` (deployment branches: main only). No agent
  runtime holds it. The owner creates a NEW key used only there and revokes every old one (cloud network secret, `.env`, `config/local.toml`).
* **Defence in depth in code:** `MoneyLine._get` refuses unless `GITHUB_ACTIONS=true` and `MONEYLINE_GATEWAY_RUNTIME=actions` (set by the
  workflow) AND a gateway session is active. Locally the client makes no paid call whatever the ledger says. The old `proxy-injected`
  placeholder is removed. This check is a code control, not the physical one; the physical control is that the key is absent.
* **Single choke point:** every paid call reserves its maximum cost via `nflbet/budget/gateway.py` first. `cmd_pull_history` and
  `scripts/mnf_report.py` no longer make HTTP calls; history goes through the same workflow (`mode=history`) and limits.

## Limits (owner-controlled GitHub environment variables, not in the repo, not in the code hash)
| Variable | Default | Meaning |
|---|---|---|
| `MAX_CREDITS_PER_GAME` | 15 | standard credits per game (team + NFL week) |
| `EXPANDED_MAX_CREDITS_PER_GAME` | 30 | per-game ceiling when an allowlisted `expand_reason` is given |
| `MAX_CREDITS_PER_DAY` | 100 | per UTC day, summed over all games (probes and retries included) |
| `MIN_RESERVE` | 150 | account balance floor after outstanding reservations and this cost |
| `EXPANSION_REASONS` | `injury_update,qb_change,line_movement,near_kickoff_refresh,alt_ladders` | allowlist |
| `MIN_MINUTES_BETWEEN_REFRESH` | 60 | optional; min gap since the last pull for refresh reasons |
| `MAX_RETRIES` | 1 | optional; extra attempts after a 429 (each re-reserves its maximum) |
| `BALANCE_MAX_AGE_MINUTES` | 60 | optional; age up to which the last header balance is reused with no probe |
Any required variable missing, non-integer, out of range (hard ceilings: per-game 100, expanded 200, per-day 1000) or inconsistent
(per-game <= expanded <= per-day) refuses every request. The effective limits are written into every ledger record. The repo policy
`config/moneyline_authorization.toml` keeps only enabled/revoked/purchases and operational parameters (no spending numbers), so
changing a limit never changes the code hash.

**Expansion** is granted automatically only if: the reason is allowlisted; the game's standard budget is insufficient; game total <= expanded;
day total <= daily max; the reserve holds; and the request is not redundant (no successful pull of that game within the cache window;
`injury_update`, `qb_change`, `near_kickoff_refresh` additionally need >= `MIN_MINUTES_BETWEEN_REFRESH` since the last pull). The reason is logged.
There is no override input. **Manual approval = the owner raises the variable** in GitHub (and may lower it again afterwards).
What each reason fetches: the default request is the full research set (schedule 1 + lines 3 + all props 4 + both injury reports 2 + line history 1 = 11).
`injury_update`, `qb_change`, `near_kickoff_refresh`, `line_movement` each unlock one more full refresh of that game (another 11, total 22 <= 30)
after the redundancy window. `alt_ladders` is reserved in the allowlist for alternate-line pulls; no such endpoint exists in the cost table yet, so
it fetches nothing today (unknown endpoints are refused).

## Checks before every paid request (all under one lock; any error refuses)
policy enabled/not revoked/purchases false; endpoint in the cost table (unknown refused); no suspicious state; a verified balance exists and the last call was
verified; `balance - (outstanding + cost) >= MIN_RESERVE`; day total <= daily max; game total <= standard (or expansion rules); no duplicate or in-flight
same game+endpoint within the cache window. Endpoint maxima: /events 1, /odds 6, /player-props 8, event odds 3, event props 4, odds-history 1, team injuries 1.

## Balance verification (no non-billable balance endpoint exists)
The gateway reuses `X-Credits-Remaining` from the latest reconciled response while it is younger than `BALANCE_MAX_AGE_MINUTES`: no separate probe.
When stale (or only the owner attestation exists), the first paid call of the run must cost <= 1 credit (the schedule call, which the rundown needs anyway);
later calls need its header-verified balance. The probe obeys the reserve like any call. Probes and retries count toward the per-game and daily totals.
The initial balance comes only from the owner's variables `ATTESTED_BALANCE` / `ATTESTED_AT` (no dispatch input can attest).

**Suspicious balance movement (auto-upgrade / unaccounted spending):** on every reconcile the header balance is compared with `previous - X-Credits-Cost`.
A rise (a charge or top-up happened), a mismatch beyond `balance_tolerance_credits`, a drop with no cost header beyond the reservation, or a cost above the
table maximum writes an `alert` record and refuses everything until the owner sets a NEWER `ATTESTED_BALANCE`/`ATTESTED_AT`. Because `previous` is the last
ledger balance, spending made outside the gateway between runs shows up at the next run's first call. Missing balance header: the reserved maximum is booked
and the state is unverified (same remedy). Unreconciled reservations older than 15 minutes (crash) are counted as spent at the maximum and unverified.

## Write-ahead, ledger and concurrency
* Each reservation is committed and pushed to `ops/moneyline-ledger` BEFORE the HTTP call; if the push fails, a `cancel` record is written and no paid call is made.
* The ledger (`moneyline_audit.jsonl`, `.gitattributes` union merge) is authoritative and holds credit accounting only: no headers, key or odds data.
* Workflow `concurrency: group moneyline-credits, cancel-in-progress: false` serialises the paid section across all sessions: a RUNNING job is never interrupted.
  GitHub keeps only ONE pending run per group and CANCELS older pending runs, so the client (a) reuses the ledger/cache and any queued or running run for the same game
  instead of dispatching a duplicate (dedup key: game + week + cache window), (b) detects a cancelled run, checks the ledger for a reservation carrying its request id
  (none means nothing was spent), and re-dispatches with backoff at most 3 times, (c) falls back to cached data and says so. The global group is deliberate: the daily and reserve limits are global.
  Read-only work (cache and ledger checks) happens client-side without a run, so per-game groups would add nothing.

## Public repository: data is encrypted
The repository is public, so MoneyLine data is never published in plaintext. The workflow encrypts the pull with AES-256-GCM (`cryptography`, scrypt key derivation from the
secret `DATA_KEY`, random salt/nonce; format `MLG1`; no openssl fallback) and pushes only the ciphertext to `pulls/<UTC date>/<GAME>-<request_id>.enc`. The cloud session holds
the same value as `MONEYLINE_DATA_KEY`: it decrypts odds data only and cannot spend credits, so agents seeing it is acceptable. Trade-off: anyone with that key and the (public)
ciphertext can read the data, so keep it out of the repo. Alternative: make the repository private (then Actions minutes count against the free quota).

## What is enforced, by what (honest)
| Control | Enforced by | Residual risk |
|---|---|---|
| Agents cannot spend | key absent from agent runtimes (owner removes the cloud network secret, revokes old keys); `_get` Actions-only check | any other copy of an old key; code check alone is not a boundary |
| Limits cannot be raised by agents | owner variables on `moneyline-paid`; the session proxy returns 403 on Actions variables/environments APIs | owner-identity actions (below) |
| Code cannot be swapped | environment deployment branches = main; `GATEWAY_CODE_SHA256` pin; deny rules + guard patch | the hash check runs inside the workflow it covers: **a modified workflow merged to main could skip it.** On a solo account rulesets cannot tell the owner from an agent (same identity); only the guard patch, the deny rules and owner-only merging stop an agent merging. A second account/GitHub App as sole merger is the stronger option |
| Ledger/attestation integrity | only the workflow pushes the ledger branch; ledger-branch ruleset (bypass = GitHub Actions app only) | agents act with the owner's GitHub identity; a ruleset cannot distinguish them from the owner, so guard rules against REST/ref writes and pushes to the ledger branch matter |
| Shell-level bypass | guard patch (regex) | defence in depth, not a sandbox |
Agents act with the owner's GitHub identity, so a `main` ruleset (0 required approvals, no force-push, no deletion) only prevents accidents; the ledger-branch ruleset (bypass: GitHub Actions app) is meaningful only against non-owner pushes. See step 4 of the owner doc.

## Costs outside MoneyLine credits
The job uses `ubuntu-latest` (standard runner), `timeout-minutes: 15`, no larger runners. Set the Actions spending limit to $0 (Settings > Billing); the workflow stores no artifacts
(ciphertext goes to the ledger branch; if you switch to artifacts keep retention <= 1 day). Disable MoneyLine auto-upgrade (saved-card charging): the gateway can only detect a charge after it happens.

## Input handling (F10) and known limitations
Workflow inputs are validated with bash `[[ =~ ^...$ ]]` (whole-string match) after rejecting any newline/carriage return, passed to the gateway as a bash array (`"${ARGS[@]}"`, `--opt=value` form), and
`--ledger-dir` is hard-coded in the workflow; `actions_run.py` re-validates with `re.fullmatch` and refuses a `--ledger-dir` other than `$GITHUB_WORKSPACE/ledger`.
Known limitations (reviewer-raised, accepted): the pinned hash is checked inside the workflow it covers (the guard patch, deny rules and owner-only merging are the controls; rulesets cannot separate owner from agent); the guard is regex defence in depth; `alt_ladders` fetches nothing;
the encrypted pull's file name is not bound into the AES-GCM AAD (a fixed label is); cloud/GitHub/classifier behaviour is unverified until activation.

## Verification status
All tests are mocked (no network, 0 credits). Requirement "routine pulls need no further manual approval in a fresh session" is UNVERIFIED until the owner activates and runs the
fresh-session check (`status`, then `request --game <TEAM> --dry-run`, both without a permission prompt and the workflow succeeding with 0 credits).
Other unverified items: real MoneyLine headers/behaviour, real GitHub dispatch/permissions through the session proxy, Windows locking on a real host (fake `msvcrt` only).
