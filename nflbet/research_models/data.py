"""Row construction for STAGE3-STATS (free local data from STAGE2-DATA, gitignored under data/research/raw).

Leakage rules (tested in tests/test_research_models.py):
  * every feature is a function of the player's EARLIER games only (shift(1) before any rolling window);
  * the injury report status is the final pre-game report of the SAME week (registry: pregame_available);
  * the feature frame is passed through ``assert_features`` which wraps the STAGE2 leakage guard;
  * ``max_season`` makes seasons after a stage's window impossible to load (validation/holdout/exposed outcomes are
    not even in memory during development).
"""
from __future__ import annotations

import glob
from pathlib import Path

import numpy as np
import pandas as pd

from nflbet.research_data.registry import assert_pregame_features

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "research" / "raw"
WINDOW = 6
STATS = ["player_id", "position", "season", "week", "season_type", "game_id", "team", "opponent_team", "attempts",
         "passing_yards", "carries", "rushing_yards", "targets", "receiving_yards"]
# market: (positions, yards column, min trailing mean yards, volume column, min trailing mean volume,
#          role-holder positions for the 'incumbent out' flag). Floors identical to POSTGAME-1126 / analysis.py.
MARKETS = {
    "QB pass yds": (("QB",), "passing_yards", 150.0, "attempts", 15, ("QB",)),
    "WR/TE rec yds": (("WR", "TE"), "receiving_yards", 25.0, "targets", 3, ("WR", "TE", "RB")),
    "RB rush yds": (("RB",), "rushing_yards", 25.0, "carries", 6, ("RB",)),
}
KS = (0.5, 0.8, 1.0, 1.3, 1.6)       # line = floor(k * mu_M1) + 0.5 ; low 0.5,0.8  mid 1.0  high 1.3,1.6
K_GROUP = {0.5: "low", 0.8: "low", 1.0: "mid", 1.3: "high", 1.6: "high", "tail": "tail"}
TAIL = 0.2                            # near-zero event: y <= 0.2 * mu_M1
STEP_UP_MULT = 2.0                    # last-game volume >= 2x the earlier baseline (fixed a priori)

# Feature columns that are legitimate pre-game derived values (rolling over earlier games only). The leakage guard
# would reject the raw ``player_stats`` fields; these derived names are enumerated here and verified by shift tests.
DERIVED_PRIOR = ("mu", "vol_prior", "n6", "s_y", "s_vol", "last_vol", "base_vol", "role_change", "step_up",
                 "new_starter")
FEATURE_SOURCES = {"player_id": "players", "game_id": "schedules", "season": "schedules", "week": "schedules",
                   "team": "schedules", "opponent_team": "schedules", "market": "schedules",
                   "inj": "injuries"}
# the injury column is looked up as injuries.report_status
INJ_RENAME = {"inj": "report_status"}


def assert_features(feat: pd.DataFrame) -> pd.DataFrame:
    """Leakage guard for a model feature frame. Raw outcome/stat columns are refused (STAGE2 registry); only the
    enumerated derived-prior columns and registered pregame identifiers pass."""
    cols = [c for c in feat.columns if c not in DERIVED_PRIOR]
    probe = feat[cols].rename(columns=INJ_RENAME)
    smap = {INJ_RENAME.get(c, c): ds for c, ds in FEATURE_SOURCES.items()}
    assert_pregame_features(probe, source_map=smap)
    return feat


def load_panel(root: Path = RAW, max_season: int = 2100) -> pd.DataFrame:
    fs = sorted(glob.glob(str(root / "player_stats" / "player_stats_*.csv")))
    parts = []
    for f in fs:
        yr = int(Path(f).stem.rsplit("_", 1)[1])
        if yr > max_season:
            continue
        parts.append(pd.read_csv(f, usecols=lambda c: c in STATS))
    df = pd.concat(parts, ignore_index=True)
    df = df[(df.season_type == "REG") & df.position.isin(["QB", "RB", "WR", "TE"])].copy()
    for c in ("attempts", "passing_yards", "carries", "rushing_yards", "targets", "receiving_yards"):
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    df = df.drop_duplicates(["player_id", "season", "week"], keep="first")
    return df.sort_values(["season", "week", "player_id"]).reset_index(drop=True)


def load_injuries(root: Path = RAW, max_season: int = 2100) -> pd.DataFrame:
    """Final pre-game report per (season, week, player): latest ``date_modified`` wins (registry note)."""
    parts = []
    want = {"season", "week", "gsis_id", "report_status", "date_modified", "game_type"}
    for f in sorted(glob.glob(str(root / "injuries" / "injuries_*.csv"))):
        if int(Path(f).stem.rsplit("_", 1)[1]) > max_season:
            continue
        x = pd.read_csv(f, usecols=lambda c: c in want)
        if "game_type" in x.columns:
            x = x[x.game_type == "REG"]
        if "date_modified" in x.columns:      # 2025+ files carry no timestamp: file order (last report) is kept
            x = x.sort_values("date_modified", kind="stable")
        parts.append(x)
    inj = pd.concat(parts, ignore_index=True).dropna(subset=["gsis_id"])
    inj = inj.drop_duplicates(["season", "week", "gsis_id"], keep="last")
    return inj.rename(columns={"gsis_id": "player_id"})[["season", "week", "player_id", "report_status"]]


