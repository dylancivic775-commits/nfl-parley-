# Review workflow state

- **`tasks/<id>.json`:** one durable record per task:
  - the user's requirements (verbatim);
  - every implementer handoff (with HEAD commit and diff fingerprint);
  - every reviewer verdict, with the evidence it checked and the commands it ran;
  - every finding and its resolution.
- **`log.jsonl`:** append-only event log (start, handoff, review, escalation).

Resume after a restart with `sh scripts/run_py.sh scripts/review_workflow.py status`; it prints what must happen next for every
task.

## What is automatic, and its limits
- **The Stop hook runs `stop-check` whenever a Claude Code session in this repo tries to end.** If a task is
  `awaiting_review` or `changes_required`, the stop is blocked and the session is told to run the reviewer or the
  implementer. It needs an open Claude Code session: nothing runs while no session is open. A new session resumes
  from these files.
- **Automatic registration.** If the branch has substantive changes (compared with `main`, including uncommitted
  files) and no task was reviewed at a commit with those same files, the Stop hook blocks the stop and says to
  register a task (or to hand off an active one). After two prompts with no progress, this is logged as
  `unregistered_escalated` and the session may stop.
- **PASS integrity.** A PASS is refused while any earlier critical or high finding is still open, unless the reviewer
  lists it in `resolved`.
- **Loop limits.** A task is escalated after 3 correction-and-review cycles, or after two automatic prompts with
  no progress. It is then reported to the user and never looped.
- **The PreToolUse guard (`scripts/guard_commands.py`)** applies to every agent. It blocks paid odds pulls, pushes
  or merges to main, and printing secrets.
- **Not automatic:**
  - starting a task (the coordinator registers it);
  - merging (always the user);
  - spending credits (always the user, with the cost stated first).
