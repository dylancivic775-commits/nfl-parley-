"""Nested chronological validation of the workload engine (test seasons 2024, 2025, 2026; all parameters from EARLIER seasons).

Events: for each player-game (conditional on playing; did_not_play is void) the lines L = prior season-to-date mean x
{0.2..1.4}.  All methods are scored on IDENTICAL (player-game, L) events.  The lines of one player-game share one outcome, so
they are correlated: CIs bootstrap whole game clusters and whole player clusters, never events.
Methods: season_ratio, rec84_ratio, ratio_workload (receiving yards), compound, compound_qbtail (passing yards), and the production
champion props-v1-raw-r7 (nflbet/models/props.py, read-only) run with the pinned params (champion_pinned) and with params refit on
earlier seasons only (champion_refit).  No network, no odds."""
import json, os, sys, time
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
try:
    from . import paths as P, workload as W
    from .baselines import cluster_ci
except ImportError:
    import paths as P, workload as W
    from baselines import cluster_ci
if P.ROOT not in sys.path:
    sys.path.insert(0, P.ROOT)
from nflbet.models import props as CP  # production champion, read-only

TESTS = (2024, 2025, 2026)
STATS = ["receiving_yards", "receptions", "rushing_yards", "passing_yards"]
QB_FRACS = [0.3, 0.4, 0.5]          # candidate partial-game cutoffs, selected on 2024 only
PIN = os.path.join(P.ROOT, "docs", "results", "prop_params_r6_20261123.json")
N_BOOT = 1000
HIGH = [0.75, 0.85, 0.9, 0.95, 1.0]
OUTCOME_NOTE = "Outcomes are conditional on the player having played (did_not_play is void, as with FanDuel prop settlement). Roles/availability are not modelled: a QB benched or a RB pulled mid-game is in the sample, a player who did not dress is not."


def champion_frames(F):
    """Per-player history frames for the champion (played games, all seasons, chronological)."""
    F = F.sort_values(["gsis_id", "season", "week"], kind="mergesort").copy()
    F["pidx"] = F.groupby("gsis_id").cumcount()
    F["kickoff"] = pd.to_datetime(F.gameday)
    return F, {k: g for k, g in F.groupby("gsis_id", sort=False)}


def champ_hist(frames, pid, pidx, kick):
    g = frames[pid]
    h = g.iloc[:pidx]                                   # strictly earlier games only
    h = h[h.kickoff >= kick - pd.Timedelta(days=500)]   # production history window
    return h.tail(CP.MAX_HISTORY)


def champ_quantiles(dist, qs=(0.1, 0.9)):
    out = []
    for q in qs:
        lo, hi = 0, 700
        while lo < hi:
            m = (lo + hi) // 2
            if 1.0 - dist.sf(m) >= q: hi = m
            else: lo = m + 1
        out.append(lo)
    return out


def stats_frame(F):
    S = F.rename(columns={"gsis_id": "player_id"}).copy()
    S["kickoff"] = pd.to_datetime(S.gameday); S["passing_tds"] = S.passing_tds.astype(float)
    return S


