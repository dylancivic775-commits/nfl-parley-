"""Manifest of nflverse datasets. Each season is fetched separately; missing seasons are recorded, not fatal."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

BASE = "https://github.com/nflverse/nflverse-data/releases/download"
FIRST_SEASON = 2018
LATEST_SEASON = 2026


@dataclass(frozen=True)
class Dataset:
    name: str
    url: str                      # may contain {season}
    per_season: bool = True
    first_season: int = FIRST_SEASON
    ext: str = "csv"
    license: str = "CC-BY 4.0 (nflverse)"
    update_frequency: str = "in-season nightly"
    key: Tuple[str, ...] = ()     # natural key for dedup
    required: Dict[str, str] = field(default_factory=dict)   # column -> kind: str|num|any
    key_fields: Tuple[str, ...] = ()   # fields whose missingness is reported
    pregame: str = ""             # short note for the availability matrix
    # Format change: from ``alt_from`` season on, the file has a different layout (e.g. depth_charts 2025+).
    alt_from: Optional[int] = None
    alt_key: Tuple[str, ...] = ()
    alt_required: Dict[str, str] = field(default_factory=dict)
    alt_key_fields: Tuple[str, ...] = ()

    def _alt(self, season) -> bool:
        return self.alt_from is not None and season is not None and season >= self.alt_from

    def key_for(self, season=None) -> Tuple[str, ...]:
        return self.alt_key if self._alt(season) else self.key

    def required_for(self, season=None) -> Dict[str, str]:
        return self.alt_required if self._alt(season) else self.required

    def key_fields_for(self, season=None) -> Tuple[str, ...]:
        return self.alt_key_fields if self._alt(season) else self.key_fields

    def url_for(self, season: Optional[int] = None) -> str:
        return self.url.format(season=season)

    def seasons(self, last: int = LATEST_SEASON, first: int = FIRST_SEASON) -> List[Optional[int]]:
        if not self.per_season:
            return [None]
        return list(range(max(first, self.first_season), last + 1))


FTN_LIC = "CC-BY-SA 4.0 (FTN Data via nflverse)"

MANIFEST: Dict[str, Dataset] = {d.name: d for d in [
    Dataset("pbp", f"{BASE}/pbp/play_by_play_{{season}}.csv.gz", ext="csv.gz",
            key=("game_id", "play_id"),
            required={"game_id": "str", "play_id": "num", "season": "num", "week": "num", "posteam": "str",
                      "yardline_100": "num", "play_type": "str", "epa": "num"},
            key_fields=("posteam", "yardline_100", "epa", "play_type"),
            pregame="postgame (outcomes of plays); only prior-game aggregates are pregame"),
    Dataset("player_stats", f"{BASE}/stats_player/stats_player_week_{{season}}.csv",
            key=("player_id", "season", "week"),
            required={"player_id": "str", "season": "num", "week": "num", "team": "str"},
            key_fields=("player_id", "team", "position"),
            pregame="postgame for that week; prior weeks only"),
    Dataset("weekly_rosters", f"{BASE}/weekly_rosters/roster_weekly_{{season}}.csv",
            key=("gsis_id", "season", "week"),
            required={"season": "num", "week": "num", "team": "str", "gsis_id": "str"},
            key_fields=("gsis_id", "position", "status"),
            pregame="snapshot timestamp not guaranteed; treat as pregame only for prior weeks"),
    Dataset("depth_charts", f"{BASE}/depth_charts/depth_charts_{{season}}.csv",
            key=("season", "week", "club_code", "gsis_id", "depth_position", "formation"),
            required={"season": "num", "club_code": "str", "gsis_id": "str"},
            key_fields=("gsis_id", "depth_team", "depth_position"),
            pregame="2018-2024: weekly chart, no timestamp (pregame status unverifiable). 2025+: timestamped "
                    "snapshots (dt), pregame only if dt < kickoff",
            # 2025+ is genuinely a different product: ESPN-style depth snapshots (dt, team, pos_abb, pos_slot,
            # pos_rank), with no season/week/club_code/formation columns. Validated against its own schema.
            alt_from=2025,
            alt_key=("dt", "team", "pos_abb", "pos_slot", "pos_rank", "gsis_id"),
            alt_required={"dt": "str", "team": "str", "player_name": "str", "gsis_id": "str", "pos_abb": "str",
                          "pos_slot": "num", "pos_rank": "num"},
            alt_key_fields=("gsis_id", "dt", "pos_abb")),
    Dataset("snap_counts", f"{BASE}/snap_counts/snap_counts_{{season}}.csv",
            key=("game_id", "pfr_player_id"),
            required={"game_id": "str", "pfr_player_id": "str", "offense_snaps": "num", "season": "num",
                      "week": "num"},
            key_fields=("pfr_player_id", "offense_snaps", "offense_pct"),
            pregame="postgame"),
    Dataset("injuries", f"{BASE}/injuries/injuries_{{season}}.csv",
            key=("season", "week", "team", "gsis_id"),
            required={"season": "num", "week": "num", "team": "str", "gsis_id": "str"},
            key_fields=("gsis_id", "report_status", "practice_status"),
            pregame="final report before kickoff is pregame; no publication timestamp in file"),
    Dataset("pbp_participation", f"{BASE}/pbp_participation/pbp_participation_{{season}}.csv",
            license=FTN_LIC + " for 2023+",
            update_frequency="after season end (2023+, FTN)",
            key=("nflverse_game_id", "play_id"),
            required={"nflverse_game_id": "str", "play_id": "num"},
            key_fields=("offense_players", "defense_players", "offense_formation"),
            pregame="postgame (who was on field on each play)"),
    Dataset("players", f"{BASE}/players/players.csv", per_season=False,
            key=("gsis_id",), required={"gsis_id": "str", "display_name": "str"},
            key_fields=("gsis_id", "pfr_id", "position"), update_frequency="daily",
            pregame="pregame (identity table)"),
    Dataset("schedules", f"{BASE}/schedules/games.csv", per_season=False,
            key=("game_id",),
            required={"game_id": "str", "season": "num", "week": "num", "gameday": "str", "home_team": "str",
                      "away_team": "str", "stadium_id": "str", "roof": "str"},
            key_fields=("stadium_id", "roof", "gametime", "temp", "wind", "home_score"),
            pregame="schedule fields pregame; scores/temp/wind are postgame observations"),
    Dataset("ftn_charting", f"{BASE}/ftn_charting/ftn_charting_{{season}}.csv", first_season=2022,
            license=FTN_LIC, update_frequency="within ~48h after each game",
            key=("nflverse_game_id", "nflverse_play_id"),
            required={"nflverse_game_id": "str", "nflverse_play_id": "num", "season": "num"},
            key_fields=("is_play_action", "is_screen_pass", "n_blitzers"),
            pregame="postgame (charted after the game)"),
]}
