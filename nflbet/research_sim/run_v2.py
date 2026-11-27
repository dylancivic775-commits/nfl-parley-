"""SIM-FIX driver. Version SIM-V2-exit-latent-ot. Criteria pre-registered in docs/research/evaluation_protocol.md
(Stage 5b). Stages: dev (fit 2018-21, 2022: estimates latent noise, ablations), validate (fit 2018-22, 2023, dev check),
holdout (2024, exposed, descriptive), exposed (2025-26 wk1-11, exposed, descriptive).
Usage: python -m nflbet.research_sim.run_v2 <stage> [--sims N] [--max-games G]"""
from __future__ import annotations

import argparse
import dataclasses
import json
import multiprocessing as mp
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from . import data as D
from . import engine as S1
from . import engine_v2 as S2
from . import exits as X
from . import model as M
from .run import boot_mean, crps, gate, pit, pit_summary

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "research" / "sim_correction_results"
LOG = ROOT / "docs" / "research" / "sim_correction_look_log.jsonl"
STAGES = {"dev": (2021, [2022]), "validate": (2022, [2023]), "holdout": (2022, [2024]), "exposed": (2022, [2025, 2026])}
CONC = 5.0            # stage-5 tuning-grid choice (made on 2022 with fit <=2021); not re-tuned
TOL = {"points": 1.0, "plays": 2.0, "cover": 0.05, "driverate": 0.015, "mean_ratio": 0.05, "tail": 0.03,
       "low": 0.04, "ks_D": 0.10, "sd": 1.0, "corr": 0.08, "ot": 0.02, "extreme": 0.02}
_G = {}


def prepare(stage, max_games=None):
    fit_max, test = STAGES[stage]
    last = max(test)
    pbp = D.load_pbp(max_season=last)
    sched = D.load_schedule(max_season=last)
    scrim, drives = D.prep(pbp)
    scrim_full, _ = D.prep(pbp.assign(qtr=pbp.qtr.clip(upper=4)))      # keeps overtime plays for actual counts
    tg = D.team_game_table(drives, sched)
    drives = D.attach_team_inputs(drives, tg)
    fit_d, fit_p = drives[drives.season <= fit_max], scrim[scrim.season <= fit_max]
    mech = M.fit_mechanics(fit_d, fit_p, D.xp_rates(pbp[pbp.season <= fit_max]))
    pg = D.player_games(scrim)
    inj = D.MD.load_injuries(max_season=last)
    pos = D.positions(last)
    out_set = frozenset((r.season, r.week, r.player_id) for r in inj[inj.report_status.isin(["Out", "Doubtful"])].itertuples())
    fit_exits = X.fit_exits(X.starter_table(scrim, pg, fit_max, out_set))
    games = sched[sched.season.isin(test) & sched.home_score.notna()].sort_values(["season", "week", "game_id"])
    if stage == "exposed":
        games = games[(games.season == 2025) | (games.week <= 11)]
    if max_games:
        games = games.sample(min(max_games, len(games)), random_state=7).sort_values(["season", "week", "game_id"])
    info = D.trailing_players(pg, tg, pos, inj, set(games.game_id))
    tgi = tg.set_index(["game_id", "team"])
    info_exp = exposure_adjust(info, pg, tg)
    inputs, inputs_exp = [], []
    for r in games.itertuples():
        ti = []
        for team, opp in ((r.home_team, r.away_team), (r.away_team, r.home_team)):
            if (r.game_id, team) not in info or (r.game_id, team) not in tgi.index or (r.game_id, opp) not in tgi.index:
                ti = None
                break
            ti.append(S1.build_team_input(team, float(tgi.loc[(r.game_id, team)].off_adj),
                                          float(tgi.loc[(r.game_id, opp)].def_adj),
                                          float(tgi.loc[(r.game_id, team)].imp_adj), info[(r.game_id, team)], mech))
        if ti is None or None in ti:
            continue
        inputs.append(S1.GameInput(r.game_id, ti[0], ti[1]))
        te = [S1.build_team_input(t.team, t.off_adj, t.def_adj, t.imp_adj, info_exp[(r.game_id, t.team)], mech) for t in ti]
        inputs_exp.append(S1.GameInput(r.game_id, te[0], te[1]) if None not in te else inputs[-1])
    return dict(inputs_exp=inputs_exp, mech=mech, exits=fit_exits, inputs=inputs, games=games, drives=drives, scrim=scrim_full,
                pg=D.player_games(scrim_full), info=info, fit_d=fit_d, fit_max=fit_max)


