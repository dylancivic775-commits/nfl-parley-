#!/usr/bin/env python3
"""
NFL Value Bot
=============
Every Sunday morning it looks for bets where DraftKings or FanDuel (or the
books you choose) pay MORE than the bet is really worth, and sends the best
5 to Discord. They can be singles or 2-3 leg parlays.

Where the edge comes from:
  * Game lines (moneyline, spread, total): the "true" price is Pinnacle's,
    with its cut removed. Pinnacle is the sharpest book in the world; when a
    US book pays more than Pinnacle's fair price, that's a real edge.
  * Player props (Pinnacle props aren't in the data): the true price is the
    median of all US books, cut removed. An edge means one book is out of
    line with the rest of the market.
  * A parlay is only built from legs that each have an edge, so the edges
    multiply instead of the sportsbook's cut multiplying.

Honest limits: real edges are small (usually 1-6%), lines get corrected fast,
so bet soon after the alert, and books may limit accounts that win a lot.
Some Sundays there will be fewer than 5 good bets, or none. Skipping is
the right call then.

It does not place bets. Sportsbooks ban automated betting.

Run it
------
  python3 nfl_parlay_bot.py                               # needs ODDS_API_KEY
  python3 nfl_parlay_bot.py --books draftkings,fanduel --webhook URL
  python3 nfl_parlay_bot.py --max-legs 1                  # singles only
  python3 nfl_parlay_bot.py --from-file sample.json       # offline test

Credits per run: 3 (US game lines) + 3 (Pinnacle game lines) + about 4 per
game for props, so roughly 55-60 for a full Sunday.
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
HEADERS = {"User-Agent": "nfl-parlay-bot/3.0", "Accept": "application/json"}
GAME_MARKETS = "h2h,spreads,totals"
# Alternate lines ("X+" ladders). FanDuel usually posts only the Over side,
# so their cut can't be measured; assume ~7% and shave it off.
ALT_MARKETS = "player_receptions_alternate,player_reception_yds_alternate,player_rush_yds_alternate,player_pass_yds_alternate"
ALT_HAIRCUT = 0.93
# Anytime TD is left out: most books post only the "Yes" side, so its price
# can't be checked, and it would cost credits for nothing.
# In priority order: if credits run short, the last ones are dropped first.
DEFAULT_PROPS = "player_receptions,player_rush_yds,player_reception_yds,player_pass_yds"
SHARP = "pinnacle"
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
    "pinnacle": "Pinnacle",
}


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


def merge_books(ev: dict, bookmakers: list) -> None:
    have = {b["key"]: b for b in ev.setdefault("bookmakers", [])}
    for b in bookmakers:
        if b["key"] in have:
            have[b["key"]]["markets"].extend(b.get("markets", []))
        else:
            ev["bookmakers"].append(b)
            have[b["key"]] = b


def fetch_slate(api: OddsApi, props: str, now: datetime, hours: float,
                game_filter: Optional[str] = None) -> list:
    window = {"commenceTimeFrom": iso(now), "commenceTimeTo": iso(now + timedelta(hours=hours))}
    slate: Dict[str, dict] = {}
    wanted = [g.strip().lower() for g in (game_filter or "").split(",") if g.strip()]
    for ev in api.get("/events", **window):  # free call
        teams = f"{ev['home_team']} {ev['away_team']}".lower()
        if wanted and not any(w in teams for w in wanted):
            continue  # only pay for the game(s) asked for
        slate[ev["id"]] = {**ev, "bookmakers": []}
    print(f"[api] {len(slate)} games in the next {hours:g} hours")
    if not slate:
        return []

    # Game lines: all US books in one call, then Pinnacle in one call.
    for extra in ({"regions": "us"}, {"bookmakers": SHARP}):
        try:
            for ev in api.get("/odds", markets=GAME_MARKETS, oddsFormat="american", **extra, **window):
                if ev["id"] in slate:
                    merge_books(slate[ev["id"]], ev.get("bookmakers", []))
        except RuntimeError as e:
            print(f"[api] game lines {extra} failed: {e}")

    # Player props: one call per game, US books only. Each market costs 1
    # credit per game, so if credits are short, keep only as many markets
    # (in priority order) as fit every game, instead of running out halfway.
    markets = [m for m in props.split(",") if m] if props else []
    if markets and api.remaining is not None:
        fit = int(api.remaining // max(len(slate), 1))
        if fit < len(markets):
            dropped = markets[fit:]
            markets = markets[:fit]
            print(f"[api] {api.remaining:g} credits left: skipping {', '.join(dropped)} "
                  f"to cover all {len(slate)} games")
    props = ",".join(markets)
    cost = len(markets)
    for eid, ev in slate.items():
        if not props:
            break
        if api.remaining is not None and api.remaining < cost:
            print("[api] almost out of credits, skipping remaining props")
            break
        data = api.get(f"/events/{eid}/odds", regions="us", markets=props, oddsFormat="american")
        merge_books(ev, data.get("bookmakers", []))
    if api.remaining is not None:
        print(f"[api] credits remaining: {api.remaining:g}")
    return list(slate.values())


# -------------------------------------------------------------------- legs --

@dataclass
class Leg:
    event_id: str
    game: str
    kickoff: datetime
    label: str
    book: str
    price: float      # American odds at this book
    prob: float       # chance it hits (market, blended with research when on)
    source: str       # where the fair price came from
    market: str = ""
    player: str = ""
    side: str = ""
    point: Optional[float] = None
    home: str = ""
    away: str = ""
    market_prob: float = 0.0
    research_prob: Optional[float] = None
    note: str = ""

    @property
    def decimal(self) -> float:
        return am_to_dec(self.price)

    @property
    def edge(self) -> float:
        return self.prob * self.decimal - 1


def describe(market: str, player: str, side: str, point) -> str:
    if market == "h2h":
        return f"{side} ML"
    if market == "spreads":
        return f"{side} {point:+g}"
    if market == "totals":
        return f"{side} {point:g} total"
    if market == "player_anytime_td":
        return f"{player} anytime TD" if side == "Yes" else f"{player} NO TD"
    alt = market.endswith("_alternate")
    base = market[: -len("_alternate")] if alt else market
    stat = STAT.get(base, base.replace("player_", "").replace("_", " "))
    if alt and side == "Over" and point is not None:
        return f"{player} {int(point + 0.5)}+ {stat} (alt)"
    line = f" {point:g}" if point is not None else ""
    return f"{player} {side}{line} {stat}"


def find_legs(slate: list, my_books: Optional[set], min_books: int, now: datetime) -> List[Leg]:
    legs = []
    for ev in slate:
        kickoff = datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
        if kickoff <= now:
            continue
        game = f"{ev['away_team']} @ {ev['home_team']}"
        fair: Dict[tuple, Dict[str, float]] = {}
        prices: Dict[tuple, Dict[str, float]] = {}

        for bk in ev.get("bookmakers", []):
            for mk in bk.get("markets", []):
                market = mk["key"]
                groups: Dict[tuple, list] = {}
                for o in mk.get("outcomes", []):
                    if market in ("h2h", "spreads", "totals"):
                        # pair the two sides: spreads by |line|, totals by line
                        pt = o.get("point")
                        gk = ("", abs(pt) if market == "spreads" and pt is not None else pt)
                        if market == "h2h":
                            gk = ("", None)
                    else:
                        gk = (o.get("description", ""), o.get("point"))
                    groups.setdefault(gk, []).append(o)
                for outs in groups.values():
                    implied = [1 / am_to_dec(o["price"]) for o in outs]
                    if len(outs) == 2:
                        fairs = [p / sum(implied) for p in implied]
                    elif len(outs) == 1 and market.endswith("_alternate") and outs[0]["name"] == "Over":
                        fairs = [implied[0] * ALT_HAIRCUT]  # one-sided alt line
                    else:
                        continue  # other one-sided lines can't have the cut measured
                    for o, p in zip(outs, fairs):
                        key = (market, o.get("description", ""), o["name"], o.get("point"))
                        fair.setdefault(key, {})[bk["key"]] = p
                        prices.setdefault(key, {})[bk["key"]] = o["price"]

        for key, by_book in fair.items():
            if SHARP in by_book:
                p, source = by_book[SHARP], "Pinnacle"
            else:
                others = [v for b, v in by_book.items() if b != SHARP]
                if len(others) < min_books:
                    continue
                p, source = statistics.median(others), f"{len(others)} books"
            label = describe(*key)
            market, player, side, point = key
            for book, price in prices[key].items():
                if book == SHARP or (my_books and book not in my_books):
                    continue
                legs.append(Leg(ev["id"], game, kickoff, label, book, price, p, source,
                                market=market, player=player, side=side, point=point,
                                home=ev["home_team"], away=ev["away_team"], market_prob=p))
    return legs


def apply_research(legs: List[Leg], research, prop_weight: float, line_weight: float,
                   line_tolerance: float, prop_tolerance: float = 0.0) -> tuple:
    """Score every leg with the research model. Drop legs the research says are
    overpriced (props: research chance below the price's break-even; game lines:
    more than line_tolerance below). Blend research into the leg's probability."""
    cache: Dict[tuple, dict] = {}
    kept, dropped = [], 0
    for l in legs:
        key = (l.event_id, l.market, l.player, l.side, l.point)
        if key not in cache:
            try:
                cache[key] = research.check(l.market, l.player, l.side, l.point,
                                            l.home, l.away, l.kickoff)
            except Exception as e:  # never let one bad lookup kill the run
                cache[key] = {"prob": None, "note": f"research error: {e}"}
        res = cache[key]
        is_line = l.market in ("h2h", "spreads", "totals")
        rp = res["prob"]
        breakeven = 1 / l.decimal
        if rp is None:
            if not is_line:  # props need research behind them
                dropped += 1
                continue
            l.note = res["note"]
            kept.append(l)
            continue
        if rp < breakeven - (line_tolerance if is_line else prop_tolerance):
            dropped += 1
            continue
        w = line_weight if is_line else prop_weight
        l.research_prob = rp
        # A handful of games is a small sample, and picking the best-looking
        # players out of hundreds exaggerates them. So for the probability we
        # rank and display, pull research toward the market by sample size.
        n = res.get("n", 8)
        rp_shrunk = l.market_prob + (rp - l.market_prob) * n / (n + 8)
        l.prob = (1 - w) * l.market_prob + w * rp_shrunk
        l.note = res["note"]
        if not is_line and rp < breakeven:
            l.note += " | close call"
        kept.append(l)
    return kept, dropped


