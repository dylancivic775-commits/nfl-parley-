# TD-BASELINES: do player red-zone / goal-line features add information beyond market-aware baselines?

Status: **research-only, exploratory, exposed, descriptive.** Pre-registered in `docs/research/evaluation_protocol.md`
(TD-BASELINES entry, committed before scoring; commit c2361a7). 2023 and 2024 were already scored for stage 4 and 2025-26
is exposed, so no untouched historical holdout remains for TD models; nothing here confirms anything. The confirmatory
test is prospective (addendum in `prospective_plan.md`). **No betting-advantage claim**: there is no historical
anytime-TD price data, so nothing here speaks to price, value or EV. Production, config, frozen versions and gates are
unchanged; stage-4 code, `docs/research/stage4_results/` and the stage-4 model are unchanged (one addendum appended to
`stage4_td_model.md`).

Code `nflbet/research_td/baselines.py`; run `sh scripts/run_py.sh -m nflbet.research_td.baselines {dev|eval}`; outputs
`docs/research/td_baselines_results/` (`dev_choice.json`, `eval_scores.csv`, `eval_contrasts.csv`,
`eval_calibration_bins.csv`, `eval_info.json`); look log `td_baselines_look_log.jsonl` (one dev look, one eval look; the eval
stage refuses to run again). Tests: `tests/test_research_td_baselines.py`.

## Answer
**No measurable incremental information from the red-zone and goal-line features was found.** Once the market-implied team
TD expectation is in, a baseline that uses only all-field trailing carry and target shares (MB3, chosen on dev
before 2023/2024 were scored) is statistically indistinguishable from the stage-4 model (FULL), on both seasons and pooled,
on Brier, log loss and ECE. The best market baseline **matches** the stage-4 model, so the stage-4 "accepted" gain over
B3 is market information (team scoring expectation), not red-zone/goal-line player information. Negative result; reported as such.

## Setup (as pre-registered)
Same rows and build as stage 4 (window 16, c = 1, `mkt` team Poisson regression on market-implied team total from
schedules spread/total). Walk-forward: each test season is fit on all strictly earlier seasons (test 2023: 2018-22; test
2024: 2018-23). Anytime rush+receiving TD, available players (not Out/Doubtful) primary = 3,036 (2023) and 3,085 (2024)
player-games, 272 games each (identical to stage 4); all-rows secondary. All models share one row frame
(asserted). Every model uses the stage-4 availability weight and gamma-mixing shape (r = 4, 2 for role change) unless an
ablation removes it. FULL reproduces `run.predict_season` "cand" exactly (asserted in the run).
* MB1 = team TD expectation x position league share. MB2 = MB1 form with the player's trailing raw TD share. MB3 = player's
  trailing all-field carry and target shares (identical to ablation A1, no red-zone/goal-line).
* Dev (2021-22 walk-forward, free looks) Brier: MB1 0.1639, MB2 0.1577, **MB3 0.1545** (FULL 0.1548): MB3 fixed as BEST_MB.
* Ablations: A2 no availability, A3 no role-change widening, A4+ redistribution on (the frozen candidate already has none, so
  "without redistribution" is FULL), A5 no QB designed rush (QB rows fall back to the QB league share).

## Scores (available players; ECE with 10 bins; bins in `eval_calibration_bins.csv`)
| Model | 2023 Brier | 2023 LL | 2023 ECE | 2024 Brier | 2024 LL | 2024 ECE |
|---|---|---|---|---|---|---|
| FULL (stage 4) | 0.1614 | 0.4970 | 0.0103 | 0.1699 | 0.5186 | 0.0081 |
| MB1 | 0.1710 | 0.5242 | 0.0059 | 0.1771 | 0.5378 | 0.0124 |
| MB2 | 0.1655 | 0.5270 | 0.0353 | 0.1708 | 0.5378 | 0.0381 |
| **MB3 (= A1)** | 0.1612 | 0.4963 | 0.0125 | 0.1699 | 0.5184 | 0.0081 |
| A2 no availability | 0.1615 | 0.4972 | 0.0083 | 0.1700 | 0.5190 | 0.0152 |
| A3 no widening | 0.1614 | 0.4969 | 0.0096 | 0.1699 | 0.5186 | 0.0071 |
| A4+ redistribution | 0.1614 | 0.4958 | 0.0114 | 0.1702 | 0.5190 | 0.0102 |
| A5 no QB rush | 0.1613 | 0.4966 | 0.0113 | 0.1702 | 0.5194 | 0.0083 |

