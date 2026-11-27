> **Disabled.** The Actions agent described below is not active. There is no label trigger: `.github/workflows/agent-task.yml` is `workflow_dispatch` only and gated by the repository variable `AGENT_ACTIONS_ENABLED == 'true'`, which is **unset**. Labelling an issue `agent-task` starts nothing. Enabling it needs the owner's separate approval. The supported flow is local and user-started: see `docs/AGENT_QUEUE.md`.

The text below is historical. It describes the design only as it would behave if the workflow were enabled.

# Cloud agent: submit tasks from your phone

The implementer / independent-reviewer agent runs in **GitHub Actions** when dispatched (only if enabled; see the note above) for an issue labelled `agent-task`.
Nothing runs on your computer. A run could start only from your own labelled issue and would stop when that task (or the
queue) is finished. Nothing runs between tasks, and nothing runs on a schedule.

## Submit a task (GitHub mobile app)
1. Open the repository, go to **Issues**, then **New issue**.
2. Title: what you want. Body: the details. The agent records the body word for word as your requirements.
3. Add the label **`agent-task`** (create it the first time) and submit. You can close the app now.

## What happens
| Label | Meaning |
|---|---|
| `agent-task` | Queued. Only your own issues count. One task runs at a time per repository. |
| `agent-running` | The agent is working on branch `agent/issue-N`. |
| `agent-needs-approval` | The independent reviewer **approved** the work, and a pull request is waiting for **your** merge. |
| `agent-blocked` | The task ended unapproved (escalated, blocked, refused or out of attempts). The comment says why and lists the open findings. |

You get a comment mentioning you, which arrives as a GitHub push notification, when a task starts and when it is
approved, blocked or needs you.

## Limits and safeguards
- **Per run:** 45 minutes for the agent step and 60 for the whole job. `--max-turns` defaults to 120 and
  `--max-budget-usd` to 5. You can change these with the repository variables `AGENT_MAX_TURNS`, `AGENT_MAX_USD`
  and `AGENT_MAX_ATTEMPTS`.
- **Attempts:** an unfinished task resumes automatically, up to 2 attempts by default. Progress is saved on its
  branch.
- **Credentials:**
  - The agent step gets **no GitHub token**. It can only edit and commit locally.
  - `scripts/agent_ci.py` pushes only `agent/issue-N` and opens a PR. Nothing in the pipeline can merge.
  - A secret scan runs before every push.
- **Unchanged rules:** the Stop hook, the 3-cycle review limit, PASS integrity, the command guard (no Odds API,
  Discord, pushes to main or secret dumps) and the repository's CLAUDE.md all still apply.

## Resume or stop
- **Resume:** remove `agent-blocked` and add `agent-task` again. The agent continues on the existing branch.
- **Stop a running task:** open **Actions**, then **Agent task**, then the running job, then **Cancel workflow**.
  Saved progress stays on the branch.
- **Stop everything:** open **Actions**, then **Agent task**, then the **…** menu, then **Disable workflow**.
