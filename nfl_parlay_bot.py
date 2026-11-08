#!/usr/bin/env python3
"""
NFL Sunday Parlay Bot
=====================
Every Sunday morning it finds the 2-leg parlays most likely to hit that still
turn your stake into your target (default: $5 -> $10 or more), mixing
moneylines and player props, and sends the list to Discord.

How it picks:
  * Pulls moneylines and player props for the day's games from every major
    US sportsbook (The Odds API).
  * For each bet it removes each book's cut and takes the median across books:
    the market's best estimate of the real chance it hits.
  * Pairs up legs from different games at the same book (a parlay has to be
    placed at one book), keeps pairs that pay your target or more, and ranks
    them by chance to hit.
  * Chooses the top N so that no two parlays share a game, so your Sunday is
    spread across as many games as possible.

It does not place bets. Sportsbooks ban automated betting, so you place them.

Run it
------
  python3 nfl_parlay_bot.py                                  # needs ODDS_API_KEY
  python3 nfl_parlay_bot.py --books draftkings,fanduel --webhook URL
  python3 nfl_parlay_bot.py --stake 5 --min-payout 10 --count 5
  python3 nfl_parlay_bot.py --from-file sample.json          # offline test

Credits: about 6 per game (moneyline + 5 prop markets), so ~80 for a full
Sunday slate. The game list itself is free.
"""

import argparse
import itertools
import json
import os
import statistics
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

BASE = "https://api.the-odds-api.com/v4/sports/americanfootball_nfl"
HEADERS = {"User-Agent": "nfl-parlay-bot/2.0", "Accept": "application/json"}
DEFAULT_MARKETS = ("h2h,player_anytime_td,player_pass_yds,player_rush_yds,"
                   "player_reception_yds,player_receptions")
STAT = {
    "player_pass_yds": "pass yds", "player_rush_yds": "rush yds",
    "player_reception_yds": "rec yds", "player_receptions": "receptions",
    "player_pass_tds": "pass TDs", "player_pass_completions": "completions",
    "player_rush_attempts": "rush att", "player_anytime_td": "anytime TD",
}
BOOK_NAMES = {
    "draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM",
    "williamhill_us": "Caesars", "espnbet": "ESPN BET", "betrivers": "BetRivers",
    "fanatics": "Fanatics", "hardrockbet": "Hard Rock", "ballybet": "Bally Bet",
}
# When a book posts only one side (e.g. touchdown "Yes"), the cut can't be
# measured, so assume a typical ~8% and shave it off.
ONE_SIDED_HAIRCUT = 0.92


# ---------------------------------------------------------------- odds math --

def am_to_dec(odds: float) -> float:
    odds = float(odds)
    return 1 + (odds / 100 if odds > 0 else 100 / abs(odds))


def dec_to_am(dec: float) -> str:
    return f"+{round((dec - 1) * 100)}" if dec >= 2 else f"{round(-100 / (dec - 1))}"


def fmt_am(price: float) -> str:
    return f"+{price:g}" if price > 0 else f"{price:g}"


# ------------------------------------------------------------------- fetch --

class OddsApi:
    def __init__(self, key: str):
        self.key = key
        self.remaining: Optional[float] = None

    def get(self, path: str, **params):
        params["apiKey"] = self.key
        url = f"{BASE}{path}?{urllib.parse.urlencode(params)}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=30) as r:
                rem = r.headers.get("x-requests-remaining")
                if rem is not None:
                    self.remaining = float(rem)
                return json.load(r)
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:300]
            raise RuntimeError(f"Odds API error {e.code}: {body}") from None


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_slate(api: OddsApi, markets: str, regions: str, now: datetime, hours: float) -> list:
    events = api.get("/events", commenceTimeFrom=iso(now),
                     commenceTimeTo=iso(now + timedelta(hours=hours)))  # free call
    cost = len(markets.split(",")) * len(regions.split(","))
    print(f"[api] {len(events)} games in the next {hours:g} hours")
    slate = []
    for ev in events:
        if api.remaining is not None and api.remaining < cost:
            print("[api] almost out of credits, stopping early")
            break
        slate.append(api.get(f"/events/{ev['id']}/odds", regions=regions,
                             markets=markets, oddsFormat="american"))
    if api.remaining is not None:
        print(f"[api] credits remaining: {api.remaining:g}")
    return slate


# -------------------------------------------------------------------- legs --