# -------------------------------------------------------------------- bets --

@dataclass
class Bet:
    legs: tuple
    boost: float = 0.0   # profit boost, e.g. 0.30 for 30%

    @property
    def book(self) -> str:
        return self.legs[0].book

    @property
    def raw_decimal(self) -> float:
        d = 1.0
        for l in self.legs:
            d *= l.decimal
        return d

    @property
    def decimal(self) -> float:
        """Payout multiple including any profit boost."""
        return 1 + (self.raw_decimal - 1) * (1 + self.boost)

    @property
    def prob(self) -> float:
        p = 1.0
        for l in self.legs:
            p *= l.prob
        return p

    @property
    def edge(self) -> float:
        return self.prob * self.decimal - 1


def build_bets(legs: List[Leg], max_legs: int, min_leg_edge: float, max_leg_edge: float,
               min_prob: float, pool: int) -> List[Bet]:
    by_book: Dict[str, List[Leg]] = {}
    for l in legs:
        # Edges above max_leg_edge are almost always stale or mismatched data.
        if min_leg_edge <= l.edge <= max_leg_edge:
            by_book.setdefault(l.book, []).append(l)
    bets = []
    for book_legs in by_book.values():
        book_legs.sort(key=lambda l: l.edge, reverse=True)
        book_legs = book_legs[:pool]
        for n in range(1, max_legs + 1):
            for combo in itertools.combinations(book_legs, n):
                if len({l.event_id for l in combo}) < n:
                    continue  # one leg per game
                b = Bet(combo)
                if b.prob >= min_prob:
                    bets.append(b)
    bets.sort(key=lambda b: b.edge, reverse=True)
    return bets


