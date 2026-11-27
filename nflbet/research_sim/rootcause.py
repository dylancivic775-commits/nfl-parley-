"""SIM-FIX root-cause quantification on DEV data only (2018-2022). Writes docs/research/sim_correction_results/rootcause.json.
Part A uses pbp only. Part B runs the unchanged v1 simulator on 2022 (fit 2018-2021, the stage-5 tuning split)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import data as D
from . import exits as X

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "research" / "sim_correction_results"


def part_a(max_season=2022):
    pbp = D.load_pbp(max_season=max_season)
    scrim, drives = D.prep(pbp)
    pg = D.player_games(scrim)
    inj = D.MD.load_injuries(max_season=max_season)
    out_set = frozenset((r.season, r.week, r.player_id) for r in inj[inj.report_status.isin(['Out', 'Doubtful'])].itertuples())
    st = X.starter_table(scrim, pg, max_season, out_set)
    res = {"n_team_games": int(st.game_id.nunique())}
    # exits by slot
    res["exits"] = {k: {kk: (vv if not hasattr(vv, "tolist") else None) for kk, vv in v.items()}
                    for k, v in X.fit_exits(st).items()}
    q = st[st.slot == "QB"]
    # cause 1: starter assumed to play every snap -> expected over-prediction of a starter's yards
    tp = scrim.groupby(["game_id", "posteam"]).apply(lambda g: g.loc[(g.is_pass == 1) & (g.sack != 1), "pyds"].sum())
    pgq = pg.set_index(["game_id", "team", "player_id"])
    qy, ty = [], []
    for r in q.itertuples():
        try:
            qy.append(float(pgq.loc[(r.game_id, r.team, r.starter), "pyd"]))
        except KeyError:
            qy.append(0.0)
        ty.append(float(tp.get((r.game_id, r.team), np.nan)))
    q = q.assign(qb_yds=qy, team_pass_yds=ty)
    res["qb1_share_of_team_pass_yards"] = float(q.qb_yds.sum() / q.team_pass_yds.sum())
    res["qb1_share_of_team_attempts_mean"] = float(1 - (q.after.clip(lower=0) / q.n_rel.clip(lower=1)).mean())
    res["qb1_dnp_rate"] = float((q.n_inv == 0).mean())
    res["qb1_yds_le_20pct_of_team"] = float((q.qb_yds <= 0.2 * q.team_pass_yds).mean())
    res["implied_overprediction_if_qb1_plays_all_snaps"] = float(1.0 / res["qb1_share_of_team_pass_yards"] - 1.0)
    for slot, lab in (("RB1", "rb1"), ("WR1", "wr1")):
        x = st[st.slot == slot]
        res[lab + "_mean_involvement_share_of_team"] = float((x.n_inv / x.n_rel.clip(lower=1)).mean())
        res[lab + "_mean_trailing_share"] = float(x.share.mean())
        res[lab + "_zero_involvement_rate"] = float((x.n_inv == 0).mean())
    # selection effect: top trailing player's realised share vs trailing share (winner's curse)
    # accounting: team pass yards from passers vs receivers vs pbp total; sacks
    ps = scrim[scrim.is_pass == 1]
    res["accounting"] = {
        "pass_yds_total": float(ps.passing_yards.fillna(0).sum()),
        "pass_yds_with_receiver_id": float(ps[ps.receiver_player_id.notna()].passing_yards.fillna(0).sum()),
        "pass_yds_with_passer_id_nonsack": float(ps[(ps.sack != 1) & ps.passer_player_id.notna()].passing_yards.fillna(0).sum()),
        "sack_rate_of_pass_plays": float(ps.sack.mean()), "sack_plays_passing_yards_sum": float(ps[ps.sack == 1].passing_yards.fillna(0).sum()),
        "scramble_runs_share_of_runs": float(scrim[scrim.is_pass == 0].qb_scramble.fillna(0).mean())}
    # cause: overtime frequency and tie frequency
    sch = D.load_schedule(max_season=max_season)
    sch = sch[sch.season <= max_season]
    res["overtime_rate"] = float(sch.overtime.fillna(0).mean())
    res["ties_rate"] = float((sch.home_score == sch.away_score).mean())
    # cause: game-level variance. SD of (margin - spread) and corr(margin, spread) actual
    m = sch.home_score - sch.away_score
    res["actual_margin_sd_vs_spread"] = float((m - sch.spread_line).std())
    res["actual_corr_margin_spread"] = float(np.corrcoef(m, sch.spread_line)[0, 1])
    res["actual_total_sd_vs_line"] = float(((sch.home_score + sch.away_score) - sch.total_line).std())
    # safeties are mapped to class TO with zero points in v1
    res["safety_share_of_drives"] = float((drives.res == "Safety").mean())
    # no down & distance: share of drives where length would be tied to first downs -> reported as not tested
    return res


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    r = part_a()
    (OUT / "rootcause_pbp.json").write_text(json.dumps(r, indent=1, default=float))
    print(json.dumps(r, indent=1, default=float))
