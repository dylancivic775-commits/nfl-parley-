"""
Athena Sports second opinion.

Athena Sports (athena-sports.vercel.app) publishes free NFL game and player
predictions. This module reads a game's public prediction page (once per
game per run, identified honestly, with a pause between pages) and turns it
into probabilities for the bets the bot is looking at:

  * Player props: Athena's own "chance at this line" when it lists the line;
    otherwise interpolated between the lines it lists, or estimated from its
    projected average and 80% range.
  * Moneylines: Athena's win probability (ties excluded).
  * Totals: Athena's projected total points.

Athena has no API; if its page layout changes or the site is down, the bot
simply carries on without it.
"""

import html as htmlmod
import math
import re
import time
import urllib.request
from typing import Dict, Optional

BASE = "https://athena-sports.vercel.app/nfl/games/"
HEADERS = {"User-Agent": "nfl-parlay-bot/4.0 (personal research, one visit per game weekly)"}

# Odds API market -> Athena statistic name
STAT_NAMES = {
    "player_receptions": "Receptions",
    "player_reception_yds": "Receiving yards",
    "player_rush_yds": "Rushing yards",
    "player_rush_attempts": "Carries",
    "player_pass_yds": "Passing yards",
    "player_pass_tds": "Passing touchdowns",
    "player_pass_completions": "Completions",
}
for _k in list(STAT_NAMES):
    STAT_NAMES[_k + "_alternate"] = STAT_NAMES[_k]
COUNT_STATS = {"Receptions", "Carries", "Passing touchdowns", "Completions",
               "Receiving touchdowns", "Rushing touchdowns"}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def _norm(name: str) -> str:
    toks = re.sub(r"[^a-z ]", "", (name or "").lower().replace("-", " ")).split()
    return " ".join(t for t in toks if t not in SUFFIXES)


def _clean(s: str) -> str:
    return htmlmod.unescape(re.sub(r"<!--.*?-->", "", s)).strip()


def _phi(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _poisson_over(mean: float, line: float) -> float:
    k_max = int(math.floor(line))  # P(X > line) = 1 - P(X <= floor(line))
    cdf = sum(math.exp(-mean) * mean ** k / math.factorial(k) for k in range(k_max + 1))
    return 1 - cdf


def parse_page(page: str) -> dict:
    """Pull win chances, projected total and player tables out of a game page."""
    out = {"win": {}, "total": None, "players": {}}
    for label, value in re.findall(r'<div class="stat-block"><span>(.*?)</span><strong>(.*?)</strong>', page):
        label, value = _clean(label), _clean(value)
        num = float(re.sub(r"[^\d.]", "", value) or 0)
        if label.endswith("chance to win"):
            out["win"][label.split()[0]] = num / 100
        elif label.lower().startswith("projected total"):
            out["total"] = num

    start = page.find('id="player-outlook"')
    if start < 0:
        return out
    section = page[start:]
    section = section[: section.find("</section>")]
    for block in section.split('<details class="player-panel">')[1:]:
        m = re.search(r"<summary>(.*?)<small>(.*?)</small></summary>", block, re.S)
        if not m:
            continue
        name, pos = _clean(m.group(1)), _clean(m.group(2))
        avgs = {}
        for stat, avg, rng in re.findall(
                r'<tr><th scope="row">(.*?)</th><td>(.*?)</td><td>(.*?)</td></tr>', block):
            lo_hi = re.findall(r"-?\d+(?:\.\d+)?", _clean(rng))
            avgs[_clean(stat)] = (float(_clean(avg)), *(float(x) for x in lo_hi[:2]))
        lines: Dict[str, Dict[float, float]] = {}
        for outcome, chance in re.findall(r"<tr><td>(.*?)</td><td>(.*?)</td></tr>", block):
            o = _clean(outcome)
            mm = re.match(r"(.+?) over ([\d.]+)$", o)
            if mm:
                pct = float(re.sub(r"[^\d.]", "", _clean(chance)) or 0) / 100
                lines.setdefault(mm.group(1), {})[float(mm.group(2))] = pct
        out["players"][_norm(name)] = {"name": name, "pos": pos, "avg": avgs, "lines": lines}
    return out


class Athena:
    def __init__(self, pause: float = 1.0):
        self.pause = pause
        self._cache: Dict[str, Optional[dict]] = {}

    def game(self, game_id: str) -> Optional[dict]:
        if game_id not in self._cache:
            try:
                if self._cache:
                    time.sleep(self.pause)  # be gentle: one page at a time
                req = urllib.request.Request(BASE + game_id, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=30) as r:
                    data = parse_page(r.read().decode("utf-8", "replace"))
                self._cache[game_id] = data if (data["players"] or data["win"]) else None
            except Exception as e:
                print(f"[athena] {game_id} unavailable: {e}")
                self._cache[game_id] = None
        return self._cache[game_id]

    def prop(self, game_id: str, market: str, player: str, side: str, point) -> Optional[float]:
        stat = STAT_NAMES.get(market)
        g = self.game(game_id) if stat and point is not None else None
        p = g and g["players"].get(_norm(player))
        if not p:
            return None
        line = float(point)
        known = p["lines"].get(stat, {})
        over = None
        if line in known:
            over = known[line]
        else:
            below = [k for k in known if k < line]
            above = [k for k in known if k > line]
            if below and above:  # interpolate between the nearest listed lines
                a, b = max(below), min(above)
                over = known[a] + (known[b] - known[a]) * (line - a) / (b - a)
            elif stat in p["avg"]:
                avg = p["avg"][stat]
                mean = avg[0]
                if stat in COUNT_STATS:
                    over = _poisson_over(max(mean, 0.01), line)
                elif len(avg) >= 3 and avg[2] > avg[1]:
                    sd = (avg[2] - avg[1]) / 2.563  # 80% range = +/- 1.28 sd
                    over = 1 - _phi((line - mean) / sd)
        if over is None:
            return None
        over = min(max(over, 0.01), 0.99)
        return over if side == "Over" else 1 - over

    def moneyline(self, game_id: str, team_abbr: str) -> Optional[float]:
        g = self.game(game_id)
        if not g or team_abbr not in g["win"]:
            return None
        me = g["win"][team_abbr]
        opp = sum(v for k, v in g["win"].items() if k != team_abbr)
        return me / (me + opp) if me + opp > 0 else None

    def total(self, game_id: str, side: str, point) -> Optional[float]:
        g = self.game(game_id)
        if not g or g["total"] is None or point is None:
            return None
        p_over = 1 - _phi((float(point) - g["total"]) / 13.0)
        return p_over if side == "Over" else 1 - p_over
