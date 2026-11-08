# NFL Parlay Bot

Runs automatically on GitHub Actions. Pulls NFL odds from US sportsbooks, finds bets priced better than the market consensus, builds the best parlays per book, and posts them to Discord.

Setup: add repo secrets `ODDS_API_KEY` and `DISCORD_WEBHOOK` (Settings > Secrets and variables > Actions), then run the "NFL parlay bot" workflow from the Actions tab to test.

Edit `--books` and `--bankroll` in `.github/workflows/nfl-bot.yml`. It does not place bets.
