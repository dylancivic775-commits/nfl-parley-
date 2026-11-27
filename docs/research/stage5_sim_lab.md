# STAGE5-SIM: research-only possession-level football simulator

**Status: research-only. The realism gates FAILED on 2023, on the 2024 holdout and on the 2025-26 exposed set. The
simulator is NOT yet fit for probability estimation.** Part (b) (alt-line calibration vs stage-3/4 baselines; joint
probabilities vs independence and the POSTGAME copula) was NOT run, by the pre-registered rule
(`evaluation_protocol.md`, Stage 5). No model improvement is claimed (not demonstrated). Production SGPs stay disabled;
no production code, config, frozen version or gate was touched. Nothing here is a pick or a validated price.

## 1. Audit of earlier work (done before building)
* `nflbet/sim/lab.py` (existing "Simulation Lab"): a fictional-world harness (hidden vault, fictional market,
  hash-chained tickets). It does not simulate football plays. Left intact; not imported or duplicated.
* `research_data`: pbp 2018-2026, the registry leakage guard (`assert_pregame_features`, reused), forecast weather subset
  (226 outdoor games from 2022 only; coverage file `data/research/weather_coverage.json`: 44 requests, 12 failed,
  stopped early).
* `research_models`: reused `load_panel` (positions) and `load_injuries` (final pregame report per player-week).
* `research_td` (team-TD and player-share components) and `sgp_track` (POSTGAME-1126 copula): reviewed. Their design
  (trailing 8-game windows, pseudo-count shrinkage, market-implied team points) was carried over conceptually; they are NOT
  imported because they are only needed for part (b), which did not run.
* Isolation: `nflbet/research_sim/` is not imported by any production file; tests extend the research-only allow-list
  (`tests/test_research_data.py`, `tests/test_research_models.py`, `tests/test_research_sim.py`).

## 2. Design
* **Level: drive level for the state machine, play level for allocation.** State = score, regulation clock
  (game seconds, half boundaries), possession, field position at drive start. A drive draws its outcome (TD, FG, punt,
  turnover, defensive TD, end of half) from a multinomial logit on start yard line, score difference, time left in the
  half, trailing offence/defence points per drive and market-implied team points; then (plays, elapsed seconds, yardage
  ratio) are resampled jointly from an empirical pool conditioned on outcome x lead state (trail >8, trail, lead <=8,
  lead >8) x late-half. This keeps the score/clock identities exact and uses clean nflverse drive labels. **Down and
  distance, first downs, penalties and fourth-down decisions are NOT modelled** (a play-level chain would need models
  that could not be validated here). Overtime is not simulated (OT games excluded from scoring).
* **Run/pass** logit on score difference, quarter 4, time left, two-minute interaction, field position, red zone, goal
  line; applied with the drive-start state (trailing teams pass more; they also run faster through the clock pools).
* **Players:** per-simulated-game Dirichlet draw (concentration `conc`, selected 5) around trailing 8-game target and
  carry shares (top 8 receivers, top 5 rushers, "other" bucket); Out/Doubtful on the last pregame report removed; QB1 =
  the trailing-attempt leader among available QBs (no in-game QB changes). Per-play yards: empirical pools by play type and
  field bucket, rescaled so a drive's player yards match the drive yardage target, times a shrunk (30 targets / 60
  carries) per-player efficiency factor normalised to share-weighted mean 1. TDs are credited to a drawn receiver or
  rusher. QB passing yards = sum of the team's receiver yards, so player outcomes are jointly consistent and correlated.
* **Weather:** not used in the fit (forecast subset starts 2022, partial: 226 of ~900 outdoor games), stated, not hidden.
* Fit: drives and plays 2018-2022 only; XP/2-pt rates from the fit seasons. Seeds: per game crc32(game_id) + constant.

## 3. Protocol, looks and sample sizes
Pre-registered in `evaluation_protocol.md` (committed before 2023/2024/exposed scoring). Looks, all in
`stage5_look_log.jsonl`: two debugging runs on 2022 (fit 2018-21) before the tuning grid, which changed the design
once (efficiency normalisation, because the first run inflated yards); tune grid conc {5,15,50} (mean player-PIT KS D
0.142, 0.148, 0.170; 5 selected; marginal differences, so the choice is weak); validate 2023; holdout 2024 (one shot,
with the stage-4 caveat); exposed 2025 + 2026 wk 1-11. 100 simulated games per real game. Games scored: 258 (2023),
254 (2024), 409 (exposed) after dropping overtime games and games where a team lacked pregame history/QB. Raw result
JSON: `docs/research/stage5_results/`. PIT values are randomised for ties.

## 4. Results (real numbers; failures included)

