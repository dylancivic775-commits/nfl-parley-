# MoneyLine gateway (INFRA-MLGW / INFRA-MLGW2): design, threat model and limits

Paper analysis only. Nothing here touches models, the 12-pt gate, the lineup gate, the role check, market-gap alerts or frozen versions.
Owner activation: `docs/MONEYLINE_GATEWAY_OWNER_CHANGES.md`. The private gateway repo template is `gateway-repo/` in this repo.

## Why pulls were blocked originally
1. Claude Code's auto-mode classifier denied `python -m nflbet.cli rundown --game KC --cap 11` as a costly action.
2. `scripts/guard_commands.py` blocks `nflbet.cli ... rundown` without `--no-pull/--dry-run`, `ingest-odds`, `pull-history`, `autopilot` and any `mlapi.bet` mention.
3. `.claude/settings.json` blanks `MONEYLINE_API_KEY` in agent sessions. There is no Claude-Codex bridge in any branch (it was not rebuilt).

## Architecture (owner decision INFRA-MLGW2): the paid gateway is a SEPARATE PRIVATE repo that agents cannot write to
```
research repo (this one, public)                     private gateway repo  <owner>/nfl-moneyline-gateway
scripts/moneyline_gateway.py  status | request  -->  .github/workflows/moneyline-gateway.yml (workflow_dispatch only)
  env: GATEWAY_REPO, GATEWAY_DISPATCH_TOKEN,           environment moneyline-paid: secrets MONEYLINE_API_KEY, DATA_KEY;
       MONEYLINE_DATA_KEY                              variables = limits + attestation; deployment branch main only
  REST (urllib): dispatch, poll, read ledger/pull  <-- branch ops/moneyline-ledger: moneyline_audit.jsonl (credit accounting only)
  decrypt (AES-256-GCM) -> import -> render              and pulls/<UTC date>/<GAME>-<request_id>.enc (ciphertext only)
```
* **The key** (`MONEYLINE_API_KEY`) is a secret of the gateway repo's environment only. The research repo has no workflow, no policy, no ledger and no
  paid code path: `MoneyLine._get` there refuses outside the gateway runtime, and `pull-history` / `mnf_report` no longer make HTTP calls. The gateway repo
  never checks out or runs code from this repo (a test asserts it; the pull is exported as RAW API JSON and normalised here after decryption).
* **Agents' only credential for the gateway repo** is a fine-grained PAT scoped to that repo only: Actions read/write, Contents read, Metadata read, with an expiry.
  No Contents write: it cannot push, change the workflow, the policy, the code, the ledger, variables, secrets, environments or rulesets (those need
  repo-admin credentials the agents do not have). The owner does NOT install the Claude GitHub App on the gateway repo and does not add it to any Claude session or environment,
  so the session's own GitHub access (App/proxy) does not cover it. The client never uses `gh`, `git` or the session's git credentials against it (it has no subprocess at all; a test asserts this).
* **What the token can still do:** dispatch runs (every run goes through the gateway ledger and the owner's limits, so spend is bounded), cancel or re-run runs (a re-run is a new gated attempt:
  see below), and disable the workflow (denial of service, no spend). It can read the ledger and the ciphertext (useless without `DATA_KEY`).
* **Persistence:** nothing session-local is needed: the three environment variables plus the gateway repo's ledger. A fresh container with those variables sees the same state.