def run_test_season(F, tables, test, ud, frames, pinned, refit, qb_frac, include_tail_fracs=None):
    ev, cov = [], []
    mdl = W.WorkloadModel(tables, test, ud, qb_tail_frac=None)
    mdl_t = W.WorkloadModel(tables, test, ud, qb_tail_frac=qb_frac) if qb_frac is not None else None
    info = {"alpha": mdl.alpha, "qb_tail": None if mdl_t is None else {k: v for k, v in mdl_t.qb_tail.items() if k != "ratios"}}
    for stat in STATS:
        X = tables[stat]; oc, _, _, _, _, _, poss, floor = W.SPEC[stat]
        te = X[(X.season == test) & (X.n_prior >= W.MIN_PRIOR) & (X.pm > floor)]
        tr = X[(X.season < test) & (X.n_prior >= W.MIN_PRIOR)]
        pools = {}
        pools["season_ratio"] = (te.pm.values, (tr[tr.pm > floor][stat] / tr[tr.pm > floor].pm).values)
        ew = "ew_" + stat
        trb = tr[tr[ew] > floor]
        pools["rec84_ratio"] = (te[ew].values, (trb[stat] / trb[ew]).values)
        if stat == "receiving_yards":
            wl = lambda D: D.ew_targets * (D.cs_receiving_yards + 7.5 * 30) / (D.cs_targets + 30)
            b_te, b_tr = wl(te).values, wl(tr)
            trw = tr[b_tr > floor]
            pools["ratio_workload"] = (b_te, (trw[stat] / b_tr[b_tr > floor]).values)
        for i, x in enumerate(te.itertuples()):
            y = getattr(x, stat); Ls = W.thresholds(stat, x.pm)
            ps, qs = {}, {}
            for m, (b, r) in pools.items():
                v = b[i] * r
                if stat == "receptions": v = np.round(v)
                ps[m] = W.prob_at_least(v, Ls); qs[m] = np.quantile(v, [.1, .9], method="inverted_cdf")
            seed = [int(test), STATS.index(stat), int(x.Index)]
            s = mdl.simulate(stat, x.position, x.mu, x.eff, getattr(x, "pm_" + oc), seed=seed)
            ps["compound"] = W.prob_at_least(s, Ls); qs["compound"] = np.quantile(s, [.1, .9], method="inverted_cdf")
            if stat == "passing_yards" and mdl_t is not None:
                s2 = mdl_t.simulate(stat, x.position, x.mu, x.eff, getattr(x, "pm_" + oc), seed=seed)
                ps["compound_qbtail"] = W.prob_at_least(s2, Ls); qs["compound_qbtail"] = np.quantile(s2, [.1, .9], method="inverted_cdf")
            g = frames[x.gsis_id]
            h = champ_hist(frames, x.gsis_id, int(x.pidx), x.kickoff)
            for nm, prm in (("champion_pinned", pinned), ("champion_refit", refit)):
                d = CP.build(stat, h, x.position, prm)
                if d is None: continue
                ps[nm] = np.minimum.accumulate(np.array([d.sf(L - 0.5) for L in Ls])); qs[nm] = champ_quantiles(d)
            for j, L in enumerate(Ls):
                ev.append({"season": test, "stat": stat, "pos": x.position, "pid": x.gsis_id, "game": x.game_id, "L": L, "rel": L / x.pm, "y": int(y >= L), **{m: float(p[j]) for m, p in ps.items()}})
            cov.append({"season": test, "stat": stat, "pid": x.gsis_id, "game": x.game_id, "y": y, **{f"lo_{m}": float(q[0]) for m, q in qs.items()}, **{f"hi_{m}": float(q[1]) for m, q in qs.items()}})
        print(test, stat, len(te), flush=True)
    return ev, cov, info


def brier(p, y): return float(np.mean((p - y) ** 2))
def logloss(p, y):
    p = np.clip(p, 1e-4, 1 - 1e-4); return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def calib(p, y, edges, label_fmt="{:.2f}-{:.2f}"):
    c = pd.cut(pd.Series(p), edges, include_lowest=True)
    g = pd.DataFrame({"b": c, "p": p, "y": y}).groupby("b", observed=True).agg(n=("y", "size"), pred=("p", "mean"), obs=("y", "mean")).round(4)
    return {f"{k.left:.2f}-{k.right:.2f}": v for k, v in g.to_dict("index").items()}


def methods_in(E): return [m for m in E.columns if m in METHOD_ORDER and E[m].notna().all()]
METHOD_ORDER = ["season_ratio", "rec84_ratio", "ratio_workload", "compound", "compound_qbtail", "champion_pinned", "champion_refit"]


