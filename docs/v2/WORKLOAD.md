# V2 Stage 2: workload engine (opportunity x efficiency)

> **VERDICT (Stage 2 review F1): No improvement over the production champion is demonstrated.** 2024 and 2025 are development data (the prototype constants were set by the coordinator on 2020-2025 data, and the pinned champion parameters were trained on 2018-2025); 2026 (partial, through week 11) is the only holdout, and there the compound engine is not significantly different from the champion in any of the four stats. The pooled 2025-26 gains below are exploratory and uncorrected for multiplicity. The gains over the season-ratio baseline are baseline gains, not champion gains (the champion is significantly better on passing yards in 2024; receptions are n.s. everywhere). The engine is NOT adopted for production on this evidence; downstream V2 code treats the compound engine and the champion as peer models.

Research only. Code: `research/v2/workload.py` (engine), `research/v2/validate_workload.py` (validation), tests `research/v2/tests/test_workload.py`. Full tables: `research/v2/results/workload.md` / `.json`. Nothing in `nflbet/`, config, gates or frozen versions was changed.

## Method

For each player-game (inputs strictly prior: earlier weeks of the same season; parameters from earlier seasons only):

1. Team volume forecast: the team's prior mean targets / carries / pass attempts, shrunk to the league mean with 4 pseudo-games.
2. Player share: 50/50 blend of the recency-0.84 share and the cumulative share (shrunk to a position prior), times team volume = opportunity mean.
3. Opportunity ~ NegBin(mean, dispersion fitted on training seasons only).
4. Production: per-unit outcomes resampled from training-season play-by-play (receiving yards per target including incompletions, by position; rushing yards per carry for RBs; passing yards per attempt excluding sacks), scaled by the player's shrunk prior yards per unit relative to the pooled mean. Receptions = Binomial(targets, shrunk catch rate).
5. `prob_at_least(samples, thresholds)` is monotone non-increasing in the threshold (same samples, plus a cumulative-minimum guard). Observed violations: 0.
6. Optional QB partial-game mixture: with a training-estimated probability (2.4-2.9%), a QB's attempts are drawn from the empirical (attempts / prior mean) of his earlier-season partial games (attempts < cutoff x prior mean); dispersion is then fitted on non-partial games.

Evaluation: test seasons 2024, 2025, 2026 (2026 partial, through week 11), lines L = season-to-date prior mean x {0.2..1.4}, rounded as in the prototype (receptions to integers, yards to multiples of 5, minimum 1 / 5). Outcomes are conditional on the player having played (did_not_play is void). All methods are scored on identical (player-game, L) events. The 5-7 lines of a player-game share one outcome, so CIs bootstrap whole game clusters and whole player clusters (1000 resamples). Baselines: season_ratio (season-to-date mean x pooled training outcome/mean ratios), rec84_ratio (recency 0.84 mean), ratio_workload (receiving yards: recency targets x shrunk yards/target, as in Stage 1). Ratio methods round receptions to integers (the prototype did not for season_ratio, so numbers differ slightly).

Production champion benchmark: `nflbet/models/props.py` called read-only (`load_params` of `docs/results/prop_params_r6_20261123.json`, `build`, `sf`), history = last 12 prior games within 500 days. Two variants: `champion_pinned` (the frozen params, trained on 2018-2025, so they have already seen 2024 and 2025 outcomes; only 2026 is truly out of sample) and `champion_refit` (`fit_params` on seasons < test). The two are nearly identical because params are low-dimensional. The production role-check / injury PASS logic is not applied (it withholds a number, not changes it), and history comes from the corrected table (zero-stat games included), which may differ slightly from the live nflverse feed.

## Results (Brier; paired difference method minus reference, game-clustered 95% CI; reading uses BOTH game and player CIs)