# Same-game parlays are DISABLED. Legs from one game are correlated (game script, shared targets), but this bot
# prices a parlay by multiplying the legs' probabilities, which assumes independence. Until a validated
# joint-probability model exists, any same-game price from here would be wrong, so the path fails closed.
SAME_GAME_DISABLED = ("Same-game parlays are disabled: legs from one game are correlated and there is no "
                      "validated joint-probability model (this bot multiplies leg probabilities).")


# Workflow runs set NFLBET_NO_LEGACY_DISCORD: this bot's picks are not validated by the nflbet engine's hard
# blockers, so they must not be posted. argparse resolves any abbreviation of --webhook first, so none gets through.
LEGACY_DISCORD_DISABLED = ("Discord posting is disabled for this legacy bot: its picks are not validated by the "
                           "nflbet engine's hard blockers (DATA, STALE, STARTED, INJURY, INJURY/ROLE).")


def compatible(combo, same_game: bool = False) -> bool:
    """One leg per game, always. Asking for same-game combinations raises (see SAME_GAME_DISABLED)."""
    if same_game:
        raise ValueError(SAME_GAME_DISABLED)
    return len({l.event_id for l in combo}) == len(combo)


def build_safe(legs: List[Leg], min_mult: float, max_legs: int, min_leg_value: float,
               min_leg_prob: float, min_legs: int = 2, same_game: bool = False,
               boost: float = 0.0, rank: str = "safe", min_prob: float = 0.0,
               max_mult: Optional[float] = None) -> List[Bet]:
    """Parlays most likely to hit that still pay at least min_mult times the stake
    (rank="safe"), or the best value with any boost applied (rank="value"). Legs always come from
    different games: ``same_game=True`` raises (see SAME_GAME_DISABLED)."""
    if same_game:
        raise ValueError(SAME_GAME_DISABLED)
    by_book: Dict[str, List[Leg]] = {}
    for l in legs:
        # skip legs the book prices badly; they lower your odds of profit for nothing
        if l.prob >= min_leg_prob and l.edge >= min_leg_value:
            by_book.setdefault(l.book, []).append(l)
    bets = []
    for book_legs in by_book.values():
        book_legs.sort(key=lambda l: l.prob, reverse=True)
        pool2 = book_legs[:400]
        pool3 = [l for l in pool2 if l.prob >= 0.60][:80]
        for n, pool in ((1, pool2), (2, pool2), (3, pool3)):
            if n < min_legs or n > max_legs:
                continue
            for combo in itertools.combinations(pool, n):
                if not compatible(combo):
                    continue
                b = Bet(combo, boost)
                if b.decimal >= min_mult and b.prob >= min_prob and (
                        max_mult is None or b.decimal <= max_mult):
                    bets.append(b)
    if rank == "value":
        bets.sort(key=lambda b: (b.edge, b.prob), reverse=True)
    else:
        bets.sort(key=lambda b: (b.prob, b.edge), reverse=True)
    return bets