Mean predicted vs hit: 2023 FULL 0.2235 vs 0.2233; 2024 0.2280 vs 0.2350 (MB3 0.2241 / 0.2281). MB2 under-predicts (0.188 / 0.197).

## Paired differences (A minus B, negative favours A; 95% game-cluster CI, 2000 resamples; available players)
| Contrast | metric | 2023 | 2024 | pooled |
|---|---|---|---|---|
| **FULL - MB3 (best market baseline)** | Brier | +0.0001 [-0.0002, +0.0005] | -0.0000 [-0.0004, +0.0004] | +0.0001 [-0.0002, +0.0003] |
| | log loss | +0.0006 [-0.0003, +0.0017] | +0.0002 [-0.0008, +0.0013] | +0.0004 [-0.0003, +0.0012] |
| FULL - MB2 | Brier | -0.0042 [-0.0065, -0.0018] | -0.0009 [-0.0034, +0.0015] | -0.0025 [-0.0044, -0.0008] |
| | log loss | -0.0301 [-0.0428, -0.0171] | -0.0192 [-0.0333, -0.0064] | -0.0246 [-0.0345, -0.0152] |
| FULL - MB1 | Brier | -0.0096 [-0.0124, -0.0068] | -0.0072 [-0.0097, -0.0045] | -0.0084 [-0.0102, -0.0066] |
| | log loss | -0.0273 [-0.0346, -0.0199] | -0.0191 [-0.0260, -0.0119] | -0.0232 [-0.0282, -0.0181] |
| A2 - FULL | Brier | +0.0001 [-0.0001, +0.0004] | +0.0001 [-0.0001, +0.0004] | +0.0001 [-0.0000, +0.0003] |
| A3 - FULL | Brier | -0.0000 [-0.0001, +0.0000] | -0.0000 [-0.0001, +0.0000] | -0.0000 [-0.0001, +0.0000] |
| A4+ - FULL | Brier | +0.0000 [-0.0010, +0.0010] | +0.0003 [-0.0007, +0.0012] | +0.0002 [-0.0005, +0.0008] |
| A5 - FULL | Brier | -0.0001 [-0.0004, +0.0002] | +0.0003 [+0.0000, +0.0006] | +0.0001 [-0.0001, +0.0003] |

Decision rule (pre-registered): the CIs of FULL - BEST_MB include 0 on both seasons and |Brier diff| <= 0.0001 << 0.0018, so
**"red-zone/goal-line features add measurable information" is not demonstrated; the best market baseline matches the stage-4
model.** The point estimates slightly favour MB3 (FULL is worse by 0.0001 Brier); the difference is unresolved, not a win for MB3.
Full list of contrasts for every subgroup: `eval_contrasts.csv` (about 20 intervals per period; none corrected, read as descriptive).

## Components (ablations)
* **Availability.** On available rows A2 changes nothing resolvable. On all rows (including Out/Doubtful players, who really
  mostly do not play) removing the adjustment is clearly worse: Brier +0.0025 (2023) / +0.0033 (2024), log loss +0.011 / +0.015
  (CIs exclude 0), and in the injury-affected subgroup pooled +0.0222 [+0.0193, +0.0251]. That is a sanity check of
  the Out = 0 rule (the Out status is known pregame), not new predictive information about who scores. It is also
  carried by MB1-MB3 equally.