| stat | season | events | season_ratio | rec84 | ratio_wl | compound | champ pinned | champ refit | compound vs season_ratio | compound vs champ_pinned |
|---|---|---|---|---|---|---|---|---|---|---|
| receiving_yards | 2024 | 12995 | 0.21288 | 0.21158 | 0.21025 | 0.2061 | 0.20644 | 0.20644 | -0.0068 [-0.008755, -0.004795] better | -0.0003 [-0.002356, 0.001697] n.s. |
| receptions | 2024 | 9069 | 0.1814 | 0.17937 | - | 0.17591 | 0.17653 | 0.1766 | -0.0055 [-0.006663, -0.004269] better | -0.0006 [-0.002125, 0.000941] n.s. |
| rushing_yards | 2024 | 4324 | 0.19309 | 0.19144 | - | 0.1935 | 0.1988 | 0.19876 | +0.0004 [-0.002254, 0.003244] n.s. | -0.0053 [-0.009784, -0.001151] n.s. |
| passing_yards | 2024 | 2555 | 0.14074 | 0.1354 | - | 0.13551 | 0.13061 | 0.13024 | -0.0052 [-0.008478, -0.001753] better | +0.0049 [0.001438, 0.008531] worse |
| receiving_yards | 2025 | 12676 | 0.20989 | 0.20813 | 0.20638 | 0.20286 | 0.20588 | 0.20583 | -0.0070 [-0.008933, -0.005201] better | -0.0030 [-0.005299, -0.000764] better |
| receptions | 2025 | 8864 | 0.17978 | 0.1778 | - | 0.17524 | 0.176 | 0.176 | -0.0045 [-0.005839, -0.00327] better | -0.0008 [-0.002467, 0.000746] n.s. |
| rushing_yards | 2025 | 4295 | 0.18573 | 0.18338 | - | 0.18061 | 0.183 | 0.18301 | -0.0051 [-0.007227, -0.002857] better | -0.0024 [-0.006509, 0.001679] n.s. |
| passing_yards | 2025 | 2534 | 0.14472 | 0.14235 | - | 0.14186 | 0.14061 | 0.1406 | -0.0029 [-0.005632, -0.000222] n.s. | +0.0013 [-0.00119, 0.00392] n.s. |
| receiving_yards | 2026 | 6154 | 0.20757 | 0.20954 | 0.20777 | 0.20393 | 0.20594 | 0.20581 | -0.0036 [-0.006422, -0.001038] better | -0.0020 [-0.005379, 0.001124] n.s. |
| receptions | 2026 | 4360 | 0.17803 | 0.17873 | - | 0.17424 | 0.17447 | 0.17443 | -0.0038 [-0.005636, -0.00211] better | -0.0002 [-0.002541, 0.002134] n.s. |
| rushing_yards | 2026 | 1939 | 0.1971 | 0.19634 | - | 0.19085 | 0.19747 | 0.19746 | -0.0062 [-0.010206, -0.001952] better | -0.0066 [-0.013724, 5e-06] n.s. |
| passing_yards | 2026 | 1239 | 0.14012 | 0.14027 | - | 0.13922 | 0.13875 | 0.1388 | -0.0009 [-0.005339, 0.003931] n.s. | +0.0005 [-0.003946, 0.004843] n.s. |
| receiving_yards | pooled_2025_2026 | 18830 | 0.20913 | 0.20859 | 0.20684 | 0.20321 | 0.2059 | 0.20582 | -0.0059 [-0.007411, -0.004355] better | -0.0027 [-0.004608, -0.000893] better |
| receptions | pooled_2025_2026 | 13224 | 0.17921 | 0.17811 | - | 0.17491 | 0.1755 | 0.17548 | -0.0043 [-0.005368, -0.003328] better | -0.0006 [-0.001921, 0.000662] n.s. |
| rushing_yards | pooled_2025_2026 | 6234 | 0.18926 | 0.18741 | - | 0.18379 | 0.1875 | 0.1875 | -0.0055 [-0.007399, -0.00335] better | -0.0037 [-0.007056, -3.7e-05] better |
| passing_yards | pooled_2025_2026 | 3773 | 0.14321 | 0.14166 | - | 0.14099 | 0.14 | 0.14001 | -0.0022 [-0.004674, 0.000253] n.s. | +0.0010 [-0.001264, 0.003464] n.s. |

