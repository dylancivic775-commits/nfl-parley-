# Methodology

## Principles

1. The no-vig market price is the benchmark. A model is only useful if it adds information the market
   doesn't already have, **measured out of sample**.
2. Expected value is always computed at the **actual offered price** (FanDuel by default). No-vig
   probabilities are a benchmark, never an executable price.
3. Every input must be reconstructable as of the decision time. Event, publication and ingestion times
   are stored separately.
4. "No bet" is a correct output. Recommendations are gated on validation, not on how attractive a number looks.
5. No LLM is used to produce any probability.

## Odds arithmetic (`nflbet/odds.py`)

* Decimal `d` includes the stake. EV per unit = `p_win (d - 1) - p_loss`, with `p_loss = 1 - p_win - p_push`.
* Fair price: `1 + (1 - p_win - p_push) / p_win`. Minimum acceptable price for target EV `e`:
  `1 + (e + 1 - p_win - p_push) / p_win`.
* No-vig: multiplicative, additive, power and Shin are implemented. The backtest picks one by
  validation-season moneyline log loss. For two-outcome markets, additive and Shin give identical
  results, and the differences between all four are in the fourth decimal of log loss, so the choice
  barely matters.
* Settlement: win / loss / push / void; parlays drop pushed or void legs (the book reprices). For quoted
  parlays the reprice is unknown, so those are flagged for manual settlement.

## Game model (`nflbet/models/team_strength.py`, `score_dist.py`)

* **Team strength:** one ridge regression on team points, `points = b0 + hfa*home + off[team] - def[opp] + rest`.
  Recency-weighted (half-life tuned), 3-year lookback, ridge penalty toward league average (partial
  pooling), and an approximate Gaussian posterior for parameter uncertainty. Refit before every game day,
  using only results available at `kickoff + 4h`.
* **Coherent distributions:** expected home and away points give both the margin mean and the total mean.
  Integer pmfs are `Normal × key-number weights`, with weights learned from earlier seasons' closing lines.
  Moneyline (tie = push), every spread and every total, including push probabilities, come from the same
  two pmfs. Alternate lines are monotone by construction (tested).
* **Market stack:** a logistic regression on `[logit(no-vig market), logit(model)]`, fitted only on
  seasons before the one being predicted. This is how the market is used as an input, and the
  coefficient on the model term measures the model's incremental value. On every period tested, the
  stack is statistically indistinguishable from the market alone.
* **Uncertainty:** the probability's SD comes from shifting the mean by ±1 posterior SD, scaled through
  the stack. Conservative probability = `p - z·sd`, with `z = 1` by default.

## Player props (`nflbet/models/props.py`)

Opportunity × efficiency, never a plain normal:

| market | opportunity | production given opportunity |
|---|---|---|
| receptions | targets ~ NegBin | Binomial(catch rate) |
| receiving yards | targets ~ NegBin | shifted Gamma, Var = n·v + n²·τ² |
| rushing yards | carries ~ NegBin | shifted Gamma (allows losses) |
| passing yards | attempts ~ NegBin | shifted Gamma |
| passing TDs | attempts ~ NegBin | Poisson(n × TD rate) |

* Opportunity is a recency-weighted mean (half-life of 4 games), pooled toward the position average.
  Efficiency is pooled toward the position rate using K pseudo-opportunities.
* Dispersion parameters (NegBin size, per-unit variance v, game-level variance τ²) are fitted by
  method of moments on **training seasons only**.
* No opponent, weather or teammate adjustments are applied, because none has been validated. Instead:
  a sharp role change (last 2 games vs. the prior 4), a teammate at a competing position listed
  Out/Doubtful, or the player listed Out/Doubtful → **pass**. Questionable → two scenarios (full role,
  60% role), and the bet passes unless EV is positive in both.
* Push probabilities are handled for whole-number lines, with a continuity correction for yards.

## Decision rules (`nflbet/decision/engine.py`)

For each FanDuel offer:

1. Data checks: price freshness (default 30 min), game not started, game matched to the schedule,
   two-sided benchmark available, player identified unambiguously, enough history.
2. Probability: game markets use the stack (or the market consensus if no backtest artifact exists).
   Props use `(1 - w)·consensus + w·model` with `w = 0.5`. That weight is **not validated**, because no
   prop odds history exists.
