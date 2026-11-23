# Baseline comparison report (Phase 2.0)

| | |
|---|---|
| Run | `20261123T221333Z-10a8e7`; full tables in `docs/research/BASELINE_RUN_20261123T221333Z-10a8e7.md` |
| Code | Commit `d327c32` plus the **uncommitted** Phase 2.0 framework (13 files). The exact code is identified by `research_source_sha256` in the run manifest; until committed, re-running needs those exact files |
| Model identity | Production champion `champion:props-v1-raw-r6`, live fingerprint `c09953e4ac79a887` = frozen (**verified**). This is the model behind the pseudo-line and week-10 predictions. The prospective rows carry the probabilities of the **r5** champion that logged them (r5 differs from r6 only in Phase 1 decision code, not in prop probabilities) |
| Intervals | 95% game-clustered bootstrap, 4,000 resamples |
| Δ | Log loss minus the baseline: **negative = better** |
| Variants registered | 15 (7 in this framework + 8 earlier experiments). The registry was started fresh after review, because its spec format changed: model variants are now keyed to the champion fingerprint. The 7 development-run entries of the earlier format were the same 7 predictors |
| Cost | 0 credits |

> **None of these datasets is a holdout.** The pseudo-lines can only compare the model with a naive baseline.
> Week-10 real lines were already used by earlier experiments, and the prospective log has been viewed. Everything
> below is **development evidence**. It describes the current system; it proves nothing about future edge.

## 1. Pseudo-lines 2024 – 2026 (21,221 lines, 706 games): model vs naive only

| Market | Lines | Model − naive Δ log loss [CI] | Calibration slope | ECE |
|---|---|---|---|---|
| Passing TDs | 1,386 | **−0.035 [−0.051, −0.020]** | 0.97 | 0.020 |
| Passing yards | 1,386 | **−0.029 [−0.041, −0.015]** | 0.90 | 0.024 |
| Receiving yards | 7,941 | **−0.014 [−0.021, −0.008]** | 0.66 | 0.036 |
| Receptions | 7,941 | **−0.014 [−0.022, −0.007]** | 0.69 | 0.045 |
| Rushing yards | 2,567 | −0.001 [−0.014, +0.014] | 0.52 | 0.065 |
| All | 21,221 | **−0.015 [−0.020, −0.010]** | 0.68 | 0.037 |

**Reading.**
- The model carries real information beyond a player's raw hit rate in four of five markets. Rushing yards is the
  exception.
- Calibration slopes below 1 show over-confidence, worst for rushing yards (0.52) and the receiving markets
  (0.66–0.69).

## 2. Real closing lines, week 10 2026 (2,850 lines, 12 games): development, contaminated, insufficient sample

| Predictor | Role | Δ vs market [CI] | Calibration slope | ECE |
|---|---|---|---|---|
| market | baseline | — | 0.62 | 0.049 |
| naive | baseline | +0.098 [+0.047, +0.161] | −0.10 | 0.150 |
| model (raw) | production model | **+0.071 [+0.026, +0.136]** | −0.18 | 0.126 |
| blend w = 0.50 | **production** | **+0.020 [+0.004, +0.039]** | 0.06 | 0.066 |
| blend w = 0.10 | research challenger | +0.003 [−0.000, +0.006] | 0.52 | 0.043 |
| blend w = 0.25 | research challenger | +0.008 [+0.000, +0.017] | 0.34 | 0.055 |
| blend w = 0.75 | research challenger | +0.038 [+0.012, +0.071] | −0.11 | 0.101 |

By market, model vs market:

| Market | Δ [CI] |
|---|---|
| Rushing yards | **+0.162 [+0.031, +0.376]** |
| Receptions | +0.080 [+0.024, +0.137] |
| Passing TDs | +0.048 [−0.032, +0.123] |
| Receiving yards | +0.040 [−0.003, +0.083] |
| Passing yards | +0.027 [−0.045, +0.096] |

**Bets** (EV ≥ 2% at the closing *average* price):
- Every model-based predictor selects many bets with large *predicted* EV (+6% to +25%).
- Realised ROI is negative or not distinguishable from zero for every predictor, e.g. the production blend
  −15.9% [−32.4%, +0.6%] on 1,310 bets, and the raw model −8.9% [−23.1%, +4.8%] on 2,054.
- The market baseline selects no bets: it never sees +EV against its own vig.
- CLV is not defined because the decision is the close.

## 3. Prospective prediction log, r5 (153 lines, 5 games): development (already viewed), insufficient sample

