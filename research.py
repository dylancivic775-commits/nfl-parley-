"""
Research layer for the NFL bot.

Checks each bet against how the players and teams have actually played this
season, using free nflverse data (game-by-game stats, snap counts, injury
reports, schedule with Vegas lines) plus a weather forecast for outdoor games.

For player props it builds a "research probability" from:
  * Game logs: how often the player has gone over/under this line this season,
    weighting recent games more.
  * Role: each past game is scaled to the snap share he's had in his last two
    games, so a player losing playing time is projected lower.
  * Matchup: how much this opponent allows to his position for this stat,
    compared with the league average.
  * Game script: the team's Vegas-implied points for this game.
  * Weather: strong wind or rain lowers passing and receiving projections.
  * Injury report: Out/Doubtful players are dropped; Questionable is penalized.

For moneylines, spreads and totals it uses a simple team model built from each
team's points scored and allowed this season, home field and wind.

The bot only keeps a bet if this research says the price is fair or better.
"""

import csv
import io
import json
import math
import re
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

NFLVERSE = "https://github.com/nflverse/nflverse-data/releases/download"
HEADERS = {"User-Agent": "nfl-parlay-bot/4.0"}

TEAM_ABBR = {
    "Arizona Cardinals": "ARI", "Atlanta Falcons": "ATL", "Baltimore Ravens": "BAL",
    "Buffalo Bills": "BUF", "Carolina Panthers": "CAR", "Chicago Bears": "CHI",
    "Cincinnati Bengals": "CIN", "Cleveland Browns": "CLE", "Dallas Cowboys": "DAL",
    "Denver Broncos": "DEN", "Detroit Lions": "DET", "Green Bay Packers": "GB",
    "Houston Texans": "HOU", "Indianapolis Colts": "IND", "Jacksonville Jaguars": "JAX",
    "Kansas City Chiefs": "KC", "Las Vegas Raiders": "LV", "Los Angeles Chargers": "LAC",
    "Los Angeles Rams": "LA", "Miami Dolphins": "MIA", "Minnesota Vikings": "MIN",
    "New England Patriots": "NE", "New Orleans Saints": "NO", "New York Giants": "NYG",
    "New York Jets": "NYJ", "Philadelphia Eagles": "PHI", "Pittsburgh Steelers": "PIT",
    "San Francisco 49ers": "SF", "Seattle Seahawks": "SEA", "Tampa Bay Buccaneers": "TB",
    "Tennessee Titans": "TEN", "Washington Commanders": "WAS",
}

# Outdoor stadiums only (domes and closed roofs get no weather adjustment).
STADIUM_COORDS = {
    "Acrisure": (40.4468, -80.0158), "Bank of America": (35.2258, -80.8528),
    "Empower Field": (39.7439, -105.0201), "Estadio Banorte": (19.3029, -99.1505),
    "EverBank": (30.3239, -81.6373), "Arrowhead": (39.0489, -94.4839),
    "Gillette": (42.0909, -71.2643), "Hard Rock": (25.9580, -80.2389),
    "Highmark": (42.7738, -78.7870), "Huntington Bank": (41.5061, -81.6995),
    "Lambeau": (44.5013, -88.0622), "Levi's": (37.4030, -121.9700),
    "Lincoln Financial": (39.9008, -75.1675), "Lumen": (47.5952, -122.3316),
    "M&T Bank": (39.2780, -76.6227), "MetLife": (40.8135, -74.0745),
    "Nissan": (36.1665, -86.7713), "Northwest Stadium": (38.9078, -76.8645),
    "Paycor": (39.0955, -84.5161), "Raymond James": (27.9759, -82.5033),
    "Soldier Field": (41.8623, -87.6167), "Tottenham": (51.6043, -0.0664),
    "Wembley": (51.5560, -0.2796),
}

# Odds API prop market -> (nflverse stat columns, stat family)
PROP_STATS = {
    "player_pass_yds": (["passing_yards"], "pass"),
    "player_pass_tds": (["passing_tds"], "pass"),
    "player_pass_completions": (["completions"], "pass"),
    "player_rush_yds": (["rushing_yards"], "rush"),
    "player_rush_attempts": (["carries"], "rush"),
    "player_reception_yds": (["receiving_yards"], "rec"),
    "player_receptions": (["receptions"], "rec"),
    "player_anytime_td": (["rushing_tds", "receiving_tds"], "td"),
}
for _k in list(PROP_STATS):  # alternate lines grade the same stat
    PROP_STATS[_k + "_alternate"] = PROP_STATS[_k]

SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
ATHENA_ALIASES = {"LA": "LAR", "WAS": "WSH", "JAX": "JAC"}
# Sportradar team aliases that differ from nflverse team codes.
TEAM_ABBR_SR = {"WSH": "WAS", "LAR": "LA"}
# Minimum recent volume (average of last 4 games) to bet a player's Over.
VOLUME = {"rec": ("targets", 4.0), "rush": ("carries", 8.0)}
RECENCY = 0.85        # weight multiplier per game back in time
MIN_GAMES = 4         # fewer games than this = not enough to research
GAME_SD = 13.5        # NFL margin standard deviation (points)
TOTAL_SD = 13.0


def norm_name(name: str) -> str:
    toks = re.sub(r"[^a-z ]", "", (name or "").lower().replace("-", " ")).split()
    return " ".join(t for t in toks if t not in SUFFIXES)


def phi(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _download_csv(url: str) -> List[dict]:
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=120) as r:
        return list(csv.DictReader(io.StringIO(r.read().decode("utf-8"))))


class Research:
    def __init__(self, season: int, data_dir: Optional[str] = None, weather: bool = True,
                 athena=None, sportradar=None):
        self.season = str(season)
        self.weather_on = weather
        self.athena = athena  # optional second opinion (athena.Athena)
        self.sportradar = sportradar  # optional fresher injury source (sportradar.Sportradar)
        files = {
            "stats": f"stats_player/stats_player_week_{season}.csv",
            "snaps": f"snap_counts/snap_counts_{season}.csv",
            "inj": f"injuries/injuries_{season}.csv",
            "games": "schedules/games.csv",
        }
        data = {}
        for key, path in files.items():
            if data_dir:
                with open(f"{data_dir}/{path.split('/')[-1]}", encoding="utf-8") as f:
                    data[key] = list(csv.DictReader(f))
            else:
                data[key] = _download_csv(f"{NFLVERSE}/{path}")
        self._index(data)
        self._weather_cache: Dict[str, tuple] = {}
        self._def_cache: Dict[tuple, tuple] = {}
        self._load_sportradar()

    # ------------------------------------------------- sportradar injuries --

    def _load_sportradar(self) -> None:
        """Overlay Sportradar's injury designations on the nflverse ones.

        Sportradar is fresher, so where it has a game designation for a player
        it wins. Any failure just leaves the nflverse data in charge.
        """
        self.sr_injuries: Dict[str, dict] = {}
        if not self.sportradar:
            return
        unplayed = [int(g["week"]) for g in self.games if g["home_score"] in ("", "NA")]
        if not unplayed:
            return
        week = min(unplayed)
        try:
            self.sr_injuries = self.sportradar.injuries(int(self.season), week)
            n = sum(1 for v in self.sr_injuries.values() if v["status"])
            print(f"[sportradar] week {week}: {n} injury designations loaded")
        except Exception as e:
            print(f"[sportradar] unavailable ({e}); using nflverse injuries only")

    # ----------------------------------------------------------- indexing --

    def _index(self, data: dict) -> None:
        self.games = [g for g in data["games"] if g["season"] == self.season]
        played = [g for g in self.games if g["home_score"] not in ("", "NA")]

        # Team scoring for the team model and team-games for defense rates.
        self.team = {}
        self.team_game_ids: Dict[str, set] = {}
        for g in played:
            hs, as_ = _num(g["home_score"]), _num(g["away_score"])
            for t, pf, pa in ((g["home_team"], hs, as_), (g["away_team"], as_, hs)):
                s = self.team.setdefault(t, {"pf": 0.0, "pa": 0.0, "n": 0})
                s["pf"] += pf
                s["pa"] += pa
                s["n"] += 1
                self.team_game_ids.setdefault(t, set()).add(g["game_id"])
        # Simple Rating System: average margin adjusted for strength of schedule.
        margins: Dict[str, List[float]] = {}
        opps: Dict[str, List[str]] = {}
        for g in played:
            m = _num(g["home_score"]) - _num(g["away_score"])
            hfa = 1.5 if g.get("location") == "Home" else 0.0
            margins.setdefault(g["home_team"], []).append(m - hfa)
            margins.setdefault(g["away_team"], []).append(-m + hfa)
            opps.setdefault(g["home_team"], []).append(g["away_team"])
            opps.setdefault(g["away_team"], []).append(g["home_team"])
        srs = {t: sum(v) / len(v) for t, v in margins.items()}
        for _ in range(20):
            new = {t: sum(margins[t]) / len(margins[t]) + sum(srs[o] for o in opps[t]) / len(opps[t])
                   for t in srs}
            mean = sum(new.values()) / len(new)
            srs = {t: v - mean for t, v in new.items()}
        self.srs = srs
        n_all = sum(s["n"] for s in self.team.values()) or 1
        self.league_ppg = sum(s["pf"] for s in self.team.values()) / n_all
        lines = [_num(g["total_line"]) for g in self.games if g["total_line"] not in ("", "NA")]
        self.league_team_total = (sum(lines) / len(lines) / 2) if lines else 22.5

        # Player game logs.
        self.stats: Dict[str, Dict[int, dict]] = {}
        self.pos: Dict[str, str] = {}
        for r in data["stats"]:
            if r.get("season_type") != "REG":
                continue
            k = norm_name(r["player_display_name"])
            self.stats.setdefault(k, {})[int(r["week"])] = r
            if r.get("position"):
                self.pos[k] = r["position"]
        self.stat_rows = [r for r in data["stats"] if r.get("season_type") == "REG"]

        self.snaps: Dict[str, Dict[int, dict]] = {}
        for r in data["snaps"]:
            if r.get("game_type") != "REG" or _num(r["offense_snaps"]) <= 0:
                continue
            self.snaps.setdefault(norm_name(r["player"]), {})[int(r["week"])] = r

        self.injuries: Dict[tuple, str] = {}
        for r in data["inj"]:
            status = (r.get("report_status") or "").strip()
            if status:
                self.injuries[(norm_name(r["full_name"]), r["team"], int(r["week"]))] = status

    # ------------------------------------------------------------- lookups --

    def find_game(self, home: str, away: str, kickoff: datetime) -> Optional[dict]:
        h, a = TEAM_ABBR.get(home), TEAM_ABBR.get(away)
        if not h or not a:
            return None
        best = None
        for g in self.games:
            if {g["home_team"], g["away_team"]} != {h, a}:
                continue
            try:
                day = datetime.strptime(g["gameday"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            gap = abs((day - kickoff).total_seconds())
            if gap < 3 * 86400 and (best is None or gap < best[0]):
                best = (gap, g)
        return best[1] if best else None

    def wind_rain(self, game: dict, kickoff: datetime) -> tuple:
        """(wind mph, rain mm/h) at kickoff for outdoor games, else (0, 0)."""
        if not self.weather_on or game.get("roof") != "outdoors":
            return 0.0, 0.0
        if game["game_id"] in self._weather_cache:
            return self._weather_cache[game["game_id"]]
        coords = next((c for k, c in STADIUM_COORDS.items() if k in game.get("stadium", "")), None)
        result = (0.0, 0.0)
        if coords:
            try:
                url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
                       "&hourly=wind_speed_10m,precipitation&wind_speed_unit=mph&timezone=UTC"
                       "&forecast_days=7" % coords)
                with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=20) as r:
                    h = json.load(r)["hourly"]
                times = [datetime.fromisoformat(t).replace(tzinfo=timezone.utc) for t in h["time"]]
                idx = [i for i, t in enumerate(times)
                       if kickoff - timedelta(minutes=30) <= t <= kickoff + timedelta(hours=3)]
                if idx:
                    wind = max(h["wind_speed_10m"][i] or 0 for i in idx)
                    rain = max(h["precipitation"][i] or 0 for i in idx)
                    result = (float(wind), float(rain))
            except Exception as e:
                print(f"[research] weather unavailable for {game['game_id']}: {e}")
        self._weather_cache[game["game_id"]] = result
        return result

    def implied_total(self, game: dict, team: str) -> Optional[float]:
        if game.get("total_line") in ("", "NA", None) or game.get("spread_line") in ("", "NA", None):
            return None
        total, spread = _num(game["total_line"]), _num(game["spread_line"])  # spread: + = home favored
        return (total + spread) / 2 if team == game["home_team"] else (total - spread) / 2

    def defense_factor(self, defense: str, pos: str, cols: List[str]) -> tuple:
        """How much this defense allows to this position for this stat vs league average."""
        key = (defense, pos, tuple(cols))
        if key in self._def_cache:
            return self._def_cache[key]
        allowed: Dict[str, float] = {}
        for r in self.stat_rows:
            p = "RB" if r.get("position") == "FB" else r.get("position")
            if p == pos:
                allowed[r["opponent_team"]] = allowed.get(r["opponent_team"], 0.0) + sum(_num(r[c]) for c in cols)
        games = {t: len(ids) for t, ids in self.team_game_ids.items()}
        total_g = sum(games.values()) or 1
        league = sum(allowed.values()) / total_g
        n = games.get(defense, 0)
        if league <= 0 or n == 0:
            res = (1.0, n)
        else:
            raw = (allowed.get(defense, 0.0) / n) / league
            res = (clip(1 + (raw - 1) * n / (n + 6), 0.8, 1.2), n)
        self._def_cache[key] = res
        return res

    # --------------------------------------------------------- prop model --

    def check_prop(self, market: str, player: str, side: str, point, home: str, away: str,
                   kickoff: datetime) -> dict:
        if market not in PROP_STATS:
            return {"prob": None, "note": "no research for this market"}
        cols, family = PROP_STATS[market]
        k = norm_name(player)
        game = self.find_game(home, away, kickoff)
        if game is None:
            return {"prob": None, "note": "game not in schedule"}
        snaps = self.snaps.get(k, {})
        stats = self.stats.get(k, {})
        weeks = sorted(set(snaps) | set(stats))
        if len(weeks) < MIN_GAMES:
            return {"prob": None, "note": f"only {len(weeks)} games played"}

        latest = max(weeks)
        team = (snaps.get(latest) or stats.get(latest) or {}).get("team")
        if team not in (game["home_team"], game["away_team"]):
            return {"prob": None, "note": "player team mismatch"}
        opp = game["away_team"] if team == game["home_team"] else game["home_team"]
        pos = self.pos.get(k, "")
        pos = "RB" if pos == "FB" else pos

        status = self.injuries.get((k, team, int(game["week"])), "")
        sr = self.sr_injuries.get(k)
        if sr and sr["status"] and TEAM_ABBR_SR.get(sr["team"], sr["team"]) == team:
            status = sr["status"]  # Sportradar is fresher than nflverse
        if status in ("Out", "Doubtful"):
            return {"prob": None, "note": f"injury report: {status}"}

        # Per-game values, scaled to his current role (snap share, last 2 games).
        values = []
        pcts = {w: _num(snaps[w]["offense_pct"]) for w in snaps}
        # Current role = median snap share of his last 3 games, so one game cut
        # short (injury, blowout) doesn't swing the projection.
        recent = sorted(pcts[w] for w in sorted(pcts)[-3:])
        role_now = recent[len(recent) // 2] if recent else None
        for w in weeks:
            v = sum(_num(stats.get(w, {}).get(c)) for c in cols)
            scale = 1.0
            if pos != "QB" and role_now and pcts.get(w):
                scale = clip(role_now / pcts[w], 0.6, 1.5)
            values.append((w, v, v * scale))

        # Matchup, game script and weather.
        d_factor, _ = self.defense_factor(opp, pos, cols)
        tt = self.implied_total(game, team)
        env = clip((tt / self.league_team_total) ** 0.5, 0.88, 1.12) if tt else 1.0
        wind, rain = self.wind_rain(game, kickoff)
        wx = 1.0
        if family in ("pass", "rec"):
            wx = 0.88 if wind >= 20 else 0.94 if wind >= 15 else 1.0
            wx *= 0.95 if rain >= 2.5 else 1.0
        elif family == "rush" and wind >= 15:
            wx = 1.03
        factor = d_factor * env * wx

        n = len(values)
        weights = [RECENCY ** (n - 1 - i) for i in range(n)]
        if family == "td":
            rate = sum(w * v for w, (_, _, v) in zip(weights, values)) / sum(weights)
            p_yes = 1 - math.exp(-max(rate * factor, 0.0))
            prob = p_yes if side == "Yes" else 1 - p_yes
            raw_hits = sum(1 for _, v, _ in values if (v >= 1) == (side == "Yes"))
        else:
            line = float(point)
            over_w = sum(w for w, (_, _, v) in zip(weights, values) if v * factor > line)
            p_over = (over_w + 0.5) / (sum(weights) + 1.0)  # light smoothing for small samples
            prob = p_over if side == "Over" else 1 - p_over
            raw_hits = sum(1 for _, v, _ in values if (v > line) == (side == "Over"))
        if status == "Questionable":
            prob *= 0.85

        last3 = ",".join(f"{v:g}" for _, v, _ in values[-3:])
        trend = ""
        if role_now and len(pcts) >= 3:
            avg = sum(pcts.values()) / len(pcts)
            trend = "↑" if role_now > avg * 1.15 else "↓" if role_now < avg * 0.85 else ""
        # Don't bet against a role that's moving the other way.
        if family != "td" and pos != "QB":
            if side == "Under" and trend == "↑":
                return {"prob": None, "note": "snaps rising, skip Under"}
            if side == "Over" and trend == "↓":
                return {"prob": None, "note": "snaps falling, skip Over"}
        # Overs need volume: a player who only sees a few targets or carries
        # can go catchless on one change in game script, whatever his history.
        vol_col, vol_min = VOLUME.get(family, (None, 0))
        vol = None
        if vol_col and pos != "QB":
            last4 = weeks[-4:]
            vol = sum(_num(stats.get(w, {}).get(vol_col)) for w in last4) / len(last4)
            if side == "Over" and vol < vol_min:
                word = "targets" if vol_col == "targets" else "carries"
                return {"prob": None, "note": f"low volume ({vol:.1f} {word}/game), skip Over"}
        bits = [f"hit {raw_hits}/{n}", f"last {last3}"]
        if vol is not None:
            bits.append(f"{vol:.1f} {'tgt' if vol_col == 'targets' else 'car'}/g")
        if role_now and pos != "QB":
            bits.append(f"snaps {role_now:.0%}{trend}")
        if abs(d_factor - 1) >= 0.05:
            bits.append(f"vs {opp} {'soft' if d_factor > 1 else 'tough'}")
        if wind >= 15:
            bits.append(f"wind {wind:.0f}mph")
        if status:
            bits.append(status)
        return {"prob": clip(prob, 0.01, 0.99), "note": " | ".join(bits), "n": n}

    # --------------------------------------------------------- team model --

    def _rating(self, t: str) -> tuple:
        s = self.team.get(t)
        if not s or s["n"] == 0:
            return 0.0, self.league_ppg, self.league_ppg, 0
        shrink = s["n"] / (s["n"] + 3)
        off = self.league_ppg + (s["pf"] / s["n"] - self.league_ppg) * shrink
        dfn = self.league_ppg + (s["pa"] / s["n"] - self.league_ppg) * shrink
        return self.srs.get(t, 0.0) * shrink, off, dfn, s["n"]

    def check_line(self, market: str, side: str, point, home: str, away: str,
                   kickoff: datetime) -> dict:
        game = self.find_game(home, away, kickoff)
        if game is None:
            return {"prob": None, "note": "game not in schedule"}
        H, A = game["home_team"], game["away_team"]
        (rh, oh, dh, nh), (ra, oa, da, na) = self._rating(H), self._rating(A)
        if min(nh, na) < 3:
            return {"prob": None, "note": "too few games for team model"}
        hfa = 1.5 if game.get("location") == "Home" else 0.0
        margin_home = rh - ra + hfa
        if market == "h2h":
            pick = TEAM_ABBR.get(side)
            m = margin_home if pick == H else -margin_home
            prob = phi(m / GAME_SD)
            return {"prob": prob, "note": f"team model {prob:.0%} ({pick} proj {m:+.1f})"}
        if market == "spreads":
            pick = TEAM_ABBR.get(side)
            m = margin_home if pick == H else -margin_home
            prob = phi((m + float(point)) / GAME_SD)
            return {"prob": prob, "note": f"team model {prob:.0%} ({pick} proj {m:+.1f})"}
        if market == "totals":
            proj = (oh + da) / 2 + (oa + dh) / 2
            wind, _ = self.wind_rain(game, kickoff)
            proj -= 4 if wind >= 20 else 2 if wind >= 15 else 0
            p_over = 1 - phi((float(point) - proj) / TOTAL_SD)
            prob = p_over if side == "Over" else 1 - p_over
            extra = f", wind {wind:.0f}mph" if wind >= 15 else ""
            return {"prob": prob, "note": f"team model {prob:.0%} (proj total {proj:.0f}{extra})"}
        return {"prob": None, "note": "no research for this market"}

    def check(self, market: str, player: str, side: str, point, home: str, away: str,
              kickoff: datetime) -> dict:
        if market in ("h2h", "spreads", "totals"):
            res = self.check_line(market, side, point, home, away, kickoff)
        else:
            res = self.check_prop(market, player, side, point, home, away, kickoff)
        if self.athena is None or res.get("prob") is None:
            return res  # hard rules (injury, volume, role trend) aren't overridden
        game = self.find_game(home, away, kickoff)
        if game is None:
            return res
        gid = game["game_id"]
        a, w = None, 0.5
        try:
            if market == "h2h":
                abbr = TEAM_ABBR.get(side, "")
                for code in (abbr, ATHENA_ALIASES.get(abbr, abbr)):
                    a = self.athena.moneyline(gid, code)
                    if a is not None:
                        break
                w = 0.7  # Athena's game model beats our simple team rating
            elif market == "totals":
                a = self.athena.total(gid, side, point)
            elif market != "spreads":
                a = self.athena.prop(gid, market, player, side, point)
        except Exception as e:
            print(f"[athena] skipped: {e}")
        if a is not None:
            res["athena"] = a
            res["prob"] = (1 - w) * res["prob"] + w * a
            res["note"] = f"{res['note']} | Athena {a:.0%}"
        return res
