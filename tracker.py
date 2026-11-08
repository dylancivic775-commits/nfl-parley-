#!/usr/bin/env python3
"""
Live bet tracker
================
Checks live NFL box scores (ESPN's free public scoreboard, no API key, no
Odds API credits) for the bets listed in bets.json, and posts to Discord
whenever a leg hits or busts, a bet wins or loses, or the first touchdown
of a game you have a First TD bet on is scored.

It remembers what it already announced in a small state file, so each
check only posts what changed. The first check posts a full status.

bets.json format (edit on GitHub, or ask Claude to update it):
[
  {"name": "Kyle Williams + Chiefs", "stake": 5, "payout": 9.61,
   "legs": [
     {"type": "prop", "player": "Kyle Williams", "team": "New England Patriots",
      "stat": "receptions", "side": "under", "line": 1.5},
     {"type": "ml", "team": "Kansas City Chiefs"}
   ]}
]
Leg types: prop (stat: receptions, rec_yds, rush_yds, rush_att, pass_yds,
pass_tds, completions), ml, spread (team + line), total (game team + side
+ line), anytime_td (player + team), first_td (player + team).
"""

import argparse
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

ESPN = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
HEADERS = {"User-Agent": "nfl-parlay-bot-tracker/1.0", "Accept": "application/json"}

STAT_KEYS = {  # stat -> (box score group, ESPN key, fallback label)
    "receptions": ("receiving", "receptions", "REC"),
    "rec_yds": ("receiving", "receivingYards", "YDS"),
    "rush_yds": ("rushing", "rushingYards", "YDS"),
    "rush_att": ("rushing", "rushingAttempts", "CAR"),
    "pass_yds": ("passing", "passingYards", "YDS"),
    "pass_tds": ("passing", "passingTouchdowns", "TD"),
    "completions": ("passing", "completions/passingAttempts", "C/ATT"),
}
STAT_WORDS = {"receptions": "catches", "rec_yds": "rec yds", "rush_yds": "rush yds",
              "rush_att": "carries", "pass_yds": "pass yds", "pass_tds": "pass TDs",
              "completions": "completions"}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def norm(name: str) -> str:
    toks = re.sub(r"[^a-z ]", "", (name or "").lower().replace("-", " ")).split()
    return " ".join(t for t in toks if t not in SUFFIXES)


def get_json(url: str) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=30) as r:
        return json.load(r)


# ------------------------------------------------------------- game data --

class Game:
    def __init__(self, event: dict, summary: Optional[dict]):
        comp = event["competitions"][0]
        self.id = event["id"]
        self.state = event["status"]["type"]["state"]          # pre / in / post
        self.final = bool(event["status"]["type"].get("completed"))
        self.detail = event["status"]["type"].get("shortDetail") or event["status"]["type"].get("detail", "")
        self.teams, self.score = {}, {}
        for c in comp["competitors"]:
            name = c["team"]["displayName"]
            self.teams[c["homeAway"]] = name
            self.score[name] = int(c.get("score") or 0)
        self.summary = summary or {}

    def has(self, team: str) -> bool:
        return team in self.score

    @property
    def label(self) -> str:
        a, h = self.teams.get("away"), self.teams.get("home")
        return f"{a} {self.score.get(a, 0)}, {h} {self.score.get(h, 0)} ({self.detail})"

    def stat(self, player: str, stat: str) -> float:
        group, key, label = STAT_KEYS[stat]
        target = norm(player)
        for team in self.summary.get("boxscore", {}).get("players", []):
            for g in team.get("statistics", []):
                if g.get("name") != group:
                    continue
                keys, labels = g.get("keys") or [], g.get("labels") or []
                idx = keys.index(key) if key in keys else (labels.index(label) if label in labels else None)
                if idx is None:
                    continue
                for a in g.get("athletes", []):
                    if norm(a.get("athlete", {}).get("displayName", "")) == target:
                        raw = str(a["stats"][idx])
                        raw = raw.split("/")[0]  # "21/30" -> completions
                        try:
                            return float(raw)
                        except ValueError:
                            return 0.0
        return 0.0  # not in the box score yet = no stats yet

    def touchdowns(self) -> list:
        """Touchdown scorers in order: list of (name, description, quarter, clock)."""
        out = []
        for p in self.summary.get("scoringPlays", []):
            kind = (p.get("type", {}).get("text") or "").lower()
            text = p.get("text") or ""
            is_td = "touchdown" in kind or (
                not kind and re.search(r"\byd\b.*\b(run|rush|pass|return)\b", text, re.I)
                and "field goal" not in text.lower())
            if not is_td:
                continue
            m = re.match(r"^(.+?)\s+\d+\s+(?:yd|yard|yds)", text, re.I)
            if not m:
                continue
            out.append((m.group(1).strip(), text, p.get("period", {}).get("number"),
                        p.get("clock", {}).get("displayValue", "")))
        return out