def pick_diverse(ranked: List[Bet], n: int, allow_repeats: bool = False) -> List[Bet]:
    chosen: List[Bet] = []
    used_games, used_legs, used_players = set(), set(), set()

    def who(l):  # a player, or "this game's side/spread" for game lines
        return (l.event_id, l.player or ("side" if l.market in ("h2h", "spreads") else l.market))
    # 1st pass: no shared games; 2nd: no shared legs; 3rd (if allowed): any new parlay
    for level in ((0, 1, 2) if allow_repeats else (0, 1)):
        for b in ranked:
            if len(chosen) >= n:
                return chosen
            games = {l.event_id for l in b.legs}
            ids = {(l.event_id, l.label) for l in b.legs}
            same = any({(l.event_id, l.label) for l in c.legs} == ids for c in chosen)
            people = {who(l) for l in b.legs}
            if same or (level < 2 and (ids & used_legs or people & used_players)) or (
                    level == 0 and games & used_games):
                continue
            chosen.append(b)
            used_games |= games
            used_legs |= ids
            used_players |= people
    return chosen


# ------------------------------------------------------------------ report --

def local_tz(name: str):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        return timezone.utc


def make_report(picks: List[Bet], stake: float, tz, now: datetime, mode: str, min_payout: float,
                dropped: int = 0) -> str:
    day = now.astimezone(tz).strftime('%a %b %d')
    if mode == "safe":
        lines = [f"NFL SAFEST PARLAYS - {day}"]
        if not picks:
            lines.append(f"No parlays paying ${min_payout:g}+ found right now.")
            return "\n".join(lines)
        lines.append(f"Most likely to hit while paying ${min_payout:g}+ on ${stake:g}. "
                     f"Safest first.")
    else:
        lines = [f"NFL VALUE BETS - {day}"]
        if not picks:
            lines.append("No bets with an edge right now. Skipping is the winning move today.")
            return "\n".join(lines)
        lines.append(f"Books paying more than fair price. ${stake:g} each, best edge first.")
    for i, b in enumerate(picks, 1):
        kind = "Single" if len(b.legs) == 1 else f"{len(b.legs)}-leg"
        book = BOOK_NAMES.get(b.book, b.book)
        lines.append("")
        if len(b.legs) > 1 and len({l.event_id for l in b.legs}) == 1:
            kind = f"{len(b.legs)}-leg SGP"
        extra = f"  |  edge {b.edge:+.1%}" if (mode == "value" or b.boost) else ""
        odds = (f"{dec_to_am(b.raw_decimal)} -> {dec_to_am(b.decimal)} w/ {b.boost:.0%} boost"
                if b.boost else dec_to_am(b.decimal))
        lines.append(f"{i}) {kind} {book}  {odds}  ${stake:g} -> "
                     f"${stake * b.decimal:.2f}  |  {b.prob:.0%} to hit{extra}")
        for l in b.legs:
            when = l.kickoff.astimezone(tz).strftime("%-I:%M %p")
            fair = f", fair {dec_to_am(1 / l.prob)} per {l.source}" if mode == "value" else ""
            lines.append(f"   - {l.label} ({fmt_am(l.price)}{fair})  {l.game}, {when}")
            if l.note:
                lines.append(f"     {l.note}")
    hits = sum(b.prob for b in picks)
    back = sum(b.prob * b.decimal * stake for b in picks)
    lines += ["", f"Expect about {hits:.1f} of {len(picks)} to hit. Average return: "
                  f"${back:.2f} on ${stake * len(picks):g} (over many Sundays, not each one)."]
    if dropped:
        lines.append(f"Research threw out {dropped} bets the stats didn't support.")
    lines.append("Odds move. Check the price in the app matches before betting.")
    return "\n".join(lines)


