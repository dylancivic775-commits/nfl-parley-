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

## Builder / reviewer workflow (substantive changes: code, config, workflows, math, gates, grading, data)
1. Finish one coherent change and run the relevant tests before any review.
2. Invoke `independent-reviewer` **once** for that completed change, not after each edit. Give it:
   - concise requirements;
   - the exact diff (saved to a file);
   - the changed-file list;
   - relevant paths;
   - the test results.

   Don't copy the chat history.
3. Verify each finding in the code. Fix the confirmed ones, with targeted regression tests. Explain any
   disagreement.
4. Only if fixes were made, **resume the same reviewer** (SendMessage) for one targeted recheck of those fixes.
5. **Maximum 2 reviewer invocations per task.** Escalate one specific, unresolved serious issue to an Opus
   reviewer only when necessary, and say why.
6. Keep optional improvements out of the current change; list them for the user.
7. A reviewer that failed, or stopped partway (PARTIAL), means the review is **not complete**. Never report it
   as passed.
8. Report the reviewer and model used, confirmed findings, fixes, tests and anything unresolved.
