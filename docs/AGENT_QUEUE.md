# Agent task queue (local, user-started, $0)

Paper analysis only. Nothing here places bets, validates picks, merges, or spends money.

## Flow
1. **Task in.** You (or ChatGPT, see limits below) open a GitHub issue with the **Agent task** form
   (`.github/ISSUE_TEMPLATE/agent-task.yml`: goal, acceptance criteria, scope/files, restrictions, priority). It
   gets the `agent-task` label automatically. Or: `sh scripts/run_py.sh scripts/agent_queue.py create --title T --body-file F`
   (refuses a duplicate of an open or recently closed task).
2. **You start it.** You open Claude Code locally in this repo (your own login) and say **"process the agent queue"**.
3. **Claim / register.** `agent_queue.py list`, then `claim N` (label `agent-running` plus a claim comment with session id
   and UTC time) and `register N` (writes `review_requests/ISSUE-N.md` verbatim, runs `review_workflow start ISSUE-N`).
4. **Implement and review.** The `implementer` subagent, then the `independent-reviewer`, via `scripts/review_workflow.py`
   (handoff / review / correction cycles, max 3).
5. **Publish.** `publish N` writes `results/tasks/ISSUE-N.json`, posts a short result comment and sets the label
   `agent-needs-approval`, `agent-blocked` or (with `--done`, passed tasks only) `agent-done`. Then `status` regenerates
   `docs/PROJECT_STATUS.md`. Commit and push the results yourself; the agent does not push or merge.
6. **Retrieve.** Anyone with repo read access reads `results/tasks/ISSUE-N.json` and `docs/PROJECT_STATUS.md`
   (ChatGPT too, if its GitHub connector can read this private repo).

Recovery: `resume` lists tasks this machine claimed that are unpublished. A lock older than 6 h is stale; take it over
with `claim N --force-stale`. Fresh locks are never taken over.

## Result schema (`schema_version` 1)
`schema_version`, `task_id`, `issue`, `title`, `state` (passed, blocked, escalated, no_model_improvement), `verdict`
(last reviewer verdict or null), `review_cycle`, `findings` [`{id, severity, status}`], `blockers` (open critical/high
findings and any escalation reason), `branch`, `commit` (head at last handoff), `tests_summary` (the handoff's results
section, 600 chars), `final_label`, `created`, `published`, `links` {`issue`, `task_record`, `result`}. Validated by
`agent_queue.validate_result` before writing. Publishing is blocked if the task record or comment contains a
secret-like value (`SECRET_VALUES` env or token patterns).

## Safety
- The script aborts if `ANTHROPIC_API_KEY` is set (it would bill the API). It never runs `claude`, never schedules, and
  only handles issues authored by the repository owner.
- `.github/workflows/agent-task.yml` is disabled: `workflow_dispatch` only, gated by repository variable
  `AGENT_ACTIONS_ENABLED == 'true'` (NOT set), no API-key path. Enabling it needs the owner's separate approval.
  `agent_ci.py next` dispatches nothing unless that variable is enabled.

## Billing and terms analysis (coordinator verification, 2026-11-27)
- Both repos are private. Actions minutes on private repos are metered; spending-limit/billing status could not be
  verified, so no Actions-based agent execution is activated. The workflow had zero runs ever.
- Auth precedence: `ANTHROPIC_API_KEY` outranks `CLAUDE_CODE_OAUTH_TOKEN` outranks `/login`; in `-p` mode a present API
  key is always used and billed as API. https://code.claude.com/docs/en/authentication.md
- Subscription usage counts against plan limits (5-hour and weekly, shared with claude.ai); extra usage is opt-in usage
  credits billed at API rates. https://support.claude.com/en/articles/11145838-using-claude-code-with-your-pro-max-plan ,
  https://code.claude.com/docs/en/costs.md
- Actions with `CLAUDE_CODE_OAUTH_TOKEN` is documented to use the subscription.
  https://code.claude.com/docs/en/github-actions.md
- Terms: Consumer Terms s.3(7) restrict access "through automated or non-human means... bot, script" except via API key
  unless Anthropic permits; limits "assume ordinary, individual usage"; an end user signing in to the unmodified Claude
  Code binary with their own subscription is not restricted. Unattended or scheduled subscription automation is NOT
  clearly permitted. https://www.anthropic.com/legal/consumer-terms ,
  https://code.claude.com/docs/en/legal-and-compliance.md
- Decision: user-initiated local processing only; no daemon, cron, loop or Actions agent.

## Remaining manual steps (honest list)
- You must open Claude Code and say "process the agent queue"; nothing starts by itself.
- You commit and push the result files (`results/tasks/`, `docs/PROJECT_STATUS.md`) and decide merges.
- The hand-maintained section of `docs/PROJECT_STATUS.md` is updated by hand.
- `claim` is a label plus comment, not an atomic lock; two machines claiming at the same instant can collide.
- ChatGPT: reading needs a connector that can read this private repo (unverified). Creating issues from ChatGPT is
  untested; use the GitHub issue form (web or mobile).
- Billing for Actions minutes, and whether unattended subscription use is permitted, remain unverified.
