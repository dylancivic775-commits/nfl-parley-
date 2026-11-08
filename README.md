# NFL Value Bot

Every Sunday morning, GitHub Actions runs `nfl_parlay_bot.py`. It finds bets where DraftKings or FanDuel pay more than the fair price (Pinnacle's line for moneylines, spreads and totals; the whole US market for player props), builds singles and 2-3 leg parlays only from legs with an edge, and posts up to 5 to Discord.

- Secrets: `ODDS_API_KEY` and `DISCORD_WEBHOOK` (Settings > Secrets and variables > Actions).
- Settings: edit `--books`, `--stake`, `--count` and `--max-legs` in `.github/workflows/nfl-bot.yml`.
- Extra run: Actions tab > NFL parlay bot > Run workflow.

Edges are small and lines move fast, so bet soon after the alert. It does not place bets.
