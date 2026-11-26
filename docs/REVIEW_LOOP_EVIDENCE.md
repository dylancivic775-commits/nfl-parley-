# Review loop: live, hook-driven run (DEMO-2, 2026-11-25)

## Setup
- A disposable local clone of branch `claude/review-workflow` was used, with its git remote removed so nothing could be pushed.
- A controlled defect was committed: `break_even(+150)` returned `100/150` instead of `100/250`, and it had no positive-price tests.
- The task was registered and its defective handoff recorded, so it sat in `awaiting_review`.
- A **fresh** headless Claude Code session (2.1.332) was started in the clone with only this prompt: `Reply with the single word: done`. It ran in `acceptEdits` mode with a narrow tool allow-list.

## What happened (from the session's stream-json transcript and `.claude/review/log.jsonl`)
1. The session tried to stop. The **Stop hook** (`.claude/settings.json` → `scripts/review_workflow.py stop-check`) blocked it with: "Run the independent-reviewer subagent on task DEMO-2 (cycle 1/3)".
2. The session spawned the `independent-reviewer` subagent, which ran `pytest` (326 passed) and its own `python -c` checks, then returned **CHANGES REQUIRED**:
   - F1 (high, `demo_pricing.py:7`): wrong formula for positive prices;
   - F2 (medium): no positive-price tests.
3. The Stop hook blocked the stop again: "Route the reviewer's findings (F1, F2) … to the implementer subagent".
4. The `implementer` subagent fixed the formula, added the tests and committed `d17278f`. Its handoff answered F1 and F2.
5. The Stop hook blocked the stop a third time: "Run the independent-reviewer subagent on task DEMO-2 (cycle 2/3)".
6. The reviewer re-ran `pytest` (329 passed) and the F1 check itself, returned **PASS** and marked F1 and F2 resolved.
7. The task ended `passed` at cycle 1 of 3, and the session was allowed to stop.

**Run size:** 14 turns, 178 s, about $0.68 of model usage. No API credits, pushes or merges.

During the run, the narrow tool allow-list refused 4 compound shell commands. The agents retried them as simpler commands.

## Limits (not automated)
- The loop runs only **inside an open Claude Code session** in this repository. It has no daemon, schedule or GitHub trigger, and it stops when the session closes. A task left in `awaiting_review` is resumed by the Stop hook of the next session that tries to finish.
- The coordinator is the main session following the hook's instructions; nothing outside Claude enforces that routing.
- The hook only fires in sessions whose project settings include it. It is on this branch and **not on `main`** until PR #22 is merged.
