# Project status

Paper analysis only. Nothing here is a validated pick or a proven edge.

<!-- MANUAL:BEGIN (hand-maintained; status never overwrites this) -->
Updated 2026-11-27. Paper analysis only; nothing here is a validated pick or a proven edge.

## Production version
- Unchanged: champion `props-v1-raw-r7` (`bdd63277da74b033`); challenger `props-v1-temp-e005v1-r7` (`c76085ee4ff540a2`). Source: `nflbet/frozen_versions.json`.
- Gates, qualification rules: unchanged. Same-game parlays: disabled.
- r7 prospective rows accrue only when the owner authorizes a MoneyLine rundown (paid credits; not run).

## Research branches and commits
Merged to main today:

| PR | Branch | Commit | Tasks |
|---|---|---|---|
| #27 | integrate/stage1-2 | `e26ddd7` | STAGE1-LOG, STAGE2-DATA, POSTGAME-1126, SGP-TRACK-1, MANUAL-SGP-1126 (INTEGRATE-S12 PASS) |
| #28 | research/weather-backfill | `e3e812a` | WEATHER-2 PASS |
| #30 | infra/agent-queue | `5c29489` | INFRA-AGENTQ PASS (cycle 1), ISSUE-29 PASS, INTEGRATE-AGENTQ PASS |

Isolated research line (NOT merged to main):

| Branch | Commit | Review |
|---|---|---|
| research/integration | `4c03957` + review commit | FINAL-INT PASS |
| research/prospective | - | PROSPECTIVE-1 PASS |
| research/stage3-corrected | `f1dbff2` | STAGE3-FIX PASS |
| research/td-baselines | `8b845fb` | TD-BASELINES PASS |
| research/sim-correction | - | SIM-FIX PASS |

Earlier: stage3 `17cae41`, stage4 `e7ed9a1`, stage5 `11cc149`.

## Open and completed tasks
- Completed: the 13 tasks in the generated table below (PASS), plus the research-line tasks above.
- Open: none in the queue. Next work is listed under "Next authorized tasks".

## Independent review status
- Every task listed above has an independent-reviewer PASS.
- Open low notes: PROSPECTIVE-1 F1 (settle per season before 2027), F2 (git anchor note); STAGE3-FIX F1 (a4 dedupe on rerun); SIM-FIX F1 (record 3 dev iterations); STAGE3-STATS F4 (allow-list width).

## Test results
- Tests: 494 passed on this branch (based on main; `pytest -q -p no:cacheprovider`).
- research/integration: 594 passed.

## Data coverage
- nflverse: 10 datasets, 2018-2026; participation 2026 missing (404).
- Depth charts: 2025+ new snapshot format documented.
- Weather forecasts: 226 of 892 outdoor games (2022+). Open-Meteo daily limit; paused. Resume with `python -m nflbet.research_data weather`.
- Prospective: 315 research predictions for 2026 week 12 (12 games), created 2026-11-27T18:18:58Z, pushed 18:19:58Z before the first kickoff (DEN@PIT 20:00Z). Hash chain verifies; 0 outcomes; first interim look only per `prospective_plan.md`.

## Research acceptance decisions
- Stage 3 original: nothing promoted.
- Stage 3 corrected (identical rows, paired, Holm; 2023 exposed/exploratory): a4 (tier shrinkage) dBrier -0.00236 [-0.00398,-0.00091] and e (quantile) -0.00197 [-0.00293,-0.00107] selected for PROSPECTIVE confirmation only (C1 e vs M1: 300 games at final look; C3 a4 vs M1: 1,174 games). No improvement demonstrated.
- TD model (stage 4): research-only, no proven edge. Market-aware baseline MB3 (market team totals x all-field carry/target shares) matches it: FULL-MB3 Brier 2023 +0.0001 [-0.0002,+0.0005], 2024 -0.0000 [-0.0004,+0.0004]. Red-zone/goal-line features add no demonstrated information. No historical TD prices, so no edge claim.
- Simulator SIM-V2: fixes the root cause (starters assumed full games; QB1 ratio 0.85->1.05, RB1 0.82->0.97, QB near-zero tail ~0.18 vs 0.18 actual on 2023) but still FAILS realism gates (11 on 2023). Not usable for probabilities; SGP pricing stays off.

