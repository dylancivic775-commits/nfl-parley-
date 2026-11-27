# STAGE3-STATS: statistical foundations (research only)

Research only. No production file, config, `frozen_versions.json`, gate, qualification rule or SGP setting changed.
Nothing here is a validated edge, a pick or a profit/EV claim (no historical prop prices are owned, so accuracy is
all that can be measured). Labels: "opinion, no proven edge". Code: `nflbet/research_models/` (not imported by
production; tests enforce this). Reproduce: `sh scripts/run_py.sh -m nflbet.research_models.run {counts|diagnose|tune|power|validate|holdout|exposed}`.
Every number below is copied from `docs/research/stage3_results/*.json`, written by those commands.

**Scope of the 2024 result (read first).** The advancement tie-break compared candidates whose scopes are not
comparable. Candidates a4, b and e passed validation but were never scored on 2024. The 2024 "not demonstrated" result
therefore covers only c_new_starter. a4, b and e remain unconfirmed hypotheses, and 2024 is now exposed for any future
selection (it can no longer serve as a clean holdout for them).

## 1. Part A - pre-registration (committed BEFORE validation 2023 was scored)

### 1.1 Partitions and prior exposure (per `evaluation_protocol.md`)
| Partition | Seasons | Use here |
|---|---|---|
| Tune / development | 2018-2022 | design, MoM/MSE settings, diagnosis. Walk-forward test seasons 2020, 2021, 2022; every model's pool/prior uses strictly earlier seasons |
| Validation | 2023 | candidates frozen below, scored once each; advancement decision |
| Primary holdout | 2024 | one shot, only the single frozen candidate, only if one advances |
| Exposed secondary | 2025 and 2026 weeks 1-11 | reported after the decision, never used for selection (spent by POSTGAME-1126) |
| Prospective | 2026 week 12 on | untouched |

Disclosures. POSTGAME-1126 used 2021-2023 as its tune window and 2024 as validation for weather / role / opponent
features (M2, M3, M4). My families (shrinkage, workload x efficiency, exit mixture, quantile regression) were not
examined there. Candidate (c) reuses the "incumbent Out" idea of POSTGAME M3 (rejected there), so for (c) 2023 and
2024 are not clean of that feature family. 2026 week 12 is excluded everywhere. Outcomes of later partitions are not
loaded by earlier stages (`max_season`).

### 1.2 Data, rows, leakage guard
Free local data from STAGE2-DATA (`data/research/raw`: player weekly stats, injuries; schedules). Rows are the POSTGAME-1126
rows: regular-season player-games with trailing-six mean (`mu`, earlier games only, >= 3 games) above the same floors:
QB pass yds (mu >= 150, mean attempts >= 15), WR/TE rec yds (mu >= 25, targets >= 3), RB rush yds (mu >= 25, carries >= 6).
Lines for every model: `X = floor(k*mu)+0.5`, k = 0.5, 0.8 (low), 1.0 (mid), 1.3, 1.6 (high), plus the near-zero event
`y <= 0.2*mu` ("tail"). Lines come from `mu`, not from any candidate, so all models are scored on identical events.
`assert_features` runs the STAGE2 registry guard (`assert_pregame_features`) on every feature frame; raw outcome columns
are refused, derived columns are rolling values over earlier games (shift tests), the injury status is the final
pre-game report of the same week. Forecast weather was NOT used by any model: the stage-2 forecast file covers
226 of 892 outdoor games since 2022 (rate-limited fetch), and observed weather is postgame.

### 1.3 Baselines
- M0 player-blind pool of raw `y` (training seasons).
- M0b naive league rate: training hit rate of each line type. Because lines scale with each player's own `mu`, this
  constant is almost the same as M1 (see results); both are reported.
- M1 trailing-six ratio pool (the POSTGAME-1126 estimator, re-implemented; a test checks it reproduces
  `nflbet.sgp_track.postgame` probabilities and row sets). **The comparator for every candidate is M1.**

### 1.4 Candidates (nine; the count for multiplicity)
Shared form (a, c, d): `y ~ center * R`, R from an empirical ratio pool of earlier seasons.
- a1 EB-MoM-market: `center = w*mu + (1-w)*prior`, `w = n/(n+k)`, n = games in the trailing window (3-6), prior = training mean of y,
  `k = sigma2/tau2` by method of moments (sigma2 = pooled within-player variance of y, tau2 = E[(mu-prior)^2] - sigma2*E[1/n]), capped at 200.