def exposure_adjust(info, pg, tg_order):
    """Trailing shares include games the top receiver/rusher missed or left early (the exits now simulated), so they are
    diluted. For the slot-0 players only, rescale volume to the per-ACTIVE-game rate (games with any such involvement):
    stat * n_prev / n_active_games. Estimated from the same trailing window; no constants."""
    pgd = {k: v for k, v in pg.groupby(["game_id", "team"])}
    order = tg_order.sort_values(["season", "week", "game_id"])
    res = {}
    for team, g in order.groupby("team", sort=False):
        ids = list(g.game_id)
        for i, gid in enumerate(ids):
            if (gid, team) not in info:
                continue
            prev = [pgd[(x, team)] for x in ids[max(0, i - D.WINDOW):i] if (x, team) in pgd]
            allp = pd.concat(prev)
            n_prev = len(prev)
            c = info[(gid, team)]["stats"].copy()
            for vol, cols in (("tgt", ["tgt", "rec", "recyd"]), ("car", ["car", "ryd"])):
                if c[vol].sum() <= 0:
                    continue
                top = c[vol].idxmax()
                n_act = int((allp[(allp.player_id == top) & (allp[vol] > 0)]).shape[0])
                if n_act:
                    c.loc[top, cols] = c.loc[top, cols] * (n_prev / n_act)
            res[(gid, team)] = {**info[(gid, team)], "stats": c}
    return res


def _work(a):
    gi, n, params = a
    return gi.game_id, S2.simulate_game(_G["mech"], gi, n, CONC, params)


def run_sims(P, params, n_sims, inputs=None, procs=4):
    _G["mech"] = P["mech"]
    with mp.get_context("fork").Pool(procs) as pool:
        return dict(pool.map(_work, [(gi, n_sims, params) for gi in (inputs or P["inputs"])], chunksize=4))


def estimate_latent(P, res0, n_slope_games=40, n_sims=100):
    """Method of moments on development residuals (latent-free sims res0). Returns sd_common, sd_team (points) and
    the measured slope (points per imp_adj unit) by common-random-number perturbation."""
    g = P["games"].set_index("game_id")
    ids = [gi.game_id for gi in P["inputs"]]
    rh = np.array([g.home_score[i] - res0[i]["score"][:, 0].mean() for i in ids])
    ra = np.array([g.away_score[i] - res0[i]["score"][:, 1].mean() for i in ids])
    wv = np.mean([res0[i]["score"][:, 0].var() + res0[i]["score"][:, 1].var() for i in ids]) / 2
    wc = np.mean([np.cov(res0[i]["score"][:, 0], res0[i]["score"][:, 1])[0, 1] for i in ids])
    cov_r = float(np.cov(rh, ra)[0, 1])
    var_r = float((rh.var() + ra.var()) / 2)
    extra = var_r - wv                       # variance of team points NOT explained by within-game simulation noise
    supported = extra > 0
    sc2 = min(max(cov_r - wc, 0.0), extra) if supported else 0.0
    st2 = max(extra - sc2, 0.0) if supported else 0.0
    sub = P["inputs"][:n_slope_games]
    d = 0.5

    def bump(gi, k):
        return S1.GameInput(gi.game_id, dataclasses.replace(gi.home, imp_adj=gi.home.imp_adj + k * d),
                            dataclasses.replace(gi.away, imp_adj=gi.away.imp_adj + k * d))
    p0 = S2.V2Params(exits={}, ot=False)
    up = run_sims(P, p0, n_sims, [bump(gi, 1) for gi in sub])
    dn = run_sims(P, p0, n_sims, [bump(gi, -1) for gi in sub])
    slope = float(np.mean([(up[gi.game_id]["score"].mean() - dn[gi.game_id]["score"].mean()) / (2 * d) for gi in sub]))
    return {"extra_variance_supported": bool(supported), "extra_variance": float(extra),
            "sd_common": float(np.sqrt(sc2)), "sd_team": float(np.sqrt(st2)), "pts_per_imp": slope,
            "resid_var": var_r, "within_var": float(wv), "resid_cov": cov_r, "within_cov": float(wc),
            "n_games": len(ids)}


