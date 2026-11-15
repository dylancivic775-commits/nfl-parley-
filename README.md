# NFL betting research platform

A research and paper-trading system that looks for **defensible** positive-EV bets at actual FanDuel
prices, measures uncertainty, and demonstrates out of sample whether any edge exists. It places no bets.
**"No bet" is a successful output.** No model can guarantee profit.

## Current evidence (2026-11-14)

| Question | Answer |
|---|---|
| Does the team model beat the no-vig closing market? | **No.** It is clearly worse alone (test moneyline log loss 0.641 vs market 0.607). Stacked with the market it is indistinguishable from the market (difference CI includes 0 in every market and period). |
| Did any game-market EV threshold survive validation (2016–21)? | **No.** The best threshold had validation ROI ≈ 0% with P(ROI ≤ 0) = 0.51. Game-market recommendations are disabled. |
| Untouched test seasons 2022–25, betting at the close | Stack: 177 bets, **−7.4%** ROI (95% CI −24% to +11%). Raw model without guards: 2,868 bets, **−7.2%** (CI −11.5% to −2.7%), a reliable loser. |
| 2026 to date | 16 stack bets, +25%: far too few to mean anything (CI −1% to +65%). |
| Player props | Predictive only: no historical prop odds exist here. Passing-TD and receiving-yard distributions beat a naive hit-rate baseline on development and test seasons. Receptions and rushing yards show an over-bias and are not supported. **No evidence yet of an edge against sportsbook prices.** |
| What is recommended today? | Nothing is eligible. Watchlist items are tracked as shadow paper bets to build forward evidence. |

Full tables: [`docs/results/game_backtest.md`](docs/results/game_backtest.md),
[`docs/results/prop_backtest.md`](docs/results/prop_backtest.md). Method: [`docs/METHODOLOGY.md`](docs/METHODOLOGY.md).
Data limits: [`docs/DATA.md`](docs/DATA.md). Audit of the previous code: [`docs/AUDIT.md`](docs/AUDIT.md).

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                                  # add ODDS_API_KEY for live odds (optional)

python -m nflbet.cli fetch-data                       # nflverse schedules/stats/injuries (cached in data/raw)
python -m nflbet.cli backtest-games                   # ~1 min: tuning + walk-forward + reports/backtest/*
python -m nflbet.cli backtest-props                   # ~2 min: prop distribution evaluation

# live odds (MoneyLine; needs MONEYLINE_API_KEY - ~22 credits with props, 6 with --no-props):
python -m nflbet.cli ingest-odds --moneyline          # append timestamped FanDuel + comparison-book snapshots
# python -m nflbet.cli ingest-odds --api              # alternative: The Odds API (ODDS_API_KEY)
python -m nflbet.cli slate -v                         # eligible / watchlist / pass, paper-tracked
python -m nflbet.cli settle                           # after games: settle paper bets, record CLV
python -m nflbet.cli status

# or import your own prices
python -m nflbet.cli ingest-odds --csv my_odds.csv    # format in nflbet/data/importers.py

# no key? exercise the pipeline with clearly-labelled synthetic prices
python -m nflbet.cli demo && python -m nflbet.cli slate --demo-only -v

# parlay check (2-3 legs, different games, needs the actual FanDuel quote)
python -m nflbet.cli parlay --rec 12,57 --quote +264 --stake 5

streamlit run dashboard/app.py                        # dashboard
python -m pytest                                      # tests
```

Configuration lives in `config/default.toml`. Override it in `config/local.toml` (git-ignored) or via `NFLBET_CONFIG`.
Thresholds that drive recommendations are taken from the backtest artifact, not hand-tuned.

## Layout

```
nflbet/odds.py               odds conversion, no-vig, EV, fair/min price, settlement
nflbet/storage.py            SQLite: ingestion log, append-only odds snapshots, recommendations, paper ledger
nflbet/data/                 nflverse, The Odds API, CSV import, demo fixtures, validation
nflbet/models/               team strength (ridge), coherent margin/total pmfs, prop distributions
nflbet/evaluation/           metrics, clustered bootstrap, walk-forward game backtest, prop evaluation
nflbet/decision/             recommendation engine, bankroll caps, parlay safeguards
nflbet/paper.py              paper ledger, settlement, CLV, forward evidence
dashboard/app.py             Streamlit dashboard
tests/                       pytest suite (offline, synthetic fixtures)
```

## Automated paper tracking

`.github/workflows/paper-tracking.yml` wakes every 15 minutes during NFL game windows; `nflbet autopilot`
decides from real kickoff times whether to pull MoneyLine odds (5-80 min before each kickoff window, plus
one Sunday-morning pull), so late or skipped GitHub schedules don't matter and idle runs cost no credits.
Each pull evaluates the slate, settles finished games and stores the ledger as `nflbet.sqlite.gz` on the
`paper-ledger` branch. About 80-90 credits per NFL week.
Requires the repo secret `MONEYLINE_API_KEY` (and optionally `DISCORD_WEBHOOK` for a short PAPER summary on
the three main pulls). Scheduled workflows only run from the default branch. To inspect the ledger locally:

```bash
git fetch origin paper-ledger && git show origin/paper-ledger:nflbet.sqlite.gz | gunzip > data/nflbet.sqlite
streamlit run dashboard/app.py
```

## Operating it honestly

* Run `ingest-odds --api` several times before kickoff, including once within 30 minutes of it, so
  closing prices and CLV get recorded. History is appended, never overwritten.
* Let shadow paper bets accumulate. A prop market becomes eligible only after 200 settled forward bets
  with week-clustered bootstrap P(ROI ≤ 0) < 10%. Expect most markets never to qualify.
* Never raise stakes after losses. The bankroll caps limit exposure; they don't create an edge.
* Treat anything flagged DEMO, STALE, DATA, INJURY or UNVALIDATED exactly as labelled.

## Legacy scripts (unvalidated)

`nfl_parlay_bot.py`, `research.py`, `fair_prices.py`, `first_td.py`, `tracker.py`, `athena.py` and
`sportradar.py`, plus their GitHub workflows, are kept unchanged so existing automations still run.
They predate this platform, **have never been validated**, multiply probabilities of correlated
same-game legs, and their default "safe" mode ranks by hit rate rather than value (see
`docs/AUDIT.md`). Prefer `nflbet`.