- a2 as a1 with the prior = mean of y in the player's usage tier (terciles of trailing volume = "role"; hierarchical position -> role -> player).
- a3 / a4 as a1 / a2 with `k` chosen from a fixed grid to minimise training squared error. **Added after development
  (2018-2022) showed MoM over-shrinks** (k sweep on tune data: all-line Brier 0.1801 at k=0, 0.1793 at k=1-2, 0.1819 at k=7).
- b workload x efficiency: `y = V*E`, `V = round(vol_prior * rv)` with rv from the empirical volume-ratio pool, `E = ypo*re`,
  `ypo` = (sum yards + k0*position ypo)/(sum volume + k0) over the trailing window (k0 from a grid by training weighted error),
  `re` from the training efficiency-ratio pool of the same volume-ratio quintile; 1500 simulated games per row.
- c new-starter: rows flagged `new_starter` (incumbent top volume holder Out on the final pre-game injury report, as in POSTGAME M3, OR last-game
  volume >= 2x the earlier baseline) use the empirical ratio pool of historically flagged rows of that market (comparable
  transitions) when >= 60 exist; else M1. Reports n.
- d1 early-exit mixture: exit game = volume < 0.5 * trailing mean volume. `R ~ (1-pi)*N + pi*E`, N / E the training ratio pools of
  non-exit / exit games, **pi = exit rate of the last two training seasons**. Without the recency weighting the mixture with
  pooled pi is identical to M1 (the empirical distribution already is such a mixture), so the recency (non-stationarity) is the substantive choice.
  The design follows the development diagnosis in section 1.7.
- d2 d1 with pi scaled by the training exit-rate ratio of players listed Questionable/Doubtful/Out vs unlisted.
- e quantile regression: `Q_q(y) = a_q + b_q*mu` for q = 5%..95% (step 5%), Nelder-Mead on the check loss, sorted, interpolated to a CDF
  (0-yard left knot, right tail 2*(Q95-Q90)); gives line probabilities and 50/80/90% intervals.

### 1.5 Metrics
Brier, log loss (probabilities clipped to [0.001, 0.999]), calibration (equal-width 10-bin ECE; mean predicted vs observed hit rate by market and k),
central-interval coverage at 50/80/90% with mean width, all by market and by alt-line group (low / mid / high / tail).
Paired differences vs M1 with 95% **game-cluster bootstrap** CIs (2000 resamples of whole games; lines and players in a game are correlated).
Candidates (d) additionally report the QB near-zero tail event separately.

### 1.6 Accept rule (fixed before validation was run)
A candidate **advances** to the 2024 holdout only if ALL hold on validation 2023 vs M1 (scope = all lines, all markets; for (c) the scope is lines of flagged rows):
- R1 paired dBrier 95% CI upper bound < 0;
- R2 paired dLogLoss point estimate < 0;
- R3 no calibration degradation: pooled 80% interval coverage in [0.75, 0.85] and pooled ECE <= M1 ECE + 0.005;
- R4 direction consistent in tune: tune walk-forward dBrier point estimate < 0 on the same scope;
- R5 (c only) at least 60 flagged player-games in the validation season, otherwise "not testable".
If several advance, the lowest validation dBrier is frozen. If none advances, **2024 stays sealed** and the stage reports no advancement.
Promotion language: a frozen candidate whose 2024 dBrier 95% CI upper bound is < 0 (and dLogLoss < 0) is labelled
"improves accuracy on the 2024 holdout, research only"; it still needs a new frozen version, a prospective test and cannot support any profit claim.
Anything else is "not demonstrated". 2025-26 results are a secondary check; a disagreement is reported, never retuned. Multiplicity: 9 candidates are scored on
validation (Bonferroni-adjusted level 1-0.05/9 = 99.44% is shown next to the 95% CI); the holdout test has one candidate, so no adjustment there.