## Acceptance checks (owner list) -> mechanism -> test
| Check | Mechanism | Tests |
|---|---|---|
| Agents cannot modify the gateway repo by any API/git/credential | scoped PAT without Contents write; App not installed on it; client has no `gh`/`git`/subprocess; guard patch blocks gh/git against the repo name, GraphQL mutations, curl/wget writes to api.github.com, `git push --mirror/--all/--prune`; deny rules on `gateway-repo/**` | `test_client_never_uses_gh_or_git_or_the_sessions_credentials`, `test_patched_guard_sample_suite` |
| Re-runs cannot bypass limits or duplicate paid requests | every run (including a GitHub re-run of the same run id/attempt: same inputs, same `request_id`) goes through the ledger: `request_id` already reserved => NO paid call (idempotent), enforced in the precheck AND in `authorize` per endpoint; plus per-game/daily/reserve limits and the cache/refresh windows | `test_rerun_of_the_same_request_id_makes_no_paid_call_even_after_the_cache_expires`, `test_authorize_refuses_a_reused_request_id_per_endpoint`, `test_cancelled_reservation_does_not_block_a_retry_of_the_request_id` |
| Concurrent requests queued and accounted | one global concurrency group `moneyline-credits` (cancel-in-progress false: a running job is never interrupted). GitHub keeps ONE pending run per group and cancels older pending ones, so the client reuses an already queued/running run for the game, detects a cancelled run, checks the ledger for a reservation under its request id (none => nothing was spent) and re-dispatches at most 3 times with backoff | `test_dedup_reuses_a_queued_run_for_the_same_game`, `test_cancelled_pending_run_is_redispatched_bounded_and_ledger_shows_no_spend`, `test_cancelled_run_that_reserved_is_not_redispatched`, `test_concurrent_*` |
| A proxy cannot substitute a broader credential | the client sends the PAT itself and VERIFIES the effective identity before every dispatch: `permissions.push/admin/maintain` must be false and `GET /user/repos` must list only the gateway repo; otherwise it REFUSES (fail closed, falls back to the cache). The dry run prints the result. A fine-grained token with an expiry header is checked as a soft signal | `test_broader_credential_substituted_by_a_proxy_is_refused` (push/admin/maintain), `test_token_that_reaches_other_repositories_is_refused`, `test_scoped_token_passes_and_dry_run_reports_the_check`, `test_unreadable_repo_reports_proxy_hint_and_falls_back` |
| Excessive triggering cannot cause Actions charges | the workflow refuses redundant/over-limit runs in a stdlib-only precheck step (3 min timeout) BEFORE setup-python/pip/secrets: duplicate `request_id`, `MAX_RUNS_PER_DAY` dispatch-rate guard (runs recorded in the ledger), limits, reserve, cache freshness, budget preflight. Job timeout 15 min on `ubuntu-latest`. Client rate-limits its own dispatches (20 s apart, 6 per hour). Owner sets the Actions spending limit to $0 | `test_dispatch_rate_guard_counts_runs_in_the_ledger`, `test_precheck_needs_no_secret_and_signals_skip`, `test_workflow_refuses_fast_before_any_setup_heavy_step`, `test_client_rate_limits_its_own_dispatches` |
| Results return automatically | `request` blocks (read-only polling, 15 min timeout, clear message), decrypts, imports into the local rundown scratch DB, renders with `--no-pull` and prints a completion summary (paid calls, credits, balance, spent today) | `test_poll_fetch_decrypt_and_import_roundtrip`, `test_request_blocks_until_completion_then_prints_a_summary`, `test_request_times_out_with_a_clear_message` |
| Persistence across sessions/restarts | env vars + gateway-repo ledger only | `test_persistence_needs_only_env_vars_and_the_gateway_repo`, `test_fresh_process_enforces_committed_ledger` |
| Zero credits in tests | the MoneyLine API, GitHub API, git and bash are mocked or local; no network | all tests |

Billing note: the gateway repo is private, so runs use Actions minutes; the free quota covers short runs (a refused run is about 1 minute; a full pull a few). With the Actions spending limit at $0 GitHub
STOPS runs when the quota is used instead of charging. (If you make the repo public instead, runs are free but your `MONEYLINE_*` setup is then visible in code, though secrets stay secret.)

## Fixture identity

The client and workflow independently resolve the free nflverse schedule before paid authorization. Full team names, nicknames, abbreviations, matchup text and an explicit nflverse ID resolve to the same fixture ID. A single team selects its next unstarted fixture within seven days. For an ambiguous matchup use the exact fixture ID. The precheck pins the fixture for the paid step. MoneyLine's schedule response must match both teams, their home/away designation and kickoff within 15 minutes before any matchup endpoints can run. Cache entries and all reservations use the fixture ID; both teams draw from one standard or expanded cap. The Actions concurrency group still serializes all paid runs.

Standalone paid history requires an exact event-to-fixture mapping from a previous gateway rundown, and charges the same fixture. Unknown mappings fail closed. An existing ledger with non-cancelled team/week or standalone history reservations cannot spend until the owner reconciles those records to the corresponding fixture IDs, preserving credits and reservations. An empty or dry-run-only ledger needs no migration.