def load_games(now: datetime, tz) -> Dict[str, "Game"]:
    days = {now.astimezone(tz).strftime("%Y%m%d")}
    if now.astimezone(tz).hour < 6:  # late Sunday/Monday night games
        days.add((now.astimezone(tz) - timedelta(days=1)).strftime("%Y%m%d"))
    games = {}
    for d in days:
        sb = get_json(f"{ESPN}/scoreboard?dates={d}")
        for ev in sb.get("events", []):
            state = ev["status"]["type"]["state"]
            summary = get_json(f"{ESPN}/summary?event={ev['id']}") if state != "pre" else None
            games[ev["id"]] = Game(ev, summary)
    return games


def find_game(games: Dict[str, Game], team: str) -> Optional[Game]:
    for g in games.values():
        if g.has(team):
            return g
    return None


# ------------------------------------------------------------- grading --

def grade_leg(leg: dict, games: Dict[str, Game]) -> tuple:
    """Return (status, progress text, game). status: pending, won, lost."""
    g = find_game(games, leg["team"])
    if g is None:
        return "pending", "game not found today", None
    if g.state == "pre":
        return "pending", f"not started ({g.detail})", g
    t = leg["type"]

    if t == "prop":
        v = g.stat(leg["player"], leg["stat"])
        line, over = float(leg["line"]), leg["side"].lower() == "over"
        prog = f"{v:g} {STAT_WORDS.get(leg['stat'], leg['stat'])} (line {line:g})"
        if over:
            if v > line:
                return "won", prog, g
            return ("lost" if g.final else "pending"), prog, g
        if v > line:
            return "lost", prog, g
        return ("won" if g.final else "pending"), prog, g

    if t == "ml":
        me = g.score[leg["team"]]
        opp = [s for n, s in g.score.items() if n != leg["team"]][0]
        prog = f"{me}-{opp}"
        if not g.final:
            return "pending", prog, g
        return ("won" if me > opp else "lost"), prog, g

    if t == "spread":
        me = g.score[leg["team"]]
        opp = [s for n, s in g.score.items() if n != leg["team"]][0]
        margin = me - opp + float(leg["line"])
        prog = f"{me}-{opp} ({float(leg['line']):+g})"
        if not g.final:
            return "pending", prog, g
        return ("won" if margin > 0 else "lost"), prog, g

    if t == "total":
        total, line = sum(g.score.values()), float(leg["line"])
        over = leg["side"].lower() == "over"
        prog = f"{total} pts (line {line:g})"
        if over and total > line:
            return "won", prog, g
        if not over and total > line:
            return "lost", prog, g
        return (("lost" if over else "won") if g.final else "pending"), prog, g

    if t in ("anytime_td", "first_td"):
        tds = g.touchdowns()
        me = norm(leg["player"])
        if t == "anytime_td":
            n = sum(1 for name, *_ in tds if norm(name) == me)
            if n:
                return "won", f"scored ({n} TD)", g
            return ("lost" if g.final else "pending"), "no TD yet", g
        if not tds:
            return ("lost" if g.final else "pending"), "no TD scored yet", g
        name, text, q, clock = tds[0]
        prog = f"first TD: {text} (Q{q} {clock})"
        return ("won" if norm(name) == me else "lost"), prog, g

    return "pending", f"unknown leg type {t}", g