### 1.7 Development diagnosis of near-zero QB games (2018-2022 only)
`stage3_results/qb_diagnosis.json`. 2,313 QB player-games, 71 near-zero (y <= 0.2 mu). 69 of them (97.2%) were early-exit
games (attempts < 0.5 of the trailing mean; 133 such games, 5.7%); P(near-zero | exit) = 0.519, P(near-zero | not exit) = 0.0009
(2 events). So the tail is an exit phenomenon, not a distribution-shape phenomenon. Exit rate by season: 3.5%, 5.2%, 7.3%, 6.5%, 5.7% (2018-2022):
non-stationary, which is why d1 uses recent pi. Pre-game injury listing (Questionable) 5/65 = 7.7% vs 128/2248 = 5.7% unlisted
(not distinguishable at this n). Of the 133 exit games, 52 (39%) were followed by a missed week and 35 (26%) by no later game that season
(injury-like, can be known only after the fact), the rest (about 35%) were followed by normal appearances (benching, game state, short injury).
Dome vs outdoor 5.8% vs 5.7%. Forecast wind could be joined for only 93 of 2,313 QB rows (6 windy, 0 exits): weather cannot be assessed with this data.
M1 walk-forward 2020-22: predicted tail probability 0.0267 vs observed 0.0352 (52 events in 1,479 QB lines), i.e. about 24% too rare.

### 1.8 Sample sizes and power (label-free counts; MDD from tune only)
Player-games / games (clusters): validation 2023: 2,860 / 272 (QB 498, WR/TE 1,626, RB 736; flagged new-starter 176: QB 8, WR/TE 115, RB 53).
Holdout 2024: 2,898 / 272 (QB 501, WR/TE 1,682, RB 715; flagged 199: QB 4, WR/TE 155, RB 40). Exposed 2025-26 wk 1-11: 4,651 / 439 (QB 805; flagged 299).
Lines: five k per player-game plus the tail event (6 per player-game, strongly correlated, so inference uses 272 game clusters, not 17k lines).
Minimum detectable true dBrier (80% power, two-sided 5% = 2.80 x SE; SE from the tune paired-difference bootstrap, scaled by sqrt(clusters)):
| Candidate | tune SE | MDD validation 2023 | MDD holdout 2024 | MDD exposed |
|---|---|---|---|---|
| a1 EB-MoM | 0.00052 | 0.00250 | 0.00250 | 0.00197 |
| a2 EB-MoM tier | 0.00068 | 0.00326 | 0.00326 | 0.00257 |
| a3 EB-MSE | 0.00037 | 0.00179 | 0.00179 | 0.00141 |
| a4 EB-MSE tier | 0.00037 | 0.00180 | 0.00180 | 0.00142 |
| b workload | 0.00049 | 0.00235 | 0.00235 | 0.00185 |
| c new starter (flagged rows) | 0.00176 | 0.00752 | 0.00707 | 0.00577 |
| d1 exit mixture | 0.00002 | 0.00012 | 0.00012 | 0.00009 |
| d2 exit mixture + injury | 0.00003 | 0.00014 | 0.00014 | 0.00011 |
| e quantile regression | 0.00023 | 0.00112 | 0.00112 | 0.00088 |
A "not significant" result with an estimated difference smaller than the MDD is "not demonstrated", not "no effect". For (c) the clusters are approximated by flagged
player-games; for (d) the MDD is tiny only because d changes few probabilities (tune dBrier about 0.00001): the realistic
gain is below anything this sample could confirm except on the QB tail event itself, where QB tail events number about 25 per season.
No power statement is made for M0b vs M1 (they are the same model class).

### 1.9 Tune (development) results, 2020-2022 walk-forward, all lines (n lines 53,142; 799 games)
Disclosed as development results; they informed the design above (a3/a4, grid, d1) and are NOT evidence.
Brier / log loss / ECE: M0 0.19171 / 0.56544 / 0.0431; M0b 0.18010 / 0.53707 / 0.0040; **M1 0.18010 / 0.53706 / 0.0037**.
dBrier vs M1 [95% CI]: a1 +0.00077 [-0.00020, +0.00180]; a2 +0.00117 [-0.00021, +0.00246]; a3 -0.00050 [-0.00120, +0.00021];
a4 -0.00155 [-0.00230, -0.00081]; b -0.00067 [-0.00163, +0.00027]; c -0.00021 [-0.00043, +0.00003] (flagged rows -0.00310 [-0.00669, +0.00023], 3,576 lines);
d1 +0.00001 [-0.00004, +0.00006]; d2 +0.00005 [-0.00001, +0.00011]; e -0.00179 [-0.00224, -0.00133].
Calibration (ECE) of the shrinkage candidates worsens: a1 0.0154, a2 0.0183, a3 0.0145, a4 0.0092, b 0.0089, e 0.0052, c 0.0050, d1 0.0044.
80% coverage: M1 0.798; e 0.796 (90%: 0.886 vs M1 0.925). QB tail p/observed: M1 0.0267/0.0352; d1 0.0298; d2 0.0300; e 0.0286.

