# POSTGAME-1126 research validation (free local data only)

Paper research. No production file, config, `frozen_versions.json`, gate, qualification rule or SGP setting changed.
Nothing here is an edge or a validated pick. All numbers come from `nflbet.sgp_track.postgame_run` (stages `weather`,
`tune`, `validate`, `final`, `joint-*`, `r7`); the code is research-only inside `nflbet/sgp_track/` and is not
imported by production (tests enforce this). Reproduce: `sh scripts/run_py.sh -m nflbet.sgp_track.postgame_run <stage>`.

## Protocol (fixed before looking at results)
- Rows: QB pass yds, WR/TE rec yds, RB rush yds player-games, 2018-2026 regular season, using the same trailing-six
  mean (`mu`, prior games only) and the same volume/mu floors as the existing `analysis.py`.
- Lines: X = floor(k*mu)+0.5, k = 0.5, 0.8 (low), 1.0 (mid), 1.3, 1.6 (high), plus a near-zero tail event y <= 0.2*mu
  and an 80% central interval. Hit = y >= X.
- Chronological walk-forward: the pool for each test season uses only strictly earlier seasons.
  Tune = test 2021-2023; validate = 2024; **final = 2025 and 2026 weeks 1-11, evaluated once** after the accept/reject
  rule was fixed (2026 week 12 = the 11/26 games, excluded from all aggregate metrics; nothing was tuned on them).
- Accept rule: a feature (change vs the M1 trailing-six pool) is accepted only if pooled over all lines its paired
  Brier difference has a game-cluster-bootstrap 95% CI entirely below 0 in tune AND in validate.
- Models: M0 player-blind empirical y pool; M1 existing trailing-six ratio pool; M2 ratio pool conditioned on weather
  bucket (indoor / mild / cold <40F / windy >=15 mph; pools < 200 rows fall back to M1); M3 conditioned on role change
  (pools < 30 fall back); M4 conditioned on opponent defence (tough/avg/soft by trailing-8 yards allowed vs league, +/-7%).
- Rows in score tables are *lines* (about 6 per player-game, strongly correlated); CIs resample whole games.
- Blockers: **market prices are not available historically** (no alt-line or prop price history locally), so no
  market-implied-probability baseline and no profit/EV claim is possible. r7 can only be compared on the 18 lines of
  11/26 (below). Precipitation is not in the data; neither are gusts vs sustained wind, forecasts (recorded weather
  is a proxy for a forecast, so forecast error is not modelled), routes, pressure or coverage (FTN is 2026-only).
  Weather coverage: `temp/wind` is recorded for only part of some seasons (e.g. 2022: 107 games, 2023: 158, 2026: 45 of 272); the "unknown" bucket (about 10% of player-games) is not used by M2.

## (A) Historical weather effects (estimated on 2018-2023; 2024 shown as replication)
Mean of outcome / the player's trailing-six mean (ratio), by bucket, with the difference vs mild outdoors and
game-cluster bootstrap 95% CI (2018-2023):
| Metric | windy (>=15 mph) vs mild | cold (<40F) vs mild | indoor vs mild |
|---|---|---|---|
| QB pass yds ratio (n windy 220 QB games) | -0.094 [-0.149, -0.038] | -0.016 [-0.063, +0.035] | +0.031 [-0.004, +0.064] |
| WR/TE rec yds ratio (n windy 750) | -0.097 [-0.153, -0.029] | -0.027 [-0.082, +0.033] | +0.048 [+0.015, +0.085] |
| QB pass TDs per game | -0.096 [-0.277, +0.089] | +0.009 [-0.162, +0.182] | +0.157 [+0.050, +0.263] |
| QB completion rate | -0.017 [-0.030, -0.004] | -0.020 [-0.035, -0.006] | +0.016 [+0.008, +0.024] |
| Team RB carries / trailing | -0.011 [-0.045, +0.024] | -0.002 [-0.037, +0.031] | +0.008 [-0.016, +0.030] |
Findings: sustained wind >= 15 mph cut passing and receiving yards by about 9-10% (CI roughly -3% to -15%) and
completion rate by 1.7 points; no detectable effect on team rush volume or passing TDs (CIs include 0, TD n is
small). 2024 (windy n = 28 QB games) points the same way for receiving (-14%) but is too small to confirm. These are
average effects of a coarse >= 15 mph bucket: the 11/26 KC@BUF gusts of 30-37 mph are far outside what this bucket
measures, and gust-vs-sustained and precipitation are not in the data.

