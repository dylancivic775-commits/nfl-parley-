# V2 program status (Stage 8 consolidated report, 2026-11-30)

Research only. Docs-only task V2-DOCS. Nothing in `nflbet/`, config, gates, frozen versions or `main` was changed by any V2 stage.
Every number below is copied from a file named beside it; where a number is not in a file it is marked "not measured".

**Branches.** `research/v2-foundation` (Stage 1, reviewed PASS at `a124f83`), `research/v2-workload` (Stage 1 + Stage 2, `89761aa`), `research/v2-market` (Stages 1, 2, 5 and the Stage 3 feature notes, this branch). The branches are stacked, so `research/v2-market` contains everything.

## 1. Executive summary

V2 built a corrected, leakage-checked player-game dataset (zero-stat games reconstructed, DNP separated from zero, 0 duplicates, 10/10 quality checks), a prior-only feature and baseline harness, an opportunity-times-efficiency workload engine, a market layer (no-vig, boost, monotone alternate curves, separate-metric ranking and classification A-F), a hash-chained paper ledger with a kickoff lock, and a daily A-H research report. Measured result: the workload engine beats simple season-average and ratio baselines on most stat/season cells, but it shows **no demonstrated improvement over the production champion `props-v1-raw-r7`** on the only holdout (2026, partial): the paired difference is not significant in all four stats (`research/v2/results/workload.md`; `docs/v2/WORKLOAD.md` verdict block; V2-S2 review: NO DEMONSTRATED MODEL IMPROVEMENT). Neither model is validated against market prices, because no historical prop, alternate-line or SGP prices exist, so no edge or profit claim is made. On the CAR@TB acceptance run (`docs/v2/acceptance/2026-11-30_CAR-at-TB_v2.md`): 0 production-qualified lines, 1 single-model research candidate (Tetairoa McMillan 5+ receptions at -114: compound 56.1%, champion 48.6%, break-even 53.3%, conservative EV 1.7%), and no bet recommended. That run is not an independent holdout.

## 2. The 18 required deliverables (program section 31, owner's list)

Status words are literal: done / partial / not started. "Measured effect" cites only files; "not measured" where true. Items outside this list (policy comparison, game simulation, injury scenarios, owner-bet learning, QB-conditioned volume, weather forecasts) are in sections 5 and 7.

