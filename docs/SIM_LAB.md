# Synthetic Football Simulation Lab (fictional, paper only)

`python -m nflbet.sim run --out sim_lab_runs/seed7 --seed 7 --seasons 4` runs the whole workflow:

1. **Fictional teams.** There are 32 invented teams, such as "Harbor City Gulls". Each has hidden, drifting true strengths, and one QB per team with a hidden attempts mean and yards per attempt.
2. **Historical data.** Every season is simulated. The outcomes go into a hidden vault, and only a SHA-256 commitment of the vault is written before any prediction (`commitment.json`).
3. **Existing-model predictions.** These run week by week, using only results revealed before each week's `as_of`. The models are the unchanged `team_strength.fit` plus `score_dist` (moneyline) and `props.build("passing_yards")`. The fictional book's prices come from the truth plus noise plus vig.
4. **Saved pregame tickets.** Tickets are selected by a constant, predeclared rule (`RULE`, hashed into each record). They are written to the hash-chained `tickets.jsonl` before that week's reveal.
5. **Hidden outcome reveal.** Outcomes stay in the vault until each week's tickets have been written. Two things enforce this: the order of the run loop, and an assertion that no game in the week was revealed before its ticket record. The vault's own early-reveal guard (`LeakageError`) is unit-tested only, because `run()` always reveals at the week's latest result time. The commitment is checked at the end of the run.
6. **Settlement.** Tickets are settled at the posted prices (`settled_tickets.csv`).
7. **Held-out evaluation.** Season 1 is warm-up, the middle seasons are development, and the last season is held out. The output (`evaluation.json`) reports log loss and Brier for the model against the de-vigged market, plus ticket ROI with a bootstrap 95% interval.

## Isolation
- Output must sit outside the repository's `data/`, `reports/` and `config/` folders; anything else is refused. The default location, `sim_lab_runs/`, is git-ignored.
- No live module imports `nflbet.sim`. An AST-based test checks this, and it catches relative and `from nflbet import sim` forms. Further tests show that `run()` refuses a live folder and that a run leaves `git status` unchanged. The lab makes no network calls, spends 0 API credits and never touches the prediction log or paper ledger.

## Measured result (seed 7, 4 seasons)
| Split | Moneyline log loss, model vs market | Passing-yards log loss, model vs 0.5 | Tickets | ROI (95% CI) |
|---|---|---|---|---|
| Development (S2–S3) | 0.693 vs 0.652 | 0.712 vs 0.693 | 204 | +6.5% (−9.4%, +23.5%) |
| Held-out (S4) | 0.670 vs 0.648 | 0.701 vs 0.693 | 102 | +1.3% (−18.0%, +19.7%) |

The existing models are **worse than the fictional market on both splits**, and the ticket ROI intervals include zero. **No predictive improvement is shown.** A simulated league also proves nothing about real NFL accuracy or profitability.

## Limitations
- The world generator is the lab author's own design, so models that happen to match its assumptions get an advantage.
- The passing-yards "market" line is a noisy median at −110/−110, so the benchmark for it is 0.5.
- The weekly cap (6 tickets) binds in every simulated week, so `min_edge` never rejected a ticket here. ROI is pooled over both markets. Per market (`by_market` in `evaluation.json`): development moneyline 86 tickets at +15.0% and passing yards 118 at +0.3%; held-out moneyline 18 at −14.0% and passing yards 84 at +4.5%. These samples are small and unstable.
- The "model vs 0.5" comparison for passing yards is against a constant, not a market price.
- Player ids are fictional (`QB_Harbor_City_Gulls`). Real team codes are used only inside the model adapter, and a test checks that they never appear in any output.
- Only QB passing yards are simulated (no injuries, weather or rest).
- Single seed. Seed variation has not been studied.
