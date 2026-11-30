# CAR @ TB (2026-11-30) research corrections: methodology audit and Otton re-estimate

**Status:** research only. Opinion, no proven edge. No wagers, no paid data or API credits, no production model, config,
gate or frozen-version change. Same-game parlays stay disabled. This supersedes the Otton conclusions in
`docs/pregame/2026-11-30_CAR-at-TB_pregame.md`.

## Bottom line
- **No bet on Cade Otton Under 24.5.** After the corrections, the workload model with an in-sample lean correction (not
  validated out of sample) puts it at **52.2%**, below the 53.1% break-even at −113. The correction's own 95% CI
  (−6.5 to −0.6 points, applied to the uncorrected 55.8%) implies roughly 49–55% (0.558−0.065=0.493; 0.558−0.006=0.552).
  The plausible alternative models range from 46.4% to 58.4%. The earlier 72.6% came from a
  recency baseline that does not validate better than a season average, plus a missing 0-target game.
- **No other bet is newly supported.** No prop edge is demonstrated. There are no historical prop prices, so no comparison
  with the market is possible. Same-game parlays remain unsupported.
- **Promotional value only:** a 25% profit boost on any near-fair −113 line is about +5% EV if the market is right. That
  comes from the boost, not from Otton or the model.

## How each correction changed Otton's estimated P(Under 24.5)
| Step | P(Under) | Material? |
|---|---|---|
| Original report (full-season roles, recency decay 0.84, opponent K=0.5, 9 game logs) | 72.6% | — |
| 1. Prior-only (pregame) role assignment, plus the corrected log with week 8 = 0 yards | 72.8% | **No** (+0.2) |
| 4. Nested selection of opponent adjustment: K chosen on 2024 is 0 for receiving yards | included above | Small |
| 5. Baseline chosen by validation: workload (targets × shrunk yards/target) beats recency for receiving yards | **55.8%** | **Yes** (−17) |
| 5b. Workload model with an in-sample lean correction (TE1 receiving yards; not validated out of sample; CI-implied range about 49–55%) | **52.2%** | **Yes** (−3.6) |
| 6. Workload with targets projected from historical persistence of share drops | 46.4% | Alternative |
| Season-average baseline (simple baseline) | 58.4% | Alternative |
| 3. Genuine halftime states (from play-by-play) | 51.3–59.6% across states | Moderate |

## 1. Prior-only role classification
- **Change:** `pm2.py` assigns RB1/WR1/WR2/TE1/QB at each game from the player's cumulative workload in **earlier** games
  of that team-season. Baselines use only earlier games (≥4).
- **Marginal calibration re-run** (pool = all seasons before the test season):
  - **2025:** 60–90% band obs − pred = −0.7 pts (95% CI −2.7 to +1.2), n=5,054.
  - **2026:** −1.2 pts (−4.1 to +1.7), n=2,537. Calibration still holds. 2026 was not used to select the opponent
    adjustment K (selected on 2024 alone), but it was used in the choice of the workload baseline and in the TE1 lean
    correction (see sections 5 and limitations), so it is not a clean holdout for those.
- **Joint re-run (3 prop-pair types):**
  - **2025:** joint minus independence Brier −0.00035 (95% CI −0.00105 to +0.00043), 203 games.
  - **2026:** −0.00031 (−0.0012 to +0.0006), 101 games.
  - Pair-level misses reach 6–8 points in 2026.
  - **Joint modelling is still not validated, so same-game parlays stay not approved.**

## 2. Uncertainty methods (90% intervals for Otton P(Under))
| Method | Interval | Comment |
|---|---|---|
| Original: resample the 10 logs at random, then apply recency weights | 43–84% | Destroys chronology; also double-counts baseline error, which is already inside the historical ratios |
| Moving-block bootstrap (blocks of 3 keep local order) | 37–95% | Preserves recent-run structure; shows how unstable a recency baseline is on 10 games |
| Pool-only bootstrap on the validated workload model | 53–59% | Sampling error of the historical pool only; the ratios were built from prior-only baselines, so workload-forecast error is already in them |
| Model choice (season / recency / workload / persistence) | 46–73% | The dominant uncertainty. 73% is the rejected recency baseline; the plausible range is 46–58% |
| Empirical calibration error, TE1 workload model, P(Under) 0.50–0.70, 2024–26 | −3.5 pts (95% CI −6.5 to −0.6) | The model over-predicts Unders for TE1s; applied as a correction |

## 3. Genuine in-game score states (halftime margin from 2018–2025 play-by-play)
| State at halftime | Weight in analogs | P(Under), workload model, uncorrected |
|---|---|---|
| TB leads by 7+ | 31% | 59.6% |
| Within 6 | 49% | 55.1% |
| CAR leads by 1+ | 39% | 53.3% |
| CAR leads by 7+ | 20% | 51.3% |

The states overlap ("CAR leads by 7+" is inside "CAR leads by 1+", and "within 6" includes games where CAR leads by 1–6),
so the weights sum to more than 100%. Each probability is conditional on its own state and is shown uncorrected.

The old "TB_lead7" label was a final-margin filter and has been replaced by these halftime states. After the TE1 lean
correction (−3.5), every state except "TB leads by 7+" falls below break-even.

## 4. Nested validation of the opponent adjustment
- **Method:** K selected per stat on 2024 only (pool 2018–2023), then evaluated on 2025 (pool to 2024) and 2026 (pool
  to 2025).
- **Choices:** passing K=0.25, receiving yards K=0, receptions K=0, rushing K=0.75.