def _trail(g, col: str, how: str) -> pd.Series:
    s = g[col].shift(1)
    r = s.rolling(WINDOW, min_periods=3)
    return {"mean": r.mean, "sum": r.sum, "count": s.rolling(WINDOW, min_periods=0).count}[how]()


def add_prior_features(panel: pd.DataFrame, injuries: pd.DataFrame) -> pd.DataFrame:
    d = panel.sort_values(["season", "week"]).copy()
    g = d.groupby("player_id", sort=False)
    for c in ("passing_yards", "attempts", "rushing_yards", "carries", "receiving_yards", "targets"):
        d["mu_" + c] = g[c].transform(lambda s: s.shift(1).rolling(WINDOW, min_periods=3).mean())
        d["sum_" + c] = g[c].transform(lambda s: s.shift(1).rolling(WINDOW, min_periods=3).sum())
        d["last_" + c] = g[c].transform(lambda s: s.shift(1))
        d["base_" + c] = g[c].transform(lambda s: s.shift(2).rolling(WINDOW - 1, min_periods=2).mean())
    d["n6"] = g["week"].transform(lambda s: s.shift(1).rolling(WINDOW, min_periods=0).count())
    d = d.merge(injuries, on=["season", "week", "player_id"], how="left")
    d["inj"] = d.report_status.fillna("none")
    return d.drop(columns="report_status")


def incumbent_out_flags(d: pd.DataFrame, injuries: pd.DataFrame, vol: str, holder_pos) -> dict:
    """(season, team, week) -> player_id of the team's trailing-4 top volume holder (share >= 0.2 through the previous
    team game) when that holder is on the pregame injury list as Out this week (mirrors POSTGAME-1126 role check)."""
    out = set(map(tuple, injuries[injuries.report_status == "Out"][["season", "week", "player_id"]].to_numpy()))
    t = d[d.position.isin(holder_pos)].sort_values(["season", "week"]).copy()
    t["roll"] = t.groupby("player_id")[vol].transform(lambda s: s.rolling(4, min_periods=3).mean())
    flag = {}
    for (s, tm), g in t.groupby(["season", "team"]):
        weeks = sorted(g.week.unique())
        for prev, w in zip(weeks[:-1], weeks[1:]):
            pr = g[(g.week == prev) & g.roll.notna()]
            if len(pr) < 3 or pr.roll.sum() <= 0:
                continue
            share = pr.roll / pr.roll.sum()
            top = pr.loc[share.idxmax()]
            if share.max() >= 0.2 and (s, w, top.player_id) in out:
                flag[(s, tm, w)] = top.player_id
    return flag


def market_rows(d: pd.DataFrame, injuries: pd.DataFrame, name: str) -> pd.DataFrame:
    pos, ycol, min_mu, vcol, min_vol, holders = MARKETS[name]
    r = d[d.position.isin(pos)].copy()
    r["mu"] = r["mu_" + ycol]
    r["vol_prior"] = r["mu_" + vcol]
    r = r[(r.vol_prior >= min_vol) & (r.mu >= min_mu)].copy()
    r["s_y"] = r["sum_" + ycol]; r["s_vol"] = r["sum_" + vcol]
    r["last_vol"] = r["last_" + vcol]; r["base_vol"] = r["base_" + vcol]
    flag = incumbent_out_flags(d, injuries, vcol, holders)
    r["role_change"] = [int(flag.get((s, t, w), p) != p) for s, t, w, p in
                        zip(r.season, r.team, r.week, r.player_id)]
    r["step_up"] = ((r.last_vol >= STEP_UP_MULT * r.base_vol) & (r.last_vol >= min_vol)).astype(int)
    r["new_starter"] = ((r.role_change == 1) | (r.step_up == 1)).astype(int)
    r["y"] = r[ycol]
    r["vol"] = r[vcol]
    r["market"] = name
    keep = ["market", "player_id", "game_id", "season", "week", "team", "opponent_team", "inj", "mu", "vol_prior",
            "n6", "s_y", "s_vol", "last_vol", "base_vol", "role_change", "step_up", "new_starter", "y", "vol"]
    return r[keep].reset_index(drop=True)


OUTCOME_COLS = ("y", "vol")


def feature_frame(rows: pd.DataFrame) -> pd.DataFrame:
    return rows.drop(columns=list(OUTCOME_COLS))


def build(root: Path = RAW, max_season: int = 2100) -> dict:
    """{market: rows} up to ``max_season``; the feature part of every frame is checked by the leakage guard."""
    panel = load_panel(root, max_season)
    inj = load_injuries(root, max_season)
    d = add_prior_features(panel, inj)
    out = {}
    for m in MARKETS:
        rows = market_rows(d, inj, m)
        assert_features(feature_frame(rows))
        out[m] = rows
    return out