## (E) Alt-line distribution estimator: calibration and baselines
Pooled over all lines (Brier / log loss; n lines in parentheses):
| Stage | M0 blind | M1 trailing-six | M2 weather | M3 role | M4 opp |
|---|---|---|---|---|---|
| Tune 2021-23 (52,704) | .1911 / .5641 | .1797 / .5364 | .1797 / .5363 | .1797 / .5363 | .1795 / .5358 |
| Validate 2024 (17,388) | .1935 / .5698 | .1806 / .5386 | .1803 / .5382 | .1807 / .5390 | .1801 / .5376 |
| Final 2025-26 (27,906) | .1903 / .5622 | .1771 / .5305 | .1768 / .5297 | .1771 / .5304 | .1768 / .5297 |
M1 beats the player-blind baseline in every stage: paired Brier difference -0.0114 [-0.0134, -0.0094] (tune), -0.0130
[-0.0162, -0.0099] (validate), -0.0132 [-0.0158, -0.0105] (final). Stable across seasons (per-season Brier
2021 .1791, 2022 .1802, 2023 .1799, 2024 .1806, 2025 .1752, 2026 .1802 for M1).

Paired Brier difference vs M1, all lines (negative = better), 95% CI:
| Feature | Tune | Validate | Final (one look) | Decision |
|---|---|---|---|---|
| M2 weather | -0.00003 [-0.00023, +0.00019] | -0.00023 [-0.00072, +0.00028] | -0.00030 [-0.00063, +0.00003] | **rejected** (CI spans 0 in tune and validate) |
| M3 role change | -0.00004 [-0.00018, +0.00009] | +0.00017 [-0.00002, +0.00040] | -0.00004 [-0.00020, +0.00013] | **rejected** (worse on validate) |
| M4 opponent | -0.00027 [-0.00060, +0.00006] | -0.00044 [-0.00094, +0.00009] | -0.00033 [-0.00075, +0.00010] | **rejected** (CI spans 0; consistent sign, magnitude ~0.0003-0.0004) |
Rejected means not adopted. Do not read the consistent negative signs as evidence of an effect; they are not
distinguishable from zero under the rule written down in advance.

Adverse weather (windy or cold rows), M2 vs M1: tune -0.00039 [-0.00120, +0.00040] (n 8,154 lines), validate -0.00095
[-0.00330, +0.00191] (n 2,520), final -0.00353 [-0.00582, -0.00130] (n 2,748). Windy rows only: tune -0.0012
[-0.0031, +0.0006] (3,636), validate -0.0025 [-0.0091, +0.0039] (960), final -0.0078 [-0.0123, -0.0029] (1,140).
The final-stage adverse-weather gain is the only place a feature clears zero, but it is a subset not named in the
accept rule, it did not clear zero in tune or validate, and the games are few (~190 windy player-games). Status: **not
accepted; a candidate for prospective re-test**, i.e. the data are consistent with a real windy-game shift but this
run does not demonstrate it by the pre-set rule. No model improvement is demonstrated.