def _bin_ci(k, n):
    p = k / n
    se = np.sqrt(max(p * (1 - p), 1e-12) / n)
    return p, p - 1.96 * se, p + 1.96 * se


def headline(P, res):
    """Compact metrics used in ablation tables."""
    ids = [gi.game_id for gi in P["inputs"]]
    g = P["games"].set_index("game_id")
    spread = np.array([g.spread_line[i] for i in ids], float)
    m_sim = np.concatenate([res[i]["score"][:, 0] - res[i]["score"][:, 1] - g.spread_line[i] for i in ids])
    m_act = np.array([g.home_score[i] - g.away_score[i] - g.spread_line[i] for i in ids], float)
    corr_sim = float(np.mean([np.corrcoef(np.array([res[i]["score"][s, 0] - res[i]["score"][s, 1] for i in ids]), spread)[0, 1]
                              for s in range(min(50, len(res[ids[0]]["score"])))]))
    mean_sim = np.array([res[i]["score"][:, 0] - res[i]["score"][:, 1] for i in ids]).mean(1)
    return {"sd_margin_minus_spread_sim": float(m_sim.std()), "sd_margin_minus_spread_actual": float(m_act.std()),
            "corr_single_draw_margin_spread_sim": corr_sim,
            "corr_mean_margin_spread_sim(v1 stat)": float(np.corrcoef(mean_sim, spread)[0, 1]),
            "corr_margin_spread_actual": float(np.corrcoef([g.home_score[i] - g.away_score[i] for i in ids], spread)[0, 1])}


