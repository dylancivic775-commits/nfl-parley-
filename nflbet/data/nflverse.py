"""nflverse data (free, public GitHub releases): schedules/results, closing lines, player stats, snaps,
injury reports.

Provenance: every download is logged with URL, time and sha256. Files are cached under data/raw and
re-downloaded only when older than ``cache_max_age_hours``.

Point-in-time notes (important for leakage):
* Results and player stats are treated as available at kickoff + 4h (``available_at``).
* Closing lines in games.csv have NO timestamp and NO book attribution. They are usable only as the
  "closing consensus" price, i.e. a price available shortly before kickoff, never as an earlier price.
* Injury reports have NO publication timestamp; they are assumed published by the final pre-game report
  (``kickoff - 2 days``) for live use and are NOT used as backtest features.
* Weather columns (temp, wind) are game-time observations, not forecasts -> never used as features.
"""
from __future__ import annotations

import hashlib
import logging
import os
import time
import urllib.request
from pathlib import Path
from typing import Iterable, List, Optional

import numpy as np
import pandas as pd

from ..teams import ALL, to_abbr
from ..timeutil import RESULT_DELAY, kickoff_utc, utcnow, iso

log = logging.getLogger(__name__)
HEADERS = {"User-Agent": "nflbet-research/0.1"}

FILES = {
    "games": "schedules/games.csv",
    "stats": "stats_player/stats_player_week_{season}.csv",
    "snaps": "snap_counts/snap_counts_{season}.csv",
    "injuries": "injuries/injuries_{season}.csv",
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(kind: str, raw_dir: str, base: str, season: Optional[int] = None, max_age_hours: float = 12,
          store=None, offline: bool = False) -> Path:
    rel = FILES[kind].format(season=season)
    path = Path(raw_dir) / rel.split("/")[-1]
    fresh = path.exists() and (time.time() - path.stat().st_mtime) < max_age_hours * 3600
    if offline or fresh:
        if not path.exists():
            raise FileNotFoundError(f"{path} missing and offline mode is on")
        return path
    url = f"{base}/{rel}"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=120) as r:
            tmp.write_bytes(r.read())
        os.replace(tmp, path)
        log.info("downloaded %s", url)
        if store is not None:
            store.log_ingestion(f"nflverse:{kind}", url, iso(utcnow()), -1, _sha256(path))
    except Exception as e:  # keep using the cached copy if there is one
        if path.exists():
            log.warning("download failed (%s); using cached %s", e, path)
        else:
            raise
    return path


def load_games(path: Path) -> pd.DataFrame:
    g = pd.read_csv(path, low_memory=False)
    g = g[g["game_type"].isin(["REG", "WC", "DIV", "CON", "SB"])].copy()
    # Relocated franchises keep one identity (OAK->LV, SD->LAC, STL->LA).
    for c in ("home_team", "away_team"):
        g[c] = g[c].map(lambda t: to_abbr(t) or t)
    unknown = set(g["home_team"]) | set(g["away_team"])
    unknown -= ALL
    if unknown:
        raise ValueError(f"unknown team codes in schedule: {sorted(unknown)}")
    g["kickoff"] = [kickoff_utc(d, t) for d, t in zip(g["gameday"], g["gametime"])]
    g["kickoff"] = pd.to_datetime(g["kickoff"], utc=True)
    g["result_available_at"] = g["kickoff"] + RESULT_DELAY
    g["neutral"] = (g["location"] == "Neutral").astype(int)
    g["played"] = g["home_score"].notna() & g["away_score"].notna()
    g["margin"] = g["home_score"] - g["away_score"]
    g["total_pts"] = g["home_score"] + g["away_score"]
    g["rest_diff"] = (g["home_rest"] - g["away_rest"]).clip(-7, 7)
    g = g.sort_values(["kickoff", "game_id"]).reset_index(drop=True)
    return g


def load_player_stats(paths: Iterable[Path], games: pd.DataFrame) -> pd.DataFrame:
    cols = ["player_id", "player_display_name", "position", "season", "week", "season_type", "game_id",
            "team", "opponent_team", "completions", "attempts", "passing_yards", "passing_tds", "carries",
            "rushing_yards", "receptions", "targets", "receiving_yards", "target_share"]
    frames = []
    for p in paths:
        df = pd.read_csv(p, low_memory=False, usecols=lambda c: c in cols)
        frames.append(df)
    s = pd.concat(frames, ignore_index=True)
    s = s[(s["season_type"] == "REG") & s["player_id"].notna() & s["position"].isin(["QB", "RB", "FB", "WR", "TE"])]
    s = s.assign(position=s["position"].replace({"FB": "RB"}))
    s = s.merge(games[["game_id", "kickoff", "result_available_at"]], on="game_id", how="inner")
    for c in ["completions", "attempts", "passing_yards", "passing_tds", "carries", "rushing_yards",
              "receptions", "targets", "receiving_yards"]:
        s[c] = pd.to_numeric(s[c], errors="coerce").fillna(0.0)
    return s.sort_values(["kickoff", "player_id"]).reset_index(drop=True)