def paired(E, a, b):
    """Brier(b) - Brier(a) on events where both exist; negative = b better.  Game- and player-clustered 95% CIs."""
    M = E.dropna(subset=[a, b]); d = ((M[b] - M.y) ** 2 - (M[a] - M.y) ** 2).values
    o = {"n_events": int(len(M))}
    for nm, col in (("game_clustered", "game"), ("player_clustered", "pid")):
        mean, lo, hi, nc = cluster_ci(d, M[col].values, n=N_BOOT)
        o[nm] = {"diff": round(mean, 6), "ci95": [round(lo, 6), round(hi, 6)], "n_clusters": nc}
    return o


def verdict(pd_):
    g, p = pd_["game_clustered"]["ci95"], pd_["player_clustered"]["ci95"]
    if g[1] < 0 and p[1] < 0: return "better"
    if g[0] > 0 and p[0] > 0: return "worse"
    return "n.s."


def score_cell(E, C):
    methods = [m for m in METHOD_ORDER if m in E.columns and E[m].notna().any()]
    out = {"n_events": int(len(E)), "n_player_games": int(len(C)), "n_games": int(E.game.nunique()), "n_players": int(E.pid.nunique()), "methods": {}, "paired": {}}
    for m in methods:
        M = E.dropna(subset=[m]); p, y = M[m].values, M.y.values
        cm = {"n_events": int(len(M)), "brier": round(brier(p, y), 5), "logloss": round(logloss(p, y), 5), "mean_pred": round(float(p.mean()), 4), "base_rate": round(float(y.mean()), 4),
              "calibration": calib(p, y, np.linspace(0, 1, 11)), "high_prob_bands": calib(p[p >= .75], y[p >= .75], HIGH)}
        lo, hi = f"lo_{m}", f"hi_{m}"
        if lo in C.columns:
            Z = C.dropna(subset=[lo]); cm["coverage80"] = round(float(((Z.y >= Z[lo]) & (Z.y <= Z[hi])).mean()), 4); cm["coverage80_n"] = int(len(Z))
        out["methods"][m] = cm
    pairs = [("season_ratio", m) for m in methods if m != "season_ratio"]
    pairs += [("champion_pinned", "compound"), ("champion_refit", "compound")]
    if "compound_qbtail" in methods: pairs.append(("compound", "compound_qbtail"))
    for a, b in pairs:
        if a in methods and b in methods:
            r = paired(E, a, b); r["verdict"] = verdict(r); out["paired"][f"{b}_minus_{a}"] = r
    return out