| # | Deliverable | Status | Location | Measured effect (source) | Reviewing verdict |
|---|---|---|---|---|---|
| 1 | A complete audit of the previous model | done | `docs/v2/AUDIT.md` | Analysis, no accuracy effect. Cites model log loss worse than market by +0.0707 [+0.026, +0.136] on week-10 lines (AUDIT.md s2) | V2-S1 PASS after F1 fix |
| 2 | A documented list of retained, removed, and modified components | done | `docs/v2/AUDIT.md` s3 table; summarised in section 3 below | Not measured (documentation). The 0.12 gap value itself was never tested (AUDIT.md s3) | V2-S1 PASS |
| 3 | A corrected historical data pipeline | done | `research/v2/dataset.py`, `quality.py`, `build.py`; `results/quality.json`; `docs/v2/DATA_COVERAGE.md`; branch `research/v2-foundation` | Integrity only: 0 duplicate keys, 0 pbp contradictions, 705-945 zero-stat games recovered per season 2018-2025 (442 in 2026) (`DATA_COVERAGE.md`, `quality.json`). Accuracy effect of the repair alone: not measured | V2-S1 PASS |
| 4 | Improved player workload models | partial (research, not adopted) | Workload engine and QB partial-game tail: `research/v2/workload.py`, `validate_workload.py`; `docs/v2/WORKLOAD.md`; `results/workload.md`; branch `research/v2-workload` | Vs season-ratio baseline, 2026 Brier: receiving yds -0.0036 [-0.006422, -0.001038]; receptions -0.0038 [-0.005636, -0.00211]; rushing -0.0062 [-0.010206, -0.001952]; passing -0.0009 [-0.005339, 0.003931] n.s. Vs champion 2026 all n.s. (see row 6). QB tail: 2024 Brier 0.1364 vs 0.13551 without (slightly worse); difference vs no tail about 0, n.s. (`WORKLOAD.md`) | V2-S2 NO DEMONSTRATED MODEL IMPROVEMENT |
| 5 | A football matchup intelligence system | partial | `docs/v2/FEATURES.md`; `research/v2/stage3/` (`situational.py`, `playerfeat.py`); report section B | Unverified scratch-run results, not re-run or independently verified (FEATURES.md provenance). Situational factors: none beyond the market (n=3,919), rejected. Opponent defence: 2025 only (passing -0.00096 [-0.00145, -0.00044]), 2026 n.s. Wind>=15 uses observed wind, no 2026 wind data. No CB/WR assignment, scheme, coverage or film data: not testable, not tested | V2-S5 PASS (provenance noted; figures not reviewed) |
| 6 | Improved statistical forecasting | partial | Compound engine vs champion vs baselines: `results/workload.md`, `results/baselines.md` | **No demonstrated improvement over the champion `props-v1-raw-r7`.** 2026 holdout paired differences vs champion (pinned): receiving yds -0.0020 [-0.005379, 0.001124]; receptions -0.0002 [-0.002541, 0.002134]; rushing -0.0066 [-0.013724, 5e-06]; passing +0.0005 [-0.003946, 0.004843]; all n.s. Passing 2024: champion better (+0.0049 [0.001438, 0.008531]). 2025/pooled better readings are development-era or post hoc, uncorrected for multiplicity (`WORKLOAD.md` verdict block). Ensembles not built | V2-S2 NO DEMONSTRATED MODEL IMPROVEMENT |
| 7 | A comprehensive market-ranking system | done (pipeline) | `research/v2/market.py`, `ranking.py`, `report.py`; acceptance `docs/v2/acceptance/2026-11-30_CAR-at-TB_v2_candidates.csv` | Not measured as a predictor (no historical prop prices). On CAR@TB: 18 lines with p_model >= 75%, 9 high-probability but overpriced, 9 insufficient information, 0 research candidates; 1 single-model research candidate overall | V2-S5 PASS |
| 8 | Alternate-line research | partial | `market.py` monotone alt-line curves; `workload.py` `prob_at_least`; `tests/test_market.py` | Monotonicity: 0 observed violations (`WORKLOAD.md` method 5). Alternate-line performance is untestable without historical alternate-line prices: not measured | V2-S5 PASS (odds math correct) |
| 9 | Historical validation results | partial | `results/baselines.md/.json`, `results/workload.md/.json` | Baselines pooled 2024-26 all role-stats, rec84 vs season average: -0.001386 [-0.002548, -0.000294]; 2026 alone +0.000736 [-0.00137, 0.002865] (no gain). Receiving yds workload: -0.003042 [-0.005012, -0.001126] pooled. QB tail narrows the over-confidence in the >=0.95 band (gap about 1.7 pts vs about 3.8 pts without it in 2025: 0.971/0.954 vs 0.981/0.943, `WORKLOAD.md`), at no measurable Brier cost; cutoff chosen from 3 candidates. No market-relative validation possible | V2-S1 PASS; V2-S2 as row 6 |
| 10 | A prospective paper-betting ledger | done (pipeline); settlement pending | `research/v2/ledger.py`; `research/v2/ledger/2026-11-30_CAR-at-TB.jsonl` (65 entries); `tests/test_ledger.py` | Not measured: zero settled predictions. Reviewer: ledger verifies, entries 15:30:28Z before 01:15Z kickoff | V2-S5 PASS |
| 11 | Automated data and model tests | done | `research/v2/tests/` (quality, synthetic, workload, market, ranking, ledger, report); `build.py` quality gate | Review records: full suite 494 passed (V2-S1, V2-S2, V2-S5 reviews); research tests 21 passed (V2-S1) and 28 (V2-S2) at those times; build 10/10 checks. Not re-run for this docs-only task | V2-S1, V2-S2, V2-S5 as recorded |
| 12 | Model documentation | done | `docs/v2/WORKLOAD.md`, `research/v2/README.md`, `docs/v2/FEATURES.md`, `docs/v2/DATA_COVERAGE.md`, `docs/v2/AUDIT.md` | Not measured (documentation) | Reviewed with their stages |
| 13 | Independent review results | done for Stages 1, 2, 5 | Task records `.claude/review/tasks/V2-S1.json`, `V2-S2.json` (in worktrees `nfl-v2`, `nfl-v2s2`), `V2-S5.json`; summarised in section 6 | See section 6. Not checked, per the records: S1 (first) prototype dup counts, games.csv timestamps, some AUDIT experiment claims, multiple-comparison correction; S1 (final) build rerun, 705-945 counts recompute, baselines.json caveat; S2 prototype-constant tuning seasons, Stage 1 provenance, production role/injury logic; S5 `daily.py` rerun, threshold tuning across runs, calibration-margin recompute. Stage 3 not separately reviewed | S1 PASS (after CHANGES REQUIRED); S2 NO DEMONSTRATED MODEL IMPROVEMENT; S5 PASS |
| 14 | A comparison between the previous model and the new system | done | Section 4 below; `research/v2/lines/cartb_comparison.md` | See section 4 | V2-DOCS pending review |
| 15 | Remaining weaknesses and unavailable data | done | Section 5 below | n/a | V2-DOCS pending review |
| 16 | A prioritized roadmap for future development | done | Section 7 below | n/a | V2-DOCS pending review |
| 17 | A reproducible daily execution command | done | Section 8 below; `research/v2/README.md`; `research/v2/daily.py` | CAR@TB run: 0 production-qualified, 1 single-model research candidate, no bet (`docs/v2/acceptance/2026-11-30_CAR-at-TB_v2.md`); not an independent holdout. Rerun not repeated in V2-S5 review (`daily.py` rerun not checked) | V2-S5 PASS |
| 18 | A recommendation regarding production readiness | done | Section 9 below | NOT READY | V2-DOCS pending review |

