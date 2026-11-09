# NFL Parlay Bot

Every Sunday morning, GitHub Actions runs `nfl_parlay_bot.py`. In `--mode safe` (the default) it sends the 5 parlays most likely to hit that still pay `--min-payout` on `--stake`, using the fairest available prices. In `--mode value` it finds bets where DraftKings or FanDuel pay more than the fair price (Pinnacle's line for moneylines, spreads and totals; the whole US market for player props), builds singles and 2-3 leg parlays only from legs with an edge, and posts up to 5 to Discord.

Before anything is picked, `research.py` checks every bet against this season's stats (free nflverse data): the player's game logs, recent snap share, the opponent's defense against his position, the team's Vegas-implied points, the injury report and the weather forecast. It also gets a second opinion from Athena Sports' free game predictions (`athena.py`, one page per game per run) and averages the two. Props the research doesn't support at their price are thrown out; game lines are checked with a simple team rating model.

- Secrets: `ODDS_API_KEY` and `DISCORD_WEBHOOK` (Settings > Secrets and variables > Actions).
- Settings: edit `--books` (currently FanDuel only), `--stake`, `--count` and `--max-legs` in `.github/workflows/nfl-bot.yml`.
- Extra run: Actions tab > NFL parlay bot > Run workflow.

Edges are small and lines move fast, so bet soon after the alert. It does not place bets.

## Live bet tracker

`tracker.py` checks ESPN's free box scores every 10 minutes during NFL game windows (no Odds API credits) for the bets in `bets.json`, and posts to Discord when a leg hits or busts, a bet wins or loses, or the first TD is scored in a game you have a First TD bet on. Edit `bets.json` each week (or ask Claude to). Run "Live bet tracker" manually to post a full status.
