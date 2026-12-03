# nfl-moneyline-gateway (private)

The only place the MoneyLine API key exists. Agents in the research repo cannot write here: they hold a fine-grained token with
Actions read/write, Contents read, Metadata read on THIS repo only (no Contents write: they cannot change the workflow, the policy
or the code). This repo never checks out or runs code from the research repo.

* `.github/workflows/moneyline-gateway.yml`: `workflow_dispatch` only; environment `moneyline-paid`; concurrency group `moneyline-credits`
  (cancel-in-progress false); `contents: write` (pushes the ledger branch only); ubuntu-latest, 15 minute timeout.
* `gateway/budget.py`: policy, owner-variable limits, reservations, write-ahead publish, reconcile, suspicious-balance halt (identical copy of
  the research repo's `nflbet/budget/gateway.py`, which a test there keeps in sync).
* `gateway/client.py`: raw MoneyLine client; refuses outside the workflow and without a gateway session.
* `gateway/runner.py`: the run (checks, dry run, pull, AES-256-GCM encryption with `DATA_KEY`, publish).
* `config/moneyline_authorization.toml`: enabled/revoked and operational parameters only. Spending limits are environment variables.
* Ledger branch `ops/moneyline-ledger`: `moneyline_audit.jsonl` (credit accounting only) and `pulls/<UTC date>/<GAME>-<id>.enc` (ciphertext).

Environment `moneyline-paid` (deployment branches: main only): secrets `MONEYLINE_API_KEY`, `DATA_KEY`; variables `MAX_CREDITS_PER_GAME=15`,
`EXPANDED_MAX_CREDITS_PER_GAME=30`, `MAX_CREDITS_PER_DAY=100`, `MIN_RESERVE=150`, `EXPANSION_REASONS=injury_update,qb_change,line_movement,near_kickoff_refresh,alt_ladders`,
optional `MIN_MINUTES_BETWEEN_REFRESH`, `MAX_RETRIES`, `BALANCE_MAX_AGE_MINUTES`, `MAX_RUNS_PER_DAY` (dispatch-rate guard, default 50), `GATEWAY_CODE_SHA256` (optional integrity check:
`python -m gateway.cli code-hash`), and `ATTESTED_BALANCE` / `ATTESTED_AT` (initial balance, and the only way to clear a suspicious-balance halt).

Tests: `pip install -r requirements.txt && python -m pytest -q` (no network; the MoneyLine API and git are mocked).
Full owner activation sequence: the research repo's `docs/MONEYLINE_GATEWAY_OWNER_CHANGES.md`.

Cost control: the workflow first runs a stdlib-only **precheck** step (3 minute timeout, no secrets, no pip) that refuses duplicate `request_id`s (a GitHub re-run makes no paid call),
enforces `MAX_RUNS_PER_DAY`, the limits, the reserve and the cache window, and skips the heavy steps when nothing paid is needed. Set the Actions spending limit to $0.

Budget reservations use the nflverse fixture ID. Team aliases and matchup selectors resolve using the free schedule before any paid call. The pinned fixture is checked against MoneyLine’s schedule. Standalone history uses the verified mapping saved by a previous rundown and draws from that fixture’s budget. A legacy ledger with paid team/week records requires owner reconciliation before activation.
