# Project status

Paper analysis only. Nothing here is a validated pick or a proven edge.

<!-- MANUAL:BEGIN (hand-maintained; status never overwrites this) -->
## Production version
- Champion `props-v1-raw-r7` (fingerprint `bdd63277da74b033`); challenger `props-v1-temp-e005v1-r7` (fingerprint `c76085ee4ff540a2`, tracked only, never used for picks). Source of truth: `nflbet/frozen_versions.json`.

## Research branches and commits
- stage1 `914f7b9`, stage2 `5fa815c`, stage3 `17cae41`, stage4 `e7ed9a1`, stage5 `11cc149`; postgame `e8de39c`; sgp-track (same-game parlays stay disabled).

## Acceptance decisions and failed experiments
- Stage 3: nothing promoted.
- Stage 4: TD model accepted as research-only.
- Stage 5: realism check failed.
- POSTGAME M2-M4: rejected.
- No model or prediction improvement is demonstrated; nothing here is a validated pick.

## Data coverage
- Weather: 226 of 892 games covered.

## Blockers
- Weather coverage gap above. Actions-minute billing for this private repo is unverified (see `docs/AGENT_QUEUE.md`).

## Financial restrictions
- $0 by default: no paid API calls, no MoneyLine/Odds credits beyond what the user asks for, no purchases, no `ANTHROPIC_API_KEY` use, no scheduled jobs. Actions agent execution is disabled (`AGENT_ACTIONS_ENABLED` unset).

## Agent workflow status
- Issue queue is local and user-started (`docs/AGENT_QUEUE.md`); implementer / independent-reviewer loop via `scripts/review_workflow.py`.

## Next authorized tasks
- None are pre-authorized beyond those the owner files as `agent-task` issues.
<!-- MANUAL:END -->

<!-- GENERATED:BEGIN (scripts/agent_queue.py status; do not edit) -->
## Agent tasks (generated)

| Task | Title | State | Verdict | Cycle | Open findings | Published |
|---|---|---|---|---|---|---|
| DEMO-1 | Demo: break-even and EV helpers | passed | PASS | 1 | 0 | no |
| DEMO-2 | break_even/expected_value helper (controlled defect, live hook run) | passed | PASS | 1 | 0 | no |
| INFRA-AGENTQ | GitHub task queue, local runner, results format, project status (no paid execution) | implementing | - | 0 | 0 | no |
| R7-PIN-EV | Pin Nov-23 prop params, EV breakdown in rundown, freeze r7 | passed | PASS | 0 | 0 | no |

Result files in `results/tasks/`: 0. Counts by state: implementing=1, passed=3
<!-- GENERATED:END -->
