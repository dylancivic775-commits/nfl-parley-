"""STAGE5-SIM driver: fit on 2018-2022, simulate test games, score realism (pre-registered in
docs/research/evaluation_protocol.md, Stage 5). Every scoring is appended to docs/research/stage5_look_log.jsonl.
Usage: python -m nflbet.research_sim.run <stage> [--sims N] [--conc C] [--max-games G]
stages: tune (fit 2018-21, score 2022), validate (fit 2018-22, 2023), holdout (2024), exposed (2025-26)."""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from . import data as D
from . import model as M
from . import engine as S

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "research" / "stage5_results"
LOG = ROOT / "docs" / "research" / "stage5_look_log.jsonl"
STAGES = {"tune": (2021, [2022]), "validate": (2022, [2023]), "holdout": (2022, [2024]), "exposed": (2022, [2025, 2026])}
TOL = {"points": 1.0, "plays": 2.0, "passrate": 0.02, "driverate": 0.015, "mean_ratio": 0.05, "cover": 0.05,
       "tail": 0.03}
_G = {}


def _work(args):
    gi, n_sims, conc = args
    return gi.game_id, S.simulate_game(_G["mech"], gi, n_sims, conc)


def pit(sims, y, rng):
    sims = np.asarray(sims)
    lo, eq = (sims < y).sum(), (sims == y).sum()
    return (lo + rng.random() * eq) / len(sims)


def crps(sims, y):
    """Sample CRPS: E|X-y| - 0.5 E|X-X'| (sims capped at 100 draws by the caller)."""
    s = np.asarray(sims, float)
    return float(np.abs(s - y).mean() - np.abs(s[:, None] - s[None, :]).mean() / 2)


def boot_mean(x, n_boot=2000, seed=1):
    x = np.asarray(x, float)
    r = np.random.default_rng(seed)
    m = np.array([x[r.integers(len(x), size=len(x))].mean() for _ in range(n_boot)])
    return float(x.mean()), float(np.quantile(m, 0.025)), float(np.quantile(m, 0.975))


def gate(effect, lo, hi, tol, ref=0.0):
    """pass unless CI excludes ref AND |effect - ref| > tol (pre-registered rule)."""
    excl = (lo > ref) or (hi < ref)
    return bool(not (excl and abs(effect - ref) > tol))


def pit_summary(p, tol=TOL["cover"]):
    p = np.asarray(p)
    out = {"n": int(len(p)), "ks_p": float(stats.kstest(p, "uniform").pvalue), "ks_D": float(stats.kstest(p, "uniform").statistic)}
    for lvl in (0.5, 0.8, 0.9):
        c = float(((p >= (1 - lvl) / 2) & (p <= 1 - (1 - lvl) / 2)).mean())
        se = np.sqrt(lvl * (1 - lvl) / len(p))
        out[f"cov{int(lvl * 100)}"] = c
        out[f"cov{int(lvl * 100)}_ci"] = [c - 1.96 * se, c + 1.96 * se]
    c, ci = out["cov80"], out["cov80_ci"]
    out["cov80_gate"] = gate(c, ci[0], ci[1], tol, 0.8)
    return out


