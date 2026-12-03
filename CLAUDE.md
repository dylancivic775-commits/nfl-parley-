# Project instructions (nfl-parley-)

On-demand NFL betting research for fun, paper analysis only. See `RUNDOWN.md` and `docs/IMPROVEMENT_LOG.md`.

## Standing restrictions
- **Bets:** never place bets or present picks as validated. Labels are "price-gap" or "opinion, no proven edge".
  Return fewer bets, or zero, when the rules are not met.
- **Merging:** no merging to `main` without the user's explicit approval.
- **Spending:** no MoneyLine credits beyond what the user asked for. State the cost first: 1 + 10 per game, cap
  60, 150-credit reserve. No purchases, and no paid data or API calls.
- **Standing MoneyLine authorization (INFRA-MLGW/INFRA-MLGW2):** the owner authorises paid MoneyLine pulls within owner-adjustable limits: 15 credits per game
  (expandable to 30 with an allowlisted reason), 100 per UTC day, 150-credit reserve, no purchases or auto-upgrade, cache first. The limits, the key and the ledger live in a
  SEPARATE PRIVATE gateway repo (template: `gateway-repo/`) that agents cannot write to; this repo has no paid path. Agents request pulls ONLY with
  `sh scripts/run_py.sh scripts/moneyline_gateway.py request --game <TEAM>` (or `status`), which uses the scoped `GATEWAY_DISPATCH_TOKEN`; never call MoneyLine, `gh` or `git`
  against the gateway repo any other way, never edit `gateway-repo/**`, `nflbet/budget/**` or the client (see `docs/MONEYLINE_GATEWAY.md`). Over-limit requests need the owner to raise a variable in the gateway repo.
  All other spending rules still apply.
- **Scheduling:** no scheduled jobs. All GitHub workflows are manual-only. The gateway workflow lives in the private gateway repo (dispatch-only; agents may trigger it
  only through `moneyline_gateway.py request` within the standing authorization); every workflow in this repo stays manual-only. `agent-task.yml` has no `issues` trigger: it
  runs only on manual `workflow_dispatch`, and only if the repository variable `AGENT_ACTIONS_ENABLED` is `'true'`,
  which is not set (see `docs/AGENT_QUEUE.md`).
- **Secrets:** never commit keys, `.env` files, credentials or large datasets.
- **Unchanged without approval:**
  - the 12-pt gate;
  - the lineup gate and role check;
  - market-gap alerts.

  Same-game parlays stay disabled.
- **Versions:** prediction-log versions are fingerprint-frozen (`nflbet/frozen_versions.json`). Any model,
  decision, config or parameter change needs a new frozen version.

## Implementer / independent reviewer workflow (every substantive change)
Coordinator = the main session. Roles: `.claude/agents/implementer.md` and `.claude/agents/independent-reviewer.md`.
State: `.claude/review/` (see its README). Driver: `scripts/review_workflow.py`.

1. **Register (enforced).** The Stop hook compares the branch with `main`, covering both committed and uncommitted files except
   `.claude/review/`. If any substantive file changed since the last reviewed commit, the session cannot end until
   the work is registered, handed off and reviewed. To register, write the user's requirements verbatim to `review_requests/<ID>.md`, then run
   `sh scripts/run_py.sh scripts/review_workflow.py start <id> --title ... --requirements <file>`.
2. **Implement.** The `implementer` subagent works on a non-main branch, commits, runs
   `sh scripts/run_py.sh -m pytest -q -p no:cacheprovider`, then runs `... handoff <id> --file <handoff.md>`.
3. **Review.** The `independent-reviewer` subagent gets the task id and base commit only, never the chat
   history. Record its JSON with `... review <id> --verdict "<VERDICT>" --file <review.json>`.
4. **Route.** On CHANGES REQUIRED, send the open findings to the `implementer`, which must answer every finding id.
   Then review again.
5. **Limits and cost controls:**
   - at most 3 correction cycles (at most 4 reviewer runs and 3 implementer runs per task), then automatic escalation;
   - a task stalled for 2 Stop-hook prompts is escalated;
   - subagents run on `sonnet` with `maxTurns` 40 (implementer) and 30 (reviewer);
   - a headless run must pass `--max-budget-usd` and `--max-turns`.
6. **Enforcement.** The `Stop` hook will not let a session end while a task is `awaiting_review` or
   `changes_required`, or while substantive changes have no reviewed task. A PASS is rejected while any earlier
   critical or high finding is still open, unless the reviewer explicitly resolves it. Severity is case-normalised,
   and re-raising a finding never lowers it. An escalated, BLOCKED or NO DEMONSTRATED task still covers its
   commit, because those are reported to the user rather than looped. If no `main` ref exists, the hook reports
   that it cannot check. The `PreToolUse` guard blocks odds fetches, Discord posts, pushes or merges to main, and
   printing secrets.
7. **Report** verdicts, findings and unresolved items from the task record. Escalated, BLOCKED and NO
   DEMONSTRATED MODEL IMPROVEMENT tasks go to the user.

## Agent permissions (`.claude/settings.json`)
- **Allowed without a prompt:**
  - the workflow script and pytest, through `sh scripts/run_py.sh`;
  - `git status/diff/log/show/rev-parse/add/commit`;
  - `mkdir -p review_requests`;
  - file edits inside the project (`acceptEdits`).
- **Denied:** reading `.env*` and `config/local.toml`, and `gh pr merge`.
- **Asks you first:** everything else, including `git push`, network tools and any new command. The guard
  (`scripts/guard_commands.py`) still blocks MoneyLine and Odds API pulls (`rundown` without `--no-pull`/`--dry-run`, `ingest-odds`,
  `pull-history`, `autopilot`), pushes or merges to `main`,
  force-pushes and printing secrets, even when you approve them.

## Agent task queue (INFRA-AGENTQ)
When the user says "process the agent queue" (see `docs/AGENT_QUEUE.md`): run `sh scripts/run_py.sh scripts/agent_queue.py list`;
for each owner issue `claim N`, `register N`, then run the implementer / independent-reviewer workflow above, then
`publish N` and `status`. Use `resume` after a crash. Never run it unprompted, on a schedule or in a loop. Do not use
`ANTHROPIC_API_KEY` (the script aborts if set). The Actions agent stays disabled (`AGENT_ACTIONS_ENABLED` unset)
without the owner's separate approval. Results are in `results/tasks/ISSUE-N.json`; status in `docs/PROJECT_STATUS.md`.
