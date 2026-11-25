# On-demand betting rundown

This project is now for fun, on demand. Nothing runs on a schedule, posts to Discord or spends credits unless you
ask. Every GitHub Actions workflow is manual-only (Run workflow button). No paper bets are recorded.

## How to use it

Ask Claude: **"give me today's betting rundown"**, or name a game (**"rundown for BAL"**). Claude then:

1. **Plans and states the credit cost first:**
   `python -m nflbet.cli rundown --dry-run [--game BAL]`. The dry run itself costs 1 credit for the schedule lookup.
2. **Searches the web** (0 credits) for this week's news and analyst takes: injuries, role changes, weather, line
   moves and credible analyst picks. Only sources from this season and this week count; old-season pages and
   recycled creator videos are ignored. Each source is cited with its date. Analyst picks go into a small CSV:
   `game,market,player,side,point,source,date,url,recycled`.
3. **Pulls once:** `python -m nflbet.cli rundown [--game BAL] [--cap 60] --analysts picks.csv`. That is MoneyLine
   single-game lines, props, both teams' injury reports and the line history. To add analyst picks after the pull,
   re-render with `--no-pull --analysts picks.csv`, which costs 0 credits.
4. **Writes one short card per game:**
   - key news and who is confirmed in or out, with timestamps;
   - a market summary;
   - **what analysts are saying:** picks that 2+ credible sources from this week agree on, each with source and date.
     Single-source picks are marked as such. Agreement between analysts is not an edge;
   - price-gap bets first;
   - **best 5**, always ranked, even when support is weak. Each one shows the best price, a take-it-at price, its
     support, what could go wrong, a label, and a support rating with the reason:
     - **strong:** price at or better than take-it-at, the line moved this way, and 2+ analysts agree;
     - **moderate:** price at or better than take-it-at, plus a line move or 2+ analysts;
     - **weak:** anything less. Weak ones are marked "NOT value at this price";
   - a pass list;
   - "flat small stakes, singles only, no parlays".

   If fewer than 5 bets survive the injury and QB checks, the card says how many. Bets are never invented to fill it.

Ask **"how did my picks do"** to run `python -m nflbet.cli grade-picks`. It grades from nflverse box scores and costs 0 credits.

## Credits

| | Credits |
|---|---|
| Schedule lookup | 1 |
| Per game: lines 3 + props 4 + both injury reports 2 + line history 1 | 10 |
| One game | 11 |
| Default cap per rundown | 60 (5 games) |

Over the cap, the biggest games are kept: prime time first, then late afternoon, then the rest. Skipped games are
listed. Pulls also stop at the 150-credit reserve.

## Rules the card follows

- **Price-gap:** a FanDuel or DraftKings price 2+ probability points better than the consensus no-vig fair price.
- **Leans:** the prop/game model is **one input** with no proven edge. It is weighted equally with the market and never more.
  The take-it-at price is the worst price that is still +2% EV at that 50/50 blend. Every lean is labelled
  "opinion, no proven edge".
- **Drops:** any bet on a player listed Out, Doubtful or Questionable (also IR, Suspended, NFI, PUP, Day-to-Day,
  Unknown), and anything that depends on an unconfirmed starting QB. A starting QB counts as confirmed when the books
  post passing lines for exactly one QB on that team. A confirmed QB change is shown as a risk, not a drop.
- **Sources:**
  - Injuries: MoneyLine's team injury report, which is *unofficial* (not the NFL's inactives list).
  - Starters: books' passing lines.
  - Every source is shown with its timestamp.

## Saved picks

Every lean and price-gap bet a rundown shows is appended to `picks/rundown_picks.csv`, with its date, price, book and
take-it-at price. `grade-picks` reads that file and shows the record at 1 unit per pick:
- win, loss or push;
- **void** when the player did not play;
- **pending** until the box score is out.

## Prospective tracking (no background jobs, 0 extra credits)

Every rundown also appends to `picks/predictions.csv`: one row per priced prop line and per frozen model version.
Each row holds:
- the odds, with MoneyLine's poll time and age;
- the model probability, and the market's no-vig probability (with its method and book count);
- break-even, model EV and market EV (kept separate);
- the engine's own blockers (stale, data, injury, role);
- each part of the qualification rule `qual-v2`:
  - model EV > 0;
  - inside the existing 12-pt model-market gate;
  - no engine blocker;
  - no Out/Doubtful/Questionable player or unconfirmed QB;
  - at least 1 dated source naming the same selection at the same numerical line (a pick with no line never counts);
  - odds no older than 45 minutes.

`validated` is always false.

**Frozen versions.** Each version is bound to a fingerprint of:
- the model and decision code;
- the config;
- the backtest artifacts;
- the fitted prop parameters.

They are listed in `nflbet/frozen_versions.json`, frozen 2026-11-19 19:37 UTC. If the live fingerprint does not
match, nothing is logged under that version: any change needs a new version.

| Version | Role |
|---|---|
| `champion:props-v1-raw` | The unchanged model; the only version picks may use |
| `challenger:props-v1-temp-e005v1` | The E-005 rescale. It failed its development test, so it is tracked only. |

**Clean evidence only.** A row counts only if all of these hold:
- its fingerprint matches;
- its odds were polled at or after the freeze, before kickoff;
- its odds were no more than 45 minutes old when logged.

Identical re-renders (same version, fingerprint, line and odds snapshot) are never logged twice. The first clean
decision per line is the one that counts; later rows never replace it. The rows logged before these rules are kept
in `picks/predictions_seed_2026-11-19.csv`; they are not evidence.

`python -m nflbet.cli evaluate` grades clean rows from nflverse for 0 credits. It reports two things separately:
- **probability accuracy:** log loss vs the market, per market;
- **betting returns:** the qualifying picks, and all positive-model-EV lines.

Both use 95% game-clustered intervals and flag samples under 300 lines or 8 games. It also counts the excluded rows
and why. Same-game parlays stay disabled.

## What else is in the repo

The research system (paper ledger, backtests, scorecard, market-gap alerts, role check and lineup gate) is still in
the code but runs only by hand. `docs/IMPROVEMENT_LOG.md` is the paused research log, with every experiment and its
result. `AUDIT.md` and `docs/results/` hold the earlier findings: the model has not beaten the market in any test.
