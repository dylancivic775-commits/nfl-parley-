"""Lineup and inactives gate: runs before any pick is paper-tracked or any alert is posted.

BLOCKS a model pick or a market-gap alert when:
  * the player is Out / Doubtful / Questionable (also IR, Suspended, NFI, PUP, Day-to-Day, or an unrecognised
    report wording such as "Inactive for Week N", which MoneyLine reports as Unknown),
  * the team's starting QB is unknown, is listed on the injury report, or changed from last week,
  * the lineup data was fetched more than ``max_minutes_before_kickoff`` (90) minutes before kickoff, or is missing.
Game lines (spread, total, moneyline) check both teams' QBs; props check the player's team.

It changes no probability, EV, blend weight or the 12-point gate: it only decides whether a pick or alert goes out.

Sources, named on every alert and block line:
  * inactives: no official NFL inactives feed is available to this system (MoneyLine has none; nfl.com is not
    reachable from the cloud session), so it uses MoneyLine's team injury report, labelled
    "MoneyLine injury report (not official inactives)" with its fetch time.
  * today's starting QB: the QB the books post passing lines for in this game (MoneyLine props payload).
  * last week's starting QB: nflverse schedule (``away_qb_name`` / ``home_qb_name``) for the team's last played
    game, falling back to the QB with the most pass attempts in that game's box score.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import pandas as pd

from ..teams import to_abbr
from .engine import norm_name
from .role_check import PASSING_MARKETS

INACTIVES_LABEL = "MoneyLine injury report (not official inactives)"
QB_LABEL = "books' passing lines via MoneyLine"
BLOCK_STATUS = {"out", "doubtful", "questionable", "ir", "injured reserve", "suspended", "nfi", "pup",
                "day-to-day", "unknown"}
DEFAULTS = {"enabled": True, "max_minutes_before_kickoff": 90, "window_minutes": 100}


def _et(ts: pd.Timestamp) -> str:
    return ts.tz_convert("America/New_York").strftime("%-I:%M %p ET")


@dataclass
class Verdict:
    blocked: bool = False
    reasons: List[str] = field(default_factory=list)
    sources: List[str] = field(default_factory=list)

    def block(self, why: str) -> None:
        self.blocked = True
        self.reasons.append(why)

    @property
    def source_text(self) -> str:
        return "; ".join(dict.fromkeys(self.sources)) or f"{INACTIVES_LABEL}: none fetched"


class LineupGate:
    def __init__(self, cfg: dict, reports: pd.DataFrame, stats: Optional[pd.DataFrame], games: pd.DataFrame,
                 now: pd.Timestamp):
        self.c = {**DEFAULTS, **cfg.get("lineup_gate", {})}
        self.now, self.stats = now, stats
        self.games = games
        self.gidx = games.set_index("game_id")
        r = reports.copy() if reports is not None and len(reports) else pd.DataFrame(
            columns=["event_id", "team", "player", "status", "source", "markets", "fetched_at", "ingested_at"])
        r["ing"] = pd.to_datetime(r["ingested_at"], utc=True)
        r["fet"] = pd.to_datetime(r["fetched_at"], utc=True, errors="coerce").fillna(r["ing"])
        r = r[r["ing"] <= now]                            # leakage guard
        r["nm"] = r["player"].map(norm_name)
        self.r = r

    # ---------------------------------------------------------------------------------------------- sources --

    def injury_report(self, team: str) -> Tuple[Optional[pd.DataFrame], Optional[pd.Timestamp]]:
        x = self.r[(self.r["source"] == "injury_report") & (self.r["team"] == team)]
        if not len(x):
            return None, None
        last = x["ing"].max()
        return x[x["ing"] == last], last

    def starter(self, team: str, event_id: str) -> Tuple[List[str], Optional[pd.Timestamp]]:
        """QBs with a passing line for this game, from the latest props capture that has any passing line."""
        x = self.r[(self.r["source"] == "props") & (self.r["team"] == team) & (self.r["event_id"] == event_id)]
        x = x[x["markets"].fillna("").map(lambda m: bool(PASSING_MARKETS & set(m.split(","))))]
        if not len(x):
            return [], None
        last = x["ing"].max()
        x = x[x["ing"] == last]
        return sorted(set(x["player"])), min(last, x["fet"].min())

    def last_week_qb(self, team: str) -> Tuple[Optional[str], Optional[str]]:
        """(name, game label) of the starting QB in the team's last played game before now."""
        g = self.games
        played = g["played"].astype(bool) if "played" in g else g["home_score"].notna()
        g = g[played & (g["kickoff"] < self.now) & ((g["home_team"] == team) | (g["away_team"] == team))]
        if not len(g):
            return None, None
        last = g.sort_values("kickoff").iloc[-1]
        side = "home" if last["home_team"] == team else "away"
        name = last.get(f"{side}_qb_name")
        label = f"week {last['week']}"
        if isinstance(name, str) and name:
            return name, label
        st = self.stats
        if st is not None and len(st):
            q = st[(st["game_id"] == last["game_id"]) & (st["team"] == team) & (st["position"] == "QB")]
            if len(q) and q["attempts"].max() > 0:
                return str(q.sort_values("attempts").iloc[-1]["player_display_name"]), label
        return None, label

    def player_team(self, player: str, event_id: str, game_id: str) -> Optional[str]:
        nm = norm_name(player)
        x = self.r[(self.r["source"] == "props") & (self.r["event_id"] == event_id) & (self.r["nm"] == nm)]
        if len(x):
            return str(x.iloc[-1]["team"])
        st = self.stats
        if st is None or game_id not in self.gidx.index:
            return None
        g = self.gidx.loc[game_id]
        g = g if isinstance(g, pd.Series) else g.iloc[0]
        h = st[st["team"].isin([g["home_team"], g["away_team"]]) & (st["kickoff"] < self.now)]
        h = h[h["player_display_name"].map(norm_name) == nm]
        return str(h.sort_values("kickoff").iloc[-1]["team"]) if len(h) else None

    # ------------------------------------------------------------------------------------------------ check --

    def check(self, event_id: str, game_id: str, kickoff: str, player: str = "") -> Verdict:
        v = Verdict()
        ko = pd.Timestamp(kickoff)
        ko = ko.tz_localize("UTC") if ko.tzinfo is None else ko
        earliest = ko - pd.Timedelta(minutes=self.c["max_minutes_before_kickoff"])
        if game_id in self.gidx.index:
            g = self.gidx.loc[game_id]
            g = g if isinstance(g, pd.Series) else g.iloc[0]
            game_teams = [g["away_team"], g["home_team"]]
        else:
            game_teams = []
        if player:
            t = self.player_team(player, event_id, game_id)
            if t is None:
                v.block(f"{player}: team unknown")
                return v
            teams = [t]
        else:
            teams = game_teams
            if not teams:
                v.block("game not found in schedule")
                return v
        mins = int(self.c["max_minutes_before_kickoff"])
        for team in teams:
            rep, at = self.injury_report(team)
            if rep is None:
                v.block(f"{team}: no injury report fetched")
            else:
                v.sources.append(f"{INACTIVES_LABEL} {_et(at)}")
                if at < earliest:
                    v.block(f"{team}: lineup data from {_et(at)} is more than {mins} min before kickoff")
                elif player:
                    hit = rep[rep["nm"] == norm_name(player)]
                    st = str(hit.iloc[-1]["status"]).lower() if len(hit) else ""
                    if st in BLOCK_STATUS:
                        v.block(f"{player} listed {hit.iloc[-1]['status']}")
            qbs, qat = self.starter(team, event_id)
            if len(qbs) != 1:
                v.block(f"{team}: starting QB unknown" + (f" (lines for {', '.join(qbs)})" if qbs else
                                                          " (no passing line posted)"))
                continue
            sq = qbs[0]
            v.sources.append(f"{team} QB {sq} ({QB_LABEL} {_et(qat)})")
            if qat < earliest:
                v.block(f"{team}: QB data from {_et(qat)} is more than {mins} min before kickoff")
            if rep is not None:
                hit = rep[rep["nm"] == norm_name(sq)]
                if len(hit) and str(hit.iloc[-1]["status"]).lower() in BLOCK_STATUS:
                    v.block(f"{team}: starting QB {sq} listed {hit.iloc[-1]['status']}")
            lq, wk = self.last_week_qb(team)
            if lq is None:
                v.block(f"{team}: last week's starting QB unknown")
            elif norm_name(lq) != norm_name(sq):
                v.block(f"{team}: starting QB changed ({lq} {wk} -> {sq} today)")
        return v


