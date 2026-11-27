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

## 4. Stage log
Procedure only; no model was changed or evaluated in STAGE2-DATA. No model improvement is claimed (not demonstrated).

### Stage 4 (STAGE4-TD, touchdown model): partition use and pre-registration
Written and committed before any validation or holdout scoring. Look log: `docs/research/stage4_look_log.jsonl`.

* **Partitions.** Tune 2018-2022 (walk-forward by season: test 2021, 2022, each trained on strictly earlier seasons;
  later seasons are not even loaded: `max_season`). Validate 2023. Holdout 2024, one shot. Exposed 2025 and 2026
  weeks 1-11: secondary confirmation only.
* **2024 status for this family.** Touchdown models were never screened on 2024, so 2024 is a fresh one-shot holdout
  *for this feature family*. Caveat: 2024 outcomes were seen in other stages (STAGE3-STATS used 2024 as its
  holdout; POSTGAME-1126 and general knowledge of that season), and the team/player feature ideas (trailing windows,
  shrinkage, role-change flag) were carried over from that work. The holdout is therefore not untouched in the
  strict sense; treat a pass as weaker than a prospective result.
* **Candidate (frozen after tuning, before 2023 is scored).** Anytime TD (rush + receiving TDs, passing TDs excluded):
  `p = 1 - (1 + mu / r)^(-r)` (r = inf gives `1 - exp(-mu)`), `mu = a * lambda_team * sum_j w_j * share_j`,
  `lambda_team` from a Poisson regression on trailing offence x opponent defence TD rates (shrunk) and/or the
  market-implied team total from schedules `spread_line`/`total_line` (both registered pregame-available),
  `share_j` = trailing red-zone (yardline_100 <= 20) / goal-line (<= 5) / all carry and target shares, shrunk toward
  zero with a pseudo-count, `a` = availability weight (Out 0, Doubtful = training play rate, else 1), optional
  teammate-share redistribution, and a gamma-mixing shape `r` (smaller when a same-position teammate with >= 10% of
  team opportunities is Out/Doubtful: simple widening, not a stage-3 validated method). Grid (all on 2018-2022 only):
  window {8,16} team games, shrink pseudo-count {1,3} games, team model {trail, market, both}, redistribution
  {off,on}, widening (r_base, r_role) in {(inf,inf),(8,8),(8,4),(4,2)}: 96 configs; lowest mean Brier on the
  2021-22 walk-forward is frozen. Secondary (separately registered): QB 1+ and 2+ passing TD =
  `lambda_team x trailing pass-TD share x QB attempt share`, NB(mu, r_team) with r_team by method of moments.
* **Baselines.** B1 player trailing TD-game rate (shrunk 4 games to the position rate); B2 position x role-rank league
  rate; B3 share-only (same share model, constant league team rate, no team distribution). "Best baseline" = lowest
  2021-22 walk-forward Brier among them (fixed before validation).
* **Population.** Player-games whose *pregame* history qualifies (trailing opportunities = carries + targets
  >= 3 per team game; QB passing: >= 15 attempts per game). Primary scoring population excludes players listed Out or
  Doubtful on the final pregame report (a book would not list them); a separate row shows all rows including them.
* **Metrics.** Brier, log loss, calibration by probability bin and position, game-cluster bootstrap 95% CI (2000
  resamples) on paired differences (candidate minus best baseline).
* **Accept rule (anytime TD).** On 2023 AND on 2024: the CI of the Brier difference and the CI of the log-loss
  difference both lie entirely below 0. Failing either = not demonstrated. Passing both only licenses the label
  "research-only, no proven edge"; nothing is promoted to production, no profit or EV claim (no historical TD prices).
  The 2025-26 exposed result is reported next to it and never used to select. Same rule for the QB passing-TD secondary
  (1+ and 2+ separately, counted as separate looks).
* **Multiple comparisons.** The number of candidates/configs scored on each partition is in the look log and write-up.
* **Power.** Minimum detectable Brier difference (80% power, 5% two-sided) is computed from the tuning-period
  cluster-bootstrap SE scaled by sqrt(G_dev / G_target) and written below *before* validation is scored.