## Failed experiments
- POSTGAME M2 weather, M3 role, M4 opponent: rejected.
- Stage 3 a1-a3, b, c, d1/d2: not selected.
- Stage 5 v1: failed realism.

## Remaining blockers
- No historical prop/TD/SGP prices (paid only; nothing purchased): no EV/profitability validation.
- Weather backfill rate-limited.
- No 2026 participation data.
- Injury report publication timestamps unavailable.
- Simulator realism.

## Financial restrictions
- $0 additional spend. No MoneyLine/Odds credits used today (0). Open-Meteo is free.
- No paid API calls, purchases, `ANTHROPIC_API_KEY` use or scheduled jobs. Actions agent disabled (`AGENT_ACTIONS_ENABLED` unset).

## Agent workflow status
- GitHub issue queue live (form, labels, `results/tasks/*.json`, this status doc). Processing only when the owner starts Claude Code locally ("process the agent queue"); see `docs/AGENT_QUEUE.md`.
- End-to-end tested on issue #29 via GitHub MCP from a cloud session. Local `gh` CLI path and ChatGPT connector untested.
- Implementer / independent-reviewer loop via `scripts/review_workflow.py`.

## Next authorized tasks
- Resume weather backfill (next day).
- Settle week-12 prospective outcomes after 11/30; predict week 13 before 12/3 kickoffs.
- Fix the open low notes.
- SIM-V3 (player-share concentration, OT rate, down-and-distance).
- Evaluation script before the first prospective look.
<!-- MANUAL:END -->

<!-- GENERATED:BEGIN (scripts/agent_queue.py status; do not edit) -->
## Agent tasks (generated)

| Task | Title | State | Verdict | Cycle | Open findings | Published |
|---|---|---|---|---|---|---|
| DEMO-1 | Demo: break-even and EV helpers | passed | PASS | 1 | 0 | no |
| DEMO-2 | break_even/expected_value helper (controlled defect, live hook run) | passed | PASS | 1 | 0 | no |
| INFRA-AGENTQ | GitHub task queue, local runner, results format, project status (no paid execution) | passed | PASS | 1 | 0 | no |
| INTEGRATE-AGENTQ | Record queue end-to-end test; honest docs; integrate agent workflow infra | passed | PASS | 0 | 0 | no |
| INTEGRATE-S12 | Integrate stages 1-2 (log integrity + data infra) into main | passed | PASS | 0 | 0 | no |
| ISSUE-29 | [agent] Correct CLAUDE.md scheduling rule for the dispatch-only agent workflow | passed | PASS | 0 | 0 | 2026-11-27T18:27:08Z |
| MANUAL-SGP-1126 | Record user-built CHI@DET SGP as research case study | passed | PASS | 0 | 0 | no |
| POSTGAME-1126 | Postgame 11/26 case study + weather/workload/distribution/joint research | passed | PASS | 0 | 1 | no |
| R7-PIN-EV | Pin Nov-23 prop params, EV breakdown in rundown, freeze r7 | passed | PASS | 0 | 0 | no |
| SGP-TRACK-1 | Separate research track for game-script alt-line parlays | passed | PASS | 1 | 0 | no |
| STAGE1-LOG | Log integrity: exclude unverified/live wagers from pregame aggregates | passed | PASS | 0 | 0 | no |
| STAGE2-DATA | Research data infrastructure + availability matrix + market-data survey | passed | PASS | 0 | 0 | no |
| STATUS-1127 | Update central project status (final state 2026-11-27) | implementing | - | 0 | 0 | no |
| WEATHER-2 | Resumable rate-limit-aware weather backfill + nflverse dataset audit | passed | PASS | 0 | 0 | no |

Result files in `results/tasks/`: 1. Counts by state: implementing=1, passed=13
<!-- GENERATED:END -->
