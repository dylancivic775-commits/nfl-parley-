#!/usr/bin/env python3
"""
NFL Parlay Bot (autonomous)
===========================
Runs on its own: pulls live NFL odds from every major US sportsbook, works out
each bet's fair probability from the whole market, finds the books that are
paying more than that fair price, and builds the best parlays and singles at
each book. It saves a report and can ping your phone through a Discord or
Slack webhook. It can also re-run itself every few hours.

How it decides (no guessing, no "hot picks"):
  * For every bet, it removes each book's cut (vig) and takes the median across
    all books. That's the market's consensus fair probability.
  * Your edge on a leg = fair probability x the best payout at your book - 1.
    Positive means that book is paying more than the bet is worth.
  * A parlay has to be placed at ONE book, so it builds parlays separately for
    each book, using one leg per game (same-game legs are correlated).
  * Stake sizing is quarter-Kelly off your bankroll. $0 = skip it.

It does NOT place bets. Sportsbooks ban automated betting and close accounts
for it, so you review the report and place anything you want by hand.

Setup (one time)
----------------
  1. Get a free API key at https://the-odds-api.com
  2. Set it:   export ODDS_API_KEY=your_key        (Mac/Linux)
               setx ODDS_API_KEY your_key           (Windows, then reopen terminal)
  3. Python 3.8+ is all you need. No packages to install.

Run it
------
  python3 nfl_parlay_bot.py                               # one run, all US books
  python3 nfl_parlay_bot.py --books draftkings,fanduel    # only books you use
  python3 nfl_parlay_bot.py --bankroll 200 --every 6      # re-run every 6 hours
  python3 nfl_parlay_bot.py --webhook https://discord.com/api/webhooks/...
  python3 nfl_parlay_bot.py --from-file sample.json       # offline test run

Each run costs 3 API credits (moneyline + spreads + totals, US region).
"""

import argparse
import itertools
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

API_URL = "https://api.the-odds-api.com/v4/sports/americanfootball_nfl/odds"
MARKET_NAMES = {"h2h": "ML", "spreads": "spread", "totals": "total"}


# ---------------------------------------------------------------- odds math --

def american_to_decimal(odds: float) -> float:
    odds = float(odds)
    return 1 + (odds / 100 if odds > 0 else 100 / abs(odds))


def decimal_to_american(dec: float) -> str:
    return f"+{round((dec - 1) * 100)}" if dec >= 2 else f"{round(-100 / (dec - 1))}"


def kelly(dec: float, p: float, fraction: float = 0.25) -> float:
    b = dec - 1
    return max(0.0, (b * p - (1 - p)) / b) * fraction


# ------------------------------------------------------------------- fetch --