def realism(P, res, params):
    rng = np.random.default_rng(11)
    inputs, g = P["inputs"], P["games"].set_index("game_id")
    ids = [gi.game_id for gi in inputs]
    ah = np.array([g.home_score[i] for i in ids], float)
    aa = np.array([g.away_score[i] for i in ids], float)
    spread = np.array([g.spread_line[i] for i in ids], float)
    sh = [res[i]["score"][:, 0] for i in ids]
    sa = [res[i]["score"][:, 1] for i in ids]
    out, gates = {}, {}

    def block(name, actual, sims, tol):
        p = np.array([pit(s, a, rng) for s, a in zip(sims, actual)])
        m, lo, hi = boot_mean(actual - np.array([s.mean() for s in sims]))
        d = {"actual_mean": float(actual.mean()), "sim_mean": float(np.mean([s.mean() for s in sims])), "bias": m,
             "bias_ci": [lo, hi], "pit": pit_summary(p),
             "crps": boot_mean(np.array([crps(s[:100], a) for s, a in zip(sims, actual)]))}
        out[name] = d
        gates[name + "_bias"] = gate(m, lo, hi, tol)
        gates[name + "_pit80"] = d["pit"]["cov80_gate"]
        gates[name + "_pitKS_D"] = d["pit"]["ks_D"] <= TOL["ks_D"]
    block("total_points", ah + aa, [a + b for a, b in zip(sh, sa)], TOL["points"])
    block("team_points", np.concatenate([ah, aa]), sh + sa, TOL["points"])
    block("margin", ah - aa, [a - b for a, b in zip(sh, sa)], TOL["points"])
    tp = P["scrim"][P["scrim"].game_id.isin(ids)].groupby("game_id").size()
    ok = np.array([i in tp.index for i in ids])
    block("plays_per_game", np.array([tp[i] for i, k in zip(ids, ok) if k], float),
          [res[i]["plays"].sum(1) for i, k in zip(ids, ok) if k], TOL["plays"])
    # margin dispersion and relation to the spread (single simulated draws vs realised games)
    h = headline(P, res)
    nb = np.random.default_rng(2)
    m_act = ah - aa - spread
    sds = [m_act[k].std() for k in (nb.integers(len(m_act), size=len(m_act)) for _ in range(1000))]
    cs = [np.corrcoef((ah - aa)[k], spread[k])[0, 1] for k in (nb.integers(len(m_act), size=len(m_act)) for _ in range(1000))]
    h["actual_sd_ci"], h["actual_corr_ci"] = list(np.quantile(sds, [.025, .975])), list(np.quantile(cs, [.025, .975]))
    out["margin_vs_spread"] = h
    gates["margin_sd"] = bool(not ((h["sd_margin_minus_spread_sim"] < h["actual_sd_ci"][0] or h["sd_margin_minus_spread_sim"] > h["actual_sd_ci"][1])
                                    and abs(h["sd_margin_minus_spread_sim"] - h["sd_margin_minus_spread_actual"]) > TOL["sd"]))
    gates["margin_spread_corr"] = bool(not ((h["corr_single_draw_margin_spread_sim"] < h["actual_corr_ci"][0] or h["corr_single_draw_margin_spread_sim"] > h["actual_corr_ci"][1])
                                             and abs(h["corr_single_draw_margin_spread_sim"] - h["corr_margin_spread_actual"]) > TOL["corr"]))
    # overtime rate and extreme outcomes
    ot_a = g.overtime.reindex(ids).fillna(0).values.astype(float)
    ot_s = float(np.mean([res[i]["ot"].mean() for i in ids]))
    pa, lo, hi = _bin_ci(ot_a.sum(), len(ot_a))
    out["overtime"] = {"actual": pa, "ci": [lo, hi], "sim": ot_s}
    gates["overtime_rate"] = bool(not ((ot_s < lo or ot_s > hi) and abs(ot_s - pa) > TOL["ot"]))
    tm_a = np.concatenate([ah, aa])
    tm_s = [np.concatenate([a, b]) for a, b in zip(sh, sa)]
    ext = {"team_pts<=7": (tm_a <= 7, [s <= 7 for s in sh + sa]), "team_pts>=35": (tm_a >= 35, [s >= 35 for s in sh + sa]),
           "abs_margin>=21": (np.abs(ah - aa) >= 21, [np.abs(a - b) >= 21 for a, b in zip(sh, sa)])}
    out["extremes"] = {}
    for k, (a, s) in ext.items():
        sv = float(np.mean([x.mean() for x in s]))
        pa, lo, hi = _bin_ci(a.sum(), len(a))
        out["extremes"][k] = {"actual": pa, "ci": [lo, hi], "sim": sv}
        gates["extreme_" + k] = bool(not ((sv < lo or sv > hi) and abs(sv - pa) > TOL["extreme"]))
    # drive outcomes (regulation)
    dd = P["drives"][P["drives"].game_id.isin(ids)]
    sim_out = np.sum([res[i]["outc"].sum(1) for i in ids], axis=0)
    rate = sim_out.sum(0) / sim_out.sum()
    out["drive_outcomes"] = {}
    for c, name in enumerate(S1_NAMES):
        per = np.array([((x.cls == c).sum(), len(x)) for _, x in dd.groupby("game_id")])
        r = per[:, 0].sum() / per[:, 1].sum()
        br = np.random.default_rng(3)
        bs = [per[k, 0].sum() / per[k, 1].sum() for k in (br.integers(len(per), size=len(per)) for _ in range(1000))]
        lo, hi = np.quantile(bs, [0.025, 0.975])
        out["drive_outcomes"][name] = {"actual": float(r), "ci": [float(lo), float(hi)], "sim": float(rate[c])}
        gates["drive_" + name] = bool(not ((rate[c] < lo or rate[c] > hi) and abs(rate[c] - r) > TOL["driverate"]))
    # player marginals
    pgi = P["pg"].set_index(["game_id", "team", "player_id"])
    rows = {"QB pass yds": [], "RB rush yds": [], "WR rec yds": []}
    for gi in inputs:
        for ti, t in enumerate((gi.home, gi.away)):
            c, npv, pp = P["info"][(gi.game_id, t.team)]["stats"], P["info"][(gi.game_id, t.team)]["n_prev"], P["info"][(gi.game_id, t.team)]["pos"]
            R = res[gi.game_id]

            def act(pid, col):
                try:
                    return float(pgi.loc[(gi.game_id, t.team, pid), col])
                except KeyError:
                    return 0.0
            if c.loc[t.qb, "att"] / npv >= 15:
                rows["QB pass yds"].append((act(t.qb, "pyd"), R["qb_yd"][:, ti, 0], c.loc[t.qb, "pyd"] / npv))
            rb = [p for p in c[c.car > 0].sort_values("car", ascending=False).index if pp.get(p) == "RB"]
            if rb and rb[0] in t.rush_ids and c.loc[rb[0], "car"] / npv >= 6:
                rows["RB rush yds"].append((act(rb[0], "ryd"), R["ru_yd"][ti][:, t.rush_ids.index(rb[0])], c.loc[rb[0], "ryd"] / npv))
            wr = [p for p in c[c.tgt > 0].sort_values("tgt", ascending=False).index if pp.get(p) == "WR"]
            if wr and wr[0] in t.rec_ids and c.loc[wr[0], "tgt"] / npv >= 3:
                rows["WR rec yds"].append((act(wr[0], "recyd"), R["rec_yd"][ti][:, t.rec_ids.index(wr[0])], c.loc[wr[0], "recyd"] / npv))
    out["players"] = {}
    for k, rr in rows.items():
        a, sims = np.array([x[0] for x in rr]), [x[1] for x in rr]
        mu = np.array([max(x[2], 1.0) for x in rr])
        sm = np.array([s.mean() for s in sims])
        p = np.array([pit(s, y, rng) for s, y in zip(sims, a)])
        br = np.random.default_rng(5)
        bs = [a[kk].mean() / sm[kk].mean() for kk in (br.integers(len(a), size=len(a)) for _ in range(1000))]
        lo, hi = np.quantile(bs, [0.025, 0.975])
        ratio = float(a.mean() / sm.mean())
        d = {"n": len(a), "actual_mean": float(a.mean()), "sim_mean": float(sm.mean()), "ratio": ratio, "ratio_ci": [float(lo), float(hi)],
             "pit": pit_summary(p), "crps": boot_mean(np.array([crps(s[:100], y) for s, y in zip(sims, a)]))}
        gates[k + "_mean"] = gate(ratio, lo, hi, TOL["mean_ratio"], 1.0)
        gates[k + "_pit80"] = d["pit"]["cov80_gate"]
        gates[k + "_pitKS_D"] = d["pit"]["ks_D"] <= TOL["ks_D"]
        for lab, f, tol in (("tail0.2", 0.2, TOL["tail"]), ("low0.5", 0.5, TOL["low"])):
            ta = (a <= f * mu).astype(float)
            ts = np.array([(s <= f * m_).mean() for s, m_ in zip(sims, mu)])
            m_, tlo, thi = boot_mean(ta)
            d[lab] = {"actual": m_, "ci": [tlo, thi], "sim": float(ts.mean())}
            gates[f"{k}_{lab}"] = bool(not ((ts.mean() < tlo or ts.mean() > thi) and abs(ts.mean() - m_) > tol))
        one = np.array([s[rng.integers(len(s))] for s in sims])
        ks = stats.ks_2samp(a / mu, one / mu)
        d["ks_pooled_ratio"] = {"D": float(ks.statistic), "p": float(ks.pvalue)}
        gates[k + "_ksD"] = bool(ks.statistic <= TOL["ks_D"])
        out["players"][k] = d
    out["gates"], out["realism_pass"] = gates, bool(all(gates.values()))
    out["failed_gates"] = [k for k, v in gates.items() if not v]
    return out