Calibration of M1 by market and threshold (mean predicted vs observed hit rate), final 2025-26: QB pass yds k=0.5
.905/.902, 0.8 .692/.686, 1.0 .474/.483, 1.3 .185/.181, 1.6 .051/.050; RB rush yds .718/.741, .521/.523, .407/.404,
.262/.248, .159/.150; WR/TE rec yds .696/.693, .511/.503, .399/.381, .268/.250, .170/.169. Tune and validate are
similar (largest gap 0.035: QB k=0.8 in 2024, .698 vs .663, n=501). Low alternate lines are calibrated on average,
but a high hit rate (QB k=0.5 about 90%) is not safety: the fixed-rate tail events matter below.

Near-zero tail (y <= 0.2*mu), M1 predicted vs observed: QB pass yds .029/.038 (tune), .033/.054 (validate), .037/.055
(final, 44 events in 805 games); RB .108/.110, .107/.101, .105/.083; WR/TE .127/.122, .126/.126, .125/.125. **The
QB near-zero tail is underestimated in all three stages (about 30-50% too rare)**; RB and WR/TE tails are fine.
Per-QB sample is small (events are early exits, blowouts, benchings); no feature was found to explain it.

Interval coverage (80% central interval): M1 .802 (tune), .810 (validate), .802 (final); M0 blind .819, .815, .826.
By market (final): QB .789, RB .823, WR/TE .796. Windy rows M1 .794 in tune; weather conditioning moved coverage by
at most 0.01.

## (B) Role-change uncertainty (top holder Out)
Flag: a non-holder on a team whose trailing-4 top carry/target holder (>= 20% share) is on the Out list; selection
uses only the pregame injury report and prior usage. Flagged rows (WR/TE/RB filtered): 762 lines (127 player-games)
in tune, 186 (31) in validate, 612 in final. M3 uses the ratio pool of earlier flagged rows (min 30).
- Pooled effect: rejected (above). On flagged rows only, M3 vs M1: tune -0.0029 [-0.0118, +0.0064], validate +0.0146
  [-0.0032, +0.0273] (worse; M3 predicted .437 vs .317 observed hit rate), final -0.0014 [-0.0103, +0.0059].
- 80% interval coverage on flagged rows: M1 .732 (tune, n=127), .839 (validate, n=31); M3 .772 and .871. Neither is
  distinguishable from 80% except tune M1, where it is too narrow: role-change players are under-dispersed by the
  plain trailing-six pool in tune, but this did not replicate (n=31).
- Honest conclusion: the flagged events are too few (and concentrated in a few teams) to estimate a role-change
  distribution; a wider distribution is **not demonstrated**. The 11/26 case itself shows the flag is incomplete:
  Emmett Johnson (Walker out) was not flagged (no trailing share >= 20% holder match) and Milton had no trailing row.

