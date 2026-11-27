# [agent] Correct CLAUDE.md scheduling rule for the dispatch-only agent workflow

### Goal

`CLAUDE.md` still says `agent-task.yml` "runs only when the repository owner labels their own issue `agent-task`". After INFRA-AGENTQ, that workflow has no `issues` trigger. It runs only on manual `workflow_dispatch`, and only if the repository variable `AGENT_ACTIONS_ENABLED` is `'true'`, which is not set. Correct the standing-restrictions line so the instructions match the code.

### Acceptance criteria

- [ ] The CLAUDE.md "Scheduling" bullet states that agent-task.yml is manual-dispatch only and gated by the unset `AGENT_ACTIONS_ENABLED` variable, and points to docs/AGENT_QUEUE.md.
- [ ] No other CLAUDE.md content changes.
- [ ] Full pytest passes.

### Scope / files

CLAUDE.md only.

### Restrictions

- Cost: $0. No paid API calls, no MoneyLine/Odds credits, no purchases.
- No production change: do not touch nflbet model code, config, frozen versions, the 12-pt gate, the lineup gate or role check, or market-gap alerts.
- No real bets; nothing is presented as validated.

### Priority

low (end-to-end queue test, non-destructive)

<!-- agent-task-key: 1523340baf29 -->

(GitHub issue #29, opened by the repository owner)
