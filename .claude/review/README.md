# Review workflow state

- **`tasks/<id>.json`:** one durable record per task:
  - the user's requirements (verbatim);
  - every implementer handoff (with HEAD commit and diff fingerprint);
  - every reviewer verdict, with the evidence it checked and the commands it ran;
  - every finding and its resolution.
- **`log.jsonl`:** append-only event log (start, handoff, review, escalation).

Resume after a restart with `python scripts/review_workflow.py status`; it prints what must happen next for every
task.

## What is automatic, and its limits
- **The Stop hook runs `stop-check` whenever a Claude Code session in this repo tries to end.** If a task is
  `awaiting_review` or `changes_required`, the stop is blocked and the session is told to run the reviewer or the
  implementer. It needs an open Claude Code session: nothing runs while no session is open. A new session resumes
  from these files.
- **Loop limits.** A task is escalated after 3 correction-and-review cycles, or after two automatic prompts with
  no progress. It is then reported to the user and never looped.
- **The PreToolUse guard (`scripts/guard_commands.py`)** applies to every agent. It blocks paid odds pulls, pushes
  or merges to main, and printing secrets.
- **Not automatic:**
  - starting a task (the coordinator registers it);
  - merging (always the user);
  - spending credits (always the user, with the cost stated first).