Corrections to the numbers above found while finishing: the exposed stage has 435 games (the label-free count of 439 did not apply the week-12 cut), which changes the exposed MDD by
about 0.5%; nothing else in section 1 changed. Development exploration (a k sweep, a quantile-regression smoke run, the diagnosis) was done interactively on 2018-2022 only and is not in the look log;
the look log (`stage3_look_log.jsonl`) records every stage run: tune x1, diagnose, power, validate x1, holdout x1, exposed x1.

## 2. Part B - results (after the rule above was applied)

### 2.1 Validation 2023 (272 games, 2,860 player-games, 17,160 lines; M1 Brier 0.17993, log loss 0.53730, ECE 0.0074)
Paired dBrier vs M1, all lines (negative = better), 95% game-cluster bootstrap CI, with the Bonferroni-adjusted (9 candidates, 99.44%) CI.
| Candidate | dBrier [95% CI] | dBrier [99.44% CI] | dLogLoss | ECE | 80% cov | Rule |
|---|---|---|---|---|---|---|
| a1 EB-MoM market | +0.00070 [-0.00087, +0.00222] | [-0.00135, +0.00284] | +0.00081 | 0.0153 | 0.799 | fail R1 R2 R3 R4 |
| a2 EB-MoM tier | +0.00073 [-0.00159, +0.00284] | [-0.00244, +0.00387] | +0.00185 | 0.0162 | 0.808 | fail R1 R2 R3 R4 |
| a3 EB-MSE market | -0.00033 [-0.00153, +0.00082] | [-0.00188, +0.00132] | -0.00156 | 0.0139 | 0.802 | fail R1 R3 |
| a4 EB-MSE tier | -0.00192 [-0.00328, -0.00068] | [-0.00385, -0.00005] | -0.00519 | 0.0051 | 0.809 | pass |
| b workload x efficiency | -0.00193 [-0.00375, -0.00018] | [-0.00458, +0.00051] | -0.00409 | 0.0082 | 0.818 | pass |
| c new starter (all lines) | -0.00050 [-0.00090, -0.00010] | [-0.00107, +0.00004] | -0.00121 | 0.0078 | 0.804 | pass (scope below) |
| c new starter (flagged rows, 176 player-games, 1,056 lines) | -0.00820 [-0.01418, -0.00210] | - | -0.01960 | - | - | pass |
| d1 exit mixture | +0.00003 [-0.00003, +0.00010] | [-0.00006, +0.00012] | +0.00005 | 0.0088 | 0.803 | fail R1 R2 R4 |
| d2 exit mixture + injury | +0.00004 [-0.00003, +0.00012] | [-0.00006, +0.00016] | +0.00007 | 0.0088 | 0.805 | fail R1 R2 R4 |
| e quantile regression | -0.00179 [-0.00258, -0.00104] | [-0.00294, -0.00063] | -0.00609 | 0.0093 | 0.804 | pass |
Baselines on validation: M0 blind Brier 0.19081 (ECE 0.0379); M0b league rate 0.17992 (ECE 0.0067), identical to M1 within 0.00001.
By alt-line group (all lines, validation): the improvements of a4, b and e are in mid and high thresholds (e: low -0.00068, mid -0.00245, high -0.00303, tail -0.00088);
shrinkage a1/a3 make the low lines worse (a1 low +0.00312 [+0.00130, +0.00481], a3 low +0.00176 [+0.00039, +0.00304]) and the near-zero tail event worse (a1 +0.00139, a3 +0.00098); a2 tail +0.00082.

