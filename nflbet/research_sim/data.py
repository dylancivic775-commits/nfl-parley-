"""pbp -> drive table, play table and pregame (earlier-games-only) team and player inputs for the STAGE5 simulator.

Leakage rules (tested in tests/test_research_sim.py): every team/player input for a game is a function of EARLIER team
games only (shift before rolling), the only same-game inputs are registered pregame fields (schedules spread/total, the
last pregame injury report); ``max_season`` keeps later seasons out of memory.
"""
from __future__ import annotations

import glob
from pathlib import Path

import numpy as np
import pandas as pd

from nflbet.research_data.registry import assert_pregame_features
from nflbet.research_models import data as MD

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "research" / "raw"
PBP_COLS = ["game_id", "play_id", "season", "week", "season_type", "posteam", "defteam", "home_team", "away_team",
            "fixed_drive", "fixed_drive_result", "qtr", "half_seconds_remaining", "game_seconds_remaining",
            "yardline_100", "play_type", "score_differential", "passing_yards", "rushing_yards", "complete_pass",
            "pass_touchdown", "rush_touchdown", "touchdown", "td_team", "sack", "qb_scramble", "two_point_attempt",
            "passer_player_id", "receiver_player_id", "rusher_player_id", "extra_point_result",
            "two_point_conv_result", "total_home_score", "total_away_score", "home_score", "away_score"]
CLASSES = ["TD", "FG", "PUNT", "TO", "DTD", "EOH"]
RESULT_MAP = {"Touchdown": 0, "Field goal": 1, "Punt": 2, "Turnover": 3, "Turnover on downs": 3,
              "Missed field goal": 3, "Safety": 3, "Opp touchdown": 4, "End of half": 5}
WINDOW = 8            # trailing team games
SOURCES = {"game_id": "schedules", "season": "schedules", "week": "schedules", "team": "schedules",
           "opp": "schedules", "spread_line": "schedules", "total_line": "schedules", "inj": "injuries"}
DERIVED = ("off_adj", "def_adj", "imp_adj")
INJ_RENAME = {"inj": "report_status"}


def assert_features(df: pd.DataFrame) -> pd.DataFrame:
    cols = [c for c in df.columns if c not in DERIVED]
    assert_pregame_features(df[cols].rename(columns=INJ_RENAME),
                            source_map={INJ_RENAME.get(c, c): d for c, d in SOURCES.items()})
    return df


def load_pbp(root: Path = RAW, min_season: int = 2018, max_season: int = 2100) -> pd.DataFrame:
    parts = []
    for f in sorted(glob.glob(str(root / "pbp" / "pbp_*.csv.gz"))):
        yr = int(Path(f).name.split("_")[1].split(".")[0])
        if yr < min_season or yr > max_season:
            continue
        x = pd.read_csv(f, usecols=lambda c: c in PBP_COLS, low_memory=False)
        x = x[x.season_type == "REG"].copy()
        x["season"] = yr
        parts.append(x)
    return pd.concat(parts, ignore_index=True)


def load_schedule(root: Path = RAW, max_season: int = 2100) -> pd.DataFrame:
    s = pd.read_csv(root / "schedules" / "schedules.csv",
                    usecols=["game_id", "season", "week", "game_type", "spread_line", "total_line", "home_team",
                             "away_team", "home_score", "away_score", "overtime"])
    s = s[(s.game_type == "REG") & (s.season <= max_season) & (s.season >= 2018)].drop(columns="game_type")
    # the registry guard only sees pregame columns; scores/overtime are outcome fields kept for evaluation only
    assert_pregame_features(s[["game_id", "season", "week", "spread_line", "total_line"]], dataset="schedules")
    return s.reset_index(drop=True)


