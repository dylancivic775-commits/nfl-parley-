# Project instructions (nfl-parley-)

On-demand NFL betting research for fun, paper analysis only. See `RUNDOWN.md` and `docs/IMPROVEMENT_LOG.md`.

## Standing restrictions
- **Bets:** never place bets or present picks as validated. Labels are "price-gap" or "opinion, no proven edge".
  Return fewer bets, or zero, when the rules are not met.
- **Merging:** no merging to `main` without the user's explicit approval.
- **Spending:** no MoneyLine credits beyond what the user asked for. State the cost first: 1 + 10 per game, cap
  60, 150-credit reserve. No purchases, and no paid data or API calls.
- **Scheduling:** no scheduled jobs. GitHub workflows are manual-only.
- **Secrets:** never commit keys, `.env` files, credentials or large datasets.
- **Unchanged without approval:**
  - the 12-pt gate;
  - the lineup gate and role check;
  - market-gap alerts.

  Same-game parlays stay disabled.
- **Versions:** prediction-log versions are fingerprint-frozen (`nflbet/frozen_versions.json`). Any model,
  decision, config or parameter change needs a new frozen version.

## Implementer / independent reviewer workflow (every substantive change: code, config, workflows, math, gates, grading, data)
Coordinator = the main session. Roles: `.claude/agents/implementer.md` and `.claude/agents/independent-reviewer.md`.
State and history: `.claude/review/` (see `.claude/review/README.md`). Driver: `scripts/review_workflow.py`.

1. **Register the task.** Write the user's requirements verbatim to a file, then run
   `python scripts/review_workflow.py start <id> --title ... --requirements <file>`.
2. **Implement.** The implementer subagent builds the change on a non-main branch, runs the checks, and records a
   handoff (`... handoff <id> --file <handoff.md>`). The task becomes `awaiting_review`.
3. **Review.** Run the `independent-reviewer` subagent on the task id and base commit, never with the chat history.
   It reads the requirements, the diff and the results itself, and runs verification. Record its JSON verbatim:
   `... review <id> --verdict "<VERDICT>" --file <review.json>`.
4. **Route findings back.** On CHANGES REQUIRED, send the open findings to the implementer subagent. It corrects
   them and hands off again, answering every finding id. Repeat from step 3.
5. **Stop.**
   - At most **3** correction-and-review cycles; the script escalates the task automatically.
   - A task the Stop hook prompts twice without progress is escalated as stalled.
   - Escalated, BLOCKED and NO DEMONSTRATED MODEL IMPROVEMENT tasks are reported to the user, not looped.
6. **Automatic enforcement.** The `Stop` hook (`.claude/settings.json`) will not let the session end while a task
   is `awaiting_review` or `changes_required`; it tells the session what to run next. The `PreToolUse` guard blocks
   paid odds pulls, pushes or merges to main, and secret printing, for every agent.
7. **Never** weaken acceptance criteria, edit expected results to match behaviour, tune on held-out data, merge
   into main or spend credits without the user's approval.
8. Report the verdicts, findings, resolutions and anything unresolved from the task record, not from memory.