#### Stage 4: frozen candidate, comparators and power (written after the 2018-2022 tuning, before 2023 was scored)
* Frozen candidate (`docs/research/stage4_results/frozen_candidate.json`): window 16 team games, shrink 1 game-equivalent,
  team model = market-implied team total only (`mkt`), no teammate redistribution, widening r = 4 (2 when a same-position
  teammate holding >= 10% of team opportunities is Out/Doubtful). 96 configs were scored on the 2021-22 walk-forward.
  2021-22 team-TD Poisson deviance: const 0.902, trail 0.847, mkt 0.789, both 0.789 (so the market line adds most
  and trailing rates add nothing once it is present).
* Best dev baseline = B3 share-only (Brier 0.1580 vs B2 0.1610, B1 0.1690; candidate 0.1548, dev-selected so optimistic).
  The accept-rule comparator for anytime TD is therefore **B3**. For QB passing TD the dev-best comparator is the
  share-only baseline (`Q_share_only`) for both 1+ and 2+.
* Power (anytime TD, available players, paired Brier difference vs B3): dev cluster-bootstrap SE 0.000446 on 543 games.
  Scaled to a 272-game season (2023, 2024): SE ~0.00063, minimum detectable difference at 80% power / 5% two-sided
  ~0.0018 Brier (about 1.1% of the 0.155 Brier). Expect ~3,100 available player-games per season. A real
  difference smaller than ~0.002 cannot be resolved in one season; "not demonstrated" then means under-powered.

### Stage 5 (STAGE5-SIM, possession-level simulator): partition use and pre-registration
Written and committed before the 2023 validation, 2024 holdout or 2025-26 exposed scoring. Look log:
`docs/research/stage5_look_log.jsonl` (every run of `python -m nflbet.research_sim.run`, plus the debugging looks
listed in `stage5_sim_lab.md`). Label: research-only; production SGPs stay disabled; no frozen version, config, gate or
production code is touched.

* **Partitions.** Fit 2018-2022 (drive-outcome softmax, run/pass logistic, duration/yardage/start-position pools, play
  yard pools, XP rates). Tuning/check: the one free hyperparameter (Dirichlet concentration of player shares,
  grid {5, 15, 50}) is chosen by fitting 2018-2021 and scoring 2022 (mean of the three player-marginal PIT KS
  distances). Check on 2023. One-shot holdout 2024 (same caveat as stage 4: 2024 outcomes were seen in other
  stages, and the simulator's design borrows trailing windows/shrinkage from them, so a pass is weaker than a
  prospective result). 2025 and 2026 weeks 1-11 are exposed/secondary and never used to select.
  Regulation only: overtime games are excluded from scoring (the simulator has no overtime).
* **Pregame-only inputs.** Team trailing points per drive (offence and defence, previous 8 games, shrunk to the league
  mean of earlier weeks), market-implied team points from schedules `spread_line`/`total_line`, trailing player shares and
  efficiency (previous 8 team games), and the final pregame injury report (Out/Doubtful removed). Weather forecast
  subset (226 outdoor games 2022+, partial coverage) is NOT used in the fit: it begins in 2022, so a dev-period effect
  is not estimable; this is stated, not hidden.
* **Realism gates (all pre-registered, evaluated on 2023 and on 2024; per-game simulated distributions, 100 sims/game).**
  A gate FAILS only when the 95% bootstrap/binomial CI excludes the reference AND the effect exceeds a practical tolerance;
  otherwise it passes. Gates:
  1. total points, team points, margin (home-away): bias (actual minus sim mean) CI vs 0, tolerance 1.0 pt; 80% PIT
     interval coverage vs 0.80, tolerance 0.05.
  2. plays per game (run+pass scrimmage plays): bias tolerance 2.0 plays; 80% coverage as above.
  3. drive outcome rates (TD, FG, punt, turnover, defensive TD, end of half): sim rate vs actual rate CI, tolerance 1.5 pp.
  4. pass rate by drive-start score difference (<=-9, -8..-1, 0, 1..8, >=9): tolerance 2 pp.
  5. player marginals, for the pregame-identified QB1 / RB1 / WR1 (floors as in stage 3: trailing 15 attempts, 6 carries,
     3 targets per game; actual zero if the player did not play): ratio actual mean / sim mean vs 1 (tolerance 5%), 80%
     PIT coverage (tolerance 0.05), near-zero tail share P(y <= 0.2 x trailing mean) actual vs sim (tolerance 3 pp).
  6. Reported descriptively with CIs, not gated: margin-vs-spread relation, sample CRPS, PIT KS tests, pooled
     two-sample KS on y/trailing mean.
  `realism_pass` = every gate passes. Both 2023 and 2024 must pass for the label "realism gates passed"; if either fails
  the statement is "not yet fit for probability estimation" and part (b) is NOT run.