def fetch_odds(api_key: str, regions: str) -> list:
    params = urllib.parse.urlencode({
        "apiKey": api_key,
        "regions": regions,
        "markets": "h2h,spreads,totals",
        "oddsFormat": "american",
        "dateFormat": "iso",
    })
    req = urllib.request.Request(f"{API_URL}?{params}", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            left = r.headers.get("x-requests-remaining")
            if left is not None:
                print(f"[api] credits remaining: {left}")
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        raise RuntimeError(f"Odds API error {e.code}: {body}") from None


# -------------------------------------------------------------------- model --

@dataclass
class Leg:
    event_id: str
    game: str
    kickoff: datetime
    label: str
    book: str
    price: float          # American odds at this book
    fair_prob: float      # market consensus, vig removed
    n_books: int

    @property
    def decimal(self) -> float:
        return american_to_decimal(self.price)

    @property
    def edge(self) -> float:
        return self.fair_prob * self.decimal - 1


@dataclass
class Parlay:
    legs: tuple

    @property
    def decimal(self) -> float:
        return math.prod(l.decimal for l in self.legs)

    @property
    def prob(self) -> float:
        return math.prod(l.fair_prob for l in self.legs)

    @property
    def edge(self) -> float:
        return self.prob * self.decimal - 1


def outcome_label(market: str, outcome: dict) -> str:
    name, point = outcome["name"], outcome.get("point")
    if market == "h2h":
        return f"{name} ML"
    if market == "spreads":
        return f"{name} {point:+g}"
    return f"{name} {point:g}"  # totals: "Over 47.5"


def find_legs(events: list, my_books: Optional[set], min_books: int,
              days_ahead: float, now: datetime) -> List[Leg]:
    legs = []
    horizon = now + timedelta(days=days_ahead)
    for ev in events:
        kickoff = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
        if not (now < kickoff <= horizon):
            continue  # skip games that started or are too far out
        game = f"{ev['away_team']} @ {ev['home_team']}"
        fair: Dict[tuple, List[float]] = {}
        prices: Dict[tuple, Dict[str, float]] = {}

        for bk in ev.get("bookmakers", []):
            for mk in bk.get("markets", []):
                outs = mk.get("outcomes", [])
                if mk["key"] not in MARKET_NAMES or len(outs) != 2:
                    continue
                imp = [1 / american_to_decimal(o["price"]) for o in outs]
                total = sum(imp)
                for o, p in zip(outs, imp):
                    key = (mk["key"], o["name"], o.get("point"))
                    fair.setdefault(key, []).append(p / total)
                    prices.setdefault(key, {})[bk["key"]] = o["price"]

        for key, probs in fair.items():
            if len(probs) < min_books:
                continue  # not enough books on this exact line to trust a consensus
            p = statistics.median(probs)
            market, name, point = key
            label = outcome_label(market, {"name": name, "point": point})
            if market != "h2h":
                label += f" ({MARKET_NAMES[market]})"
            for book, price in prices[key].items():
                if my_books and book not in my_books:
                    continue
                legs.append(Leg(ev["id"], game, kickoff, label, book, price, p, len(probs)))
    return legs


def build_parlays(legs: List[Leg], max_legs: int, pool: int, min_edge: float) -> Dict[str, List[Parlay]]:
    by_book: Dict[str, List[Leg]] = {}
    for l in legs:
        if l.edge > 0 and l.edge >= min_edge:  # zero-edge legs add risk, not value
            by_book.setdefault(l.book, []).append(l)

    out = {}
    for book, cands in by_book.items():
        # best leg per game first, then the strongest legs overall
        cands.sort(key=lambda l: l.edge, reverse=True)
        cands = cands[:pool]
        parlays = []
        for n in range(2, max_legs + 1):
            for combo in itertools.combinations(cands, n):
                if len({l.event_id for l in combo}) == n:  # one leg per game
                    parlays.append(Parlay(combo))
        parlays.sort(key=lambda p: p.edge, reverse=True)
        if parlays:
            out[book] = parlays
    return out


# ------------------------------------------------------------------- report --

def make_report(legs, parlays, args, now) -> str:
    lines = [f"NFL PARLAY BOT - {now.astimezone().strftime('%a %b %d %Y %I:%M %p')}", ""]
    positive = sorted((l for l in legs if l.edge > 0), key=lambda l: l.edge, reverse=True)

    lines.append(f"TOP SINGLES (best value, lowest risk) - {len(positive)} with an edge")
    if not positive:
        lines.append("  None. Every book is at or below the fair price right now.")
    for l in positive[: args.top]:
        stake = f"  stake ${args.bankroll * kelly(l.decimal, l.fair_prob):.2f}" if args.bankroll else ""
        lines.append(f"  {l.label:<28} {l.price:>+5.0f} @ {l.book:<12} fair {l.fair_prob:.1%}  "
                     f"edge {l.edge:+.1%}{stake}")
        lines.append(f"      {l.game}, {l.kickoff.astimezone().strftime('%a %I:%M %p')}")

    lines += ["", "TOP PARLAYS (one book each, one leg per game)"]
    flat = [(b, p) for b, ps in parlays.items() for p in ps[: args.top]]
    flat.sort(key=lambda bp: bp[1].edge, reverse=True)
    if not flat:
        lines.append("  None with a positive edge. Skip parlays this run.")
    for book, p in flat[: args.top]:
        stake = f"  stake ${args.bankroll * kelly(p.decimal, p.prob):.2f}" if args.bankroll else ""
        lines.append(f"  [{book}] {len(p.legs)}-leg  {decimal_to_american(p.decimal)}  "
                     f"hit {p.prob:.1%}  edge {p.edge:+.1%}{stake}")
        for l in p.legs:
            lines.append(f"      - {l.label} {l.price:+.0f}  ({l.game})")

    lines += ["", "Edges come from comparing books to the market consensus. They're small, "
                  "results swing a lot, and books often limit bettors who win consistently. "
                  "Re-check the line in the app before you bet; odds move."]
    return "\n".join(lines)


def send_webhook(url: str, text: str) -> None:
    text = text if len(text) <= 1900 else text[:1880] + "\n...(see report file)"
    if "hooks.slack.com" in url:
        payload = {"text": f"```{text}```"}
    else:
        payload = {"content": f"```\n{text}\n```"}  # Discord
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        # Discord blocks Python's default User-Agent with a 403
        headers={"Content-Type": "application/json", "User-Agent": "nfl-parlay-bot/1.0"},
    )
    try:
        urllib.request.urlopen(req, timeout=15).close()
        print("[webhook] sent")
    except Exception as e:
        print(f"[webhook] failed: {e}")