## (G) Joint probability (shared game-level factor)
Method: marginals = ratio pools fit on the earlier-season *pairs themselves* (this fixed an early version that used
all-player pools and mis-stated a WR1's marginal; that fix was made on tune/validate data, before the final);
dependence = one-factor Gaussian copula with rho estimated from same-game randomised-PIT residuals of earlier seasons
(rho: QB-WR1/TE1 about +0.30 to +0.40, opposing QBs +0.06 to +0.25, RB1 vs own QB -0.14 to -0.02, varying by season
as more data accumulate); windy-game rho estimated separately when >= 60 training pairs. Simulation: 20,000 draws per
rho. Combos are pregame-selected (QB by volume, the team's WR1/TE1 or RB1 by trailing volume) and require the
player to have a stat row (DNP survivorship, which a book would void, cannot be removed).
Out of sample paired Brier difference joint minus independent (negative = joint better), pairs n, hit rate,
mean p independent / joint:
| Combination | Tune 2021-23 | Validate 2024 | Final 2025-26 |
|---|---|---|---|
| Both QBs 175+ | -0.0010 [-0.0018,-0.0002] n618 hit .607 p .547/.556 | -0.0001 [-0.0014,+0.0012] n202 | -0.0006 [-0.0016,+0.0004] n332 hit .569 p .509/.517 |
| QB & WR1/TE1 both >= 0.8 mu | -0.0059 [-0.0084,-0.0032] n1414 hit .470 p .388/.440 | -0.0033 [-0.0082,+0.0018] n469 hit .452 p .395/.450 | -0.0022 [-0.0062,+0.0019] n760 hit .442 p .395/.448 |
| QB & WR1/TE1 both >= 1.0 mu | -0.0054 [-0.0081,-0.0024] n1414 hit .277 p .204/.267 | -0.0049 [-0.0103,+0.0003] n469 hit .275 p .205/.272 | -0.0041 [-0.0083,-0.0002] n760 hit .270 p .206/.270 |
| RB1 & own QB, 0.8 / 1.0 | +0.0005 / -0.0005 | -0.0000 / +0.0002 | +0.0003 / +0.0002 (all CIs span 0) |
Takeaways: for a QB and his top receiver, treating the legs as independent **understates** the joint hit rate by
roughly 7-8 points at 0.8*mu (p_ind .39 vs observed .44-.47) and 6-7 points at 1.0*mu; the copula closes most of the gap
(p_joint .44-.45 vs .44-.47; .27 vs .27-.28) and improves Brier in all three stages, significantly in tune and in the 1.0 line
in final, but the validate/final CIs for the 0.8 line include 0, so the improvement is **directionally consistent
but not significant by the strict rule** on 2024 alone. RB1-QB (weak negative rho) and both-QBs (weak positive rho)
show no usable gain. Residual error: all three joint hit rates are still somewhat above the joint probability
in tune (marginals slightly low), so the model is not perfectly calibrated either.
**Weather-correlated failure is NOT captured**: windy-game pairs hit far less often than predicted by either
approach (final windy n=33 pairs, QB+WR1 1.0: observed .061 vs p_ind .207 vs p_joint .269; both-QBs n=14 observed .214 vs
p_ind .517), and the joint model is *worse* than independence there (final dBrier +0.0222 [+0.0114, +0.0298] and
+0.0165 [+0.0050, +0.0268]; windy CIs tiny n). Reason: the failure is a level shift in both marginals (a shared
weather factor), which the unconditioned marginals ignore, and a larger windy rho does not fix that. A joint
model with weather-conditioned marginals (M2 feeding the copula) was not run in this task; it is the obvious next step.
Same-game parlays stay disabled; this does not pass an independent validation for pricing multi-leg tickets
(no prices exist to compare to, and the windy-failure case is worse than independence).

## r7 overlap (11/26 only; n tiny, not used for any decision)
Over-side yardage lines from the r7 champion rows (created 20:07Z, pregame) that match free-data players, outcomes
from the box score: n = 18; Brier r7 0.2966, M1 trailing-six 0.2767, constant 0.5 0.2500; hit rate 0.333. The
difference between 0.2966 and 0.2767 is far inside the sampling noise at n = 18 (and correlated within games).

## C, D, F (minimal)
- C opponent adjustment: implemented as M4 above; rejected under the rule (small consistent gain, CI spans 0).
  Pressure rate, OL, coverage and pace features are not available historically.
- D possession-level game-script simulation: **not implemented**. Needs 2018-2025 play-by-play; only a partial 2026 PBP
  file (ending 11/16) is local. Not attempted to avoid an unvalidated simulator.
- F TD model: **not implemented**. Needs red-zone/goal-line usage history (PBP). TD legs stay unpriced. Observed:
  of 29 logged legs 5 were TD legs.

## Limitations
- Weather is recorded game weather, not a forecast; no precipitation or gust data; 2022 and 2026 coverage is low.
- All line-level n are inflated by within-player-game correlation; bootstrap CIs are by game.
- No historical prices: no market baseline, no EV, no profitability statement; "no model improvement demonstrated".
- r7 comparison covers 18 lines from one day.
- The 2026 final stage has 11 weeks; 11/26 games are excluded from aggregates.