* **Power / sample sizes.** 2023: 272 games (about 270 after exclusions; ~540 team-games; player marginals ~430-500
  player-games each). Binomial 95% half-width of an 80% coverage estimate: ~4.8 pp at 272 games, ~3.4 pp at 540.
  SD of game total points ~13, so the bias CI half-width is ~1.6 pts: biases below ~1.6 pts in totals cannot be
  resolved in one season (a pass is then weak evidence). Drive-rate CI half-widths ~1 pp (about 6,000 drives).
* **Part (b) (probability use)**: single-leg alt-line calibration vs the stage-3 M1/e and stage-4 TD baselines, and joint
  probabilities vs independence and the POSTGAME copula (Brier, log loss, game-cluster bootstrap CI), would be run only if
  the realism gates pass; accept rule would be CI of paired Brier and log-loss differences vs the best baseline both
  below 0 on 2023 and 2024. Not run if realism fails.

### Stage 3 correction (STAGE3-FIX): pre-registered corrected selection procedure
Written and committed BEFORE any corrected scoring. Code: `nflbet/research_models/corrected.py` (not yet written when this
text was committed). Look log: `docs/research/stage3_corrected_look_log.jsonl`. Original findings stay in
`stage3_statistical_foundations.md` and `stage3_results/` unchanged. Write-up: `stage3_corrected_selection.md`.
Label: research-only, "opinion, no proven edge". Nothing here changes a production gate, config or frozen version.