3. Guards: a model/market gap larger than the configured limit is treated as missing information, not
   edge. EV above 12% is treated as a stale or mismatched line.
4. Validation gate:
   * Game markets: the backtest must have selected a threshold. That requires positive validation ROI
     with week-clustered bootstrap P(ROI ≤ 0) < 10%.
   * Props: the market must pass the predictive check (beats the naive baseline on development seasons,
     ECE ≤ 0.04), **and** it must have ≥ 200 settled forward paper bets with P(ROI ≤ 0) < 10%.
5. Status: **eligible** = all checks pass, validated, conservative EV ≥ threshold. **watchlist** =
   positive point EV but blocked by validation or uncertainty (recorded as 1-unit shadow paper bets so
   evidence accumulates). **pass** = everything else, always with a reason.
6. Ranking: by conservative EV, never by payout.

## Pre-pick role check (`nflbet/decision/role_check.py`)

Runs after the engine on model picks only (props, and game lines that use the model); market-gap alerts never
pass through it. It changes no probability, EV, uncertainty, blend weight or eligibility gate. It adds one label:

* `ROLE_BLOCKED`: the player is Out / Doubtful / IR / Suspended / NFI / PUP on a fresh MoneyLine report. The pick
  is not paper-tracked or posted; its recommendation row is kept for audit.
* `ROLE_FLAGGED`: a material teammate (same skill group, 4+ targets+carries a game in the team's last 3 games) is
  out, the starting QB differs from the QB with the most attempts in those games, or the player is Questionable.
* `ROLE_UNVERIFIED`: the injury report or availability is missing, older than 90 minutes, or `unknown`, or the
  starting QB is not confirmed (no passing line for that game).
* `ROLE_CHECKED`: all of the above verified from fresh, timestamped data with nothing changed.

Sources: MoneyLine team injury reports (single-game pulls, 1 credit per team) and the per-player availability and
passing lines that arrive with the props pull. nflverse injury rows carry no publication time and never verify.

## Lineup and inactives gate (`nflbet/decision/lineup_gate.py`)

Runs on every slate, after the role check, on model picks AND market-gap alerts. It blocks (no paper bet, no
alert) when the player is Out, Doubtful or Questionable (also IR, Suspended, NFI, PUP, Day-to-Day, Unknown);
when a team's starting QB is unknown, is on the injury report, or differs from last week's starter; or when the
lineup data was fetched more than 90 minutes before kickoff (or not at all). Game lines check both teams' QBs.

* Inactives: no official feed is available, so the source is MoneyLine's team injury report, labelled
  "MoneyLine injury report (not official inactives)" with its fetch time on every alert and block line.
* Today's starter: the one QB the books post passing lines for in that game (MoneyLine props). None or two
  priced means unknown.
* Last week's starter: nflverse schedule QB for the team's last played game, else that box score's most attempts.

Discord gets one `BLOCKED ...` line per blocked alert with the reasons and the source. It changes no
probability, EV, blend weight or the 12-point gate.

## Bankroll (`nflbet/decision/bankroll.py`)

Paper only. Flat stakes, or fractional Kelly (10%) on the **conservative** probability. Caps: per bet 2%,
per game 3% (parlay legs count against every game they touch), daily 8%, open exposure 15%. Stakes never
increase after losses. Caps limit damage; they do not create an edge.

## Parlays (`nflbet/decision/parlays.py`)

Straight bets are the default. Parlays must have 2–3 legs from different games, and every leg must be
non-pass. Joint probability = product of legs **only across different games**, and that is labelled as
an assumption. Same-game parlays are refused. EV is computed only against the sportsbook's actual
parlay quote. Overlap with open singles is reported and counted against the per-game caps.

## Evaluation protocol

See `nflbet/evaluation/backtest_games.py` for the full protocol. In short:

* tune seasons 2010–2015 (hyperparameters)
* validation seasons 2016–2021 (no-vig method, threshold)
* untouched test seasons 2022–2025 (scored once)
* 2026 to date reported separately as a forward check

All resampling is clustered by season-week. Every threshold is shown on every period for transparency,
with an explicit warning that choosing among them after the fact is cherry-picking.