# ------------------------------------------------------------------------------------------------ apply --

def enabled(cfg: dict) -> bool:
    return bool({**DEFAULTS, **cfg.get("lineup_gate", {})}["enabled"])


def gate_model_picks(cands, gate: LineupGate) -> Dict[str, Verdict]:
    """Model picks (not pass): a blocked pick becomes ROLE_BLOCKED (no paper bet, not posted). Returns verdicts."""
    from .role_check import BLOCKED, is_model_pick
    out = {}
    for i, c in enumerate(cands):
        if c.status == "pass" or not is_model_pick(c):
            continue
        v = gate.check(c.event_id, c.game_id, c.commence_time, c.player if c.market.startswith("player_") else "")
        out[i] = v
        if v.blocked:
            c.role_status = BLOCKED
            c.role_notes = list(c.role_notes) + [f"LINEUP: {r}" for r in v.reasons]
        c.role_notes = list(c.role_notes) + [f"lineup source: {v.source_text}"]
    return out


def gate_flags(flags, gate: LineupGate):
    """Split market-gap flags into (passed [(flag, verdict)], blocked [(flag, verdict)])."""
    ok, blocked = [], []
    for f in flags:
        v = gate.check(f.event_id, f.game_id, f.commence_time, f.player if f.market.startswith("player_") else "")
        (blocked if v.blocked else ok).append((f, v))
    return ok, blocked


def split_by_window(blocked, now: pd.Timestamp, window_min: float):
    """Blocked alerts for games inside the lineup window (each gets its own Discord line) vs later games (one
    summary line: they get their own lineup check in their own window)."""
    soon, later = [], []
    for f, v in blocked:
        mins = (pd.Timestamp(f.commence_time) - now).total_seconds() / 60
        (soon if mins <= window_min else later).append((f, v))
    return soon, later


def held_line(n: int, window_min: float) -> str:
    return (f"HELD {n} alert(s) for games more than {window_min:g} min away: no lineup check yet "
            f"({INACTIVES_LABEL}); each is re-checked in its own pre-kickoff pull")


def alert_with_source(line: str, v: Verdict) -> str:
    return f"{line} | lineup: {v.source_text}"


def block_line(desc: str, v: Verdict) -> str:
    """One line per block: what was blocked, why, and the source with its time."""
    return f"BLOCKED {desc} | {'; '.join(v.reasons)} | {v.source_text}"


def flag_desc(f, fees: dict, min_edge: float) -> str:
    from .market_gap import describe, _am
    who, prop, side, line = describe(f)
    return f"{f.app_name}: {who}, {prop}, {side}, {line} @ {_am(f.price_american)}"


def model_desc(c) -> str:
    return f"model lean: {c.label} ({c.matchup}) FD {c.price_american:+.0f}"
