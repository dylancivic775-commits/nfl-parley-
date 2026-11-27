# STAGE4-TD: research-only touchdown model

Status: **research-only, no proven edge.** Nothing here is wired into production, no frozen version, gate or config
changed, and no market price was used for scoring (there are no historical TD prices in the repo). Pre-registration,
partition rules and power are in `docs/research/evaluation_protocol.md` (stage-4 entries, committed before scoring).
Code: `nflbet/research_td/` (run: `sh scripts/run_py.sh -m nflbet.research_td {dev|validate|holdout|exposed|market}`).
Outputs: `docs/research/stage4_results/`; look log: `docs/research/stage4_look_log.jsonl`.

## 1. What was built
* **Team TD distribution:** offensive (rush + pass) TDs per team-game, Poisson regression on market-implied team total
  (`(total_line +/- spread_line)/2`, registered pregame-available) and/or trailing 16-game offence x opponent-defence TD rates
  shrunk to the league mean (8 pseudo-games). Spread/total are *market information*: the model's gain over a baseline
  without a team distribution is largely the market's game script, not independent knowledge.
* **Player share:** trailing (16 team games, shrunk by pseudo-count toward zero) shares of designed carries, red-zone
  (yardline_100 <= 20) and goal-line (<= 5) carries, targets, red-zone and goal-line targets; per-position non-negative
  least-squares weights fitted on training seasons. QB designed rushes are carries with `qb_scramble == 0`.
* **Availability:** Out = 0, Doubtful = training-season play rate, from the final pregame report; optional teammate-share
  redistribution (tested in tuning, not selected). Role-change widening is **simple widening**: gamma-mixing shape r = 4
  normally and 2 when same-position Out/Doubtful teammates held >= 10% of team opportunities. Stage-3 role-change methods
  were not reused (not validated for TDs).
* **P(anytime TD)** = `1 - (1 + mu/r)^-r`, `mu = a x lambda_team x share` (rush + receiving TDs; passing TDs excluded).
  **QB passing TD** 1+ / 2+ = negative binomial on `lambda_team x trailing pass-TD share x QB attempt share`
  (r from method of moments on training team-games).
* Reused: `research_data.registry` leakage guard, `research_models.metrics` (bootstrap, calibration, power) and
  `research_models.data` (injuries, positions). Not duplicated.

## 2. Sample sizes and power (stated before interpretation)
Primary population = players whose pregame trailing opportunities qualify (>= 3 carries+targets per game) and who are not
Out/Doubtful. Games are the bootstrap cluster (2000 resamples).

| Partition | Anytime player-games (available) | Games | QB pass player-games |
|---|---|---|---|
| Dev 2021-22 walk-forward | 6,382 | 543 | 972 |
| Validation 2023 | 3,036 | 272 | 485 |
| Holdout 2024 | 3,085 | 272 | 472 |
| Exposed 2025 + 2026 wk 1-11 | 4,783 | 435 | 759 |

Pre-registered power: minimum detectable Brier difference ~0.0018 per season (80% power, 5% two-sided; from the dev SE
0.000446 on 543 games scaled to 272). Observed differences vs the comparator (0.0025-0.0027) are only just above that,
so they are barely resolved: effect sizes are small.

## 3. Looks and multiple comparisons
96 tuning configs on 2018-22 (dev; free looks). **One** frozen candidate scored on 2023, **one** on 2024 (once), one on
exposed. Frozen: window 16, shrink 1, `mkt` team model, no redistribution, r = (4, 2). Dev-chosen comparator: B3. Because the
candidate was chosen on dev by Brier among 96, the dev margin is optimistic; the 2023/2024 numbers are not selected.

