# V2 program — user request (2026-11-30): "NFL PREDICTIVE INTELLIGENCE AND BETTING MODEL — COMPLETE V2 REBUILD"

The full request (33 sections) is in the session transcript. Verbatim key constraints and the stage order follow; other sections
are summarised faithfully in brackets.

VERBATIM CONSTRAINTS
- "Do not interpret this objective as permission to manufacture betting edges, guarantee profits, or force real-money wagers."
- "The system must produce useful, ranked research for every game, even when no outcome qualifies as a recommended wager."
- "Use our established repository workflow, including research branches, task registration, scratchpad research, implementer agents, and independent review."
- "Do not merge to main, alter frozen production configurations, spend paid API credits, purchase subscriptions, or place wagers without authorization."
- "Preserve the existing production champion as a benchmark."
- "Do not remove legitimate safeguards merely to increase the number of bets."
- "Never automatically treat missing information as zero."
- "Every historical feature must represent information genuinely available before that game's kickoff."
- "Player roles must be assigned using prior-only information, not full-season totals."
- "Create automated data-quality tests and a reproducible dataset-building pipeline."
- "Do not invent film observations or claim to have watched footage that was not accessed."
- "More complex models must demonstrate meaningful improvements rather than merely appearing sophisticated."
- "Do not substitute final winning margins for early-game leads."
- "Never fabricate unavailable odds."
- "Prevent impossible or nonmonotonic probability estimates across alternate thresholds."
- "A single combined score must never hide important weaknesses."
- "Do not optimize thresholds on the final holdout."
- "Same-game parlays must remain disabled in production until joint probability modeling is independently validated."
- "Do not present thousands of correlated threshold events as thousands of independent observations."
- "For profitability testing, require actual historical sportsbook prices or explicitly label the results as hypothetical."
- "The ledger must be immutable after kickoff except for adding settlement information and clearly labeled corrections."
- "Do not claim the new model is ten or one hundred times better without evidence."
- "Keep all changes isolated on research branches until independently validated and explicitly approved for production."

STAGE ORDER (verbatim headings, section 29)
Stage 1 — Foundation: Audit existing models, repair historical data integrity, eliminate leakage, and establish reproducible baselines.
Stage 2 — Workload modeling. Stage 3 — Football intelligence. Stage 4 — Predictive models. Stage 5 — Market intelligence.
Stage 6 — Validation. Stage 7 — Prospective evaluation (paper ledger). Stage 8 — Final reporting.

[SUMMARY OF OTHER SECTIONS] Separate rankings: highest probability, best market value, most reliable, best football
matchups, promotional, best per game; classifications production-qualified / research candidate / high-probability but
overpriced / promotional value only / insufficient information / avoid. Audit every rejection rule (purpose, empirical
support, accuracy, profitability, over-elimination, retain/modify/replace/remove). Data integrity: reconstruct zero-stat
games from snaps/participation/pbp; distinguish DNP vs zero; duplicates, IDs, team changes, missing weeks, OT, leakage.
Football intelligence: schemes, coverage, pressure, personnel, situational, weather, injuries, QB engine — each tested out of
sample, no arbitrary bonuses. Workload engine: opportunity x efficiency. Competing models vs simple baselines; ensembles only
if validated. Simulation with genuine in-game states. Market scanner, alt-line monotone curves, transparent candidate
scoring with separate metrics. Policies compared without tuning on holdout. User preferences control ranking, not
probabilities. Paper ledger for every game. Learn from the owner's bets without training only on winners. Daily report
sections A-H. Explainability. Independent review each stage. 18 final deliverables. CAR@TB 2026-11-30 acceptance test
(pregame info only; not an independent holdout).

## This task: V2-DOCS (Stage 8 — final reporting for this session)
Consolidated program status covering the 18 required deliverables (section 31): what exists, where, whether each
improvement was measured to improve performance, previous-vs-new comparison, remaining weaknesses and unavailable data,
prioritized roadmap, reproducible daily command, production-readiness recommendation. Docs only.