def prep(pbp: pd.DataFrame):
    """(plays, drives). plays: run/pass scrimmage plays excluding 2-pt tries. drives: one row per regulation drive."""
    p = pbp[pbp.posteam.notna()].sort_values(["game_id", "play_id"]).copy()
    p = p[p.qtr <= 4]
    scrim = p[p.play_type.isin(["run", "pass"]) & (p.two_point_attempt.fillna(0) != 1)].copy()
    scrim["is_pass"] = (scrim.play_type == "pass").astype(int)
    scrim["sack"] = scrim.sack.fillna(0)
    scrim["complete"] = scrim.complete_pass.fillna(0)
    scrim["pyds"] = np.where(scrim.is_pass == 1, scrim.passing_yards.fillna(0), scrim.rushing_yards.fillna(0))
    drv_rows = p[p.play_type.isin(["run", "pass", "punt", "field_goal", "qb_kneel", "qb_spike"])
                 & p.fixed_drive.notna()]
    g = drv_rows.groupby(["game_id", "fixed_drive"], sort=False)
    d = g.agg(season=("season", "first"), week=("week", "first"), team=("posteam", "first"), opp=("defteam", "first"),
              home_team=("home_team", "first"), qtr=("qtr", "first"), start_yl=("yardline_100", "first"),
              sd=("score_differential", "first"), half_rem=("half_seconds_remaining", "first"),
              gsr=("game_seconds_remaining", "first"), res=("fixed_drive_result", "first")).reset_index()
    d["cls"] = d.res.map(RESULT_MAP)
    d = d.dropna(subset=["cls", "start_yl", "sd", "gsr"]).copy()
    d["cls"] = d.cls.astype(int)
    d["half"] = (d.qtr >= 3).astype(int)
    d = d.sort_values(["game_id", "fixed_drive"]).reset_index(drop=True)
    nxt = d.groupby("game_id").gsr.shift(-1)
    nxt_half = d.groupby("game_id").half.shift(-1)
    bound = np.where(d.half == 0, 1800.0, 0.0)
    d["elapsed"] = np.where((nxt_half == d.half) & nxt.notna(), d.gsr - nxt, d.gsr - bound).clip(0, None)
    agg = scrim.groupby(["game_id", "fixed_drive"]).agg(n_plays=("is_pass", "size"), n_pass=("is_pass", "sum"),
                                                        yds=("pyds", "sum")).reset_index()
    d = d.merge(agg, on=["game_id", "fixed_drive"], how="left")
    d[["n_plays", "n_pass", "yds"]] = d[["n_plays", "n_pass", "yds"]].fillna(0)
    d["is_home"] = (d.team == d.home_team).astype(int)
    d["pts"] = np.select([d.cls == 0, d.cls == 1], [7.0, 3.0], 0.0)      # for efficiency features only
    d["pts_def"] = np.where(d.cls == 4, 7.0, 0.0)
    # next drive's start field position (for the start-position pools): the drive that follows in the same game/half
    d["next_start_yl"] = np.where((nxt_half == d.half), d.groupby("game_id").start_yl.shift(-1), np.nan)
    return scrim, d


def xp_rates(pbp: pd.DataFrame) -> dict:
    """Post-TD conversion rates per touchdown scored by the offence (fit data only)."""
    td = ((pbp.touchdown == 1) & (pbp.td_team == pbp.posteam) & (pbp.two_point_attempt.fillna(0) != 1)
          & ((pbp.pass_touchdown == 1) | (pbp.rush_touchdown == 1))).sum()
    xp = (pbp.extra_point_result == "good").sum()
    two = (pbp.two_point_conv_result == "success").sum()
    return {"xp": float(xp / td), "two": float(two / td)}


def team_game_table(d: pd.DataFrame, sched: pd.DataFrame, k_shrink: float = 30.0) -> pd.DataFrame:
    """Per team-game pregame inputs: trailing offence/defence points per drive (previous WINDOW games, shrunk to the
    league mean of strictly earlier games) and the market-implied team points. Only earlier games enter."""
    tg = d.groupby(["game_id", "season", "week", "team", "opp"], as_index=False).agg(
        pts=("pts", "sum"), allowed=("pts_def", "sum"), nd=("pts", "size"))
    # points allowed by the defence = opponent offence points + own defensive TDs
    oppo = tg[["game_id", "team", "pts", "nd"]].rename(columns={"team": "opp", "pts": "opp_pts", "nd": "opp_nd"})
    tg = tg.merge(oppo, on=["game_id", "opp"], how="left")
    tg["allowed_pts"] = tg.opp_pts.fillna(0)
    tg["allowed_nd"] = tg.opp_nd.fillna(0)
    tg = tg.sort_values(["season", "week", "game_id"]).reset_index(drop=True)
    out = []
    for _, g in tg.groupby("team", sort=False):
        g = g.copy()
        for src, nd, name in (("pts", "nd", "off"), ("allowed_pts", "allowed_nd", "def")):
            ps = g[src].shift(1).rolling(WINDOW, min_periods=1).sum()
            ns = g[nd].shift(1).rolling(WINDOW, min_periods=1).sum()
            g["_" + name + "_p"], g["_" + name + "_n"] = ps.fillna(0), ns.fillna(0)
        out.append(g)
    tg = pd.concat(out).sort_values(["season", "week", "game_id"]).reset_index(drop=True)
    # league mean of strictly earlier games (expanding over the sorted table, lagged one game-day via cumulative)
    wk = tg.groupby(["season", "week"], sort=True)[["pts", "nd"]].sum().cumsum().shift(1)   # strictly earlier weeks
    lgw = (wk.pts / wk.nd).fillna(1.8)
    lg = pd.Series(lgw.reindex(pd.MultiIndex.from_arrays([tg.season, tg.week])).values, index=tg.index).fillna(1.8)
    for name in ("off", "def"):
        tg[name + "_adj"] = (tg["_" + name + "_p"] + k_shrink * lg) / (tg["_" + name + "_n"] + k_shrink) - lg
    s = sched.set_index("game_id")
    sp, tot = s.spread_line.reindex(tg.game_id).values, s.total_line.reindex(tg.game_id).values
    home = (tg.team.values == s.home_team.reindex(tg.game_id).values)
    imp = np.where(home, (tot + sp) / 2, (tot - sp) / 2)
    tg["imp_adj"] = (imp - 22.5) / 5.0
    tg["imp_adj"] = tg.imp_adj.fillna(0.0)
    return tg[["game_id", "season", "week", "team", "opp", "off_adj", "def_adj", "imp_adj"]]


