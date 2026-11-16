# Market-only rule, week 10 (0 credits, from saved MoneyLine history + our pulls)

**Rule:** a line is flagged when a price beats the consensus no-vig fair price (MoneyLine, odds-ratio, sportsbooks
only) by **2+ probability points**. Each line-side is bet once, at its first flag, for 1 unit, graded from
nflverse. Players who didn't play are void.

## All books (the best price anywhere)

| | Bets | CLV vs close (pts) [95% CI] | Beat close | W-L | ROI [95% CI] |
|---|---|---|---|---|---|
| All | 59 | **+2.27 [+1.41, +3.25]** | 82% | 22–37 | −17.4% [−49%, +17%] |
| Main lines | 21 | +3.06 [+2.35, +4.04] | 89% | 10–11 | −2.1% |

- **Most flags came from Bally Bet** (28). Receptions were 42 of the 59.
- **The CLV is the price gap itself.** The market moved 0.9 points *away* from the flagged side on average.

## Your apps only (FanDuel, DraftKings, Novig, Polymarket; fees included)

| | Bets | CLV (pts) [95% CI] | W-L | ROI |
|---|---|---|---|---|
| All your apps | 8 | +2.16 [+0.38, +3.96] | 3–5 | −8.6% |
| FanDuel | 7 | +1.49 [−0.15, +3.09] | 2–5 | −25% |
| DraftKings | 1 | +6.17 | 1–0 | +107% |
| Novig | 0 | — | — | — |
| Polymarket (6.95% per-contract fee) | 0 | — | — | — |

**Average price vs fair:**

| App | Average vs fair (pts) |
|---|---|
| FanDuel | −2.6 |
| DraftKings | −2.5 |
| Novig | **+0.05** (fair, no margin) |
| Polymarket, after fee | −1.1 |

**Coverage is a lower bound.** History only names the single best book. A FanDuel or DraftKings price that beat
fair while some other book was even better isn't visible. Our own pulls see every app, but only for receiving
yards, passing TDs and game lines.

## Live fair-price check

Our live fair price, recomputed at 8 week-10 pull times, vs MoneyLine's history fair:

| Measure | Value |
|---|---|
| Line-sides compared | 494 |
| Mean difference | +0.01 pts |
| Median absolute difference | 0.08 pts |
| 90th-percentile absolute difference | 0.33 pts |