#### validate (2018-2022 fit; 258/259 games; 100 sims/game; conc 5.0); realism_pass=False

| quantity | actual | sim | bias (actual-sim) [95% CI] | PIT 80% cov [CI] | PIT KS p | CRPS [CI] | gates |
|---|---|---|---|---|---|---|---|
| total_points | 43.14 | 44.11 | -0.98 [-2.57, 0.65] | 0.802 [0.754, 0.851] | 0.056 | 7.37 [6.71, 8.09] | bias pass, cov pass |
| team_points | 21.57 | 22.06 | -0.49 [-1.28, 0.39] | 0.791 [0.756, 0.825] | 0.306 | 5.27 [4.95, 5.63] | bias pass, cov pass |
| margin | 2.84 | 1.42 | 1.43 [-0.23, 3.18] | 0.756 [0.707, 0.805] | 0.050 | 7.53 [6.81, 8.33] | bias pass, cov pass |
| plays_per_game | 123.67 | 123.74 | -0.07 [-1.01, 0.80] | 0.876 [0.827, 0.925] | 0.135 | 4.23 [3.90, 4.59] | bias pass, cov FAIL |

margin vs spread: actual mean(margin-spread) 1.25, sim -0.17; SD actual 13.27; corr(sim mean margin, spread) 0.970 vs corr(actual margin, spread) 0.436

| drive outcome | actual [CI] | sim | gate |
|---|---|---|---|
| TD | 0.204 [0.192, 0.215] | 0.211 | pass |
| FG | 0.150 [0.140, 0.159] | 0.138 | pass |
| PUNT | 0.372 [0.358, 0.386] | 0.395 | FAIL |
| TO | 0.194 [0.183, 0.203] | 0.181 | pass |
| DTD | 0.012 [0.009, 0.015] | 0.012 | pass |
| EOH | 0.070 [0.066, 0.073] | 0.062 | pass |

| pass rate, drive-start score diff | actual [CI] | sim | gate |
|---|---|---|---|
| <=-9 | 0.680 [0.664, 0.696] | 0.675 | pass |
| -8..-1 | 0.608 [0.595, 0.622] | 0.604 | pass |
| 0 | 0.564 [0.549, 0.578] | 0.565 | pass |
| 1..8 | 0.536 [0.524, 0.550] | 0.555 | pass |
| >=9 | 0.472 [0.451, 0.491] | 0.471 | pass |

| player marginal | n | actual mean | sim mean | ratio [CI] | PIT80 cov [CI] | PIT KS D | near-zero tail actual [CI] | tail sim | pooled KS D (p) | gates (mean/cov/tail) |
|---|---|---|---|---|---|---|---|---|---|---|
| QB pass yds | 469 | 190.6 | 225.3 | 0.85 [0.80, 0.89] | 0.595 [0.559, 0.631] | 0.227 | 0.181 [0.147, 0.215] | 0.000 | 0.207 (0.000) | False/False/False |
| RB rush yds | 499 | 51.8 | 62.8 | 0.82 [0.78, 0.87] | 0.756 [0.720, 0.791] | 0.110 | 0.152 [0.122, 0.184] | 0.088 | 0.106 (0.007) | False/True/False |
| WR rec yds | 514 | 61.0 | 57.9 | 1.05 [0.99, 1.12] | 0.862 [0.827, 0.896] | 0.143 | 0.146 [0.115, 0.177] | 0.244 | 0.163 (0.000) | True/False/False |

Failed gates: ['plays_per_game_pit80', 'drive_PUNT', 'QB pass yds_mean', 'QB pass yds_pit80', 'QB pass yds_tail', 'RB rush yds_mean', 'RB rush yds_tail', 'WR rec yds_pit80', 'WR rec yds_tail'] ; min clock 0.0

#### holdout (2018-2022 fit; 254/256 games; 100 sims/game; conc 5.0); realism_pass=False

| quantity | actual | sim | bias (actual-sim) [95% CI] | PIT 80% cov [CI] | PIT KS p | CRPS [CI] | gates |
|---|---|---|---|---|---|---|---|
| total_points | 45.21 | 45.38 | -0.17 [-1.69, 1.31] | 0.827 [0.778, 0.876] | 0.440 | 6.82 [6.20, 7.50] | bias pass, cov pass |
| team_points | 22.61 | 22.69 | -0.08 [-0.86, 0.67] | 0.803 [0.768, 0.838] | 0.967 | 5.06 [4.75, 5.38] | bias pass, cov pass |
| margin | 1.80 | 1.42 | 0.39 [-1.25, 1.93] | 0.783 [0.734, 0.833] | 0.511 | 7.32 [6.66, 8.03] | bias pass, cov pass |
| plays_per_game | 121.76 | 123.82 | -2.06 [-2.95, -1.14] | 0.890 [0.841, 0.939] | 0.000 | 4.23 [3.89, 4.58] | bias FAIL, cov FAIL |