| Predictor | Role | Δ vs market [CI] | Calibration slope |
|---|---|---|---|
| model (raw) | production model | **+0.037 [+0.011, +0.060]** | 0.13 |
| blend w = 0.50 | **production** | +0.008 [−0.004, +0.020] | 0.34 |
| blend w = 0.10 | research challenger | +0.000 [−0.002, +0.003] | 0.87 |
| blend w = 0.25 | research challenger | +0.002 [−0.004, +0.008] | 0.67 |
| blend w = 0.75 | research challenger | +0.019 [+0.000, +0.037] | 0.19 |

By market (model vs market):
- **Receiving yards −0.026 [−0.045, −0.007]** (61 lines, 5 games). This is the only favourable estimate. It
  conflicts with week 10 (+0.040), it is 1 of about 15 market × predictor comparisons in this table alone, and it
  rests on 5 games. Not evidence.
- Rushing yards +0.191 [+0.116, +0.271].

**CLV is undefined.** None of the 5 games has an observed close: the stored odds histories were pulled at rundown
time and end 99–493 minutes before kickoff. An earlier draft of this framework treated that last snapshot as a
close and produced a spurious CLV of about −2.5 pts. The builder now requires history pulled after kickoff, and
this case has a test.

## What the baseline establishes

1. **No predictor beats the market on real lines overall.** The ordering is monotone: the more weight on the
   model, the worse the log loss vs market (w = 0.10 < 0.25 < 0.50 < 0.75 < 1.0). This holds for all markets combined
   in both real datasets. The one per-market exception (prospective receiving yards, −0.026 [−0.045, −0.007]) is
   discounted in section 3: 5 games, about 15 comparisons, and it conflicts with week 10.
2. **The production blend (w = 0.5) is measurably worse than market-only on week 10** (+0.020 [+0.004, +0.039]).
   On the prospective log the estimate is +0.008 with a CI that includes 0.
3. **The low-weight challengers (w ≤ 0.25) are statistically indistinguishable from the market.** They are not
   better: shrinking toward the market only removes damage. These are research challengers scored on development
   data; no weight is recommended for production on this evidence.
4. **The predicted EV of model-based bets is not realised.** Large predicted EV with zero-or-negative realised
   ROI matches the model's over-confidence (calibration slopes far below 1 on real lines).
5. **Rushing yards is the weakest market everywhere:** no gain over naive on pseudo-lines, and the worst result
   vs market on both real datasets.

## Data limitations

- **Real lines.** Only 17 games: 12 at week 10 (contaminated) and 5 prospective (viewed). No market-relative claim
  meets the ≥ 50-game rule.
- **Historical prop odds.** None for earlier weeks or seasons, so pseudo-lines are the only long history, and
  they say nothing about the market.
- **Closes for prospective decisions.** No observed close for any of them, so bet-level CLV is not yet measurable.
- **Prices.**
  - Week-10 prices are closing averages across books, not a price you could necessarily get at your books.
  - Prospective prices are the best FanDuel/DraftKings price.
- **Prospective bets are conditional on the logged side.** Prices exist only for the side(s) the logging version
  evaluated, so the ROI/CLV of the other predictors in that dataset is restricted to those sides.
- **Over-framed scoring.** Accuracy is scored on the over side of each line (the under is its complement). Lines
  that were only logged on the under side are flipped.
- **Selection in pseudo-lines.** Zero-target games are missing from history, which biases toward overs.

## Recommended first predictive experiment (to pre-register; not started)

**PR-2026-001: posterior-predictive uncertainty for receiving yards and receptions** (Phase 2 roadmap item H2).

- **Why first.** Over-confidence is the dominant measured failure: calibration slope 0.66–0.69 on pseudo-lines and
  below 0.2 on real lines. The fix needs no fitting on real lines, so it cannot overfit the scarce market data.
  These two markets have the most lines per game, so a decision comes fastest.
- **Change.** Integrate over the posteriors of the opportunity mean and efficiency in `props.PropDist`, instead of
  plugging in point estimates. No other change.
- **Primary metric.** Log loss vs the champion.
  - Secondary: ECE, calibration slope, Brier, and Δ vs market (reported, not decisive).
- **Data.**
  - Pre-check: pseudo-lines for games after the freeze.
  - Test: real closing lines for games after the freeze, collected under plan A of `ODDS_COLLECTION_PROTOCOL.md`
    (about 16 credits a week, needs your approval).
- **Success.** Δ vs champion with a game-clustered CI entirely < 0, ≥ 300 lines and ≥ 50 games, ECE lower.
  **Failure:** CI entirely > 0 or point estimate > 0 at the end.
- **Multiplicity.** One variant; 15 registered to date.
- **Timing.** Freeze before the next slate's first kickoff, so every later game is untouched evidence.