def attach_team_inputs(d: pd.DataFrame, tg: pd.DataFrame) -> pd.DataFrame:
    a = tg.rename(columns={"off_adj": "off_adj", "def_adj": "x_def"})[["game_id", "team", "off_adj", "imp_adj"]]
    b = tg[["game_id", "team", "def_adj"]].rename(columns={"team": "opp"})
    return d.merge(a, on=["game_id", "team"], how="left").merge(b, on=["game_id", "opp"], how="left").fillna(
        {"off_adj": 0.0, "def_adj": 0.0, "imp_adj": 0.0})


# ------------------------------------------------------------------ players
def player_games(scrim: pd.DataFrame) -> pd.DataFrame:
    """Player-game counts from pbp: carries (incl. QB runs), rush yds, targets, receptions, rec yds, attempts, pass
    yds, plus TDs. Used both as trailing inputs (earlier games only) and as actuals."""
    s = scrim
    run = s[(s.is_pass == 0) & s.rusher_player_id.notna()]
    r = run.groupby(["game_id", "posteam", "rusher_player_id"]).agg(car=("pyds", "size"), ryd=("pyds", "sum"),
                                                                    rtd=("rush_touchdown", "sum")).reset_index()
    r.columns = ["game_id", "team", "player_id", "car", "ryd", "rtd"]
    tg = s[(s.is_pass == 1) & s.receiver_player_id.notna()]
    t = tg.groupby(["game_id", "posteam", "receiver_player_id"]).agg(tgt=("pyds", "size"), rec=("complete", "sum"),
                                                                     yd=("pyds", "sum"),
                                                                     ptd=("pass_touchdown", "sum")).reset_index()
    t.columns = ["game_id", "team", "player_id", "tgt", "rec", "recyd", "ptd"]
    at = s[(s.is_pass == 1) & (s.sack != 1) & s.passer_player_id.notna()]
    q = at.groupby(["game_id", "posteam", "passer_player_id"]).agg(att=("pyds", "size"), pyd=("pyds", "sum")
                                                                   ).reset_index()
    q.columns = ["game_id", "team", "player_id", "att", "pyd"]
    out = r.merge(t, on=["game_id", "team", "player_id"], how="outer").merge(q, on=["game_id", "team", "player_id"],
                                                                             how="outer").fillna(0)
    return out


def positions(max_season: int) -> dict:
    pn = MD.load_panel(max_season=max_season)
    pn = pn.sort_values(["season", "week"])
    return pn.drop_duplicates("player_id", keep="last").set_index("player_id").position.to_dict()


def trailing_players(pg: pd.DataFrame, tg_order: pd.DataFrame, pos: dict, inj: pd.DataFrame, games: set) -> dict:
    """{(game_id, team): dict(qb=[(id,att)], rush=[(id,car,ryd)], rec=[(id,tgt,rec,yd)])} using the previous WINDOW
    team games only; players whose last pregame report is Out/Doubtful for that game are dropped (availability)."""
    pgd = {k: v for k, v in pg.groupby(["game_id", "team"])}
    out_set = set()
    for r in inj[inj.report_status.isin(["Out", "Doubtful"])].itertuples():
        out_set.add((r.season, r.week, r.player_id))
    res = {}
    order = tg_order.sort_values(["season", "week", "game_id"])
    for team, g in order.groupby("team", sort=False):
        ids = list(zip(g.game_id, g.season, g.week))
        for i, (gid, se, wk) in enumerate(ids):
            if gid not in games:
                continue
            prev = [pgd[(x[0], team)] for x in ids[max(0, i - WINDOW):i] if (x[0], team) in pgd]
            if not prev:
                continue
            c = pd.concat(prev).groupby("player_id")[["car", "ryd", "tgt", "rec", "recyd", "att", "pyd"]].sum()
            keep = [p for p in c.index if (se, wk, p) not in out_set]
            c = c.loc[keep]
            res[(gid, team)] = {"stats": c, "n_prev": len(prev), "pos": {p: pos.get(p, "") for p in c.index}}
    return res