**Pre-registration defect, disclosed.** Four candidates passed R1-R5 (a4, b, c on flagged rows, e). The tie-break "lowest validation dBrier" compares scopes that are not comparable:
c's flagged-row figure (-0.00820, 176 player-games) is about four times larger than the all-line figures of the other three
(-0.00179 to -0.00193) only because it is measured on a small subset. Applied literally, the rule froze **c_new_starter**, and that
is what was sent to 2024; I did not substitute a different candidate after seeing validation, because that would be a post-hoc choice. On the all-line scale the best
were b (-0.00193), a4 (-0.00192) and e (-0.00179), none of which was scored on 2024; 2024 stays sealed for them.

### 2.2 Primary holdout 2024 (one look, c only; 272 games, 2,898 player-games, 17,388 lines)
M1 Brier 0.18058, log loss 0.53859, ECE 0.0064; M0 blind 0.19354; M0b 0.18056.
c vs M1, all lines: dBrier +0.00005 [-0.00029, +0.00038], dLogLoss +0.00015 [-0.00059, +0.00091].
c vs M1, flagged rows (199 player-games, 1,194 lines; WR/TE 930 lines, RB 240, QB 24): **dBrier +0.00066 [-0.00431, +0.00572]**, dLogLoss +0.00219 [-0.00911, +0.01343].
RB flagged lines (the source of the validation gain, -0.02783 in 2023): +0.00493 [-0.01828, +0.02812].
Decision: **not demonstrated; c is not promoted.** The 2023 flagged-row gain did not replicate (the 2024 flagged-row CI is +/-0.005 wide, MDD about 0.007, so
a gain of the 2023 size or smaller is neither confirmed nor excluded). The validation winner was also subject to winner's curse: it was the maximum over four passers on a 176-game subset.
Note c reuses POSTGAME M3's incumbent-Out idea, which was rejected there.

### 2.3 Exposed secondary 2025 and 2026 weeks 1-11 (435 games, 4,651 player-games, 27,906 lines; not used for any decision)
M1 Brier 0.17710, log loss 0.53053, ECE 0.0081. dBrier vs M1, all lines [95% CI]:
a1 +0.00143 [+0.00008, +0.00279]; a2 +0.00247 [+0.00077, +0.00411] (both worse); a3 -0.00003 [-0.00099, +0.00094]; a4 -0.00089 [-0.00181, +0.00001];
b -0.00030 [-0.00160, +0.00092]; c -0.00018 [-0.00052, +0.00016] (flagged rows, 1,794 lines: -0.00279 [-0.00811, +0.00234]);
d1 +0.00001 [-0.00006, +0.00009]; d2 +0.00003 [-0.00005, +0.00010]; **e -0.00170 [-0.00235, -0.00104]** (Brier 0.17540, log loss 0.52471; low -0.00053, mid -0.00182, high -0.00318; QB -0.00287, WR/TE -0.00122, RB -0.00199).
Disagreements with validation, reported not retuned: a4 (-0.00192 in 2023) shrinks to -0.00089 with a CI touching 0; b (-0.00193) shrinks to -0.00030 with a CI spanning 0.
Only e is consistent (CI excludes 0 in tune, validation and exposed). ECE of all shrinkage / workload / quantile candidates is worse than M1 (e 0.0119, a4 0.0141, b 0.0146 vs M1 0.0081); e's 90% interval covers 0.891 (target 0.90) vs M1 0.923, 80% 0.808 vs 0.802.

### 2.4 Near-zero QB games (the documented underestimation)
M1 predicted vs observed probability of y <= 0.2*mu (QB pass yds; events / lines): tune 2020-22 0.0267 vs 0.0352 (52/1,479); validation 2023 0.0307 vs 0.0442 (22/498);
holdout 2024 0.0331 vs 0.0539 (27/501; M1 only scored); exposed 0.0373 vs 0.0547 (44/805). The underestimation reproduces in every window (predicted is 61-76% of observed: tune 76%, validation 69%, holdout 61%, exposed 68%), but with 22-52 events per window each single
estimate is imprecise.
Diagnosis (2018-2022, section 1.7): about 97% of near-zero games are early-exit games (attempts under half the trailing mean), the exit rate is non-stationary (3.5% to 7.3% by season), pre-game injury listing and roof add no
detectable signal, forecast weather could not be tested (93 QB rows with a forecast), and roughly 65% of exits were followed by a missed week or season end.
The explicit-exit mixture d1 moves the predicted tail probability in the right direction but not far enough: validation 0.0325 (M1 0.0307, observed 0.0442), exposed 0.0463 (M1 0.0373, observed 0.0547).
Its QB-tail dBrier is -0.00005 [-0.00011, +0.00002] in validation and -0.00021 [-0.00051, +0.00004] on exposed data; across all markets' tail events exposed -0.00011 [-0.00018, -0.00004] (d1) and -0.00011 [-0.00019, -0.00003] (d2).
Its all-line dBrier is +0.00003 (validation) and +0.00001 (exposed): no overall effect, and it fails R1, R2 and R4. **Verdict: the QB tail underestimation is real and is an early-exit phenomenon; the recency-weighted exit mixture is a
plausible but unconfirmed partial remedy; not demonstrated.** Quantile regression e makes the QB tail worse (0.0257 validation, 0.0295 exposed). Predicting who exits (pre-game) is not possible with the data tested.