## Limits (owner-controlled GitHub environment variables on `moneyline-paid` in the gateway repo)
| Variable | Default | Meaning |
|---|---|---|
| `MAX_CREDITS_PER_GAME` | 15 | standard credits per nflverse fixture ID |
| `EXPANDED_MAX_CREDITS_PER_GAME` | 30 | per-game ceiling with an allowlisted `expand_reason` |
| `MAX_CREDITS_PER_DAY` | 100 | per UTC day, all games, probes/retries/history included |
| `MIN_RESERVE` | 150 | balance floor after outstanding reservations and this cost |
| `EXPANSION_REASONS` | `injury_update,qb_change,line_movement,near_kickoff_refresh,alt_ladders` | allowlist |
| `MIN_MINUTES_BETWEEN_REFRESH` | 60 | optional; refresh reasons need this gap since the last pull |
| `MAX_RETRIES` | 1 | optional; extra attempts after a 429 (each re-reserves its maximum) |
| `BALANCE_MAX_AGE_MINUTES` | 60 | optional; header balance reused with no probe while younger |
| `MAX_RUNS_PER_DAY` | 50 | optional; dispatch-rate guard (runs recorded in the ledger per UTC day) |
Missing/non-integer/out-of-range/inconsistent required variables refuse everything (hard ceilings: per-game 100, expanded 200, per-day 1000, runs 500). Effective limits are written into every ledger record.
Manual approval beyond the limits = the owner raises a variable (no override input). The policy file in the gateway repo has only enabled/revoked/purchases-false and operational parameters.
Expansion rules, balance verification (reuse headers; a stale balance requires the 1-credit schedule call first, which must itself respect the reserve), suspicious-balance halt (a balance rise or an unexplained
drop writes an alert and refuses everything until a NEWER `ATTESTED_BALANCE`/`ATTESTED_AT`), write-ahead publication of every reservation, crash recovery (unreconciled reservation counts as spent at its maximum),
and ledger union-merge behave as before; see `gateway-repo/gateway/budget.py` and its tests. What each reason fetches: the default request is the full research set (schedule 1 + lines 3 + props 4 + injuries 2 + history 1 = 11 credits);
`injury_update`, `qb_change`, `near_kickoff_refresh`, `line_movement` each unlock one more full refresh (total 22 <= 30) after the redundancy window; `alt_ladders` fetches nothing today (no such endpoint in the cost table; unknown endpoints are refused).

## Public data, encrypted
The pull is exported as raw API JSON, encrypted with AES-256-GCM (`cryptography`; scrypt key from `DATA_KEY`, random salt/nonce, fixed AAD label; the file name is not bound) and committed as ciphertext to the gateway repo's ledger branch. The research session
holds the same value as `MONEYLINE_DATA_KEY`: it decrypts odds data only and cannot spend credits, so agents seeing it is acceptable. The ledger holds credit accounting only (no headers, key or odds data).

## Threat model: enforced by GitHub permissions vs. what remains
Enforced by GitHub (not regex): agents cannot change the gateway workflow, policy, code, ledger branch, variables, secrets or environment (the PAT has no Contents write; Actions variables/secrets/environment APIs need admin);
the key never exists in an agent runtime; limits live in owner-only variables. Remains: (a) a leaked/misused PAT can dispatch, cancel/re-run and disable runs (bounded spend, possible denial of service); (b) if the owner installs the Claude
GitHub App on the gateway repo, or the cloud proxy substitutes a broader credential, isolation fails: the client detects the substitution (push/admin/other-repos check) and refuses, but cannot prevent a different tool from using the substituted credential;
(c) the regex guard patch in the research repo is defence in depth only; (d) a compromised owner account defeats everything; (e) balance changes made outside the gateway (including a MoneyLine auto-charge) are detected only at the next call, so auto-upgrade must be OFF in the MoneyLine dashboard;
(f) the cloud proxy may override Authorization headers to api.github.com (the dry run detects and reports this); (g) real GitHub dispatch/permission behaviour, MoneyLine headers and the classifier's treatment of `request` are UNVERIFIED until the owner activates.

## Verification status
All tests are mocked: the MoneyLine API, the GitHub REST API and bash/git are fake or local; zero credits were consumed. "No manual approval in a fresh session" is UNVERIFIED until the owner runs step 7 of the activation guide.
Known limitations: `alt_ladders` fetches nothing; the encrypted pull's file name is not bound into the AAD; the gateway's `budget.py`, `crypt.py`, `fixtures.py` and `teams.py` are verbatim copies of `nflbet/budget/gateway.py`, `crypt.py`, `fixtures.py` and `nflbet/teams.py` (a test fails on drift);
lowering `MIN_RESERVE` below 150 also needs a research-side config change for the old client-level reserve in `nflbet/data/moneyline.py` (not used by the gateway).