@dataclass
class Leg:
    event_id: str
    game: str
    kickoff: datetime
    label: str
    kind: str        # "ML" or "prop"
    book: str
    price: float     # American odds at this book
    prob: float      # market consensus chance, cut removed
    n_books: int

    @property
    def decimal(self) -> float:
        return am_to_dec(self.price)


def describe(market: str, player: str, side: str, point) -> tuple:
    if market == "h2h":
        return f"{side} ML", "ML"
    if market == "player_anytime_td":
        return (f"{player} anytime TD" if side == "Yes" else f"{player} NO TD"), "prop"
    stat = STAT.get(market, market.replace("player_", "").replace("_", " "))
    line = f" {point:g}" if point is not None else ""
    return f"{player} {side}{line} {stat}", "prop"


def find_legs(slate: list, my_books: Optional[set], min_books: int, now: datetime) -> List[Leg]:
    legs = []
    for ev in slate:
        kickoff = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
        if kickoff <= now:
            continue
        game = f"{ev['away_team']} @ {ev['home_team']}"
        fair: Dict[tuple, List[float]] = {}
        prices: Dict[tuple, Dict[str, float]] = {}

        for bk in ev.get("bookmakers", []):
            for mk in bk.get("markets", []):
                market = mk["key"]
                groups: Dict[tuple, list] = {}
                for o in mk.get("outcomes", []):
                    gk = ("", None) if market == "h2h" else (o.get("description", ""), o.get("point"))
                    groups.setdefault(gk, []).append(o)
                for (player, point), outs in groups.items():
                    implied = [1 / am_to_dec(o["price"]) for o in outs]
                    if len(outs) == 2:
                        total = sum(implied)
                        probs = [p / total for p in implied]
                    elif len(outs) == 1:
                        probs = [implied[0] * ONE_SIDED_HAIRCUT]
                    else:
                        continue
                    for o, p in zip(outs, probs):
                        key = (market, player, o["name"], point)
                        fair.setdefault(key, []).append(p)
                        prices.setdefault(key, {})[bk["key"]] = o["price"]

        for key, probs in fair.items():
            if len(probs) < min_books:
                continue  # too few books on this exact line to trust it
            p = statistics.median(probs)
            label, kind = describe(*key)
            for book, price in prices[key].items():
                if my_books and book not in my_books:
                    continue
                legs.append(Leg(ev["id"], game, kickoff, label, kind, book, price, p, len(probs)))
    return legs


# ----------------------------------------------------------------- parlays --

@dataclass
class Parlay:
    a: Leg
    b: Leg

    @property
    def legs(self):
        return (self.a, self.b)

    @property
    def book(self) -> str:
        return self.a.book

    @property
    def decimal(self) -> float:
        return self.a.decimal * self.b.decimal

    @property
    def prob(self) -> float:
        return self.a.prob * self.b.prob

    @property
    def value(self) -> float:
        return self.prob * self.decimal - 1


def rank_pairs(legs: List[Leg], min_mult: float, min_value: float, min_leg_prob: float) -> List[Parlay]:
    by_book: Dict[str, List[Leg]] = {}
    for l in legs:
        if l.prob >= min_leg_prob:
            by_book.setdefault(l.book, []).append(l)
    out = []
    for book_legs in by_book.values():
        for a, b in itertools.combinations(book_legs, 2):
            if a.event_id == b.event_id:
                continue  # same-game legs are correlated and priced differently
            p = Parlay(a, b)
            if p.decimal >= min_mult and p.value >= min_value:
                out.append(p)
    out.sort(key=lambda p: (p.prob, p.value), reverse=True)
    return out


def pick_diverse(ranked: List[Parlay], n: int) -> List[Parlay]:
    chosen: List[Parlay] = []
    used_games, used_legs = set(), set()
    # First pass: no game used twice. Second pass (only if needed): no leg used twice.
    for strict in (True, False):
        for p in ranked:
            if len(chosen) >= n:
                return chosen
            games = {l.event_id for l in p.legs}
            leg_ids = {(l.event_id, l.label) for l in p.legs}
            if p in chosen or leg_ids & used_legs or (strict and games & used_games):
                continue
            chosen.append(p)
            used_games |= games
            used_legs |= leg_ids
    return chosen


# ------------------------------------------------------------------ report --

def local_tz(name: str):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        return timezone.utc


