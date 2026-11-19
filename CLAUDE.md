# Project instructions (nfl-parley-)

On-demand NFL betting research for fun. Paper analysis only. See `RUNDOWN.md` for how the rundown works and
`docs/IMPROVEMENT_LOG.md` for the (paused) research log and evaluation rules.

## Standing restrictions
- **Never place bets automatically or recommend real bets as validated.** Picks are labelled "price-gap" or
  "opinion, no proven edge". Return fewer bets, or zero, when the qualification rules are not met.
- **No merging to `main` without the user's explicit approval** for that change.
- **No MoneyLine credit spend beyond what the user asked for.** State the credit cost up front: a rundown is
  1 + 10 per game, with a default cap of 60. Pulls stop at the 150-credit reserve.
- **No purchases** of data or services.
- **No scheduled jobs:** no cron, triggers or scheduled workflows. Every GitHub Actions workflow is manual-only.
- **Never commit** API keys, `.env` files, credentials or large datasets.
- **Keep these as they are unless the user approves a change:**
  - the 12-point model-market gate;
  - the lineup gate and role check;
  - same-game parlays disabled;
  - market-gap alerts.
- **Prediction-log versions are frozen** (`nflbet/frozen_versions.json`, fingerprint-bound). Changing model or
  decision code, config, artifacts or fitted parameters needs a new version, frozen before it predicts.

## Builder / reviewer workflow (required for substantive changes)
"Substantive" covers anything that changes behaviour:
- code;
- config;
- workflows;
- probability, EV, gate, grading or evaluation logic;
- versioning;
- data handling.

Pure prose edits to docs, and one-off analysis that commits nothing, do not need a review.

1. **Build:** implement the requested work and run the appropriate checks: `python -m pytest -q`, plus any targeted
   checks.
2. **Review:** invoke the `independent-reviewer` subagent (`.claude/agents/independent-reviewer.md`, read-only,
   fresh context). Give it:
   - the user's requirements, verbatim or close to it;
   - the review scope: branch, commits or PR, and the changed files;
   - a saved diff file it can read (e.g. `git diff <base>..HEAD > <scratchpad>/review.diff`);
   - the relevant surrounding files.

   Don't give it only your own explanation of the change.
3. **Fix:** inspect each finding against the code. Fix the confirmed issues, with tests. For any finding you
   disagree with, explain why, with evidence.
4. **Recheck:** have the reviewer recheck the changes after the fixes.
5. **Stop** after at most two review/fix rounds. Clearly report anything still unresolved.

- If the reviewer failed to run or returned nothing usable, the review is **not complete**. Say so; never report
  it as passed.
- Do not automatically implement optional suggestions that are unrelated to the request. List them for the user
  instead.
- Report to the user: the reviewer used, confirmed findings, fixes made, disagreements, test results and anything
  unresolved.
