"""
Sportradar NFL v7 client (optional second data source for research.py).

Gives the research step fresher injury designations (Out / Doubtful /
Questionable) and weekly depth charts than the free nflverse files, which can
lag by a day or more. It has NO betting odds: prices still come from The Odds
API.

The key is read from the SPORTRADAR_API_KEY environment variable (a GitHub
Actions secret). It is sent in the x-api-key header and never printed.
SPORTRADAR_ACCESS picks the access level ("trial" or "production"); if it is
not set, "trial" is tried first and then "production".

Run `python sportradar.py --check` to test the key and look up a few players.
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from typing import Dict, List, Optional

BASE = "https://api.sportradar.com/nfl/official"
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
KNOWN_STATUS = {"out": "Out", "doubtful": "Doubtful", "questionable": "Questionable"}
# Worst first, so a player with several injuries gets the most serious status.
SEVERITY = ["Out", "Doubtful", "Questionable"]


class SportradarError(Exception):
    pass


def norm_name(name: str) -> str:
    """Same normalization as research.norm_name so names match across sources."""
    toks = re.sub(r"[^a-z ]", "", (name or "").lower().replace("-", " ")).split()
    return " ".join(t for t in toks if t not in SUFFIXES)


class Sportradar:
    def __init__(self, key: Optional[str] = None, access: Optional[str] = None):
        self.key = (key or os.environ.get("SPORTRADAR_API_KEY", "")).strip()
        if not self.key:
            raise SportradarError("no SPORTRADAR_API_KEY set")
        env_access = (access or os.environ.get("SPORTRADAR_ACCESS", "")).strip().lower()
        self.access_levels = [env_access] if env_access else ["trial", "production"]
        self.access = None  # the level that worked, once known

    def _get(self, path: str) -> dict:
        last = None
        levels = [self.access] if self.access else self.access_levels
        for level in levels:
            url = f"{BASE}/{level}/v7/en/{path}"
            req = urllib.request.Request(url, headers={"x-api-key": self.key,
                                                       "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=25) as r:
                    data = json.load(r)
                self.access = level
                return data
            except urllib.error.HTTPError as e:
                # Only the status code is reported, never the URL or key.
                last = f"HTTP {e.code} on {level} access"
            except Exception as e:  # network trouble, bad JSON
                last = f"{type(e).__name__} on {level} access"
        raise SportradarError(last or "request failed")

    @staticmethod
    def _week(week: int) -> str:
        return f"{int(week):02d}"

    # ----------------------------------------------------------------- feeds --

    def injuries(self, season: int, week: int, season_type: str = "REG") -> Dict[str, dict]:
        """{normalized player name: {team, position, status, practice, detail}}.

        Only players with a game designation (Out/Doubtful/Questionable) get a
        status; practice-only entries are kept with status "".
        """
        data = self._get(f"seasons/{season}/{season_type}/{self._week(week)}/injuries.json")
        out: Dict[str, dict] = {}
        for team in data.get("teams", []):
            alias = team.get("alias") or ""
            for p in team.get("players", []):
                status, practice, detail = "", "", ""
                for inj in p.get("injuries", []) or []:
                    s = KNOWN_STATUS.get((inj.get("status") or "").strip().lower(), "")
                    if s and (not status or SEVERITY.index(s) < SEVERITY.index(status)):
                        status = s
                    practice = practice or ((inj.get("practice") or {}).get("status") or "")
                    detail = detail or (inj.get("primary") or "")
                out[norm_name(p.get("name", ""))] = {
                    "team": alias, "position": p.get("position", ""),
                    "status": status, "practice": practice, "detail": detail,
                }
        return out

    def depth_charts(self, season: int, week: int, season_type: str = "REG") -> Dict[str, dict]:
        """{normalized player name: {team, slot, depth}} for offense."""
        data = self._get(f"seasons/{season}/{season_type}/{self._week(week)}/depth_charts.json")
        out: Dict[str, dict] = {}
        for team in data.get("teams", []):
            alias = team.get("alias") or ""
            for unit in team.get("offense", []) or []:
                slot = (unit.get("position") or {}).get("name", "")
                for p in (unit.get("position") or {}).get("players", []) or []:
                    out[norm_name(p.get("name", ""))] = {
                        "team": alias, "slot": slot, "depth": p.get("depth")}
        return out


# ------------------------------------------------------------------- check --

CHECK_PLAYERS = ["Jahan Dotson", "Drake London", "Olamide Zaccheaus", "Zachariah Branch",
                 "Samaje Perine", "Chase Brown", "Laquon Treadwell", "Isaac TeSlaa",
                 "Amon-Ra St. Brown", "Kyle Juszczyk"]


def _check(season: int, week: int) -> int:
    try:
        sr = Sportradar()
    except SportradarError as e:
        print(f"[check] FAIL: {e}. Is the repo secret SPORTRADAR_API_KEY set?")
        return 1
    ok = True
    try:
        inj = sr.injuries(season, week)
        designated = sum(1 for v in inj.values() if v["status"])
        print(f"[check] injuries OK on '{sr.access}' access: {len(inj)} players, "
              f"{designated} with a game designation")
        for name in CHECK_PLAYERS:
            v = inj.get(norm_name(name))
            print(f"   {name:20s} " + (f"{v['team']} {v['status'] or '(no designation)'} "
                                       f"| practice: {v['practice'] or '-'} | {v['detail']}"
                                       if v else "not on injury report"))
    except SportradarError as e:
        ok = False
        print(f"[check] injuries FAIL: {e}")
    try:
        dc = sr.depth_charts(season, week)
        print(f"[check] depth charts OK: {len(dc)} offensive players")
        for name in CHECK_PLAYERS:
            v = dc.get(norm_name(name))
            print(f"   {name:20s} " + (f"{v['team']} {v['slot']} depth {v['depth']}"
                                       if v else "not on depth chart"))
    except SportradarError as e:
        ok = False
        print(f"[check] depth charts FAIL: {e}")
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Test the Sportradar NFL key.")
    ap.add_argument("--check", action="store_true", required=True)
    ap.add_argument("--season", type=int, default=2026)
    ap.add_argument("--week", type=int, default=10)
    a = ap.parse_args()
    sys.exit(_check(a.season, a.week))