## 3. Components retained, modified, replaced, removed (from `docs/v2/AUDIT.md` section 3)

| Disposition | Components | V2 scope |
|---|---|---|
| Retained (production and research) | Row validation; book coverage; credit cap and reserve; STARTED rule; implausible-EV cap; forward gate (>=200 bets, >=50 games, P(ROI<=0)<0.10); bankroll caps; market-gap alerts (unchanged, owner rule); same-game parlays disabled; 12-pt gap gate in production | Unchanged. Nothing proposed. |
| Retained in production, shown differently in research | STALE 45 min (shown as "stale price" flag); <4 prior games (shown as insufficient information); no two-sided market (probability shown, EV n/a); injury Out/Doubtful; supported-markets list; lineup gate; slate role check; game-line QB gate | Research-only presentation changes; production code untouched |
| Modified | Alternate lines kept as research ladders (production still drops them); 12-pt gate shown as "likely model error" in research and its 0.12 value flagged as never tested; 50/50 model-market blend (market-anchored in research ranking, per E-004) | Research-only. Proposed for production: none. |
| Replaced (in research only) | Role-ratio blocker (0.5-1.8), teammate-out >=4 opp/game rule, ad-hoc `prob_sd` conservative margin | The V2 engine's replacement is **not validated**: the compound engine does not beat the champion on 2026; the V2 calibration margin is a floor (see section 5). Production keeps the old rules. |
| Removed from research output | Card lean pool `0 < gap <= 0.12` (root cause of silent drops); `MAX_LEANS = 5` | Research output now ranks every priced line (65 for CAR@TB) in separate rankings; production card unchanged |

Research-only: every V2 change (dataset, features, workload engine, market layer, ranking, ledger, report). Proposed for production: **none**.

## 4. Previous vs new system

