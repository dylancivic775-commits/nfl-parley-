#!/usr/bin/env python3
"""
First TD Scorer finder (for FanDuel profit boosts)
==================================================
For today's games that haven't started, it pulls First TD Scorer odds from
the US books and ranks FanDuel's players by expected value WITH your profit
boost applied.

Fair chance for each player blends two things:
  * Market: every book's first-TD prices for the game, with the book's cut
    removed (prices are scaled so all players add up to ~92%, leaving room
    for defense/special-teams TDs and no-TD games), median across books.
  * Research: chance his team scores the first TD (from Vegas team totals)
    x his share of his team's offensive TDs this season. Players listed Out
    or Doubtful are dropped.

Cost: 1 credit per game.

  python3 first_td.py --boost 0.25 --stake 10 --webhook URL
"""

import argparse
import os
import statistics
import sys
from datetime import datetime, timezone

from nfl_parlay_bot import BOOK_NAMES, OddsApi, am_to_dec, dec_to_am, fmt_am, iso, local_tz, send_webhook
from research import Research, TEAM_ABBR, norm_name, _num

MARKET = "player_1st_td"
LISTED_SHARE = 0.92   # share of first TDs that go to listed (offensive) players


def team_td_shares(R: Research) -> tuple:
    player_tds, team_tds, player_team = {}, {}, {}
    for r in R.stat_rows:
        tds = _num(r.get("rushing_tds")) + _num(r.get("receiving_tds"))
        k = norm_name(r["player_display_name"])
        player_tds[k] = player_tds.get(k, 0.0) + tds
        team_tds[r["team"]] = team_tds.get(r["team"], 0.0) + tds
        player_team[k] = r["team"]  # rows are in week order; last one wins
    return player_tds, team_tds, player_team


def main() -> None:
    ap = argparse.ArgumentParser(description="First TD Scorer finder with profit boost.")
    ap.add_argument("--api-key")
    ap.add_argument("--book", default="fanduel")
    ap.add_argument("--boost", type=float, default=0.25, help="profit boost, 0.25 = 25%%")
    ap.add_argument("--stake", type=float, default=10.0)
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--hours", type=float, default=14)
    ap.add_argument("--research-weight", type=float, default=0.5)
    ap.add_argument("--webhook")
    ap.add_argument("--tz", default="America/New_York")
    args = ap.parse_args()

    key = args.api_key or os.environ.get("ODDS_API_KEY")
    if not key:
        sys.exit("No API key.")
    now = datetime.now(timezone.utc)
    tz = local_tz(args.tz)
    api = OddsApi(key)
    from datetime import timedelta
    events = api.get("/events", commenceTimeFrom=iso(now),
                     commenceTimeTo=iso(now + timedelta(hours=args.hours)))
    print(f"[api] {len(events)} games not started yet")

    season = now.year if now.month >= 3 else now.year - 1
    R = Research(season, weather=False)
    player_tds, team_tds, player_team = team_td_shares(R)

    picks = []
    for ev in events:
        data = api.get(f"/events/{ev['id']}/odds", regions="us", markets=MARKET,
                       oddsFormat="american")
        kickoff = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
        game = R.find_game(ev["home_team"], ev["away_team"], kickoff)
        fair_by_book, prices = {}, {}
        for bk in data.get("bookmakers", []):
            for mk in bk.get("markets", []):
                if mk["key"] != MARKET:
                    continue
                outs = [o for o in mk["outcomes"] if o.get("name") in ("Yes", None) or o.get("description")]
                implied = {(o.get("description") or o["name"]): 1 / am_to_dec(o["price"]) for o in outs}
                total = sum(implied.values())
                if total <= 0:
                    continue
                for player, p in implied.items():
                    fair_by_book.setdefault(player, {})[bk["key"]] = p / total * LISTED_SHARE
                for o in outs:
                    prices.setdefault(o.get("description") or o["name"], {})[bk["key"]] = o["price"]

        for player, by_book in fair_by_book.items():
            if args.book not in prices.get(player, {}) or len(by_book) < 3:
                continue
            mkt = statistics.median(by_book.values())
            k = norm_name(player)
            team = player_team.get(k)
            research = None
            note = "no season stats"
            if game and team in (game["home_team"], game["away_team"]):
                status = R.injuries.get((k, team, int(game["week"])), "")
                if status in ("Out", "Doubtful"):
                    continue
                tt = R.implied_total(game, team)
                opp = game["away_team"] if team == game["home_team"] else game["home_team"]
                ot = R.implied_total(game, opp)
                if tt and ot:
                    team_first = tt / (tt + ot) * LISTED_SHARE
                    share = (player_tds.get(k, 0.0) + 0.5) / (team_tds.get(team, 0.0) + 5)
                    research = team_first * share
                    note = (f"{player_tds.get(k, 0):g} of {team} {team_tds.get(team, 0):g} TDs"
                            f" | team first {team_first / LISTED_SHARE:.0%}"
                            + (f" | {status}" if status else ""))
            if research is None:
                continue  # no season stats to back it up
            p = (1 - args.research_weight) * mkt + args.research_weight * research
            price = prices[player][args.book]
            boosted = 1 + (am_to_dec(price) - 1) * (1 + args.boost)
            ev_pct = p * boosted - 1
            picks.append((ev_pct, player, price, boosted, p, note,
                          f"{ev['away_team']} @ {ev['home_team']}", kickoff))

    picks.sort(reverse=True)
    lines = [f"FIRST TD SCORER - {BOOK_NAMES.get(args.book, args.book)} {args.boost:.0%} boost, ${args.stake:g} max",
             "Ranked by value with the boost applied. Long shots: most of these lose."]
    for i, (e, player, price, boosted, p, note, game, ko) in enumerate(picks[: args.top], 1):
        lines += ["", f"{i}) {player}  {fmt_am(price)} -> {dec_to_am(boosted)} boosted  |  "
                      f"${args.stake:g} wins ${args.stake * (boosted - 1):.2f}",
                  f"   {p:.1%} to score first  |  value {e:+.0%}",
                  f"   {note}",
                  f"   {game}, {ko.astimezone(tz).strftime('%-I:%M %p')}"]
    if not picks:
        lines.append("No First TD odds found for FanDuel.")
    if api.remaining is not None:
        print(f"[api] credits remaining: {api.remaining:g}")
    report = "\n".join(lines)
    print(report)
    if args.webhook:
        send_webhook(args.webhook, report)


if __name__ == "__main__":
    main()
