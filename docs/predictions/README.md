# /predict outputs (research only)

Paper analysis only: no bets, nothing validated. V2 has no demonstrated improvement over the production champion and no market validation.

## Commands (all through `sh scripts/run_py.sh`)
- `research/v2/predict.py resolve tonight|today|2026-12-06|KC|"KC at LA"` : game ids and kickoff (ET and UTC).
- `research/v2/predict.py run --game <id> [--lines CSV] [--sims 100000] [--no-refresh] [--ledger PATH|--no-ledger] [--spread S --total T] [--gateway [--gateway-reason R]]`
- `research/v2/predict.py review [--date D | --game ID]` : append-only settlement + accuracy, Brier, log loss, calibration bins, projection MAE, hypothetical unit returns. Writes `docs/predictions/reviews/`.
- `research/v2/predict.py refresh` : free nflverse refresh + V2 table rebuild.

## Outputs per game: `docs/predictions/<date>_<AWAY>-at-<HOME>/`
`report.md` (7 sections), `projections.csv` (medians, 10/90, recent logs, snap trend, flags, both models), `curves.csv` (monotone alt-line probabilities, compound and champion), `game.json` (consensus lines, win/spread/total/team-total curves, score percentiles, sensitivity), `team_metrics.csv`, `audit.json` (timestamps, data max weeks, stale warnings, sims, credits consumed, gateway message, ledger result). With a lines CSV also `daily_report.md` and `candidates.csv`.

## Supplying prices
`--lines` takes the v2 lines CSV (see `research/v2/README.md` and `research/v2/lines/*.csv`): columns `kind,player,team,market,side,line,line_type,odds,timestamp,sportsbook,status,p_model,p_source,note`. Without it the run is fair-odds-only (consensus game lines from `data/raw/games.csv`, not a FanDuel quote; no EV or price-based classes).

## Credits
`predict.py` never calls a paid endpoint itself. `--gateway` (only on an explicit user prediction request) calls the frozen gateway CLI `scripts/moneyline_gateway.py` (`status`, then `request --game <HOME>`) when the script and env vars GATEWAY_REPO, GATEWAY_DISPATCH_TOKEN, MONEYLINE_DATA_KEY exist and status reports an activated gateway; the gateway enforces the owner's policy. If absent/refused, the run continues with free data and the audit records the message. Credits consumed come from the gateway output (0 otherwise). The imported lines CSV is used only if its path appears in the gateway output.

## Limitations
Ledger is append-only and hash-chained (`data/research/v2/ledger.jsonl`, git-ignored); predictions are refused at/after kickoff. Free data lags (see `audit.json` stale warnings). Not modelled: pressure, blitz, coverage, penalties, special teams, weather, TDs, game-script-conditioned player outcomes. Player outcomes are conditional on playing. CLV is unavailable (no closing lines recorded). Injury/weather/news verification and independent subagent reviews are done by the `/predict` skill coordinator, not the script.
