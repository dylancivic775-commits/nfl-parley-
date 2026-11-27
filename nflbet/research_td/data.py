"""Row construction for STAGE4-TD from the stage-2 local files (gitignored under data/research/raw).

Leakage rules (tested in tests/test_research_td.py): every player/team feature is a rolling sum over EARLIER team
games only (window starts at lag 1); the only same-game inputs are registered pregame fields (schedules spread/total,
injuries report_status); ``max_season`` keeps later seasons out of memory; the feature frame passes the STAGE2 guard.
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
FEATS = ["car", "rz_car", "gl_car", "tgt", "rz_tgt", "gl_tgt"]
CNT = FEATS + ["att", "td", "pass_td"]
OPP_FLOOR = 3.0      # carries + targets per team game in the window (pre-registered)
QB_ATT_FLOOR = 15.0  # pass attempts per team game in the window (pre-registered)
SCALE_MAX_SEASON = 2022
PBP_COLS = ["game_id", "week", "season_type", "posteam", "play_type", "yardline_100", "touchdown", "pass_touchdown",
            "rush_touchdown", "td_team", "two_point_attempt", "qb_kneel", "qb_scramble", "sack", "rusher_player_id",
            "receiver_player_id", "passer_player_id"]
# derived pregame columns (rolling over earlier games); everything else must be a registered pregame field
DERIVED = tuple(["w_" + c for c in CNT] + ["T_" + c for c in CNT] + ["f_" + c for c in FEATS] +
                ["w_tdg", "n_present", "n_tw", "T_off_td", "T_pass_td", "w_opp", "role", "qb_share", "ppass", "tidx",
                 "lam_trail", "imp", "off_rate", "def_rate", "opp_share_out"])
SOURCES = {"player_id": "players", "game_id": "schedules", "season": "schedules", "week": "schedules",
           "team": "schedules", "opp": "schedules", "spread_line": "schedules", "total_line": "schedules",
           "position": "players", "inj": "injuries", "home": "schedules"}
INJ_RENAME = {"inj": "report_status"}


def assert_features(df: pd.DataFrame) -> pd.DataFrame:
    cols = [c for c in df.columns if c not in DERIVED]
    probe = df[cols].rename(columns=INJ_RENAME)
    smap = {INJ_RENAME.get(c, c): ds for c, ds in SOURCES.items()}
    assert_pregame_features(probe, source_map=smap)
    return df


def load_pbp(root: Path = RAW, max_season: int = 2100) -> pd.DataFrame:
    parts = []
    for f in sorted(glob.glob(str(root / "pbp" / "pbp_*.csv.gz"))):
        yr = int(Path(f).name.split("_")[1].split(".")[0])
        if yr > max_season:
            continue
        x = pd.read_csv(f, usecols=lambda c: c in PBP_COLS, low_memory=False)
        x = x[x.season_type == "REG"].copy()
        x["season"] = yr
        parts.append(x)
    return pd.concat(parts, ignore_index=True)


def load_schedule(root: Path = RAW, max_season: int = 2100) -> pd.DataFrame:
    s = pd.read_csv(root / "schedules" / "schedules.csv", usecols=["game_id", "season", "game_type", "spread_line",
                                                                   "total_line"])
    s = s[(s.game_type == "REG") & (s.season <= max_season)].drop(columns="game_type")
    assert_pregame_features(s, dataset="schedules")
    return s


def plays_to_counts(p: pd.DataFrame):
    """(player-game counts, team-game totals) from play rows. Passing TDs are credited to the receiver (rush+rec TDs)
    and the passer (pass_td); returns, 2-pt tries and kneels are excluded."""
    f = lambda c: p[c].fillna(0)
    two = f("two_point_attempt") == 1
    is_td = ((f("touchdown") == 1) & (p.td_team == p.posteam) & ~two &
             ((f("pass_touchdown") == 1) | (f("rush_touchdown") == 1)))
    rz = p.yardline_100 <= 20
    gl = p.yardline_100 <= 5
    run = (p.play_type == "run") & p.rusher_player_id.notna() & (f("qb_kneel") != 1) & ~two
    des = run & (f("qb_scramble") != 1)
    tg = (p.play_type == "pass") & p.receiver_player_id.notna() & ~two
    at = (p.play_type == "pass") & (f("sack") != 1) & p.passer_player_id.notna() & ~two
    base = pd.DataFrame({"game_id": p.game_id, "team": p.posteam, "season": p.season, "week": p.week})

    def part(mask, pid, **cols):
        d = base[mask].copy()
        d["player_id"] = p.loc[mask, pid]
        for c in CNT:
            d[c] = cols[c][mask].astype(float) if c in cols else 0.0
        return d
    rush = part(run, "rusher_player_id", car=des, rz_car=des & rz, gl_car=des & gl,
                td=is_td & (f("rush_touchdown") == 1))
    rec = part(tg, "receiver_player_id", tgt=tg, rz_tgt=tg & rz, gl_tgt=tg & gl,
               td=is_td & (f("pass_touchdown") == 1))
    pas = part(at, "passer_player_id", att=at, pass_td=is_td & (f("pass_touchdown") == 1))
    pl = pd.concat([rush, rec, pas], ignore_index=True).groupby(["game_id", "team", "player_id", "season", "week"],
                                                                 as_index=False)[CNT].sum()
    tm = pd.DataFrame({"game_id": p.game_id, "team": p.posteam, "season": p.season, "week": p.week})
    for c, m in [("car", des), ("rz_car", des & rz), ("gl_car", des & gl), ("tgt", tg), ("rz_tgt", tg & rz),
                 ("gl_tgt", tg & gl), ("att", at), ("off_td", is_td), ("pass_td", is_td & (f("pass_touchdown") == 1))]:
        tm[c] = m.astype(float)
    tm = tm[p.posteam.notna()].groupby(["game_id", "team", "season", "week"], as_index=False).sum()
    return pl, tm


def team_games(tm: pd.DataFrame, sched: pd.DataFrame) -> pd.DataFrame:
    t = tm.sort_values(["season", "week", "game_id"]).reset_index(drop=True)
    t["tidx"] = t.groupby("team").cumcount()
    teams = t.groupby("game_id").team.agg(list)
    t["opp"] = [(teams[g][1] if teams[g][0] == tm_ else teams[g][0]) if len(teams[g]) == 2 else None
                for g, tm_ in zip(t.game_id, t.team)]
    t["home"] = (t.team == t.game_id.str.split("_").str[-1]).astype(int)
    t = t.merge(sched[["game_id", "spread_line", "total_line"]], on="game_id", how="left")
    sp, tot = t.spread_line, t.total_line
    # nflverse: positive spread_line = home favoured by that many points
    t["imp"] = np.where(t.home == 1, (tot + sp) / 2, (tot - sp) / 2)
    opp_td = t[["game_id", "team", "off_td"]].rename(columns={"team": "opp", "off_td": "allowed"})
    return t.merge(opp_td, on=["game_id", "opp"], how="left")


def scales(tm: pd.DataFrame) -> dict:
    s = tm[tm.season <= SCALE_MAX_SEASON]
    return {c: float(s[c].mean()) for c in FEATS + ["att"]}


def _trail_sum(g: pd.Series, W: int) -> pd.Series:
    return g.shift(1).rolling(W, min_periods=1).sum()


def load_base(root: Path = RAW, max_season: int = 2100):
    pbp = load_pbp(root, max_season)
    sched = load_schedule(root, max_season)
    pl, tm = plays_to_counts(pbp)
    return pl, team_games(tm, sched), scales(tm)


def build(root: Path = RAW, max_season: int = 2100, W: int = 8, c: float = 1.0, base=None) -> dict:
    pl, tg, scale = base if base is not None else load_base(root, max_season)
    return assemble(pl, tg, W, c, scale, root, max_season)


def assemble(pl, tg, W, c, scale, root: Path = RAW, max_season: int = 2100, panel=None, inj=None) -> dict:
    pl = pl.merge(tg[["game_id", "team", "tidx"]], on=["game_id", "team"], how="inner")
    pl["tdg"] = (pl.td > 0).astype(float)
    cols = CNT + ["tdg"]
    parts = []
    for l in range(1, W + 1):
        x = pl[["team", "player_id", "tidx"] + cols].copy()
        x["tidx"] = x.tidx + l
        x["n_present"] = 1.0
        parts.append(x)
    w = pd.concat(parts, ignore_index=True).groupby(["team", "player_id", "tidx"], as_index=False).sum()
    w = w.rename(columns={**{c_: "w_" + c_ for c_ in CNT}, "tdg": "w_tdg"})
    tg = tg.sort_values(["team", "tidx"]).copy()
    g = tg.groupby("team", sort=False)
    tcn = FEATS + ["att", "off_td", "pass_td"]
    for c_ in tcn:
        tg["T_" + c_] = g[c_].transform(lambda s: _trail_sum(s, W))
    tg["n_tw"] = g["tidx"].transform(lambda s: s.shift(1).rolling(W, min_periods=1).count())
    keep = ["game_id", "team", "tidx", "season", "week", "opp", "home", "spread_line", "total_line", "imp"] + \
           ["T_" + c_ for c_ in tcn] + ["n_tw"]
    u = w.merge(tg[keep], on=["team", "tidx"], how="inner")
    u = u[u.n_tw.notna()].copy()
    if panel is None:
        panel = MD.load_panel(root, max_season)
    pos = panel.sort_values(["season", "week"]).drop_duplicates("player_id", keep="last").set_index("player_id").position
    u["position"] = u.player_id.map(pos)
    u = u[u.position.isin(["QB", "RB", "WR", "TE"])].copy()
    if inj is None:
        inj = MD.load_injuries(root, max_season)
    u = u.merge(inj.rename(columns={"report_status": "inj"}), on=["season", "week", "player_id"], how="left")
    u["inj"] = u.inj.fillna("none")
    for c_ in FEATS:
        u["f_" + c_] = u["w_" + c_] / (u["T_" + c_] + c * scale[c_])
    u["qb_share"] = u.w_att / (u["T_att"] + c * scale["att"])
    u["w_opp"] = u.w_car + u.w_tgt
    act = pl[["team", "player_id", "tidx", "td", "pass_td", "car", "tgt", "att"]].rename(
        columns={"td": "y_td", "pass_td": "y_ptd", "car": "a_car", "tgt": "a_tgt", "att": "a_att"})
    u = u.merge(act, on=["team", "player_id", "tidx"], how="left")
    u["played"] = u.a_car.notna().astype(int)
    for c_ in ("y_td", "y_ptd", "a_car", "a_tgt", "a_att"):
        u[c_] = u[c_].fillna(0.0)
    u = u.drop(columns=["a_car", "a_tgt", "a_att"]).sort_values(["season", "week", "game_id", "player_id"])
    unav = u.inj.isin(["Out", "Doubtful"]).astype(float)
    u["_ow"] = u.w_opp * unav
    gk = ["game_id", "team", "position"]
    out = u.groupby(gk)._ow.transform("sum")
    teamopp = (u["T_car"] + u["T_tgt"]).clip(lower=1)
    u["opp_share_out"] = ((out - u._ow) / teamopp).clip(lower=0)
    u = u.drop(columns=["_ow"])
    anyt = u[(u.w_opp / u.n_tw >= OPP_FLOOR)].copy()
    anyt["role"] = anyt.groupby(["game_id", "team", "position"]).w_opp.rank(ascending=False, method="first").clip(upper=3)
    qb = u[(u.position == "QB") & (u.w_att / u.n_tw >= QB_ATT_FLOOR)].copy()
    assert_features(anyt.drop(columns=["y_td", "y_ptd", "played"]))
    return {"any": anyt.reset_index(drop=True), "qb": qb.reset_index(drop=True), "tg": tg.reset_index(drop=True),
            "scale": scale}