'better' / 'worse' = both the game-clustered and the player-clustered CI exclude zero; otherwise 'n.s.'.

## QB partial-game tail

Cutoffs 0.3/0.4/0.5 x prior mean attempts were compared on 2024 only (2025/2026 not used for selection):

| cutoff | 2024 Brier | n >=0.95 | pred >=0.95 | obs >=0.95 |
|---|---|---|---|---|
| 0.3 | 0.1364 | 495 | 0.9705 | 0.9717 |
| 0.4 | 0.13666 | 437 | 0.972 | 0.9725 |
| 0.5 | 0.13703 | 405 | 0.9728 | 0.9704 |
| none | 0.13551 | 696 | 0.9815 | 0.9641 |

Selected cutoff 0.3 (lowest 2024 Brier among tails). In 2024 every tail variant has a slightly WORSE overall Brier than no tail (0.1364 vs 0.1355) but repairs the >=0.95 band (pred 0.971 vs obs 0.972; without tail 0.982 vs 0.964). Held-out 2025/2026 passing yards, >=0.95 band (pred/obs):

| method | 2025 | 2026 | 2025+26 Brier |
|---|---|---|---|
| compound | 0.981/0.943 (n=688) | 0.981/0.954 (n=327) | 0.14099 |
| compound_qbtail | 0.971/0.954 (n=439) | 0.970/0.952 (n=209) | 0.141 |
| champion_pinned | 0.982/0.948 (n=613) | 0.981/0.946 (n=296) | 0.14 |

The tail fixes the over-confident top band in 2025 and 2026 at no measurable Brier cost (paired difference vs no tail about 0, n.s.) but costs a little in 2024. It is therefore offered as an option (`qb_tail_frac`), not claimed as an improvement in accuracy; the result depends on one cutoff chosen from three candidates.

## What improved, what did not

* Receiving yards: compound beats the season-ratio baseline in 2024, 2025 and 2026 (both CIs exclude zero). Versus the champion: not distinguishable in 2024 and 2026, better in 2025 and pooled 2025-26 (see table readings).
* Receptions: compound beats the baseline all three seasons; against the champion the differences are about 0.0006 and not significant. The champion is as good.
* Rushing yards: compound beats the baseline in 2025 and 2026, not in 2024 (n.s.). The champion is not better than the baseline in any season. Versus the champion compound is better pooled 2025-26 (both CIs exclude zero); individual seasons are n.s. (2024's game CI excludes zero but the player CI does not).
* Passing yards: compound beats the baseline in 2024 only (n.s. in 2025/2026). The champion is as good or better than compound for passing (significantly better in 2024). Compound does not improve on the champion for passing yards.
* Calibration: high-probability bands are generally close to nominal for receiving yards, receptions and rushing yards; QB passing >=0.95 is over-confident for compound and for the champion (pred 0.98, obs ~0.947); the tail mixture removes most of that gap. 80% interval coverage is in the markdown tables (the baselines are overconfident for passing, around 0.78).
* Whether any of this beats the champion in a decision-relevant way is not demonstrated: gaps are 0.0005-0.007 Brier, mostly n.s. against the champion.

## Limitations

* No market prices were used: no edge or profit claim. Brier gains vs a baseline are about probability accuracy only.
* Outcomes are conditional on playing; availability, role changes and inactive risk are not modelled, and roles are not part of the engine. A listed-out player who would be void is simply not scored.
* 2026 is partial (through week 11, about 1/3 fewer events). 2024 and 2025 results for the pinned champion are in-sample for its parameters.
* Efficiency uses within-season cumulative stats only (no cross-season carryover) and positional priors fixed a priori (from the prototype, not tuned here); early-season games rely on those priors. Events require at least 4 prior games in the season.
* One Stage 1 table row (a player on two teams in one week) lets the second row see the first same-week row; a single row, noted in the tests.
* Lines are multiples of the player's own mean, not actual sportsbook lines; many events are far from the money.
* The QB tail cutoff was chosen from three candidates on one season of QBs (~365 player-games).