def leg_label(leg: dict) -> str:
    t = leg["type"]
    if t == "prop":
        return f"{leg['player']} {leg['side']} {leg['line']} {STAT_WORDS.get(leg['stat'], leg['stat'])}"
    if t == "ml":
        return f"{leg['team']} ML"
    if t == "spread":
        return f"{leg['team']} {float(leg['line']):+g}"
    if t == "total":
        return f"{leg['side'].title()} {leg['line']} total"
    if t == "anytime_td":
        return f"{leg['player']} anytime TD"
    if t == "first_td":
        return f"{leg['player']} first TD"
    return t


# ---------------------------------------------------------------- main --

def main() -> None:
    ap = argparse.ArgumentParser(description="Live bet tracker -> Discord")
    ap.add_argument("--bets", default="bets.json")
    ap.add_argument("--state", default="tracker_state.json")
    ap.add_argument("--webhook")
    ap.add_argument("--dry-run", action="store_true", help="print, don't post")
    ap.add_argument("--full", action="store_true", help="post full status even if nothing changed")
    ap.add_argument("--from-file", help="offline test: JSON {scoreboard events + summaries}")
    args = ap.parse_args()

    from nfl_parlay_bot import local_tz, send_webhook
    tz = local_tz("America/New_York")
    now = datetime.now(timezone.utc)

    with open(args.bets, encoding="utf-8") as f:
        bets = json.load(f)
    state = {}
    if os.path.exists(args.state):
        try:
            with open(args.state, encoding="utf-8") as f:
                state = json.load(f)
        except (OSError, ValueError):
            state = {}
    first_run = not state

    # Skip the network entirely when every bet is already settled.
    open_bets = [b for b in bets if state.get(b["name"], {}).get("result") not in ("won", "lost")]
    if not open_bets and not args.full:
        print("[tracker] all bets settled, nothing to check")
        return

    if args.from_file:
        with open(args.from_file, encoding="utf-8") as f:
            data = json.load(f)
        games = {e["id"]: Game(e, data["summaries"].get(e["id"])) for e in data["events"]}
    else:
        games = load_games(now, tz)

    alerts, status_lines = [], []
    for bet in bets:
        bs = state.setdefault(bet["name"], {"legs": {}, "result": None, "first_td": None})
        results = []
        lines = []
        for i, leg in enumerate(bet["legs"]):
            status, prog, g = grade_leg(leg, games)
            results.append(status)
            key = str(i)
            prev = bs["legs"].get(key)
            icon = {"won": "✅", "lost": "❌", "pending": "⏳"}[status]
            lines.append(f"  {icon} {leg_label(leg)}: {prog}")
            if status != "pending" and prev != status and not first_run:
                verb = "HIT" if status == "won" else "BUSTED"
                alerts.append(f"{icon} {leg_label(leg)} {verb} - {prog}\n   ({bet['name']})")
            bs["legs"][key] = status
            if leg["type"] == "first_td" and g is not None:
                tds = g.touchdowns()
                if tds and bs.get("first_td") != tds[0][1]:
                    bs["first_td"] = tds[0][1]
                    if not first_run:
                        alerts.append(f"🏈 First TD in {g.label.split(' (')[0]}: {tds[0][1]}")

        if "lost" in results:
            result = "lost"
        elif all(r == "won" for r in results):
            result = "won"
        else:
            result = None
        if result and bs.get("result") != result and not first_run:
            if result == "won":
                alerts.append(f"🎉 WON: {bet['name']} - ${bet.get('payout', 0):.2f} back on ${bet.get('stake', 0):g}")
            else:
                alerts.append(f"💀 LOST: {bet['name']}")
        bs["result"] = result
        head = {"won": "WON", "lost": "LOST", None: "LIVE"}[result]
        status_lines.append(f"{bet['name']} [{head}] - ${bet.get('payout', 0):.2f} on ${bet.get('stake', 0):g}")
        status_lines += lines

    stamp = now.astimezone(tz).strftime("%-I:%M %p")
    if first_run or args.full:
        msg = f"BET TRACKER - status at {stamp}\n\n" + "\n".join(status_lines)
    elif alerts:
        msg = f"BET TRACKER - {stamp}\n\n" + "\n\n".join(alerts)
    else:
        msg = ""

    print(msg or f"[tracker] {stamp}: no changes")
    if msg and args.webhook and not args.dry_run:
        send_webhook(args.webhook, msg)
    with open(args.state, "w", encoding="utf-8") as f:
        json.dump(state, f)


if __name__ == "__main__":
    main()