def send_webhook(url: str, text: str) -> None:
    # Discord caps messages at 2000 characters, so send in chunks at blank lines.
    chunks, cur = [], ""
    for block in text.split("\n\n"):
        piece = block if not cur else cur + "\n\n" + block
        if len(piece) > 1850 and cur:
            chunks.append(cur)
            cur = block[:1850]
        else:
            cur = piece[:1850]
    if cur:
        chunks.append(cur)
    for chunk in chunks:
        if "hooks.slack.com" in url:
            payload = {"text": f"```{chunk}```"}
        else:
            payload = {"content": f"```\n{chunk}\n```"}  # Discord
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode(),
            # Discord blocks Python's default User-Agent with a 403
            headers={"Content-Type": "application/json", "User-Agent": "nfl-parlay-bot/4.0"},
        )
        try:
            urllib.request.urlopen(req, timeout=15).close()
        except Exception as e:
            print(f"[webhook] failed: {e}")
            return
    print(f"[webhook] sent ({len(chunks)} message{'s' if len(chunks) > 1 else ''})")


# -------------------------------------------------------------------- main --

def main() -> None:
    ap = argparse.ArgumentParser(description="NFL value-bet finder (singles and parlays).")
    ap.add_argument("--api-key", help="The Odds API key (or set ODDS_API_KEY)")
    ap.add_argument("--books", help="books you bet at, e.g. draftkings,fanduel")
    ap.add_argument("--props", default=DEFAULT_PROPS, help="prop markets ('' for none)")
    ap.add_argument("--mode", choices=["safe", "value"], default="safe",
                    help="safe = most likely parlays paying --min-payout; value = best edges")
    ap.add_argument("--min-payout", type=float, default=10.0,
                    help="safe mode: minimum total payout if it hits (default 10)")
    ap.add_argument("--min-leg-value", type=float, default=-0.05,
                    help="safe mode: skip legs priced worse than this vs fair (default -5%%)")
    ap.add_argument("--min-leg-prob", type=float, default=0.40,
                    help="safe mode: skip legs less likely than this (default 0.40)")
    ap.add_argument("--cache", help="file to save fetched odds in (for free re-runs)")
    ap.add_argument("--reuse-cache", action="store_true",
                    help="reuse odds in --cache if they were fetched today (no credits)")
    ap.add_argument("--exclude", help="comma-separated players/teams to leave out")
    ap.add_argument("--no-sportradar", action="store_true",
                    help="Ignore SPORTRADAR_API_KEY and use only free nflverse injuries.")
    ap.add_argument("--no-research", action="store_true",
                    help="skip the stats/matchup/injury/weather research check")
    ap.add_argument("--no-weather", action="store_true", help="skip the weather forecast")
    ap.add_argument("--no-athena", action="store_true",
                    help="skip the Athena Sports second opinion")
    ap.add_argument("--research-data", help="folder with nflverse CSVs instead of downloading")
    ap.add_argument("--prop-weight", type=float, default=0.5,
                    help="how much research counts vs the market for props (default 0.5)")
    ap.add_argument("--line-weight", type=float, default=0.25,
                    help="how much research counts vs the market for game lines (default 0.25)")
    ap.add_argument("--line-tolerance", type=float, default=0.20,
                    help="drop a game line if the team model is this far below its price (default 0.20)")
    ap.add_argument("--game", help="only these games, e.g. 'Bills' or 'Bills,Chiefs' (saves credits)")
    ap.add_argument("--same-game", action="store_true",
                    help="DISABLED: exits with an error (no validated joint-probability model)")
    ap.add_argument("--min-legs", type=int, default=2, help="fewest legs per parlay (default 2)")
    ap.add_argument("--boost", type=float, default=0.0, help="profit boost, e.g. 0.30 for 30%%")
    ap.add_argument("--rank", choices=["safe", "value"], default="safe",
                    help="safe mode: rank by chance to hit (safe) or value incl. boost (value)")
    ap.add_argument("--title", help="custom heading for the Discord message")
    ap.add_argument("--max-payout", type=float,
                    help="safe mode: highest total payout allowed (caps risk), e.g. 12")
    ap.add_argument("--allow-repeats", action="store_true",
                    help="let a leg appear in more than one parlay if needed to fill --count")
    ap.add_argument("--show-legs", action="store_true", help="print every leg that passed research")
    ap.add_argument("--alt-lines", action="store_true",
                    help="also pull alternate prop lines (safer ladders; ~4 more credits per game)")
    ap.add_argument("--prop-tolerance", type=float, default=0.0,
                    help="keep props whose research is this close below break-even (default 0)")
    ap.add_argument("--stake", type=float, default=5.0, help="stake per bet (default 5)")
    ap.add_argument("--count", type=int, default=5, help="max bets to send (default 5)")
    ap.add_argument("--max-legs", type=int, default=3, help="1 = singles only (default 3)")
    ap.add_argument("--min-leg-edge", type=float, default=0.01, help="minimum edge per leg (default 1%%)")
    ap.add_argument("--max-leg-edge", type=float, default=0.15, help="ignore edges above this as bad data")
    ap.add_argument("--min-prob", type=float, default=0.20, help="skip bets less likely than this")
    ap.add_argument("--min-books", type=int, default=4, help="books needed when Pinnacle has no line")
    ap.add_argument("--pool", type=int, default=25, help="best legs per book to combine")
    ap.add_argument("--hours", type=float, default=20, help="games starting within N hours")
    ap.add_argument("--tz", default="America/New_York", help="time zone for kickoff times")
    ap.add_argument("--webhook", help="Discord or Slack webhook URL")
    ap.add_argument("--out-dir", default="reports")
    ap.add_argument("--from-file", help="read odds JSON from a file instead of the API")
    args = ap.parse_args()

    if args.same_game:                      # before any API call, cache read or webhook
        sys.exit(SAME_GAME_DISABLED)
    if args.webhook and os.environ.get("NFLBET_NO_LEGACY_DISCORD"):   # set by the workflow; catches --w, --we, ...
        sys.exit(LEGACY_DISCORD_DISABLED)
    if args.stake <= 0 or args.max_legs < 1:
        sys.exit("--stake must be positive and --max-legs at least 1.")
    now = datetime.now(timezone.utc)

    tz = local_tz(args.tz)
    today = now.astimezone(tz).strftime("%Y-%m-%d")
    slate = None
    if args.from_file:
        with open(args.from_file, encoding="utf-8") as f:
            slate = json.load(f)
    elif args.cache and args.reuse_cache and os.path.exists(args.cache):
        try:
            with open(args.cache, encoding="utf-8") as f:
                cached = json.load(f)
            if cached.get("date") == today:
                slate = cached["slate"]
                print(f"[cache] reusing odds fetched at {cached.get('fetched_at')} (no credits used)")
        except (OSError, ValueError, KeyError) as e:
            print(f"[cache] unreadable, fetching fresh: {e}")
    if slate is None:
        key = args.api_key or os.environ.get("ODDS_API_KEY")
        if not key:
            sys.exit("No API key. Set ODDS_API_KEY or pass --api-key.")
        props = args.props + ("," + ALT_MARKETS if args.alt_lines else "")
        slate = fetch_slate(OddsApi(key), props, now, args.hours, args.game)
        if args.cache:
            with open(args.cache, "w", encoding="utf-8") as f:
                json.dump({"date": today, "fetched_at": now.astimezone(tz).strftime("%I:%M %p"),
                           "slate": slate}, f)

    my_books = {b.strip().lower() for b in args.books.split(",")} if args.books else None
    legs = find_legs(slate, my_books, args.min_books, now)
    if args.exclude:
        skip = [s.strip().lower() for s in args.exclude.split(",") if s.strip()]
        legs = [l for l in legs if not any(s in l.label.lower() for s in skip)]
    dropped = 0
    if not args.no_research:
        from research import Research
        season = now.year if now.month >= 3 else now.year - 1
        try:
            athena = None
            if not args.no_athena:
                from athena import Athena
                athena = Athena()
            sportradar = None
            if not args.no_sportradar and os.environ.get("SPORTRADAR_API_KEY"):
                try:
                    from sportradar import Sportradar
                    sportradar = Sportradar()
                except Exception as e:
                    print(f"[sportradar] skipped ({e})")
            research = Research(season, data_dir=args.research_data, weather=not args.no_weather,
                                athena=athena, sportradar=sportradar)
            before = len(legs)
            legs, dropped = apply_research(legs, research, args.prop_weight,
                                           args.line_weight, args.line_tolerance,
                                           args.prop_tolerance)
            print(f"[research] kept {len(legs)} of {before} priced legs")
        except Exception as e:
            sys.exit(f"Research data unavailable ({e}). Re-run, or use --no-research.")
    if args.show_legs:
        for l in sorted(legs, key=lambda l: -l.prob):
            print(f"[leg] {l.label:<40} {fmt_am(l.price):>6} {l.book:<10} "
                  f"chance {l.prob:.0%} (break-even {1 / l.decimal:.0%})  {l.note}")
    if args.mode == "safe":
        if args.min_payout <= args.stake:
            sys.exit("--min-payout must be more than --stake.")
        bets = build_safe(legs, args.min_payout / args.stake, args.max_legs,
                          args.min_leg_value, args.min_leg_prob, min_legs=args.min_legs,
                          boost=args.boost, rank=args.rank,
                          min_prob=args.min_prob,
                          max_mult=(args.max_payout / args.stake) if args.max_payout else None)
    else:
        bets = build_bets(legs, args.max_legs, args.min_leg_edge, args.max_leg_edge,
                          args.min_prob, args.pool)
    picks = pick_diverse(bets, args.count, args.allow_repeats)
    print(f"[legs] {len(legs)} priced, {len(bets)} possible bets")

    report = make_report(picks, args.stake, local_tz(args.tz), now, args.mode, args.min_payout,
                         dropped)
    head = report.split("\n")
    if args.title:
        head[0] = args.title
    if args.mode == "safe" and args.rank == "value" and picks and len(head) > 1:
        head[1] = (f"Best value{' with the boost' if args.boost else ''}, each at least "
                   f"{args.min_prob:.0%} to hit. ${args.stake:g} each.")
    report = "\n".join(head)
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