* **Defect being corrected.** The stage-3 tie-break ("lowest validation dBrier among those that passed") ranked
  c_new_starter by its dBrier on the flagged-subset rows (176 player-games, 1,056 lines; -0.00820) and a4, b, e by their
  dBrier on all lines (-0.00179 to -0.00193). Those are different row sets, so the numbers are not comparable (a subset mean over
  rows where the method is the only thing that changes is mechanically larger in magnitude than the same effect diluted over all rows, and has a much wider CI and
  winner's-curse bias). c was frozen and sent to 2024; a4, b and e were never scored there.
* **Exposure status (honest).** 2018-2022 is development. 2023 is validation and EXPOSED: the per-candidate all-line 2023
  numbers already appear in `stage3_results/validate.json` and were read, so they are not blind. 2024 and 2025-26 weeks 1-11 are
  exposed (2024: c was scored; 2025-26: all nine candidates scored descriptively). No historical period is an untouched holdout.
  Therefore everything selected here is **"exposed / exploratory"**; the only confirmatory evidence is prospective (2026 week 12 on).
* **Fitting and selection data.** Models are fit exactly as in their stage-3 frozen configs (no retuning; the methods are fixed),
  walk-forward on strictly earlier seasons, i.e. fit 2018-2022 and score 2023 for selection. The 2020-2022 walk-forward is
  scored as development consistency. **No 2024 or 2025-26 outcome is loaded or scored for selection**; `corrected.py` refuses any
  season > 2023 (guard tested). Any 2024/2025-26 figure quoted in the write-up is copied from existing `stage3_results/*.json`,
  labelled "exposed, descriptive", and creates no new look.
* **Candidates (nine, unchanged):** a1-a4, b, c, d1, d2, e. Baseline and comparator for all: M1.
* **Identical row set.** Every candidate is scored on the same player-games and the same lines as M1: all eligible player-games of
  the three markets, with the fixed threshold ladder k in {0.5, 0.8, 1.0, 1.3, 1.6} (lines `floor(k*mu)+0.5`). A candidate with a
  missing prediction on any ladder line fails the run (no silent subsetting). c is scored on ALL rows (it equals M1 where not flagged).
* **Primary metric:** mean Brier over the ladder lines, as the paired per-line difference (candidate minus M1), aggregated as a
  game-cluster ratio estimator (sum over lines in a game / total lines), game = cluster. Inference: cluster-robust (linearised) z-test, two-sided p;
  95% game-cluster bootstrap CI (2000 resamples, fixed seed) reported alongside.
* **Secondary metrics (reported, not used to rank):** paired log loss (clip 1e-3), 50/80/90% quantile-interval coverage and width (predictive
  distributions), ECE, and by-market results.
* **Low-outcome calibration (secondary, reported separately):** the low-threshold lines (k 0.5, 0.8) and the near-zero event `y <= 0.2*mu`
  ("tail"; excluded from the primary ladder because it is a different event type): mean predicted vs observed rate, Brier, ECE.
* **Subgroups, never mixed into selection:** new-starter flagged rows (candidate c's subset) and early-exit / low-outcome games
  (outcome-defined, so descriptive only) are reported in their own tables with their n and CIs, labelled "subgroup, not for selection".
* **Multiplicity:** Holm step-down across the nine candidates on the primary-metric two-sided p-values, family-wise 0.05.
* **Selection rule (exploratory):** a candidate is *selected* iff (S1) Holm-adjusted p < 0.05 with primary dBrier < 0 on 2023;
  (S2) paired dLogLoss point estimate < 0 on 2023; (S3) development 2020-2022 walk-forward primary dBrier point estimate < 0.
  Selected candidates are ranked by the primary dBrier on the identical row set; at most the best two are carried forward (prospective sample
  size is finite). Nothing selected is promoted. If none is selected, the report says so and no addition is made.
  Calibration and coverage (secondary) are disclosed beside the choice; a selected candidate with a clearly worse ECE than M1 is labelled as such.
* **Confirmatory evaluation is prospective only.** Selected candidate(s) that are not already logged are added to
  `research_prospective predict` as research-only models with a new model fingerprint, and registered in `prospective_plan.md`
  as additional comparisons "C3 (and C4): candidate minus M1, same rows/lines/metrics as C1". Power and sample size follow `prospective_plan.md` section 5
  (game-clustered paired Brier difference, delta 0.002, 80% power, inflation 1.5, per-game SD = max of the e-vs-M1 SD 0.006909 and the candidate's own 2023 SD);
  four looks, Bonferroni alpha per look = 0.0125 divided by the number of added comparisons. Existing prediction records are not altered.
* **Multiplicity of this stage:** nine candidate scorings on 2023 (already seen once in stage 3, now re-scored on the identical-row
  basis), nine on the 2020-22 walk-forward; zero on 2024 and 2025-26.
### TD-BASELINES (market-aware baselines and ablations of the stage-4 TD model): pre-registration
Written and committed before any TD-BASELINES scoring. Look log: `docs/research/td_baselines_look_log.jsonl`. Code:
`nflbet/research_td/baselines.py` (new file; stage-4 code, frozen candidate and results are not edited).

* **Status: EXPLORATORY and EXPOSED.** 2023 and 2024 were both scored for stage 4 and 2025-26 is exposed, so **no untouched
  historical holdout remains for TD models**. Everything below is descriptive. A "pass" here is not confirmation. The
  confirmatory comparison is prospective (addendum in `prospective_plan.md`). Nothing here is a betting-advantage claim:
  there is no historical TD price data.
* **Data and fit.** Same rows and build as stage 4 (frozen window W = 16, c = 1, market team model `mkt`, regulation
  REG rows, `avail` = not Out/Doubtful). Walk-forward exactly as stage 4: each test season is fit on all strictly earlier
  seasons (2018 onward). Dev for choosing among the new baselines = test 2021 and 2022 (free looks). Reported (exposed,
  descriptive) = test 2023 and 2024, each season and pooled. 2025-26 is not scored. Anytime rush+receiving TD only (QB
  passing TD out of scope).
* **Identical rows.** Every model is scored on the same rows of one frame; the code asserts one shared `meta` and
  equal-length finite probabilities in [0,1] for all models. Primary population = available rows (as stage 4). Secondary
  = all rows (needed for the availability ablation and injury subgroup).
* **Market-aware baselines (all use `lambda_team` from the stage-4 `mkt` Poisson regression on market-implied team total
  from schedules spread/total, fit on training seasons; the stage-4 gamma-mixing shape r = 4, and 2 when role-change
  flag, and availability weight `a` are applied identically to every model unless an ablation removes them, so
  differences isolate the player-share information):**
  * **MB1**: `mu = a * lambda_team * s_pos`, `s_pos` = position league share = sum(training TDs of position) / sum(training
    lambda_team over that position's available rows). No player-specific information.
  * **MB2**: `mu = a * lambda_team * w_pos * f_td`, `f_td` = player trailing (16 team games, lag >= 1) raw rushing+receiving TD
    count / (team trailing offensive TDs + c x league mean team TDs per game, seasons <= 2022), `w_pos` NNLS-fitted per
    position. No red-zone, goal-line, carry or target information.
  * **MB3**: as MB2 with features = trailing all-field carry share and target share (`f_car`, `f_tgt`), no red-zone/goal-line.
  * **Dev choice.** The best market baseline = lowest mean Brier over available rows on dev (2021-22). It is fixed
    before 2023/2024 are scored and is the primary comparator ("BEST_MB").
* **Full model** (FULL) = the stage-4 frozen candidate (all six features, `mkt`, no redistribution, r = (4, 2)).
  The code asserts FULL reproduces `nflbet.research_td.run.predict_season` "cand" exactly.
* **Ablations of FULL (each is a pre-registered single variant, not a search):**
  * A1 no goal-line/red-zone features (carry and target shares only). By construction identical to MB3; reported once
    as MB3 and not double counted.
  * A2 no availability adjustment (`a = 1` for every row, in training and test).
  * A3 no role-change widening (r = 4 for every row).
  * A4 redistribution. The frozen candidate already has `redist = 0` (stage 4 did not select it), so "without
    redistribution" is the FULL model itself. The informative variant, **with** redistribution (`redist = 1`,
    stage-4 definition), is run once as A4+.
  * A5 no QB designed rush: QB rows lose all carry and target features and fall back to the QB league share
    (`f_car` set to a constant 1 and others 0 for position QB, train and test).
* **Metrics.** Brier, log loss (stage-4 clip 1e-3), calibration (ECE with 10 equal-width bins plus the full reliability
  bin table), paired differences with 95% game-cluster bootstrap CI (2000 resamples, stage-4 code), mean predicted vs hit.
  Differences are (A minus B): negative favours A.
* **Contrasts.** Primary: FULL minus BEST_MB, Brier and log loss, 2023 and 2024. Also FULL minus MB1/MB2/MB3, and
  each ablation minus FULL. No multiplicity correction; ~20 intervals per season: any single interval is descriptive.
* **Decision language (fixed in advance).** "Player-specific red-zone/goal-line features add measurable information beyond
  market-aware baselines" is stated only if both the Brier and log-loss CIs of FULL minus BEST_MB lie entirely below 0 in
  both 2023 and 2024, and the Brier point estimate magnitude exceeds the stage-4 minimum detectable difference
  (0.0018). If both CIs include 0 on either season, or |Brier diff| < 0.0018 in both, the statement is "not demonstrated;
  the stage-4 gain is market information" and the stage-4 doc receives a caveat addendum. Negative results are reported
  equally.
* **Subgroups** (primary population unless noted): by position (QB, RB, WR, TE); role-change rows
  (`opp_share_out >= 0.10`, stage-4 flag) vs not; injury-affected rows (all-rows population, report status in
  Out/Doubtful/Questionable) vs none; and goal-line opportunity: rows whose trailing `f_gl_car + f_gl_tgt` is in the top quartile of the
  training rows vs the rest. Subgroup n and CIs are reported; small cells (n < 100) are flagged and not interpreted.
* **Not done:** no tuning against 2023/2024, no re-fitting after seeing them, no further variants if these are
  negative. Results doc: `docs/research/td_market_baselines.md`.
### Stage 5b (SIM-FIX, corrected simulator SIM-V2-exit-latent-ot): pre-registration
Written and committed BEFORE any scoring of the corrected simulator on 2023, 2024 or 2025-26. Label: research-only, no
probability or parlay use while any gate fails; no production code, config, frozen version or gate touched. Baseline
version SIM-V1 (`engine.py`/`run.py`, Stage 5 results in `stage5_results/`) is preserved unchanged as the failed baseline.
Look log: `sim_correction_look_log.jsonl`.

* **Exposure status (stated now).** 2023 and 2024 were already scored by SIM-V1, and 2025-26 is exposed. Development data
  is 2018-2022 only: root cause (pbp 2018-22), exit estimation (fit seasons only), latent-noise estimation (2022 residuals of
  a latent-free simulation fitted on 2018-21), ablations on 2022. 2023 (fit 2018-22) is the one-shot dev check, scored once
  with parameters frozen from the dev stage. 2024 and 2025-26 wk 1-11 are EXPOSED and reported descriptively only; a pass
  there is not confirmation. The real confirmation is prospective (`prospective_plan.md` addendum).
* **Mechanisms (all estimated, no free constants).** Early exit/backup for QB1, RB1, WR1 (rate and exit-time empirical
  distribution from pbp, announced Out/Doubtful removed first); latent team-strength noise (method of moments on dev residuals,
  mapped to the imp_adj feature by the measured slope; concentration of player shares stays at the Stage-5 value 5);
  overtime (NFL modified sudden death, 10 min, same drive sampler); accounting (QB yards = yards of passes while that QB is
  active; team yards = sum of receivers = QB1 + backup). Down and distance: NOT implemented (out of budget).
* **Acceptance criteria (all must pass for "realism gates passed"; 100 sims per game; a gate with a CI fails only when
  the CI excludes the reference AND the effect exceeds the tolerance, otherwise as stated).**
  1. Team points, total points, margin, plays per game: bias vs 0 (tol 1.0 pt; plays 2.0); PIT 80% coverage vs 0.80
     (tol 0.05); PIT KS distance D <= 0.10. CRPS reported with CIs and compared to SIM-V1 descriptively.
  2. Margin dispersion: SD of (margin - spread) of simulated single draws vs actual (bootstrap CI, tol 1.0 pt) and
     correlation of single-draw simulated margin with the spread vs actual (bootstrap CI, tol 0.08). The Stage-5 statistic
     (correlation of the per-game simulated MEAN margin with the spread, 0.97) compares unlike objects and is reported only
     as a diagnostic.
  3. Overtime rate: simulated vs actual (binomial CI, tol 2 pp).
  4. Extremes: share of team points <= 7, team points >= 35, and |margin| >= 21 (tol 2 pp each).
  5. Drive outcomes TD/FG/PUNT/TO/DTD/EOH (tol 1.5 pp), as Stage 5.
  6. Player marginals for QB1, RB1, WR1 (same floors/definitions as Stage 5): ratio actual/sim mean (tol 5%); PIT 80%
     coverage (tol 0.05); PIT KS D <= 0.10; near-zero tail P(y <= 0.2 mu) (tol 3 pp); early-exit/low-output share
     P(y <= 0.5 mu) (tol 4 pp); pooled two-sample KS D of y/mu <= 0.10.
  7. Accounting identities hold exactly in every simulated game (tests): team pass yards = QB1 + backup yards = sum of
     receiver yards; score = sum of scoring drives; clock never negative; OT only after a regulation tie.
* `realism_pass` = every gate passes. 2023 failing means: "not fit for probability estimation" and no probability use. A
  pass on 2023 alone would not authorise probability use either: confirmation requires the prospective check. No claim of
  model improvement without it. Part (b) (calibration/joint probabilities) stays NOT run.
* **Power.** ~270 games (~540 team-games, ~430-500 player-games per marginal): coverage half-width ~3.4-4.8 pp; a KS D cut
  of 0.10 is ~2x the 5% critical value at n~500 (0.06), so mild misfit passes; stated, not hidden.

**Stage 5b amendments (committed after the 2022 dev run, before any 2023/2024/exposed scoring).**
(a) Exposure adjustment: dev ablation showed that trailing shares of the top receiver/rusher already embed the games he
missed or left early, so adding explicit exits double counts; for slot-0 players only, volume is rescaled to the per-active-game
rate (stat x n_prev / n_active_games, same trailing window). (b) Latent-noise rule: the latent shock is applied only if the
dev residual variance of team points exceeds the within-game simulated variance (method of moments); on 2022 it does not
(77.3 vs 84.5), so the estimated latent SD is 0 and the simulator runs without it. The mechanism is implemented and tested but
estimated as zero. (c) The player-share concentration stays at the Stage-5 value 5 and is NOT re-tuned. No criterion above
was changed.
