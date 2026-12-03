---
name: predict
description: Deep NFL game research and prediction run (paper analysis only). Use for "/predict tonight", "/predict today", "/predict <team or matchup>", "/predict <YYYY-MM-DD>", "/predict refresh", "/predict review", and natural language such as "run predictions for tonight's game", "analyze tonight's matchup", "run the NFL model".
argument-hint: "tonight | today | <team or matchup> | <YYYY-MM-DD> | refresh | review"
allowed-tools: Bash(sh scripts/run_py.sh research/v2/predict.py *), Bash(sh scripts/run_py.sh scripts/moneyline_gateway.py status), Read, Grep, Glob, WebSearch, WebFetch, Task
---

# /predict: comprehensive NFL research protocol (research only)

Arguments: `$ARGUMENTS`. Default mode is full deep research, never a shortened analysis.

## Honesty and standing restrictions (read first)
- Paper analysis only. Never place or recommend real bets; never present a selection as validated. Labels: "price-gap" or "opinion, no proven edge". Zero recommendations is a valid result.
- **V2 has NO demonstrated improvement over the production champion and NO market validation** (no historical sportsbook prop prices exist). The compound engine and the champion are PEER models. The analog game model is tilted to the market line, so it is not independent evidence of mispricing. Say "not demonstrated" rather than claiming improvement.
- Do not change production gates, frozen versions or models. Do not edit past ledger entries. Same-game parlays stay disabled; parlays only with a validated joint model (none exists).
- Never fabricate injuries, inactives, weather or news. Mark each item confirmed or projected, with source and timestamp, or "unverified".

## Credit policy (this skill never authorizes spending)
- Skill installation, discovery, `resolve`, `review` and tests consume 0 paid credits and never call a paid endpoint.
- Read the owner policy at runtime: `config/moneyline_authorization.toml` and `sh scripts/run_py.sh scripts/moneyline_gateway.py status` (0 credits) IF they exist on this branch. If the gateway is absent, not configured (env GATEWAY_REPO, GATEWAY_DISPATCH_TOKEN, MONEYLINE_DATA_KEY) or not activated, use free data and an owner-supplied lines CSV, and disclose that in the audit.
- Paid pulls happen only through the gateway CLI, only when the user explicitly asked for a prediction (`tonight|today|<team>|<date>|refresh`), by passing `--gateway` to `predict.py run` (add `--gateway-reason near_kickoff_refresh` on an explicit `/predict refresh`). The gateway enforces the owner's 15/30/100/150 policy; never bypass hooks, permissions or the gateway. Never call odds endpoints directly. Record credits consumed and remaining balance from the gateway output.

## Protocol
1. **Parse `$ARGUMENTS`.** `review` -> step 9 only. `refresh` -> `sh scripts/run_py.sh research/v2/predict.py refresh` (free data), then re-run the last game. Otherwise `sh scripts/run_py.sh research/v2/predict.py resolve <arg>`; if several games match (`today`/date), run each or ask which; if none, say so.
2. **Run the orchestrator:** `sh scripts/run_py.sh research/v2/predict.py run --game <id> [--lines <csv>] [--sims 100000] [--gateway]`. Without `--no-refresh` it refreshes FREE nflverse data and rebuilds the V2 table (slow). Outputs: `docs/predictions/<date>_<AWAY>-at-<HOME>/{report.md,projections.csv,curves.csv,game.json,team_metrics.csv,audit.json}` and pregame entries in the hash-chained ledger (refused after kickoff). Read `audit.json`: note stale-data warnings, credits consumed, gateway message.
3. **Verify current information (the code cannot).** Web-search official sources (team/NFL.com injury reports, inactives if within 90 minutes of kickoff, depth chart, transactions, coaching news, QB/OL/DL status) and weather for outdoor games (wind, gusts, precipitation, temperature; roof status). Record source and timestamp for each, confirmed vs projected. Compare with the nflverse flags in `projections.csv`; if a player is out or a QB changed, say the projection is invalid for that player.
4. **Read the report and data.** Check team metrics, game model, projections and flags; do not accept contaminated or flagged projections.
5. **Launch FOUR independent review subagents** (Task tool), each given ONLY the report path and data paths (not each other's conclusions): (a) quantitative analyst, (b) football matchup and personnel analyst, (c) sportsbook market analyst, (d) risk and model-validation analyst. If Task is unavailable, say the reviews were not performed; do not simulate them.
6. **Synthesis** addressing: conflicting models, leakage, overfitting, small samples, recency bias, injury uncertainty, mispricing, unsupported narratives, correlation assumptions, and reasons for any failure or exclusion. Disagreements stay visible.
7. **Classify** each candidate as one of: validated positive-EV (never assigned: no market validation); high-probability without demonstrated edge; matchup-supported research lean; insufficient or rejected. High probability is not positive EV. Always name the strongest relative research candidate when information is adequate, but never force a wager.
8. **Final report, 7 sections:** 1 Executive summary; 2 Matchup breakdown (including your verified injuries/weather/news); 3 Player projections; 4 Ranked market analysis (per market: odds, model/champion probability, break-even, no-vig fair, EV, uncertainty, classification; fair-odds-only if no lines); 5 Strongest findings; 6 Risk analysis; 7 Research audit (sources and timestamps, models, simulation count, review status, missing information, credits consumed and remaining balance, cached vs fresh, components not executed). Update `report.md`/`audit.json` notes only by appending your sections; do not alter model numbers.
9. **Review:** `sh scripts/run_py.sh research/v2/predict.py review [--date D | --game ID]` settles past ledger predictions against nflverse results (append-only) and writes accuracy, Brier, log loss, calibration, projection MAE by market and classification, hypothetical returns (not bets). Do not change the model because one prediction won or lost; list proposed improvements separately from production changes.

Lines CSV format and outputs: `docs/predictions/README.md`.