### 2.5 Summary of findings
| Candidate | Verdict |
|---|---|
| a1 / a2 EB-MoM shrinkage | **negative**: method-of-moments k (about 4.5-8 games for the market prior across all windows, up to the 200 cap for tier priors) over-shrinks; worse than M1 on exposed data, worse ECE, worse low-line and tail Brier |
| a3 EB-MSE market | not demonstrated (all-line CI spans 0 in validation and exposed); low lines and tail worse |
| a4 EB-MSE tier | passed validation; did not hold up on exposed data (CI touches 0); not holdout-tested; not promoted |
| b workload x efficiency | passed validation; Bonferroni CI spans 0; exposed gain not distinguishable from 0; not holdout-tested; not promoted. Selected efficiency pseudo-count k0 was 320 for QB and RB and 160 for WR/TE in every window (grid 0-1280, so interior, not the largest); large values mean heavy shrinkage of per-player efficiency, consistent with little persistent signal |
| c new-starter pool | frozen by rule, **failed the one-shot 2024 holdout (not demonstrated)**; n = 176 / 199 / 299 flagged player-games (validation / holdout / exposed); QB flagged 8 / 4 / 10, too few to test |
| d1 / d2 exit mixture | no overall effect; small movement of the QB tail toward observed; not demonstrated |
| e quantile regression | best and most consistent (tune, validation, exposed all CI < 0, about -0.0017 to -0.0018 dBrier, -0.006 dLogLoss), but not advanced by the frozen rule, never scored on 2024; **no promotion**; research hypothesis for the next stage |
Nothing is promoted and no model improvement is demonstrated by the pre-registered procedure. Count of candidate-scorings: 9 on validation, 1 on the holdout, 9 on the exposed data (not selection).

### 2.6 Limitations and unverified items
- Accuracy against lines built from each player's own trailing mean (`floor(k*mu)+0.5`), not against sportsbook lines or prices (none owned). M0b (a constant per k) matches M1, so these Brier gains are over a league-rate constant;
  whether e's gain survives against real market lines (which already regress to the mean) is untested. No profit, EV or "edge" claim.
- Row set is players who appeared in the box score and cleared the usage floors; scratches/DNPs are not rows (a book would void those legs). Season-level walk-forward (the pool does not update inside a season; trailing features do).
- The evaluation rows overlap the POSTGAME-1126 rows (same floors; the M1 estimator reproduces its probabilities in a test), and 2023-24 had been used by POSTGAME for the M2-M4 features; (c) overlaps one of them.
- Weather: not assessed (no usable forecast coverage); the injury file for 2025+ has no timestamps (last row of the file is used as the final report).
- Quantile regression (e) under-covers the 90% interval (0.886-0.891); its linear form and left/right tail knots are an approximation; QB near-zero events get worse.
- The tie-break defect (2.1), candidates a3/a4/d1 designed after the development look, and the multiplicity of 9 are disclosed above; a 2024 look for e, b or a4 was not made.
- A one-line guard in `mom_shrinkage` (degenerate synthetic input) was added after validation; it cannot change any real-data run (the denominator is positive).

### 2.7 What a next stage could do
Pre-register e (and, if wanted, d1 for the QB tail) with the all-line scope, test on prospective 2026 week 12+ predictions logged before kickoff and, when historical prop prices exist, against market-implied probabilities.
Nothing in this stage changes a production gate, config, model or frozen version, and nothing here should be presented as a validated pick.