def make_report(picks: List[Parlay], stake: float, tz, now: datetime) -> str:
    lines = [f"NFL PARLAYS - {now.astimezone(tz).strftime('%a %b %d')}"]
    if not picks:
        lines.append("No 2-leg parlays met your payout target today.")
        return "\n".join(lines)
    lines.append(f"{len(picks)} two-leg parlays, ${stake:g} each, ranked by chance to hit.")
    for i, p in enumerate(picks, 1):
        book = BOOK_NAMES.get(p.book, p.book)
        lines.append("")
        lines.append(f"{i}) {book}  {dec_to_am(p.decimal)}  ${stake:g} -> ${stake * p.decimal:.2f}"
                     f"  |  {p.prob:.0%} to hit")
        for l in p.legs:
            when = l.kickoff.astimezone(tz).strftime("%-I:%M %p")
            lines.append(f"   - {l.label} ({fmt_am(l.price)})  {l.game}, {when}")
    hits = sum(p.prob for p in picks)
    back = sum(p.prob * p.decimal * stake for p in picks)
    lines += ["", f"Expect about {hits:.1f} of {len(picks)} to hit. "
                  f"Average return: ${back:.2f} on ${stake * len(picks):g}.",
              "Check odds in the app before betting; lines move."]
    return "\n".join(lines)


def send_webhook(url: str, text: str) -> None:
    text = text if len(text) <= 1900 else text[:1880] + "\n...(see report file)"
    if "hooks.slack.com" in url:
        payload = {"text": f"```{text}```"}
    else:
        payload = {"content": f"```\n{text}\n```"}  # Discord
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        # Discord blocks Python's default User-Agent with a 403
        headers={"Content-Type": "application/json", "User-Agent": "nfl-parlay-bot/2.0"},
    )
    try:
        urllib.request.urlopen(req, timeout=15).close()
        print("[webhook] sent")
    except Exception as e:
        print(f"[webhook] failed: {e}")


# -------------------------------------------------------------------- main --

def main() -> None:
    ap = argparse.ArgumentParser(description="Sunday 2-leg NFL parlay finder.")
    ap.add_argument("--api-key", help="The Odds API key (or set ODDS_API_KEY)")
    ap.add_argument("--books", help="only these books, e.g. draftkings,fanduel")
    ap.add_argument("--regions", default="us", help="bookmaker regions (default us)")
    ap.add_argument("--markets", default=DEFAULT_MARKETS, help="comma-separated market keys")
    ap.add_argument("--stake", type=float, default=5.0, help="stake per parlay (default 5)")
    ap.add_argument("--min-payout", type=float, default=10.0,
                    help="minimum total payout if it hits, stake included (default 10)")
    ap.add_argument("--count", type=int, default=5, help="parlays to pick (default 5)")
    ap.add_argument("--hours", type=float, default=20, help="games starting within N hours")
    ap.add_argument("--min-books", type=int, default=3, help="books needed to trust a line")
    ap.add_argument("--min-leg-prob", type=float, default=0.40, help="skip legs less likely than this")
    ap.add_argument("--min-value", type=float, default=-0.10,
                    help="skip parlays priced worse than this vs fair (default -0.10 = -10%%)")
    ap.add_argument("--tz", default="America/New_York", help="time zone for kickoff times")
    ap.add_argument("--webhook", help="Discord or Slack webhook URL")
    ap.add_argument("--out-dir", default="reports")
    ap.add_argument("--from-file", help="read event odds JSON from a file instead of the API")
    args = ap.parse_args()

    if args.stake <= 0 or args.min_payout <= args.stake:
        sys.exit("--min-payout must be more than --stake.")
    now = datetime.now(timezone.utc)

    if args.from_file:
        with open(args.from_file, encoding="utf-8") as f:
            slate = json.load(f)
    else:
        key = args.api_key or os.environ.get("ODDS_API_KEY")
        if not key:
            sys.exit("No API key. Set ODDS_API_KEY or pass --api-key.")
        slate = fetch_slate(OddsApi(key), args.markets, args.regions, now, args.hours)

    my_books = {b.strip().lower() for b in args.books.split(",")} if args.books else None
    legs = find_legs(slate, my_books, args.min_books, now)
    ranked = rank_pairs(legs, args.min_payout / args.stake, args.min_value, args.min_leg_prob)
    picks = pick_diverse(ranked, args.count)
    print(f"[legs] {len(legs)} priced legs, {len(ranked)} qualifying parlays")

    report = make_report(picks, args.stake, local_tz(args.tz), now)
    print(report)
    os.makedirs(args.out_dir, exist_ok=True)
    path = os.path.join(args.out_dir, f"nfl_{now.strftime('%Y%m%d_%H%M')}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(report + "\n")
    print(f"[saved] {path}")
    if args.webhook:
        send_webhook(args.webhook, report)


if __name__ == "__main__":
    main()