def load_injuries(paths: Iterable[Path], games: pd.DataFrame) -> pd.DataFrame:
    df = pd.concat([pd.read_csv(p, low_memory=False) for p in paths], ignore_index=True)
    df = df[df["game_type"] == "REG"] if "game_type" in df else df
    df["report_status"] = df["report_status"].fillna("")
    df["practice_status"] = df["practice_status"].fillna("")
    # No publication timestamp in the source: assumed known 2 days before the team's game that week.
    gk = pd.concat([
        games[["season", "week", "home_team", "kickoff"]].rename(columns={"home_team": "team"}),
        games[["season", "week", "away_team", "kickoff"]].rename(columns={"away_team": "team"}),
    ])
    gk = gk[gk["week"].astype(str).str.isdigit()] if gk["week"].dtype == object else gk
    df = df.merge(gk, on=["season", "week", "team"], how="left")
    df["assumed_published_at"] = df["kickoff"] - pd.Timedelta(days=2)
    df["timestamp_quality"] = "assumed (no publication time in source)"
    return df


def zero_rows(stats: pd.DataFrame, snaps: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Player-games with offensive snaps but no stat row: real zeros the weekly stats file omits.

    Without them a receiver's history skips his zero-catch games, so the prop model overstates his
    opportunity and under-weights zeros (see docs/results/prop_research.md)."""
    from ..decision.engine import norm_name
    sn = snaps[(snaps["offense_snaps"].fillna(0) > 0) & snaps["position"].isin(["WR", "TE", "RB", "FB"])
               & (snaps["game_type"] == "REG")].copy()
    if sn.empty or stats.empty:
        return stats.iloc[0:0]
    sn["nm"] = sn["player"].map(norm_name)
    st_ = stats.assign(nm=stats["player_display_name"].map(norm_name))
    have = set(zip(st_["nm"], st_["team"], st_["season"], st_["week"]))
    ids = st_.drop_duplicates(["nm", "team", "season"], keep="last").set_index(["nm", "team", "season"])
    out = []
    for r in sn.itertuples():
        key = (r.nm, r.team, r.season)
        if (r.nm, r.team, r.season, r.week) in have or key not in ids.index:
            continue
        base = ids.loc[key]
        out.append({"player_id": base["player_id"], "player_display_name": base["player_display_name"],
                    "position": base["position"], "season": r.season, "week": r.week, "season_type": "REG",
                    "game_id": r.game_id, "team": r.team, "opponent_team": r.opponent})
    z = pd.DataFrame(out)
    if z.empty:
        return stats.iloc[0:0]
    for c in ["completions", "attempts", "passing_yards", "passing_tds", "carries", "rushing_yards",
              "receptions", "targets", "receiving_yards", "target_share"]:
        z[c] = 0.0
    return z.merge(games[["game_id", "kickoff", "result_available_at"]], on="game_id", how="inner")


def load_all(cfg: dict, seasons: List[int], store=None, offline: bool = False,
             with_props: bool = True) -> dict:
    d = cfg["data"]
    raw = cfg["general"]["raw_dir"]
    games = load_games(fetch("games", raw, d["nflverse_base"], max_age_hours=d["cache_max_age_hours"],
                             store=store, offline=offline))
    out = {"games": games}
    if with_props:
        stat_paths, inj_paths = [], []
        for s in seasons:
            try:
                stat_paths.append(fetch("stats", raw, d["nflverse_base"], s, d["cache_max_age_hours"],
                                        store, offline))
            except Exception as e:
                log.warning("no player stats for %s: %s", s, e)
            try:
                inj_paths.append(fetch("injuries", raw, d["nflverse_base"], s, d["cache_max_age_hours"],
                                       store, offline))
            except Exception as e:
                log.warning("no injuries for %s: %s", s, e)
        if stat_paths:
            out["stats"] = load_player_stats(stat_paths, games)
            if cfg.get("props", {}).get("zero_fill_history", False):
                snaps = []
                for s in seasons:
                    try:
                        snaps.append(pd.read_csv(fetch("snaps", raw, d["nflverse_base"], s, d["cache_max_age_hours"],
                                                       store, offline), low_memory=False))
                    except Exception as e:
                        log.warning("no snap counts for %s: %s", s, e)
                if snaps:
                    z = zero_rows(out["stats"], pd.concat(snaps, ignore_index=True), games)
                    out["stats"] = (pd.concat([out["stats"], z], ignore_index=True)
                                    .sort_values(["kickoff", "player_id"]).reset_index(drop=True))
                    out["zero_rows_added"] = len(z)
        if inj_paths:
            out["injuries"] = load_injuries(inj_paths, games)
    return out