| Aspect | Previous (production, `docs/v2/AUDIT.md`) | V2 research layer |
|---|---|---|
| Rejection behaviour | Research output reused production filters; "Nothing has ever reached eligible"; lines without two-sided market or FD/DK price vanish | Every priced line is ranked, classified, and ledgered (65 CAR@TB lines), including insufficient-information, avoid, and overpriced rows. Production eligibility is shown separately (section H) and was 0 lines. Result of zero recommendations is valid |
| Research output | Max 5 leans, value-only | Rankings A-F, report sections A-H, projections with 10-90% intervals, measured football facts labelled apart from unmeasured qualitative items |
| Data integrity | nflverse weekly stats omit zero-stat games; OAK/LV alias defect gave 354 duplicate keys and 265 contradicted zero rows in the prototype | 0 duplicates, 0 contradictions; 705-945 zero-stat games per season reconstructed; DNP kept as NaN, never zero (`results/quality.json`, `DATA_COVERAGE.md`) |
| Accuracy vs simple baselines | Props vs naive on pseudo-lines: model better except rush yds (`AUDIT.md` s4) | Compound beats season-ratio baseline in 2026 for receiving yds, receptions, rushing yds (CIs above); passing yds n.s. Recency rec84 and workload effects are small |
| Accuracy vs production champion | Champion `props-v1-raw-r7` is the benchmark | **No demonstrated improvement.** 2026 holdout n.s. in all four stats. Better readings in 2025 and pooled 2025-26 (receiving yds -0.0030 [-0.005299, -0.000764] in 2025; -0.0027 [-0.004608, -0.000893] pooled) are development-era or post hoc and uncorrected for multiplicity (V2-S2 review F1). Champion better for passing 2024 |
| Accuracy vs market | Model worse than market on week-10 lines (log loss +0.0707 [+0.026, +0.136]) | Not measured for V2 (no historical prop prices) |
| Profitability | Positive-model-EV lines ROI -3.6% [-15.7%, +8.9%] | Not measured; no hypothetical EV backtest was run or claimed |

## 5. Remaining weaknesses and unavailable data

Unavailable data
- No historical prop, alternate-line or SGP prices, so no market-relative accuracy or profit test is possible (`AUDIT.md` s6).
- No 2026 participation file (snap counts only); 2025-26 depth chart is a single snapshot, so DNP counts are not comparable across 2024/2025 (`DATA_COVERAGE.md`).
- No official inactives feed; injury statuses untimestamped and often blank.
- Weather forecast API blocked in this environment; only observed wind exists, and 2026 has none (`FEATURES.md`).
- MoneyLine history is deleted after 48-72 h; paid pulls need owner approval.
- 2026 is partial (through week 11 in the validation; 38 team-games lack snap counts in 2026).

Model and method weaknesses
- QB-conditioned team volume not built: TB volume is contaminated by three backup-QB games (weeks 4-6), so all dependent TB lines are insufficient information (CAR@TB report).
- Role rank among players who played that week (same-week availability look-ahead); outcomes conditional on playing (`README.md` caveat).
- The V2 calibration margin is a floor, not a validated uncertainty estimate; Stage 5 recomputation of it was not checked by the reviewer ("not_checked" in V2-S5 review).
- Stage 3 feature gains appear only in 2025, not 2026; numbers come from a scratch run that was not re-run or independently verified; `playerfeat.py` needs an uncommitted scratch frame.
- The game-line analog model has not beaten the market on main lines; V2 has no game-line model (CAR@TB game lines classified insufficient information).
- Evaluation lines are multiples of each player's own mean, not sportsbook lines; many events are far from the money. Five to seven threshold events per player-game are correlated, so CIs cluster by game and player.
- QB tail cutoff chosen from three candidates on one season.
- Contamination: weeks and seasons already used in earlier tests (`AUDIT.md` s4); 2024/2025 are development data for both models.

Program items not done
- Owner-bet analysis (section 24): not done. Policy comparison (section 19): not done. SGP joint research beyond prior tests: not done (joint models still never better than independence in any earlier test; SGPs stay disabled). Live in-game updates: not built. Game simulation with in-game states: not built. Injury scenarios with teammate redistribution: not built. Ensembles: not built.

## 6. Reviewer verdicts (task records)