## 4. Results: anytime TD (candidate minus baseline; negative = candidate better; 95% game-cluster CI)
| Partition | vs B3 share-only (pre-registered comparator) Brier | log loss | vs B2 pos/role rate Brier | vs B1 trailing rate Brier |
|---|---|---|---|---|
| Validation 2023 | -0.0025 [-0.0040, -0.0010] | -0.0069 [-0.0109, -0.0027] | -0.0056 [-0.0078, -0.0033] | -0.0113 [-0.0146, -0.0080] |
| **Holdout 2024 (one shot)** | **-0.0027 [-0.0040, -0.0015]** | **-0.0067 [-0.0100, -0.0035]** | -0.0040 [-0.0058, -0.0021] | -0.0079 [-0.0117, -0.0042] |
| Exposed 2025-26 (secondary) | -0.0041 [-0.0051, -0.0031] | -0.0102 [-0.0128, -0.0076] | -0.0093 [-0.0110, -0.0076] | -0.0147 [-0.0175, -0.0119] |

Level scores (available players): 2023 Brier cand 0.1614, B3 0.1639, B2 0.1670, B1 0.1727; log loss 0.4970 / 0.5038 / 0.5127 /
0.5267. 2024 Brier 0.1699 / 0.1726 / 0.1738 / 0.1778; log loss 0.5186 / 0.5253 / 0.5285 / 0.5376. Mean predicted vs observed
hit rate: 2023 0.224 vs 0.223; 2024 0.228 vs 0.235; exposed 0.235 vs 0.230. B1 over-predicts (0.27-0.29 vs ~0.22-0.23).

**Accept rule met on both 2023 and 2024** (Brier and log-loss CIs entirely below 0 vs the best dev baseline B3, which was
itself fixed on dev). Per protocol this licenses only the label *research-only, no proven edge*. Promoted: nothing.

Calibration by probability bin (candidate, available players): 2023 ECE 0.0103 (B2 0.0103, B3 0.0254, B1 0.0524); 2024 ECE
0.0081 (B2 0.0099, B3 0.0129, B1 0.0620); exposed ECE 0.0185. Bins in 2024: [0,0.1) n=192 p 0.085 / hit 0.094; [0.1,0.2)
n=1190 0.154 / 0.164; [0.2,0.3) n=1005 0.246 / 0.245; [0.3,0.4) n=509 0.341 / 0.346; [0.4,0.5) n=183 0.434 / 0.475; [0.5,0.6)
n=6. Files `*_calibration.csv` and `*_calibration_by_position.csv` hold every bin and position. The top bins are
under-predicted in 2023 and 2024 (hit 0.49/0.48 vs p 0.44/0.43) but are small.

By position (Brier, cand vs B3): 2024 RB 0.1596 vs 0.1636; WR 0.1782 vs 0.1802; TE 0.1697 vs 0.1711; **QB 0.2247 vs 0.2234 (n=59,
not better)**. 2023 QB: cand 0.2438 vs B3 0.2440 vs B1 0.2332 (n=57): the QB anytime TD rows show no gain, and are
too few to say more. Gains come from RB/WR/TE.

Availability: all-rows comparison (including Out/Doubtful players, 3,185 in 2023, 3,282 in 2024) vs B3 is similar
(-0.0024 and -0.0026 Brier), so zeroing/down-weighting Out/Doubtful players is not separately demonstrated as a gain
over B3 (which also uses the same weights); B1/B2 do not know availability and score worse (all rows 2024 Brier 0.1734 / 0.1668 vs 0.1597).
No ablation isolating the widening or the team distribution was run (each extra look would be counted; none was made),
so the contribution of each component is **not demonstrated**.

Team TD model, Poisson deviance (walk-forward; lower better), 2023 / 2024 / exposed: const 1.031 / 0.924 / 0.964;
trailing rates 0.939 / 0.875 / 0.880; market total 0.888 / 0.800 / 0.817; both 0.888 / 0.801 / 0.816. Trailing rates add
nothing once the market total is in.