def main(write=True):
    t0 = time.time()
    A = pd.read_parquet(P.PLAYER_GAMES)
    F = W.build_features(A)
    F, frames = champion_frames(F)
    tables = {s: W.stat_table(F, s) for s in STATS}
    pos_by_id = A.drop_duplicates("gsis_id").set_index("gsis_id").position
    pinned = CP.load_params(PIN)
    S = stats_frame(F)
    ud_cache = {}
    frames = {k: g for k, g in F.groupby("gsis_id", sort=False)}
    allev, allcov, info, tailsel = [], [], {}, {}
    # --- QB tail selection on 2024 only ---
    test = 2024
    ud = W.unit_dists(range(test - 4, test), pos_by_id); ud_cache[test] = ud
    X = tables["passing_yards"]; te = X[(X.season == test) & (X.n_prior >= 4) & (X.pm > 120)]
    sel = {}
    for fr in QB_FRACS:
        mdl = W.WorkloadModel({"passing_yards": X}, test, ud, qb_tail_frac=fr)
        ps, ys = [], []
        for x in te.itertuples():
            s = mdl.simulate("passing_yards", "QB", x.mu, x.eff, x.pm_attempts, seed=[test, 3, int(x.Index)])
            Ls = W.thresholds("passing_yards", x.pm); p = W.prob_at_least(s, Ls)
            ps += list(p); ys += [int(x.passing_yards >= L) for L in Ls]
        ps, ys = np.array(ps), np.array(ys); hi = ps >= .95
        sel[fr] = {"brier_2024": round(brier(ps, ys), 5), "n_ge95": int(hi.sum()), "pred_ge95": round(float(ps[hi].mean()), 4) if hi.any() else None, "obs_ge95": round(float(ys[hi].mean()), 4) if hi.any() else None}
        print("tail sel", fr, sel[fr], flush=True)
    mdl0 = W.WorkloadModel({"passing_yards": X}, test, ud, qb_tail_frac=None)
    ps, ys = [], []
    for x in te.itertuples():
        s = mdl0.simulate("passing_yards", "QB", x.mu, x.eff, x.pm_attempts, seed=[test, 3, int(x.Index)])
        Ls = W.thresholds("passing_yards", x.pm); ps += list(W.prob_at_least(s, Ls)); ys += [int(x.passing_yards >= L) for L in Ls]
    ps, ys = np.array(ps), np.array(ys); hi = ps >= .95
    sel["none"] = {"brier_2024": round(brier(ps, ys), 5), "n_ge95": int(hi.sum()), "pred_ge95": round(float(ps[hi].mean()), 4) if hi.any() else None, "obs_ge95": round(float(ys[hi].mean()), 4) if hi.any() else None}
    best = min(QB_FRACS, key=lambda f: sel[f]["brier_2024"])
    tailsel = {"candidates_2024_only": {str(k): v for k, v in sel.items()}, "selected_frac": best, "rule": "lowest 2024 passing-yards Brier among candidate cutoffs; 2025/2026 are evaluated, not used for selection"}
    print("selected tail frac", best, flush=True)
    for test in TESTS:
        if test not in ud_cache: ud_cache[test] = W.unit_dists(range(test - 4, test), pos_by_id)
        refit = CP.fit_params(S, [s for s in sorted(S.season.unique()) if s < test])
        ev, cov, inf = run_test_season(F, tables, test, ud_cache[test], frames, pinned, refit, best)
        allev += ev; allcov += cov; info[str(test)] = inf
    E, C = pd.DataFrame(allev), pd.DataFrame(allcov)
    res = {"config": {"test_seasons": list(TESTS), "n_sims": W.N_SIMS, "fracs": W.FRACS, "n_boot": N_BOOT, "note": OUTCOME_NOTE, "diff_sign": "Brier(method b) - Brier(method a) in the 'b_minus_a' key; negative = b better",
                      "champion": "nflbet/models/props.py read-only; champion_pinned = docs/results/prop_params_r6_20261123.json (trained on 2018-2025 so it has SEEN 2024 and 2025 outcomes; only 2026 is out-of-sample for it); champion_refit = props.fit_params on seasons < test only (nested). History = last 12 games within 500 days, any season, strictly earlier. P(Y>=L) = sf(L-0.5). Production role_check/injury PASS logic is not applied (it withholds a number rather than changing it)."},
           "qb_tail_selection": tailsel, "fitted": info, "cells": {}}
    for test in TESTS:
        for stat in STATS:
            e, c = E[(E.season == test) & (E.stat == stat)], C[(C.season == test) & (C.stat == stat)]
            res["cells"][f"{stat}|{test}"] = score_cell(e, c)
    for stat in STATS:
        e, c = E[E.stat == stat], C[C.stat == stat]
        res["cells"][f"{stat}|pooled_2024_2026"] = score_cell(e, c)
        e, c = E[(E.stat == stat) & (E.season >= 2025)], C[(C.stat == stat) & (C.season >= 2025)]
        res["cells"][f"{stat}|pooled_2025_2026"] = score_cell(e, c)
    monot = int(E.sort_values("L").groupby(["season", "stat", "pid", "game"]).compound.apply(lambda s: (s.diff() > 1e-12).sum()).sum())
    res["monotonicity_violations_compound"] = monot
    res["runtime_sec"] = round(time.time() - t0)
    if write:
        os.makedirs(P.RESULTS, exist_ok=True)
        json.dump(res, open(os.path.join(P.RESULTS, "workload.json"), "w"), indent=1)
        open(os.path.join(P.RESULTS, "workload.md"), "w").write(markdown(res))
        os.makedirs(P.OUT, exist_ok=True); E.to_parquet(os.path.join(P.OUT, "workload_events.parquet")); C.to_parquet(os.path.join(P.OUT, "workload_coverage.parquet"))
    return res


