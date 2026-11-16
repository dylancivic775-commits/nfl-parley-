"""Pre-pick role validation for MODEL-generated picks: injury status, material teammate absences, starting QB.

This is a label/block layer on top of the engine. It never changes probabilities, EV, uncertainty, the blend
weight or the engine's eligible/watchlist/pass gates. Market-gap alerts (no model) never pass through it.

Labels (one per candidate, most severe wins):
  ROLE_BLOCKED     the player is Out / Doubtful / IR / Suspended / NFI / PUP on a fresh, timestamped report.
                   Not posted and not paper-tracked; the recommendation row is still stored for audit.
  ROLE_FLAGGED     verified bad news that changes the role: a material teammate is out, the team's starting QB
                   differs from the QB in the player's recent history, or the player is Questionable.
  ROLE_UNVERIFIED  something needed is missing or stale (no fresh injury report, starter not confirmed, ...).
  ROLE_CHECKED     every needed item was verified from fresh, timestamped data and nothing changed.

Sources (all MoneyLine, all timestamped; nflverse injury rows have no publication time so they never verify):
  * team injury report  GET /teams/{id}/injuries (1 credit/team). A fresh report verifies everyone on the team:
    listed players have that status, unlisted players are active.
  * prop payload        per-player ``availability`` and ``teamAbbr`` that arrive with the props pull (no extra
    credits). ``unknown`` means MoneyLine cannot vouch for it. A passing-yards line for a QB on this event names
    the starter the books expect.
Recent usage, the history QB and teammate materiality come from nflverse weekly stats.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import pandas as pd

from ..teams import ABBR_TO_FULL, to_abbr
from .engine import norm_name

CHECKED, FLAGGED, UNVERIFIED, BLOCKED = "ROLE_CHECKED", "ROLE_FLAGGED", "ROLE_UNVERIFIED", "ROLE_BLOCKED"
SEVERITY = {CHECKED: 0, UNVERIFIED: 1, FLAGGED: 2, BLOCKED: 3}
BLOCK_STATUS = {"out", "doubtful", "ir", "suspended", "nfi", "pup", "injured reserve"}
FLAG_STATUS = {"questionable", "day-to-day", "unknown"}       # "Unknown" = report wording MoneyLine did not parse
ACTIVE_STATUS = {"active", "probable"}
PASSING_MARKETS = {"player_pass_yds", "player_pass_tds", "player_pass_attempts", "player_pass_completions"}
REPORT_ROW = "__report__"         # sentinel row: a team report was fetched (even if it lists nobody)
DEFAULTS = {"enabled": True, "max_age_minutes": 90, "lookback_games": 3, "material_opportunities": 4.0}


def team_id(abbr: str) -> str:
    """MoneyLine team id, e.g. BAL -> nfl-baltimore-ravens."""
    full = ABBR_TO_FULL[to_abbr(abbr)]
    return "nfl-" + "".join(ch if ch.isalnum() else "-" for ch in full.lower())


# ------------------------------------------------------------------------------------------- capture rows --

def rows_from_injuries(payload, team: str, event_id: str, ingested_at: str) -> List[dict]:
    """Rows for role_reports from GET /teams/{id}/injuries (payload['data'] may be a dict or a list)."""
    data = payload.get("data", payload) if isinstance(payload, dict) else payload
    players = data.get("players", []) if isinstance(data, dict) else (data or [])
    team = to_abbr(team)
    out = [{"event_id": event_id, "team": team, "player": REPORT_ROW, "position": "", "status": "", "source": "injury_report",
            "markets": "", "last_changed_at": None, "fetched_at": ingested_at, "ingested_at": ingested_at}]
    for p in players:
        out.append({"event_id": event_id, "team": team, "player": p.get("name") or "", "position": p.get("position") or "",
                    "status": p.get("status") or "", "source": "injury_report", "markets": "",
                    "last_changed_at": p.get("lastChangedAt"), "fetched_at": ingested_at, "ingested_at": ingested_at})
    return out


def rows_from_props(events, ingested_at: str) -> List[dict]:
    """Rows for role_reports from a props payload (single-game or bulk): team, availability, markets offered."""
    out = []
    for ev in events:
        for p in ev.get("players", []):
            team = to_abbr(p.get("teamAbbr") or p.get("teamName"))
            if not team:
                continue
            mk = sorted({m.get("marketType") for m in p.get("markets", []) if m.get("marketType")})
            out.append({"event_id": ev.get("eventId"), "team": team, "player": p.get("playerName") or "",
                        "position": p.get("position") or "", "status": p.get("availability") or "unknown",
                        "source": "props", "markets": ",".join(mk), "last_changed_at": None,
                        "fetched_at": ev.get("fetchedAt") or ingested_at, "ingested_at": ingested_at})
    return out


# --------------------------------------------------------------------------------------------- the check --

@dataclass
class RoleResult:
    status: str = CHECKED
    notes: List[str] = field(default_factory=list)

    def add(self, status: str, note: str) -> None:
        self.notes.append(f"{status}: {note}")
        if SEVERITY[status] > SEVERITY[self.status]:
            self.status = status


class RoleChecker:
    def __init__(self, cfg: dict, reports: pd.DataFrame, stats: Optional[pd.DataFrame], games: pd.DataFrame,
                 now: pd.Timestamp):
        self.c = {**DEFAULTS, **cfg.get("role_check", {})}
        self.now, self.games = now, games.set_index("game_id")
        self.stats = stats
        r = reports.copy() if reports is not None else pd.DataFrame()
        if len(r):
            r["ing"] = pd.to_datetime(r["ingested_at"], utc=True)
            r["fet"] = pd.to_datetime(r["fetched_at"], utc=True, errors="coerce").fillna(r["ing"])
            r = r[r["ing"] <= now]                       # leakage guard: nothing observed after the decision time
            r["nm"] = r["player"].map(norm_name)
        self.reports = r
        self._cache: Dict[Tuple, object] = {}

    # --- data access ---------------------------------------------------------------------------------------

    def _fresh(self, ts) -> bool:
        return ts is not None and (self.now - ts) <= pd.Timedelta(minutes=self.c["max_age_minutes"])

    def _team_report(self, team: str) -> Optional[pd.DataFrame]:
        """Latest fetched injury report for the team, or None if none was fetched or it is stale."""
        k = ("rep", team)
        if k not in self._cache:
            r = self.reports
            r = r[(r["source"] == "injury_report") & (r["team"] == team)] if len(r) else r
            if not len(r):
                self._cache[k] = None
            else:
                last = r["ing"].max()
                self._cache[k] = r[r["ing"] == last] if self._fresh(last) else None
        return self._cache[k]

    def _props(self, team: str, event_id: str) -> pd.DataFrame:
        r = self.reports
        if not len(r):
            return r
        r = r[(r["source"] == "props") & (r["team"] == team) & (r["event_id"] == event_id)]
        if not len(r):
            return r
        last = r["ing"].max()
        r = r[r["ing"] == last]
        return r if self._fresh(min(last, r["fet"].min())) else r.iloc[0:0]

    def status_of(self, player: str, team: str, event_id: str) -> Tuple[Optional[str], str]:
        """(status lower-case or None if unverified, source text)."""
        nm = norm_name(player)
        rep = self._team_report(team)
        if rep is not None:
            hit = rep[rep["nm"] == nm]
            return (str(hit.iloc[-1]["status"]).lower() if len(hit) else "active"), "team injury report"
        pr = self._props(team, event_id)
        hit = pr[pr["nm"] == nm] if len(pr) else pr
        if len(hit):
            s = str(hit.iloc[-1]["status"]).lower()
            if s != "unknown":
                return s, "prop availability"
        return None, "no fresh injury report"

    def starter(self, team: str, event_id: str) -> Optional[str]:
        pr = self._props(team, event_id)
        if not len(pr):
            return None
        qbs = pr[pr["markets"].fillna("").map(lambda m: bool(PASSING_MARKETS & set(m.split(","))))]
        names = sorted(set(qbs["player"]))
        return names[0] if len(names) == 1 else None

    def _recent(self, team: str) -> pd.DataFrame:
        """The team's last N completed games of weekly stats before now."""
        k = ("recent", team)
        if k not in self._cache:
            st = self.stats
            if st is None or not len(st):
                self._cache[k] = pd.DataFrame()
            else:
                t = st[(st["team"] == team) & (st["kickoff"] < self.now)]
                gids = t.sort_values("kickoff")["game_id"].drop_duplicates().tolist()[-int(self.c["lookback_games"]):]
                self._cache[k] = t[t["game_id"].isin(gids)]
        return self._cache[k]

    def history_qb(self, team: str) -> Optional[str]:
        t = self._recent(team)
        if not len(t):
            return None
        q = t[t["position"] == "QB"].groupby("player_display_name")["attempts"].sum()
        q = q[q > 0]
        return str(q.idxmax()) if len(q) else None

    def material_teammates(self, team: str, player: str, pos: str) -> List[Tuple[str, str]]:
        """Teammates whose absence changes this player's role: same skill group (plus the QB) with material usage
        in the team's last N games. Players already missing from that whole window are already in the history."""
        t = self._recent(team)
        if not len(t):
            return []
        group = {"WR": {"WR", "TE"}, "TE": {"WR", "TE"}, "RB": {"RB"}, "QB": {"WR", "TE"}}.get(pos, {pos})
        n = t["game_id"].nunique()
        use = t.groupby(["player_display_name", "position"])[["targets", "carries", "attempts"]].sum() / n
        out = []
        for (name, p), u in use.iterrows():
            if norm_name(name) == norm_name(player):
                continue
            if p == "QB":
                continue                                  # QBs are handled by the starting-QB check
            if p in group and (u["targets"] + u["carries"]) >= self.c["material_opportunities"]:
                out.append((name, p))
        return out

    # --- per-pick checks -------------------------------------------------------------------------------------

    def _qb_check(self, res: RoleResult, team: str, event_id: str) -> None:
        hq = self.history_qb(team)
        sq = self.starter(team, event_id)
        if hq is None:
            res.add(UNVERIFIED, f"{team} QB in recent games unknown")
            return
        if sq is not None:
            if norm_name(sq) != norm_name(hq):
                res.add(FLAGGED, f"{team} starting QB change: {hq} in recent games, books list {sq} today")
            return
        st, src = self.status_of(hq, team, event_id)
        if st in BLOCK_STATUS:
            res.add(FLAGGED, f"{team} starting QB change: {hq} {st.title()} ({src}); replacement not confirmed")
        else:
            res.add(UNVERIFIED, f"{team} starting QB not confirmed (no passing line for this game)")

    def check_prop(self, player: str, event_id: str, game_id: str) -> RoleResult:
        res = RoleResult()
        team, pos = self._team_pos(player, game_id)
        if team is None:
            res.add(UNVERIFIED, "player's team not found in recent stats")
            return res
        st, src = self.status_of(player, team, event_id)
        if st is None:
            res.add(UNVERIFIED, f"{player} status not verified ({src})")
        elif st in BLOCK_STATUS:
            res.add(BLOCKED, f"{player} {st.title()} ({src})")
            return res
        elif st in FLAG_STATUS:
            res.add(FLAGGED, f"{player} {st.title()} ({src})")
        mates = self.material_teammates(team, player, pos)
        unknown = []
        for name, p in mates:
            ms, msrc = self.status_of(name, team, event_id)
            if ms is None:
                unknown.append(name)
            elif ms in BLOCK_STATUS:
                res.add(FLAGGED, f"material teammate out: {name} ({p}) {ms.title()} ({msrc})")
        if unknown:
            res.add(UNVERIFIED, "teammate status not verified: " + ", ".join(unknown))
        if pos != "QB":
            self._qb_check(res, team, event_id)
        return res

    def check_game(self, event_id: str, game_id: str) -> RoleResult:
        res = RoleResult()
        g = self.games.loc[game_id]
        g = g if isinstance(g, pd.Series) else g.iloc[0]
        for team in (g["away_team"], g["home_team"]):
            self._qb_check(res, team, event_id)
        return res

    def _team_pos(self, player: str, game_id: str) -> Tuple[Optional[str], str]:
        if self.stats is None or game_id not in self.games.index:
            return None, ""
        g = self.games.loc[game_id]
        g = g if isinstance(g, pd.Series) else g.iloc[0]
        st = self.stats
        x = st[(st["team"].isin([g["home_team"], g["away_team"]])) & (st["kickoff"] < self.now)]
        x = x[x["player_display_name"].map(norm_name) == norm_name(player)]
        if not len(x):
            return None, ""
        last = x.sort_values("kickoff").iloc[-1]
        return str(last["team"]), str(last["position"])


def is_model_pick(c) -> bool:
    """Candidates whose probability uses the model (props always; game lines when a model probability exists)."""
    return c.market.startswith("player_") or c.model_prob is not None


def apply(cands, cfg: dict, reports: pd.DataFrame, stats: Optional[pd.DataFrame], games: pd.DataFrame,
          now: pd.Timestamp) -> Dict[str, int]:
    """Label each model pick in place (c.role_status, c.role_notes). Touches nothing else on the candidate."""
    counts = {CHECKED: 0, FLAGGED: 0, UNVERIFIED: 0, BLOCKED: 0}
    if not {**DEFAULTS, **cfg.get("role_check", {})}["enabled"]:
        return counts
    rc = RoleChecker(cfg, reports, stats, games, now)
    for c in cands:
        if not is_model_pick(c) or c.status == "pass":
            continue
        if c.market.startswith("player_"):
            r = rc.check_prop(c.player, c.event_id, c.game_id)
        else:
            r = rc.check_game(c.event_id, c.game_id)
        c.role_status, c.role_notes = r.status, r.notes
        counts[r.status] += 1
    return counts
