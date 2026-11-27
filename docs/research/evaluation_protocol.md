# Evaluation protocol for future research stages (STAGE2-DATA)

Research only. Nothing here changes a production gate, config, model or frozen version. Nothing here is a validated
edge. This protocol exists to limit selection bias after the 2025-26 holdout was consumed.

## 1. Prior exposure of the 2025-26 holdout (documented)
`docs/research/postgame_1126_validation.md` (POSTGAME-1126) used **2025 and 2026 weeks 1-11 as its final stage**,
evaluated once after its accept rule was fixed. That stage is spent: its results were read and reported, and
further feature ideas, thresholds or model choices informed by them would be tuned against it. Also disclosed:
- POSTGAME-1126 used 2021-2023 as its tune window and **2024 as its validation window**, and estimated weather
  effects on 2018-2023 with 2024 as replication. So 2024 is *not* fully untouched; it was seen once as validation
  for a small, pre-specified set of features (M2 weather, M3 role change, M4 opponent defence). The 2026 week 12
  games (11/26) were excluded from every aggregate and nothing was tuned on them.
- Consequence: the exposure of 2024 is limited and documented, but a model-selection claim based on 2024 must
  state that POSTGAME-1126 features were already screened on it. Any new feature family not examined in
  POSTGAME-1126 is clean on 2024.

## 2. Data partitions for future stages
| Partition | Seasons | Use | Rules |
|---|---|---|---|
| Development / tuning | 2018-2022 | feature design, hyperparameters, thresholds, model selection | any number of looks; chronological walk-forward inside it |
| Validation | 2023 | choose between candidates from development; early stopping; accept rule | a candidate is frozen (written down) before it is scored here; each look is logged |
| Primary holdout | 2024 | one confirmatory evaluation of the single frozen candidate | evaluated once per stage; no tuning, no re-running after changes; result is reported even if negative |
| Exposed secondary | 2025 and 2026 weeks 1-11 | secondary confirmation / sanity check only | **never used for selection, tuning, thresholds or choosing among candidates**; report as "exposed" |
| Prospective cleanest holdout | 2026 games after 11/26 (week 12 on), accumulated forward | final out-of-time evidence | never looked at while developing; scored only on predictions logged before kickoff (prediction log, frozen versions) |

## 3. Procedures
1. **Pre-register** each stage before scoring: candidate definition, metrics, accept rule, minimum sample size.
   Write it to the stage's request file; the reviewer checks that results match it.
2. **Chronological walk-forward only**: the training pool for any test season/week uses strictly earlier games.
   Rolling features use games before the target game; no random k-fold.
3. **Baselines always reported**: player-blind empirical pool, trailing-mean model (existing M1), and a naive
   league-average rate. A candidate must beat the best baseline.
4. **Uncertainty**: game-cluster bootstrap 95% CIs on paired metric differences (Brier, log loss). Accept only if
   the CI excludes zero in the right direction on validation (2023) and, for the one-shot, on 2024.
5. **Sample size and power**: report n of games and player-games, effective n after clustering (lines within a game
   are correlated), and the minimum detectable Brier difference. If under-powered, say "not demonstrated" rather
   than "no effect".
6. **Leakage guard**: only fields marked `pregame_available` in `nflbet/research_data/registry.py` may enter
   a feature frame; use `assert_pregame_features`. Forecast weather is allowed, observed weather is not.
7. **Multiple comparisons**: count every candidate scored on validation or holdout in the stage log; report the
   count; do not pick the best of many on 2024.
8. **One shot per holdout per stage**: if 2024 is used and the candidate then changes, 2024 is downgraded to
   "exposed" for that family and the next stage uses 2026 prospective data only.
9. **Exposed data**: 2025-26 results may be reported next to the main result as a secondary check; a disagreement
   is reported, never "fixed" by retuning.
10. **Prospective set**: grows weekly from week 12 of 2026; analysed only at pre-registered sample sizes.
11. **Accuracy vs profit**: accuracy metrics (Brier, log loss, calibration) are valid without prices. Profit, ROI
    and EV need timestamped historical prop prices, which are not owned (see the market-data section of
    `data_availability.md`). No profitability or positive-EV claim is allowed from accuracy results alone. Label
    outputs "price-gap" or "opinion, no proven edge".
12. **Negative findings** are reported with the same prominence as positive ones.

## 4. Status
Procedure only; no model was changed or evaluated in STAGE2-DATA. No model improvement is claimed (not demonstrated).