def run_stage(stage, n_sims, conc, max_games=None, procs=4):
    fit_max, test_seasons = STAGES[stage]
    last = max(test_seasons)
    pbp = D.load_pbp(max_season=last)
    sched = D.load_schedule(max_season=last)
    scrim, drives = D.prep(pbp)
    tg = D.team_game_table(drives, sched)
    drives = D.attach_team_inputs(drives, tg)
    fit_d = drives[drives.season <= fit_max]
    fit_p = scrim[scrim.season <= fit_max]
    xp = D.xp_rates(pbp[pbp.season <= fit_max])
    mech = M.fit_mechanics(fit_d, fit_p, xp)
    _G["mech"] = mech
    games = sched[sched.season.isin(test_seasons) & (sched.overtime.fillna(0) == 0) & sched.home_score.notna()]
    if stage == "exposed":
        games = games[(games.season == 2025) | (games.week <= 11)]
    games = games.sort_values(["season", "week", "game_id"])
    if max_games:
        games = games.sample(min(max_games, len(games)), random_state=7).sort_values(["season", "week", "game_id"])
    gset = set(games.game_id)
    pg = D.player_games(scrim)
    inj = D.MD.load_injuries(max_season=last)
    pos = D.positions(last)
    info = D.trailing_players(pg, tg, pos, inj, gset)
    tgi = tg.set_index(["game_id", "team"])
    inputs, sel = [], []
    for r in games.itertuples():
        ti = []
        for team, opp in ((r.home_team, r.away_team), (r.away_team, r.home_team)):
            if (r.game_id, team) not in info or (r.game_id, team) not in tgi.index or (r.game_id, opp) not in tgi.index:
                ti = None
                break
            row = tgi.loc[(r.game_id, team)]
            orow = tgi.loc[(r.game_id, opp)]
            ti.append(S.build_team_input(team, float(row.off_adj), float(orow.def_adj), float(row.imp_adj),
                                         info[(r.game_id, team)], mech))
        if ti is None or None in ti:
            continue
        inputs.append(S.GameInput(r.game_id, ti[0], ti[1]))
    t0 = time.time()
    ctx = mp.get_context("fork")
    with ctx.Pool(procs) as pool:
        res = dict(pool.map(_work, [(gi, n_sims, conc) for gi in inputs], chunksize=4))
    secs = time.time() - t0
    out = realism(stage, inputs, res, games, drives, scrim, pg, info, pos, fit_d)
    out.update({"stage": stage, "n_sims": n_sims, "conc": conc, "n_games_scored": len(inputs),
                "n_games_requested": int(len(games)), "sim_seconds": secs, "fit_seasons": f"2018-{fit_max}",
                "mechanics": mech.meta, "xp": xp, "min_clock_min": float(min(r["min_clock"] for r in res.values()))})
    return out