S1_NAMES = ["TD", "FG", "PUNT", "TO", "DTD", "EOH"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=list(STAGES))
    ap.add_argument("--sims", type=int, default=100)
    ap.add_argument("--max-games", type=int, default=None)
    ap.add_argument("--no-log", action="store_true")
    a = ap.parse_args(argv)
    t0 = time.time()
    P = prepare(a.stage, a.max_games)
    OUT.mkdir(parents=True, exist_ok=True)
    ex = {k: {"p_exit": v["p_exit"], "times": v["times"]} for k, v in P["exits"].items()}
    if a.stage == "dev":
        base = S2.V2Params(exits={}, ot=False, version="SIM-V1-equivalent")
        res0 = run_sims(P, base, a.sims)
        lat = estimate_latent(P, res0)
        abl = {"v1_equivalent": headline(P, res0)}
        sc, gg = P["scrim"], P["games"].set_index("game_id")
        noot = [gi for gi in P["inputs"] if not gg.overtime.get(gi.game_id, 0)]
        ap_ = sc[sc.is_pass == 1].groupby(["game_id", "posteam"]).pyds.sum()
        ar_ = sc[sc.is_pass == 0].groupby(["game_id", "posteam"]).pyds.sum()
        an_ = sc.groupby(["game_id", "posteam"]).size()
        tl = {"pass_yds": [0.0, 0.0], "rush_yds": [0.0, 0.0], "plays": [0.0, 0.0]}
        for gi in noot:
            for ti, t in enumerate((gi.home, gi.away)):
                tl["pass_yds"][0] += float(ap_.get((gi.game_id, t.team), 0)); tl["pass_yds"][1] += float(res0[gi.game_id]["rec_yd"][ti].sum(1).mean())
                tl["rush_yds"][0] += float(ar_.get((gi.game_id, t.team), 0)); tl["rush_yds"][1] += float(res0[gi.game_id]["ru_yd"][ti].sum(1).mean())
                tl["plays"][0] += float(an_.get((gi.game_id, t.team), 0)); tl["plays"][1] += float(res0[gi.game_id]["plays"][:, ti].mean())
        abl["team_level_v1_equivalent_non_ot_games"] = {k: {"actual_mean": v[0] / (2 * len(noot)), "sim_mean": v[1] / (2 * len(noot)),
                                                         "actual_over_sim": v[0] / v[1]} for k, v in tl.items()}
        kw = dict(sd_common=lat["sd_common"], sd_team=lat["sd_team"], pts_per_imp=lat["pts_per_imp"])
        for name, prm, expo in (("exits_only", S2.V2Params(exits=ex, ot=False), False),
                                ("exits_plus_exposure", S2.V2Params(exits=ex, ot=False), True),
                                ("ot_only", S2.V2Params(exits={}, ot=True), False),
                                ("v2_all", S2.V2Params(exits=ex, ot=True, **kw), True)):
            P2 = dict(P, inputs=P["inputs_exp"]) if expo else P
            r = run_sims(P2, prm, a.sims)
            rl = realism(P2, r, prm)
            abl[name] = {"headline": headline(P2, r), "overtime": rl["overtime"], "extremes": rl["extremes"], "margin": {"pit80": rl["margin"]["pit"]["cov80"], "bias": rl["margin"]["bias"]}, "total": {"bias": rl["total_points"]["bias"]}, "players": {k: {kk: v[kk] for kk in ("ratio", "tail0.2", "low0.5")} for k, v in rl["players"].items()},
                         "failed": rl["failed_gates"]}
        rl0 = realism(P, res0, base)
        abl["v1_equivalent"]["players"] = {k: {kk: v[kk] for kk in ("ratio", "tail0.2", "low0.5")} for k, v in rl0["players"].items()}
        abl["v1_equivalent"]["failed"] = rl0["failed_gates"]
        out = {"stage": a.stage, "latent": lat, "ablation": abl, "exits": {k: {"p_exit": v["p_exit"], "n": v["n"], "p_dnp": v["p_dnp"],
               "time_quantiles": np.quantile(v["times"], [.1, .25, .5, .75, .9]).tolist()} for k, v in P["exits"].items()}}
    else:
        lat = json.loads((OUT / "dev.json").read_text())["latent"]
        prm = S2.V2Params(exits=ex, ot=True, sd_common=lat["sd_common"], sd_team=lat["sd_team"], pts_per_imp=lat["pts_per_imp"])
        P = dict(P, inputs=P["inputs_exp"])
        res = run_sims(P, prm, a.sims)
        out = realism(P, res, prm)
        out.update({"stage": a.stage, "version": prm.version, "latent_from_dev2022": lat,
                    "exits_p": {k: v["p_exit"] for k, v in P["exits"].items()}, "n_games_scored": len(P["inputs"])})
    out.update({"n_sims": a.sims, "fit_seasons": f"2018-{P['fit_max']}", "seconds": time.time() - t0, "conc": CONC})
    if not a.no_log:
        (OUT / f"{a.stage}.json").write_text(json.dumps(out, indent=1, default=float))
        with open(LOG, "a") as f:
            f.write(json.dumps({"stage": a.stage, "version": S2.VERSION, "sims": a.sims, "max_games": a.max_games,
                                "realism_pass": out.get("realism_pass"), "failed": out.get("failed_gates"),
                                "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")
    print(json.dumps({k: out.get(k) for k in ("stage", "realism_pass", "failed_gates", "latent", "seconds")}, default=float))


if __name__ == "__main__":
    main()