# --------------------------------------------------------------------- main --

def run_once(args) -> None:
    now = datetime.now(timezone.utc)
    if args.from_file:
        with open(args.from_file, encoding="utf-8") as f:
            events = json.load(f)
    else:
        key = args.api_key or os.environ.get("ODDS_API_KEY")
        if not key:
            sys.exit("No API key. Set ODDS_API_KEY or pass --api-key (free at the-odds-api.com).")
        events = fetch_odds(key, args.regions)

    my_books = {b.strip().lower() for b in args.books.split(",")} if args.books else None
    legs = find_legs(events, my_books, args.min_books, args.days, now)
    parlays = build_parlays(legs, args.max_legs, args.pool, args.min_edge)
    report = make_report(legs, parlays, args, now)
    print(report)

    os.makedirs(args.out_dir, exist_ok=True)
    path = os.path.join(args.out_dir, f"nfl_{now.astimezone().strftime('%Y%m%d_%H%M')}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(report + "\n")
    print(f"\n[saved] {path}")
    if args.webhook:
        send_webhook(args.webhook, report)


def main() -> None:
    ap = argparse.ArgumentParser(description="Autonomous NFL value-parlay finder.")
    ap.add_argument("--api-key", help="The Odds API key (or set ODDS_API_KEY)")
    ap.add_argument("--books", help="only show bets at these books, e.g. draftkings,fanduel,betmgm")
    ap.add_argument("--regions", default="us", help="bookmaker regions: us, us2, or us,us2 (2x credits)")
    ap.add_argument("--bankroll", type=float, help="betting bankroll, for stake suggestions")
    ap.add_argument("--max-legs", type=int, default=3, help="max legs per parlay (default 3)")
    ap.add_argument("--min-edge", type=float, default=0.0, help="minimum edge per leg, e.g. 0.01 = 1%%")
    ap.add_argument("--min-books", type=int, default=4, help="books needed to trust a consensus line")
    ap.add_argument("--pool", type=int, default=12, help="top legs per book to combine")
    ap.add_argument("--days", type=float, default=7, help="only games kicking off within N days")
    ap.add_argument("--top", type=int, default=5, help="results to show per section")
    ap.add_argument("--every", type=float, help="re-run every N hours (keeps running)")
    ap.add_argument("--webhook", help="Discord or Slack webhook URL for alerts")
    ap.add_argument("--out-dir", default="reports", help="folder for saved reports")
    ap.add_argument("--from-file", help="read odds JSON from a file instead of the API")
    args = ap.parse_args()

    if not args.every:
        run_once(args)
        return
    print(f"Running every {args.every:g} hours. Ctrl+C to stop.")
    while True:
        try:
            run_once(args)
        except Exception as e:  # keep going if one run fails
            print(f"[error] {e}")
        time.sleep(args.every * 3600)


if __name__ == "__main__":
    main()