VERDICT = '> **VERDICT (Stage 2 review F1): No improvement over the production champion is demonstrated.** 2024 and 2025 are development data (the prototype constants were set by the coordinator on 2020-2025 data, and the pinned champion parameters were trained on 2018-2025); 2026 (partial, through week 11) is the only holdout, and there the compound engine is not significantly different from the champion in any of the four stats. The pooled 2025-26 gains below are exploratory and uncorrected for multiplicity. The gains over the season-ratio baseline are baseline gains, not champion gains (the champion is significantly better on passing yards in 2024; receptions are n.s. everywhere). The engine is NOT adopted for production on this evidence; downstream V2 code treats the compound engine and the champion as peer models.\n\n'


def markdown(res):
    L = ["# V2 Stage 2 workload engine: validation", "", VERDICT.rstrip("\n"), "", "Generated by `research/v2/validate_workload.py`. Brier diff = method minus reference (negative = better); CIs bootstrap whole game clusters and whole player clusters (lines of one player-game are correlated, never independent).", "", "**Caveat.** " + res["config"]["note"], "", "**Champion.** " + res["config"]["champion"], "", "No market prices are used anywhere: nothing here is an edge claim.", ""]
    ts = res["qb_tail_selection"]
    L += ["## QB partial-game tail (selection on 2024 only)", "", "| cutoff | Brier 2024 | n >=0.95 | pred >=0.95 | obs >=0.95 |", "|---|---|---|---|---|"]
    for k, v in ts["candidates_2024_only"].items(): L.append(f"| {k} | {v['brier_2024']} | {v['n_ge95']} | {v['pred_ge95']} | {v['obs_ge95']} |")
    L += ["", f"Selected cutoff: {ts['selected_frac']} (attempts < cutoff x prior mean attempts counts as a partial game). {ts['rule']}.", f"Monotonicity violations (compound, p increasing in L within a player-game): {res['monotonicity_violations_compound']}.", ""]
    for key, c in res["cells"].items():
        L += [f"## {key}", "", f"events {c['n_events']} / player-games {c['n_player_games']} / games {c['n_games']} / players {c['n_players']}", "",
              "| method | Brier | log loss | mean pred | base rate | 80% cov | calib 0.75-0.85 | 0.85-0.90 | 0.90-0.95 | 0.95-1.0 |", "|---|---|---|---|---|---|---|---|---|---|"]
        for m, v in c["methods"].items():
            hb = v["high_prob_bands"]
            f = lambda k: (f"{hb[k]['pred']:.3f}/{hb[k]['obs']:.3f} (n={hb[k]['n']})" if k in hb else "-")
            L.append(f"| {m} | {v['brier']} | {v['logloss']} | {v['mean_pred']} | {v['base_rate']} | {v.get('coverage80', '-')} | {f('0.75-0.85')} | {f('0.85-0.90')} | {f('0.90-0.95')} | {f('0.95-1.00')} |")
        L += ["", "| paired (b minus a) | events | diff | game CI | player CI | reading |", "|---|---|---|---|---|---|"]
        for k, v in c["paired"].items():
            L.append(f"| {k} | {v['n_events']} | {v['game_clustered']['diff']} | {v['game_clustered']['ci95']} | {v['player_clustered']['ci95']} | {v['verdict']} |")
        L.append("")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