def realism(stage, inputs, res, games, drives, scrim, pg, info, pos, fit_d):
    rng = np.random.default_rng(11)
    g = games.set_index("game_id")
    ids = [gi.game_id for gi in inputs]
    out = {}
    ah = np.array([g.home_score[i] for i in ids], float)
    aa = np.array([g.away_score[i] for i in ids], float)
    spread = np.array([g.spread_line[i] for i in ids], float)
    sh = [res[i]["score"][:, 0] for i in ids]
    sa = [res[i]["score"][:, 1] for i in ids]

    def block(actual, sims, tol):
        p = np.array([pit(s, a, rng) for s, a in zip(sims, actual)])
        bias = actual - np.array([s.mean() for s in sims])
        m, lo, hi = boot_mean(bias)
        d = {"actual_mean": float(actual.mean()), "sim_mean": float(np.mean([s.mean() for s in sims])),
             "bias": m, "bias_ci": [lo, hi], "bias_gate": gate(m, lo, hi, tol), "pit": pit_summary(p)}
        cr = np.array([crps(s[:100], a) for s, a in zip(sims, actual)])
        d["crps"] = boot_mean(cr)
        return d
    out["total_points"] = block(ah + aa, [a + b for a, b in zip(sh, sa)], TOL["points"])
    out["team_points"] = block(np.concatenate([ah, aa]), sh + sa, TOL["points"])
    out["margin"] = block(ah - aa, [a - b for a, b in zip(sh, sa)], TOL["points"])
    mv = np.array([(a - b).mean() for a, b in zip(sh, sa)])
    out["margin_vs_spread"] = {"actual_mean_margin_minus_spread": float((ah - aa - spread).mean()),
                               "sim_mean_margin_minus_spread": float((mv - spread).mean()),
                               "actual_sd": float((ah - aa - spread).std()),
                               "sim_sd_of_game_means": float((mv - spread).std()),
                               "corr_sim_margin_vs_spread": float(np.corrcoef(mv, spread)[0, 1]),
                               "corr_actual_margin_vs_spread": float(np.corrcoef(ah - aa, spread)[0, 1])}
    # plays per game
    tp = scrim[scrim.game_id.isin(ids)].groupby("game_id").size()
    ap = np.array([tp.get(i, np.nan) for i in ids], float)
    ok = ~np.isnan(ap)
    sp = [res[i]["plays"].sum(1) for i in ids]
    out["plays_per_game"] = block(ap[ok], [s for s, k in zip(sp, ok) if k], TOL["plays"])
    # drive outcomes and pass rate by score diff (drive-start), pooled
    dd = drives[drives.game_id.isin(ids)]
    out["drive_outcomes"], out["pass_rate_by_sd"] = {}, {}
    sim_out = np.sum([res[i]["outc"].sum(1) for i in ids], axis=0)          # (n_sims, K) summed over games
    sim_out_rate = sim_out.sum(0) / sim_out.sum()
    dg = dd.groupby("game_id")
    for c, name in enumerate(["TD", "FG", "PUNT", "TO", "DTD", "EOH"]):
        per = np.array([((x.cls == c).sum(), len(x)) for _, x in dg])
        r = per[:, 0].sum() / per[:, 1].sum()
        bs = []
        br = np.random.default_rng(3)
        for _ in range(1000):
            k = br.integers(len(per), size=len(per))
            bs.append(per[k, 0].sum() / per[k, 1].sum())
        lo, hi = np.quantile(bs, [0.025, 0.975])
        out["drive_outcomes"][name] = {"actual": float(r), "ci": [float(lo), float(hi)], "sim": float(sim_out_rate[c]),
                                       "gate": bool(not ((sim_out_rate[c] < lo or sim_out_rate[c] > hi)
                                                      and abs(sim_out_rate[c] - r) > TOL["driverate"]))}
    dd = dd.assign(b=S.sd_bucket_arr(dd.sd))
    dg = dd.groupby("game_id")
    sim_pr = sum(res[i]["passrun"].sum(0) for i in ids)
    for b, name in enumerate(["<=-9", "-8..-1", "0", "1..8", ">=9"]):
        per = np.array([(x[x.b == b].n_pass.sum(), x[x.b == b].n_plays.sum()) for _, x in dg])
        r = per[:, 0].sum() / per[:, 1].sum()
        br = np.random.default_rng(4)
        bs = []
        for _ in range(1000):
            k = br.integers(len(per), size=len(per))
            bs.append(per[k, 0].sum() / max(per[k, 1].sum(), 1))
        lo, hi = np.quantile(bs, [0.025, 0.975])
        sr = float(sim_pr[b, 0] / sim_pr[b, 1])
        out["pass_rate_by_sd"][name] = {"actual": float(r), "ci": [float(lo), float(hi)], "sim": sr,
                                        "gate": bool(not ((sr < lo or sr > hi) and abs(sr - r) > TOL["passrate"]))}
    # player marginals
    pgi = pg.set_index(["game_id", "team", "player_id"])
    mk = {"QB pass yds": {}, "RB rush yds": {}, "WR rec yds": {}}
    rows = {k: [] for k in mk}
    for gi in inputs:
        for ti, t in enumerate((gi.home, gi.away)):
            c = info[(gi.game_id, t.team)]["stats"]
            npv = info[(gi.game_id, t.team)]["n_prev"]
            pp = info[(gi.game_id, t.team)]["pos"]
            R = res[gi.game_id]
            def act(pid, col):
                try:
                    return float(pgi.loc[(gi.game_id, t.team, pid), col])
                except KeyError:
                    return 0.0
            if c.loc[t.qb, "att"] / npv >= 15:
                sim_y = R["rec_yd"][ti].sum(1)
                rows["QB pass yds"].append((act(t.qb, "pyd"), sim_y, c.loc[t.qb, "pyd"] / npv, gi.game_id))
            rb = [p for p in c[c.car > 0].sort_values("car", ascending=False).index if pp.get(p) == "RB"]
            if rb and rb[0] in t.rush_ids and c.loc[rb[0], "car"] / npv >= 6:
                j = t.rush_ids.index(rb[0])
                rows["RB rush yds"].append((act(rb[0], "ryd"), R["ru_yd"][ti][:, j], c.loc[rb[0], "ryd"] / npv, gi.game_id))
            wr = [p for p in c[c.tgt > 0].sort_values("tgt", ascending=False).index if pp.get(p) == "WR"]
            if wr and wr[0] in t.rec_ids and c.loc[wr[0], "tgt"] / npv >= 3:
                j = t.rec_ids.index(wr[0])
                rows["WR rec yds"].append((act(wr[0], "recyd"), R["rec_yd"][ti][:, j], c.loc[wr[0], "recyd"] / npv, gi.game_id))
    out["players"] = {}
    for k, rr in rows.items():
        if not rr:
            continue
        a = np.array([x[0] for x in rr])
        sims = [x[1] for x in rr]
        mu = np.array([max(x[2], 1.0) for x in rr])
        p = np.array([pit(s, y, rng) for s, y in zip(sims, a)])
        bias_ratio = a / np.array([max(s.mean(), 1e-9) for s in sims])
        ratio = float(a.mean() / np.mean([s.mean() for s in sims]))
        bs = []
        br = np.random.default_rng(5)
        sm = np.array([s.mean() for s in sims])
        for _ in range(1000):
            kk = br.integers(len(a), size=len(a))
            bs.append(a[kk].mean() / sm[kk].mean())
        lo, hi = np.quantile(bs, [0.025, 0.975])
        thr = 0.2 * mu
        tail_a = (a <= thr).astype(float)
        tail_s = np.array([(s <= t_).mean() for s, t_ in zip(sims, thr)])
        ta, tlo, thi = boot_mean(tail_a)
        one = np.array([s[rng.integers(len(s))] for s in sims])
        ks = stats.ks_2samp(a / mu, one / mu)
        out["players"][k] = {"n": len(a), "actual_mean": float(a.mean()), "sim_mean": float(sm.mean()),
                             "mean_ratio_actual_over_sim": ratio, "ratio_ci": [float(lo), float(hi)],
                             "ratio_gate": gate(ratio, lo, hi, TOL["mean_ratio"], 1.0), "pit": pit_summary(p),
                             "tail_actual": ta, "tail_actual_ci": [tlo, thi], "tail_sim": float(tail_s.mean()),
                             "tail_gate": bool(not ((tail_s.mean() < tlo or tail_s.mean() > thi)
                                                    and abs(tail_s.mean() - ta) > TOL["tail"])),
                             "ks_pooled_ratio": {"D": float(ks.statistic), "p": float(ks.pvalue)},
                             "crps": boot_mean(np.array([crps(s[:100], y) for s, y in zip(sims, a)]))}
    # verdict
    gates = {}
    for k in ("total_points", "team_points", "margin", "plays_per_game"):
        gates[k + "_bias"] = out[k]["bias_gate"]
        gates[k + "_pit80"] = out[k]["pit"]["cov80_gate"]
    for k, v in out["drive_outcomes"].items():
        gates["drive_" + k] = v["gate"]
    for k, v in out["pass_rate_by_sd"].items():
        gates["passrate_" + k] = v["gate"]
    for k, v in out["players"].items():
        gates[k + "_mean"], gates[k + "_pit80"], gates[k + "_tail"] = v["ratio_gate"], v["pit"]["cov80_gate"], v["tail_gate"]
    out["gates"] = gates
    out["realism_pass"] = bool(all(gates.values()))
    out["failed_gates"] = [k for k, v in gates.items() if not v]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=list(STAGES))
    ap.add_argument("--sims", type=int, default=100)
    ap.add_argument("--conc", type=float, default=30.0)
    ap.add_argument("--max-games", type=int, default=None)
    ap.add_argument("--procs", type=int, default=4)
    ap.add_argument("--no-log", action="store_true")
    a = ap.parse_args(argv)
    out = run_stage(a.stage, a.sims, a.conc, a.max_games, a.procs)
    OUT.mkdir(parents=True, exist_ok=True)
    if not a.no_log:
        (OUT / f"{a.stage}.json").write_text(json.dumps(out, indent=1, default=float))
        with open(LOG, "a") as f:
            f.write(json.dumps({"stage": a.stage, "conc": a.conc, "sims": a.sims, "max_games": a.max_games,
                                "n_games": out["n_games_scored"], "realism_pass": out["realism_pass"],
                                "failed": out["failed_gates"], "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")
    print(json.dumps({k: out[k] for k in ("stage", "n_games_scored", "sim_seconds", "realism_pass", "failed_gates",
                                          "min_clock_min")}, default=float))


if __name__ == "__main__":
    main()