- V2-S1: CHANGES REQUIRED (F1 AUDIT figures, F2 played-only/role caveat), then PASS after fix (`research/v2-foundation`).
- V2-S2: NO DEMONSTRATED MODEL IMPROVEMENT; F1 (verdict block in WORKLOAD.md) addressed in V2-S5 commit `c4a835d`.
- V2-S5: PASS (reviewer ran 494 tests passed, ledger verify OK; not checked: `daily.py` rerun, threshold tuning across runs, calibration margin recompute).
- V2-DOCS: this document, pending independent review.
(V2-S1 and V2-S2 task JSON live in the `research/v2-foundation` and `research/v2-workload` worktrees; V2-S5 on this branch.)

## 7. Prioritized roadmap

1. **Settle the CAR@TB ledger after the game and start weekly prospective ledgering.** It is the only route to a market-relative, genuinely out-of-sample test. Append settlement only; never edit predictions.
2. **QB-conditioned team volume plus a QB engine.** Removes the TB contamination that currently turns a whole team's lines into insufficient information; needed before any multi-game receiver evaluation is trustworthy.
3. **Policy comparison (section 19) on the prospective ledger.** Define thresholds and policies before looking at results; no tuning on the 2026 holdout.
4. **Injury and availability scenarios with teammate redistribution** (active/limited/inactive). Replaces the hand-picked role-ratio and teammate-out rules with something testable; needs a timestamped availability source.
5. **Pregame weather forecasts.** Needs network access to a forecast host in the environment (owner decision). Observed wind cannot be used prospectively.
6. **Owner-bet analysis (section 24).** Learn from all of the owner's bets, not only winners, with outcomes and prices as logged.
7. **Game simulation using genuine in-game states** (not final margins as early leads), after the volume and QB pieces exist.
8. **SGP joint models per pair type vs independence.** Keep SGPs disabled until independently validated; prior tests show no gain.
9. **Timestamped multi-book odds capture.** Required for any historical price backtest; paid credits need explicit owner approval (cap 60, 150-credit reserve rules unchanged).
10. **Ensembles, only if validated** against the champion and the compound engine on prospective data.

## 8. Reproducible daily command

From `research/v2/README.md` (no network, no paid pulls; prices only from the supplied CSV):

    sh scripts/run_py.sh research/v2/daily.py --game 2026_12_CAR_TB --lines research/v2/lines/2026-11-30_CAR-at-TB_fanduel.csv \
        --out docs/v2/acceptance/2026-11-30_CAR-at-TB_v2.md --promo boost=25,max_stake=,min_odds= --promo-available \
        [--injuries inj.csv] [--weather "text"] [--prefs '{"min_prob":0.7,"positions":["WR"]}'] \
        [--ledger data/research/v2/ledger.jsonl --snapshot research/v2/ledger/<name>.jsonl]
    sh scripts/run_py.sh research/v2/ledger.py verify <ledger.jsonl>

Dataset and checks: `sh scripts/run_py.sh research/v2/build.py` (about 1 min; exit 1 on quality failure), `sh scripts/run_py.sh research/v2/coverage.py`, `sh scripts/run_py.sh -m pytest -q -p no:cacheprovider research/v2/tests`. Needs local `data/` with `data/raw` and `data/research/raw`.

## 9. Production readiness: NOT READY

No V2 component is recommended for production. Evidence required before that could change:
1. A frozen V2 version (new fingerprint in `nflbet/frozen_versions.json`) for any model, decision, config or parameter change.
2. Improvement over the champion `props-v1-raw-r7` on data not used for development, with game- and player-clustered CIs excluding zero. Today the 2026 holdout is n.s. in all four stats.
3. Market-relative evaluation on the prospective ledger with real timestamped prices (log loss/Brier vs no-vig market, then ROI with CIs); historical backtests without real prices must be labelled hypothetical.
4. The production forward gate already defined in config: at least 200 bets, at least 50 games, P(ROI <= 0) < 0.10. Nothing has met it, and the 12-pt gate, lineup gate and role check, market-gap alerts and the SGP block stay unchanged without approval.
5. QB-conditioned volume and availability handling in place, and the Stage 3 feature results independently re-run.
6. Independent review of each step and the owner's explicit approval to merge. No merge to `main` is proposed here.
