# Repository audit (2026-11-14)

## What existed

| File | Purpose | Lines |
|---|---|---|
| `nfl_parlay_bot.py` | Pulls The Odds API prices, builds singles/parlays, posts to Discord | 703 |
| `research.py` | nflverse game logs, snaps, injuries, weather → "research probability" | 484 |
| `fair_prices.py` | Fair-price sheet without odds | 246 |
| `first_td.py` | First-TD scorer finder for profit boosts | 176 |
| `tracker.py` | ESPN box-score tracker for `bets.json` (ESPN blocks GitHub runners) | 328 |
| `athena.py` | Scrapes a third-party prediction site as a "second opinion" | 164 |
| `sportradar.py` | Optional Sportradar injury overlay (paid key) | 160 |
| `.github/workflows/*` | Scheduled/manual Actions; the Sunday bot schedule is paused | |

No tests, no dependency file, no stored data, no backtest, no dashboard (no Streamlit was present).

## Problems found (ordered by impact on money)

1. **No out-of-sample evidence.** None of the probability adjustments has ever been evaluated: the 0.85×
   "Questionable" penalty, the 0.5/0.25 research weights, the 0.88–1.12 game-script clip, the wind factors,
   the 70% weight on Athena, the 7% alt-line haircut. They are hand-picked constants.
2. **The default mode does not look for value.** `--mode safe` (the default in the workflow) ranks parlays
   by *chance to hit*, and admits legs priced up to 5% *worse* than fair (`--min-leg-value -0.05`).
   This optimises hit rate, which is the opposite of expected value.
3. **Parlays multiply marginal probabilities**, including same-game parlays (`--same-game`), where legs are
   strongly correlated. The bot also *assumes* the FanDuel SGP price equals the product of the legs.
4. **Research probabilities are not calibrated.** The prop model is a recency-weighted hit rate over
   ~4–10 games with multiplicative fudge factors. Small samples, selection from hundreds of props, and the
   blend with an unvalidated scraped source make the "edge" mostly noise.
5. **Unscraped/third-party sources.** `athena.py` scrapes a site with no API; its accuracy is unknown.
6. **No timestamps / snapshots.** `odds_cache.json` is overwritten each day; nothing records when a price
   was seen, so no bet can be audited or backtested.
7. **Injury data has no publication timestamp** in nflverse's `injuries_YYYY.csv`, so it cannot be used as a
   point-in-time backtest feature (true for the new system as well — see below).
8. **Push handling missing.** Spread/total probabilities come from a continuous normal, so whole-number lines
   get no push probability and key numbers (3, 7) are ignored.
9. **No bankroll controls.** Flat `--stake`, no exposure caps, no paper-trading ledger, no settlement record.
10. Minor: `find_game` compares kickoff to UTC midnight; weather is from a forecast in live use but
    historical `wind`/`temp` in nflverse are game-time observations (would leak in a backtest).

## What is worth keeping

- Team-name maps, stadium coordinates, nflverse download pattern, the Odds API fetch pattern, and the
  credit-budgeting idea. These are reused in `nflbet/`.
- The legacy scripts stay in place and unchanged so existing workflows still run, but they are **legacy,
  unvalidated**, and the README says so.

## Data availability (verified from this environment on 2026-11-14)

| Source | Status |
|---|---|
| nflverse schedules (`games.csv`) | Reachable. 1999–2026. Has closing moneyline, spread, total **with prices** for 2006+ but **no book attribution and no timestamps**. |
| nflverse player weekly stats, snap counts, injuries | Reachable, 2018–2026 downloaded. Injuries have no publication timestamp. |
| nflverse play-by-play | Reachable but not needed for v1 (player-week stats suffice). |
| Routes run / route participation | **Not free.** nflverse has no routes; needs PFF/FTN/NextGen (paid). Targets per game are used as the opportunity measure instead. |
| The Odds API (current + historical odds, props) | **Blocked from this sandbox** and no key present. Adapter written; documentation could not be re-checked from here. Historical odds require a paid plan. |
| Open-Meteo weather | Blocked from this sandbox. Adapter kept; weather is a warning only, never a fitted adjustment. |
| Sportradar | Paid key; existing optional adapter retained. |

## Prioritised plan (and what was delivered)

A. This audit.
B. `nflbet/` package: odds math, timestamped SQLite snapshot store, nflverse/Odds API/CSV/demo adapters,
   validation, team-strength model with coherent integer margin/total distributions, recommendation
   engine with pass reasons, paper ledger and settlement.
C. Walk-forward evaluation of game markets vs the no-vig closing market, with untouched test seasons,
   clustered bootstrap, thresholds chosen on validation seasons only. Labelled honestly: the historical
   prices are consensus **closing** lines without timestamps, so this is a closing-price evaluation, not a
   proof that FanDuel prices were executable.
D. Player-prop distributions (opportunity × efficiency, compound NB/Binomial/shifted-Gamma), evaluated
   predictively (no historical prop odds available).
E. Cross-game 2–3 leg parlays only with an actual quote; same-game parlays disabled.
F. Streamlit dashboard, docs, tests.