* **Role-change widening (A3):** no resolvable effect on any row set (|Brier diff| < 0.0001). Not demonstrated useful.
* **Redistribution (A4+):** no resolvable effect (CIs span 0, both signs across seasons). Stage 4's choice of no redistribution stands.
* **QB designed rush (A5):** no resolvable effect overall (2024 +0.0003 [+0.0000, +0.0006] borderline, 2023 opposite sign).

## Subgroups (FULL - MB3, Brier; available rows unless noted)
| Subgroup | 2023 | 2024 | n 2024 |
|---|---|---|---|
| RB | +0.0002 [-0.0004, +0.0008] | +0.0007 [+0.0001, +0.0012] | 1,332 |
| WR | -0.0001 [-0.0003, +0.0001] | -0.0001 [-0.0003, +0.0002] | 1,281 |
| TE | -0.0002 [-0.0007, +0.0003] | +0.0002 [-0.0003, +0.0007] | 413 |
| QB (small) | +0.0070 [-0.0018, +0.0169] | -0.0150 [-0.0282, -0.0027] | 59 |
| role-change rows | +0.0017 [+0.0003, +0.0032] | +0.0002 [-0.0010, +0.0015] | 154 |
| no role change | +0.0001 [-0.0003, +0.0004] | -0.0000 [-0.0004, +0.0004] | 2,931 |
| injury-affected (all rows, incl. Questionable) | +0.0005 [+0.0000, +0.0011] | +0.0004 [-0.0001, +0.0009] | 402 |
| goal-line top quartile (training threshold) | +0.0000 [-0.0007, +0.0008] | +0.0004 [-0.0006, +0.0014] | 854 |
| goal-line rest | +0.0002 [-0.0002, +0.0006] | -0.0002 [-0.0005, +0.0002] | 2,231 |

No subgroup shows FULL reliably better than MB3 in both seasons. Where one interval excludes 0 it is either unfavourable to
FULL (RB 2024, role-change 2023) or not replicated the next season (QB: opposite signs, n = 57-59, small cells,
not interpreted). The goal-line top-quartile rows (the rows where the red-zone/goal-line features should matter most) show no
gain: the goal-line allocation hypothesis is not supported by this data. (Comparing with MB1 in the top quartile rows, 2024
Brier 0.2081 FULL vs 0.2227 MB1: the player-share *information* helps vs a position-only share, but all-field shares carry
it equally; MB3 0.2077.) Role-change rows are only 154 (2024): power to see anything is poor. Calibration in the
role-change rows is weak for all models (2024 ECE FULL 0.074, MB3 0.069, observed hit 0.240 vs mean p 0.183: under-prediction,
n = 154).

## Limitations
* Exploratory and exposed: the 2023/2024 seasons were used by stage 4 and the TD-BASELINES design was written knowing the
  stage-4 results (the question was raised because of them). No confirmatory value.
* A single set of baselines/ablations was run once; ~20 intervals per period are uncorrected. Absence of significance is not proof
  of equivalence: the CIs bound a FULL-MB3 Brier difference to about +/-0.0004 (2023/2024 each), i.e. smaller than the stage-4
  minimum detectable difference (0.0018), so only effects larger than ~0.0005 are excluded for these feature families.
* The baselines were designed by us; a better market-aware player model may exist (e.g. MB3 with different windows). Not tuned here by design.
* The all-field MB3 shares and FULL share the same trailing window, shrinkage and NNLS weights; "features add nothing" applies to
  this construction, not to red-zone usage in general. MB1-MB3 also carry the stage-4 availability and dispersion map.
* TD-share scale and the stage-4 feature scales use seasons <= 2022 league means (stage-4 convention): a fixed smoothing
  constant; for dev test seasons 2021-22 that constant includes 2022 counts (immaterial smoothing constant, dev only).
  Eval seasons 2023-24 are unaffected.
* No price data: no value/EV/edge statement is possible. Anytime-TD probabilities here are accuracy comparisons only.
* QB passing-TD markets, 2025-26 and week-12+ are not scored here.
