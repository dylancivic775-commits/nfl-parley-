# Data sources, availability and limitations

Verified from the build environment on 2026-11-14 unless marked otherwise.

| Need | Source | Status | Point-in-time handling |
|---|---|---|---|
| Schedules, results, rest, venue, roof, surface | nflverse `schedules/games.csv` | Free, used | Results are treated as available at kickoff + 4h |
| Historical closing lines + prices (ML, spread, total) | nflverse `games.csv` (2006+) | Free, used | **No timestamps, no book.** Used only as the price at the close |
| Player weekly stats | nflverse `stats_player_week_YYYY.csv` | Free, used (2018+) | Available at kickoff + 4h |
| Snap counts | nflverse `snap_counts_YYYY.csv` | Free, downloaded | Not yet used as a model input |
| Injury report / practice participation | nflverse `injuries_YYYY.csv` | Free, used live | **No publication time.** Assumed known 2 days before kickoff; never used as a backtest feature |
| Routes run, route participation | PFF / FTN / NFL NGS | **Paid, not integrated** | Targets per game are the opportunity proxy |
| Red-zone usage | nflverse play-by-play | Free, not yet integrated | — |
| Depth charts / confirmed starters | nflverse depth charts, Sportradar (paid) | Not integrated in `nflbet`; legacy `sportradar.py` kept | Role-change and injury guards pass instead of guessing |
| Weather forecast | Open-Meteo (free) | **Blocked from this sandbox**; only in legacy `research.py` | nflverse weather columns are game-time observations, so they leak and are not used |
| **Live odds, FanDuel + comparison books, props (primary)** | **MoneyLine Sports API** (`mlapi.bet/v1`, key `MONEYLINE_API_KEY`) | **Verified live 2026-11-14.** Bulk game lines 6 credits/pull, each prop market 8 credits; free plan showed 1,000 credits and 10 req/min. No Pinnacle; LowVig, BetOnline and the Novig exchange serve as sharper benchmarks | `published_at` = `lastUpdate` (last price change), `provider_fetched_at` = `fetchedAt` (MoneyLine's last poll), `ingested_at` = receipt. Freshness uses the older of the last two |
| MoneyLine odds history | `GET /v1/events/{id}/odds-history` (1 credit/game) | Verified: consensus snapshots (avg/best/no-vig fair, book count) every 20 min in the last 3 h; **deleted 48-72 h after kickoff**; nothing before 2026-10-21. No weeks 1-9 backfill possible | Close = last snapshot strictly before kickoff (in-play snapshots ignored). Pulled automatically after each window (`pull-history`); raw files on branch `odds-history`, closing lines + CLV in the ledger |
| Live odds (alternative) | The Odds API v4 | **Needs `ODDS_API_KEY`; blocked from this sandbox, docs not re-verifiable here** | `published_at` = book/market `last_update`; `ingested_at` = time received |
| Historical odds snapshots (incl. props) | The Odds API historical endpoints | **Paid plans only** (per provider docs at time of writing; confirm) | `ingested_at` = snapshot timestamp, so a backtest sees only what was visible then |
| Any other odds source | CSV import (`ingest-odds --csv`) | Supported | Times must include a zone; naive timestamps are rejected |

## Consequences

* The game-market backtest is a **closing-price evaluation**. It shows whether the model beats the
  closing market. It cannot show that FanDuel offered those prices, that they were available earlier,
  or what the limits were. CLV cannot be measured from it.
* The prop evaluation is **predictive only**. Without historical prop odds there is no profit
  backtest. The "pseudo-line" is the player's trailing median, which a real book line will be sharper than.
* Valid betting evidence for any market requires **forward paper tracking**. Run `ingest-odds --api` on
  a schedule (including one run within 30 minutes of kickoff, so closing prices and CLV are captured)
  and `settle` after games.

## Validation on ingest (`nflbet/data/validate.py`)

Rejected with a reason, never silently fixed:

* unknown or identical teams
* naive timestamps
* `published_at` after `ingested_at`
* invalid American odds (between −100 and +100, non-numeric, absurd)
* missing points
* implausible spreads and totals
* props without a player
* unsupported markets or outcomes
* duplicates
* rows that match no scheduled game within 36 hours

Snapshots are append-only, with a unique index that deduplicates correctly when point or publication time is NULL.

## Demo fixtures

`python -m nflbet.cli demo` creates **synthetic** prices for real upcoming games (`is_demo=1`,
`source=demo-fixture`). The CLI refuses to mix them with real data unless `--demo-only` or
`--include-demo` is passed. The dashboard hides them unless toggled on, and banners them when shown.
`fixtures/sample_odds.csv` is a small test fixture containing deliberately malformed rows.