margin vs spread: actual mean(margin-spread) 0.26, sim -0.13; SD actual 12.90; corr(sim mean margin, spread) 0.968 vs corr(actual margin, spread) 0.506

| drive outcome | actual [CI] | sim | gate |
|---|---|---|---|
| TD | 0.224 [0.213, 0.236] | 0.221 | pass |
| FG | 0.160 [0.150, 0.171] | 0.140 | FAIL |
| PUNT | 0.349 [0.335, 0.364] | 0.382 | FAIL |
| TO | 0.187 [0.177, 0.197] | 0.183 | pass |
| DTD | 0.010 [0.008, 0.013] | 0.012 | pass |
| EOH | 0.069 [0.066, 0.073] | 0.062 | pass |

| pass rate, drive-start score diff | actual [CI] | sim | gate |
|---|---|---|---|
| <=-9 | 0.685 [0.670, 0.701] | 0.676 | pass |
| -8..-1 | 0.584 [0.571, 0.597] | 0.602 | pass |
| 0 | 0.547 [0.532, 0.559] | 0.567 | FAIL |
| 1..8 | 0.542 [0.527, 0.556] | 0.555 | pass |
| >=9 | 0.444 [0.423, 0.464] | 0.471 | FAIL |

| player marginal | n | actual mean | sim mean | ratio [CI] | PIT80 cov [CI] | PIT KS D | near-zero tail actual [CI] | tail sim | pooled KS D (p) | gates (mean/cov/tail) |
|---|---|---|---|---|---|---|---|---|---|---|
| QB pass yds | 476 | 177.6 | 228.0 | 0.78 [0.74, 0.82] | 0.592 [0.557, 0.628] | 0.257 | 0.231 [0.193, 0.271] | 0.000 | 0.244 (0.000) | False/False/False |
| RB rush yds | 485 | 53.2 | 64.7 | 0.82 [0.77, 0.87] | 0.736 [0.700, 0.772] | 0.141 | 0.202 [0.165, 0.239] | 0.089 | 0.138 (0.000) | False/False/False |
| WR rec yds | 504 | 56.8 | 56.9 | 1.00 [0.94, 1.06] | 0.881 [0.846, 0.916] | 0.121 | 0.155 [0.125, 0.187] | 0.245 | 0.139 (0.000) | True/False/False |

Failed gates: ['plays_per_game_bias', 'plays_per_game_pit80', 'drive_FG', 'drive_PUNT', 'passrate_0', 'passrate_>=9', 'QB pass yds_mean', 'QB pass yds_pit80', 'QB pass yds_tail', 'RB rush yds_mean', 'RB rush yds_pit80', 'RB rush yds_tail', 'WR rec yds_pit80', 'WR rec yds_tail'] ; min clock 0.0

#### exposed (2018-2022 fit; 409/409 games; 100 sims/game; conc 5.0); realism_pass=False

| quantity | actual | sim | bias (actual-sim) [95% CI] | PIT 80% cov [CI] | PIT KS p | CRPS [CI] | gates |
|---|---|---|---|---|---|---|---|
| total_points | 45.57 | 46.09 | -0.52 [-1.84, 0.78] | 0.778 [0.739, 0.816] | 0.357 | 7.41 [6.90, 7.93] | bias pass, cov pass |
| team_points | 22.79 | 23.05 | -0.26 [-0.88, 0.36] | 0.790 [0.762, 0.817] | 0.705 | 5.17 [4.94, 5.42] | bias pass, cov pass |
| margin | 1.54 | 1.39 | 0.15 [-1.02, 1.39] | 0.792 [0.753, 0.831] | 0.949 | 7.20 [6.74, 7.68] | bias pass, cov pass |
| plays_per_game | 120.26 | 123.99 | -3.73 [-4.48, -3.00] | 0.824 [0.785, 0.863] | 0.000 | 4.73 [4.43, 5.03] | bias FAIL, cov pass |

margin vs spread: actual mean(margin-spread) 0.06, sim -0.09; SD actual 12.42; corr(sim mean margin, spread) 0.974 vs corr(actual margin, spread) 0.513

| drive outcome | actual [CI] | sim | gate |
|---|---|---|---|
| TD | 0.229 [0.219, 0.240] | 0.226 | pass |
| FG | 0.161 [0.154, 0.169] | 0.140 | FAIL |
| PUNT | 0.342 [0.331, 0.353] | 0.377 | FAIL |
| TO | 0.190 [0.182, 0.198] | 0.183 | pass |
| DTD | 0.010 [0.008, 0.012] | 0.012 | pass |
| EOH | 0.068 [0.065, 0.071] | 0.062 | pass |