| Stat (K chosen on 2024) | 2025: K* vs K=0 (Brier diff, 95% CI) | 2026: K* vs K=0 |
|---|---|---|
| Passing yards (0.25) | **−0.00285 (−0.0045 to −0.0010)**, confirmed | −0.0009 (−0.0035 to +0.0016) |
| Receiving yards (0) | 0 | 0 |
| Receptions (0) | 0 | 0 |
| Rushing yards (0.75) | +0.0023 (−0.0038 to +0.0082) | −0.0066 (−0.0135 to +0.0012) |

The original report's K=0.5 for receiving yards does not survive nested selection.

## 5. Comparison with simple baselines (same events; Brier, lower is better)
| Baseline | 2024 | 2025 | 2026 |
|---|---|---|---|
| Recency 0.84 (original) | 0.21567 | 0.21291 | 0.21279 |
| Season average | +0.0004 (n.s.) | +0.0008 (n.s.) | −0.00001 (n.s.) |
| Recency 0.70 | +0.0030 (worse) | +0.0025 (worse) | +0.0023 (worse) |
| Last 3 games | +0.0126 (worse) | +0.0107 (worse) | +0.0094 (worse) |
| No game-script weighting | −0.0007 (better) | +0.0009 (n.s.) | +0.0008 (n.s.) |
| **Workload (receiving yards only)** | **−0.0036 (better)** | **−0.0039 (better)** | −0.0033 (CI touches 0) |

- **Market probabilities:** no free historical prop prices exist, so the model cannot be compared with the market for props.
  For game lines, the analog model did not beat the market (earlier holdout).
- **Selection caveat:** the workload baseline was chosen using 2024–26 results, including 2026. On 2026 alone its
  advantage is not significant (−0.00334, 95% CI −0.00702 to +0.00016). The shrinkage constants (30 prior targets at
  7.5 yards per target) were fixed in advance and not tuned.
- **Takeaways:** recency weighting is no better than a season average; heavier recency is worse; game-script weighting adds
  nothing; workload projections are the best tested baseline for receiving yards.

## 6. Otton's target decline
| Week | QB | TB margin | Team targets | Otton targets (share) | Yards | Snap % |
|---|---|---|---|---|---|---|
| 1 | Mayfield | −6 | 27 | 5 (18.5%) | 26 | 98 |
| 2 | Mayfield | −4 | 33 | 6 (18.2%) | 38 | 89 |
| 3 | Mayfield | −7 | 35 | 6 (17.1%) | 56 | 94 |
| 4 | Daniels | −3 | 26 | 6 (23.1%) | 37 | 95 |
| 5 | Daniels | +8 | 25 | 4 (16.0%) | 25 | 92 |
| 6 | Daniels | −7 | 41 | 2 (4.9%) | 4 | 100 |
| 7 | Mayfield (11 att) → Daniels | +30 | 11 | 1 (9.1%) | 0 | 89 |
| 8 | Mayfield (3 att) → Daniels | +16 | — | 0 | 0 | 95 (no stats row) |
| 9 | Mayfield | −3 | 30 | 8 (26.7%) | 25 | 100 |
| 11 | Mayfield | −10 | 31 | 3 (9.7%) | 8 | n/a |

- **Role:** snap share is unchanged (89–100%), so Otton has not lost the field. TE2 Payne Durham's snaps rose in some
  weeks (32–55%), but Otton stayed above 89%.
- **Quarterback:** two of the four low games were mostly Daniels games or blowouts. Mayfield's full games gave shares of
  18.5, 18.2, 17.1, 26.7 and 9.7%, so there is no clear QB effect.
- **Teammates:** Egbuka missed weeks 7 and 8 (the shares didn't rise); Godwin and Hurst played throughout; Jalen McMillan
  appeared only in week 3.
- **Game script:** week 7 (+30) and week 8 (16–0, 3 Mayfield attempts) were blowouts with little passing.
- **Randomness test:** share fell from 18.5% (weeks 1–5) to 12.4% (weeks 6–11); one-sided permutation p = 0.12, so not
  significant.
- **History:** for TEs with ≥15% early share whose share fell by 30% or more over 4 games (n=77, 2018–2025), the next game
  averaged 17.9%, against 19.5% before and 11.6% during the drop. Regression: next = −0.011 + 0.70×early + 0.36×recent.
- **Conclusion:** the decline is most consistent with game script plus random variation, not a lasting role change. That
  argues against the recency-driven Under.

## Remaining limitations
- **Missing zero-stat games:** nflverse weekly stats omit player-games with no stats. About 10% of WR/TE games with ≥50%
  snaps in 2024–25 have no stats row (an upper bound, because name-matching noise is included). The pool and validation
  carry this bias; it was corrected only for Otton's own log. The direction of the net bias is ambiguous and
  unquantified: missing zero outcomes in the historical pool push predictions toward Overs, while missing zeros in prior
  games inflate baselines and push toward Unders.
- **No historical prop prices,** so no test of profitability or of model-versus-market accuracy.
- 2024 and 2025 were viewed in earlier research. 2026 is the cleanest holdout but small (~100 games).
- The TE1 lean correction is estimated from 2024–26 (including 2026) and applied to the same family (n=2,045 events),
  so it is in-sample. Its 95% CI is −0.6 to −6.5 points, implying about 49–55% for Otton. The choice of the workload
  baseline also used 2024–26 data; only the opponent-adjustment K was selected on 2024 alone.
- In `nested.py` / `nested_report.py` the league-mean opponent ratio is shifted by row rather than by week, a tiny
  same-week look-ahead. It does not affect the K selection.
- No 2026 route-participation data, so Otton's role is inferred from snaps and targets.
- Weather and final inactives are unverified; Jalen McMillan's status matters for TB targets.

## Recommendation
**No bet.** The evidence does not support Otton Under 24.5, or any other prop, as a predictive edge.