## 5. QB passing TD (secondary, pre-registered comparator Q_share_only)
| Partition | 1+ Brier diff | 1+ log loss diff | 2+ Brier diff | 2+ log loss diff |
|---|---|---|---|---|
| 2023 (n=485) | -0.0192 [-0.0275, -0.0112] | -0.0434 [-0.0621, -0.0261] | -0.0131 [-0.0206, -0.0062] | -0.0305 [-0.0494, -0.0122] |
| 2024 (n=472) | -0.0154 [-0.0228, -0.0082] | -0.0351 [-0.0513, -0.0188] | -0.0103 [-0.0174, -0.0028] | -0.0209 [-0.0398, -0.0011] |
| Exposed (n=759) | -0.0100 [-0.0154, -0.0046] | -0.0246 [-0.0368, -0.0124] | -0.0107 [-0.0166, -0.0048] | -0.0239 [-0.0373, -0.0105] |

Rule met for 1+ and 2+ on both partitions (2+ log loss on 2024 is borderline: upper bound -0.0011). Calibration is weaker
than for anytime TD: ECE 2023 0.072 (1+) and 0.066 (2+); 2024 0.075 and 0.064. Trailing-rate and league-rate baselines are
weak by construction (the trailing-rate baseline uses a Poisson/NB map of the window mean and over-predicts, mean 0.75 vs hit 0.58-0.62), so share-only
is the meaningful comparator, and the gain mainly reflects the market total entering the team distribution.

## 6. Market comparison (illustrative only, not evidence)
No historical TD prices exist: **blocker for any value/EV statement.** `python -m nflbet.research_td market` lists the
anytime-TD prices recorded in `review_requests/POSTGAME-1126.wagers.md` (the only source in the repo; no separate chat-derived
list is present): (1) Emmett Johnson (KC@BUF) anytime TD **-160** (WON), (2) Javonte Williams (PHI@DAL) anytime TD as a leg of an
SGP at +288 with no standalone price recorded. The -160 price implies 61.5% before vig. No model probability is produced here
for these: the 11/26 games are in the prospective set (week 12) which this stage deliberately never loads. This is two
selections with outcomes known; it says nothing about calibration or edge.

## 7. Known limitations
* The 2024 holdout is not strictly untouched (protocol caveat); 2025-26 is exposed and agrees in sign, never used to select.
* Market implied totals dominate the gain; this is not a claim of beating a TD market. No profit/EV claim.
* Windows are keyed by (team, player): traded/new players have no history and drop out of the universe until they play for the team.
* Players without a pregame history are excluded by construction; unannounced inactives (not on the injury file) remain as y = 0 rows.
* Injury file has no publication timestamp; the final report of the week is assumed pregame (registry note).
* Redistribution, role-change widening and the team-trailing component were tuned only on dev; their individual value is not demonstrated.
* The QB-position anytime-TD rows (n ~ 57-59 per season) show no benefit.
* The distance of the effect from the minimum detectable difference is small (see section 2).

## Addendum (TD-BASELINES): caveat on the "accepted" label (original text above is unchanged)
`docs/research/td_market_baselines.md` (exploratory, exposed, descriptive; pre-registered before scoring) compared the stage-4
model with market-aware baselines that use the same market-implied team TD expectation. The best such baseline (MB3: team
expectation times trailing all-field carry and target shares, no red-zone/goal-line features, chosen on dev) **matches**
the stage-4 model on 2023 and 2024 (Brier FULL - MB3 +0.0001 [-0.0002, +0.0005] and -0.0000 [-0.0004, +0.0004]; log loss
+0.0006 [-0.0003, +0.0017] and +0.0002 [-0.0008, +0.0013]). The stage-4 accept rule was passed against B3, a baseline without
market information, so the accepted gain is market information (the team scoring expectation from spread/total), not demonstrated
player-specific red-zone/goal-line information. The "accepted" label means only what section 4 said ("research-only, no proven
edge"); it must not be read as evidence for the red-zone/goal-line features. There is no TD price data, so no edge claim.