| pass rate, drive-start score diff | actual [CI] | sim | gate |
|---|---|---|---|
| <=-9 | 0.673 [0.660, 0.686] | 0.676 | pass |
| -8..-1 | 0.594 [0.584, 0.603] | 0.603 | pass |
| 0 | 0.547 [0.536, 0.557] | 0.566 | pass |
| 1..8 | 0.527 [0.516, 0.538] | 0.556 | FAIL |
| >=9 | 0.453 [0.437, 0.468] | 0.470 | pass |

| player marginal | n | actual mean | sim mean | ratio [CI] | PIT80 cov [CI] | PIT KS D | near-zero tail actual [CI] | tail sim | pooled KS D (p) | gates (mean/cov/tail) |
|---|---|---|---|---|---|---|---|---|---|---|
| QB pass yds | 739 | 185.9 | 229.6 | 0.81 [0.77, 0.84] | 0.643 [0.614, 0.672] | 0.211 | 0.187 [0.158, 0.217] | 0.000 | 0.211 (0.000) | False/False/False |
| RB rush yds | 773 | 55.1 | 66.7 | 0.83 [0.79, 0.87] | 0.771 [0.743, 0.799] | 0.122 | 0.154 [0.129, 0.180] | 0.083 | 0.129 (0.000) | False/True/False |
| WR rec yds | 808 | 52.9 | 55.9 | 0.95 [0.90, 1.00] | 0.881 [0.854, 0.909] | 0.100 | 0.172 [0.146, 0.198] | 0.244 | 0.116 (0.000) | False/False/False |

Failed gates: ['plays_per_game_bias', 'drive_FG', 'drive_PUNT', 'passrate_1..8', 'QB pass yds_mean', 'QB pass yds_pit80', 'QB pass yds_tail', 'RB rush yds_mean', 'RB rush yds_tail', 'WR rec yds_mean', 'WR rec yds_pit80', 'WR rec yds_tail'] ; min clock 0.0

## 5. Interpretation
* **What works:** score, total, team-score and margin distributions are close and mostly pass (2023 total bias -0.98
  [-2.57, 0.65]; 2024 -0.17); drive TD/turnover/defensive-TD/end-of-half rates and pass rate by score difference are close.
  The relation to the market is NOT reproduced as a skill: simulated margin tracks the spread almost mechanically (corr ~0.97)
  while actual margins correlate ~0.44-0.51 with it; the real game-to-game spread of outcomes around the line (SD ~13) comes
  only from the simulation's own noise. Power is limited: one season cannot resolve total-points biases below ~1.6 pts.
* **What fails:** (1) punt rate (sim too high, +2 to +3 pp) and, in 2024/2025-26, FG rate (sim ~2 pp low); (2) plays
  per game in 2024 (-2.1 plays, CI excludes 0) and 80% coverage too wide for plays (0.88-0.89), i.e. the play-count
  pools are too dispersed or too slow; (3) player marginals: QB1 passing yards are over-predicted by ~15-20% (ratio 0.78-0.85) and RB1 rushing
  by ~18% because the simulator cannot represent QB1/RB1 not playing or leaving early, injury-shortened games or garbage-time
  benching (actual near-zero tail 15-23% vs sim 0% for QB, 8-9% for RB); WR1 mean is fine but 80% coverage is too wide
  (0.86-0.88) and the near-zero tail is under-represented (0.24 vs 0.15 actual: the sim has MORE near-zero WR games than
  real, since 'other' bucket and Dirichlet noise move volume around). (4) Pooled two-sample KS on y/trailing-mean rejects
  for all three markets in every season.
* The weak spots are structural (no in-game player exit, no down/distance, no weather, drive pools do not condition on team
  pace), not tuned away. They were not repaired after 2023 was scored (that would be tuning on validation data).
* **Label:** research-only, no proven edge, not fit for probability estimation. Joint probabilities (QB+WR1 over, both QBs
  over, RB rush over + own QB pass under) were not evaluated: **not done**, by the protocol rule.

## 6. Limitations / unverified
No down-and-distance; no OT; no QB/RB game exit; weather unused; single hyperparameter chosen on one dev season with tiny
differences; the gate "fail only if CI excludes AND effect > tolerance" is lenient by design and several gates were
under-powered; clock after the last drive is handled by truncation (end-of-half share 6.2-6.4% vs 7.0% actual).
Reproduce: `python -m nflbet.research_sim.run validate --sims 100 --conc 5` (needs local `data/research/raw`, gitignored).
