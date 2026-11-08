# NFL Parlay Bot

Every Sunday morning, GitHub Actions runs `nfl_parlay_bot.py`. It pulls moneylines and player props from US sportsbooks, finds the 2-leg parlays most likely to hit that still turn $5 into $10 or more, picks 5 that don't share a game, and posts them to Discord.

- Secrets: `ODDS_API_KEY` and `DISCORD_WEBHOOK` (Settings > Secrets and variables > Actions).
- Settings: edit `--books`, `--stake`, `--min-payout` and `--count` in `.github/workflows/nfl-bot.yml`.
- Extra run: Actions tab > NFL parlay bot > Run workflow.

It does not place bets.
