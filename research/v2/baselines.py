"""Nested walk-forward baseline comparison on the CORRECTED player-game table (zero-stat games included in baselines and
outcomes).  Reproduces the coordinator's scratch nested.py/nested_report.py without the opponent-adjustment K sweep.

For each test season (2024, 2025, 2026) the analog pool = rows of EARLIER seasons only.  For a test row with prior-only
baseline b_m the predicted P(stat >= L) = sum_i w_i * 1[b_m * r_i >= L] where r_i are the pool's outcome/baseline ratios and
w_i are game-script analog weights (Gaussian kernel on spread/total, tilted to the market's implied team scores, favourite
and underdog pools separate).  'rec84_noscript' uses uniform weights.  Lines L are five multiples of the season-average
baseline (0.6..1.4); all methods are scored on the same (row, line) events.  Events are NOT independent (five lines per
player-game share one outcome): confidence intervals therefore bootstrap whole clusters (game or player), never events."""
import json, os
import numpy as np
import pandas as pd

try:
    from . import paths as P, features as F
    from .tam import tam_weights
except ImportError:
    import paths as P, features as F
    from tam import tam_weights

TEST_SEASONS = (2024, 2025, 2026)
METHODS_ALL = ["season", "rec84", "rec70", "last3", "workload", "rec84_noscript"]
HS, HT = 2.5, 5.0  # kernel bandwidths used in the scratch prototype (fixed before this analysis; not tuned here)
N_BOOT = 1000


CAVEAT = ('Outcomes are conditional on the player having played. That matches FanDuel prop settlement, where props on a player who does not play are void, so it is the correct target for prop pricing. However, role rank is computed among players who played that week (a same-week availability look-ahead in pool construction), so this is not a fully pregame-available evaluation. did_not_play rows are never scored (void).')


def load_game_market():
    g = pd.read_csv(os.path.join(P.RAW, "games.csv"), low_memory=False)
    d = g[g.home_score.notna() & g.spread_line.notna() & g.total_line.notna()].copy()
    fh = d.spread_line >= 0
    d["S"] = d.spread_line.abs(); d["T"] = d.total_line
    d["fav"] = np.where(fh, d.home_score, d.away_score).astype(int)
    d["dog"] = np.where(fh, d.away_score, d.home_score).astype(int)
    d["fav_team"] = np.where(fh, d.home_team, d.away_team)
    return d[["game_id", "season", "S", "T", "fav", "dog", "fav_team"]]


def make_events(pool):
    gm = load_game_market()
    pool = pool.merge(gm, on=["game_id", "season"], how="inner")
    pool["is_fav"] = pool.team == pool.fav_team
    cache, rows = {}, []
    for test in TEST_SEASONS:
        for role, (pos, key, rk, stats) in F.ROLES.items():
            for stat in stats:
                ms = F.METHODS + (["workload"] if stat == "receiving_yards" else [])
                rc = [f"r_{m}_{stat}" for m in ms]; bc = [f"b_{m}_{stat}" for m in ms]
                tr = pool[(pool.role == role) & (pool.season < test)].dropna(subset=rc)
                te = pool[(pool.role == role) & (pool.season == test)].dropna(subset=bc)
                te = te[te[f"b_season_{stat}"] > F.FLOOR[stat]]
                for fav in (True, False):
                    sub = tr[tr.is_fav == fav]; T_ = te[te.is_fav == fav]
                    if len(sub) == 0:
                        continue
                    for x in T_.itertuples():
                        k = (test, role, stat, fav, round(x.S * 2) / 2, round(x.T * 2) / 2)
                        if k not in cache:
                            cache[k] = tam_weights(sub.S.values, sub["T"].values, sub.fav.values, sub.dog.values, k[4], k[5], HS, HT)
                        w = cache[k]
                        y = getattr(x, stat); sb = getattr(x, f"b_season_{stat}")
                        Ls = sorted({max(1, round(sb * f)) for f in (0.6, 0.8, 1.0, 1.2, 1.4)}) if stat == "receptions" else [round(sb * f / 5) * 5 or 5 for f in (0.6, 0.8, 1.0, 1.2, 1.4)]
                        for m in ms:
                            r = sub[f"r_{m}_{stat}"].values; b = getattr(x, f"b_{m}_{stat}")
                            v = b * r; v = np.round(v) if stat == "receptions" else v
                            for L in Ls:
                                rows.append((test, role, stat, m, L, float((w * (v >= L)).sum()), int(y >= L), x.game_id, x.gsis_id, fav))
                            if m == "rec84":
                                for L in Ls:
                                    rows.append((test, role, stat, "rec84_noscript", L, float((v >= L).mean()), int(y >= L), x.game_id, x.gsis_id, fav))
    return pd.DataFrame(rows, columns=["season", "role", "stat", "m", "L", "p", "y", "game", "player", "fav"])


def brier(X): return float(np.mean((X.p - X.y) ** 2))
def logloss(X):
    p = np.clip(X.p.values, 1e-4, 1 - 1e-4); y = X.y.values
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def cluster_ci(d, clusters, n=N_BOOT, seed=1):
    """Cluster bootstrap of mean(d): resample whole clusters, ratio-of-sums estimator. Returns (mean, lo, hi, n_clusters)."""
    g = pd.DataFrame({"d": d, "c": clusters}).groupby("c").d.agg(["sum", "count"])
    s, c = g["sum"].values, g["count"].values
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(s), size=(n, len(s)))
    bs = s[idx].sum(1) / c[idx].sum(1)
    return float(s.sum() / c.sum()), float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5)), int(len(s))


KEY = ["season", "role", "stat", "L", "game", "player", "fav"]


def paired_diff(O, m, ref="season"):
    A = O[O.m == ref]; B = O[O.m == m]
    M = A.merge(B, on=KEY, suffixes=("_a", "_b"))
    d = (M.p_b - M.y_b) ** 2 - (M.p_a - M.y_a) ** 2
    out = {"n_events": int(len(M))}
    for nm, col in (("game_clustered", "game"), ("player_clustered", "player")):
        mean, lo, hi, nc = cluster_ci(d.values, M[col].values)
        out[nm] = {"diff": round(mean, 6), "ci95": [round(lo, 6), round(hi, 6)], "n_clusters": nc}
    return out


def summarize(X):
    return {"n_events": int(len(X)), "n_games": int(X.game.nunique()), "n_players": int(X.player.nunique()),
            "brier": round(brier(X), 5), "logloss": round(logloss(X), 5), "mean_pred": round(float(X.p.mean()), 4), "base_rate": round(float(X.y.mean()), 4)}


def calibration(X):
    X = X.assign(bin=pd.cut(X.p, [-0.001, .1, .2, .3, .4, .5, .6, .7, .8, .9, 1.0]))
    g = X.groupby("bin", observed=True).agg(n=("y", "size"), pred=("p", "mean"), obs=("y", "mean")).round(4)
    return {str(k): v for k, v in g.to_dict("index").items()}


def report(O):
    res = {"config": {"caveat": CAVEAT, "test_seasons": list(TEST_SEASONS), "bandwidths": [HS, HT], "n_boot": N_BOOT, "diff_sign": "method minus season Brier; negative = better than season average"}, "per_season": {}, "pooled": {}}
    main_methods = ["season", "rec84", "rec70", "last3", "rec84_noscript"]
    scopes = {str(s): O[O.season == s] for s in TEST_SEASONS}
    scopes["pooled_2024_2026"] = O
    for name, X in scopes.items():
        ent = {"all_role_stats": {}, "receiving_yards_only": {}}
        for m in main_methods:
            Y = X[X.m == m]
            ent["all_role_stats"][m] = {**summarize(Y), "diff_vs_season": (paired_diff(X, m) if m != "season" else None)}
        R = X[X.stat == "receiving_yards"]
        for m in ["season", "rec84", "rec70", "last3", "workload", "rec84_noscript"]:
            Y = R[R.m == m]
            ent["receiving_yards_only"][m] = {**summarize(Y), "diff_vs_season": (paired_diff(R, m) if m != "season" else None)}
        ent["calibration"] = {m: calibration(X[(X.m == m) & ((X.stat != "x"))]) for m in ("season", "rec84", "rec84_noscript")}
        ent["calibration"]["workload_receiving_yards"] = calibration(R[R.m == "workload"])
        res["pooled" if name.startswith("pooled") else "per_season"][name] = ent
    return res


def markdown(res):
    L = ["# V2 baselines (corrected dataset, nested walk-forward)", "",
         "Generated by `research/v2/baselines.py`. Diff = method Brier minus season-average Brier (negative = better). 95% CIs bootstrap whole clusters (game, then player).",
         "**Caveat.** " + CAVEAT, "",
         "Events are five correlated thresholds per player-game, so the cluster count, not the event count, drives uncertainty.", ""]
    for name, ent in {**res["per_season"], **res["pooled"]}.items():
        L += [f"## {name}", "", "All role-stats (QB pass yds; RB rush yds/rec/rec yds; WR1/WR2/TE1 rec yds/rec)", "",
              "| method | events | games | players | Brier | log loss | diff vs season | game CI | player CI |", "|---|---|---|---|---|---|---|---|---|"]
        for m, v in ent["all_role_stats"].items():
            d = v["diff_vs_season"]
            L.append(f"| {m} | {v['n_events']} | {v['n_games']} | {v['n_players']} | {v['brier']} | {v['logloss']} | " + (f"{d['game_clustered']['diff']} | {d['game_clustered']['ci95']} | {d['player_clustered']['ci95']} |" if d else "- | - | - |"))
        L += ["", "Receiving yards only (includes workload method)", "", "| method | events | Brier | log loss | diff vs season | game CI | player CI |", "|---|---|---|---|---|---|---|"]
        for m, v in ent["receiving_yards_only"].items():
            d = v["diff_vs_season"]
            L.append(f"| {m} | {v['n_events']} | {v['brier']} | {v['logloss']} | " + (f"{d['game_clustered']['diff']} | {d['game_clustered']['ci95']} | {d['player_clustered']['ci95']} |" if d else "- | - | - |"))
        L.append("")
    rs = res.get("roster_role_sensitivity")
    if rs:
        sc = rs["slot_changes"]
        L += ["## Sensitivity: roster-based role assignment", "", rs["description"] + ".", "",
              "Role slots (season, week, team, role) whose holder changes vs the played-only ranking: " + ", ".join(f"{k}: {v['changed']}/{v['slots']} (roster holder did not play: {v['roster_holder_did_not_play']})" for k, v in sc.items()) + ".", "",
              "| scope | method | Brier (roster roles) | diff vs season | game CI |", "|---|---|---|---|---|"]
        for name in ("pooled_2024_2026", "2024", "2025", "2026"):
            for m, v in rs["scores"][name]["all_role_stats"].items():
                d = v["diff_vs_season"]
                L.append(f"| {name} all role-stats | {m} | {v['brier']} | " + (f"{d['game_clustered']['diff']} | {d['game_clustered']['ci95']} |" if d else "- | - |"))
        for m, v in rs["scores"]["pooled_2024_2026"]["receiving_yards_only"].items():
            d = v["diff_vs_season"]
            L.append(f"| pooled receiving yards | {m} | {v['brier']} | " + (f"{d['game_clustered']['diff']} | {d['game_clustered']['ci95']} |" if d else "- | - |"))
        L.append("")
    L += ["Calibration bins are in `baselines.json`. No method is claimed to improve on the season average unless both the game-clustered and player-clustered CIs exclude zero in the held-out seasons; see `docs/v2/DATA_COVERAGE.md` and the handoff for the reading."]
    return "\n".join(L) + "\n"


def compact(res):
    """Keep only the headline numbers for the sensitivity block."""
    out = {}
    for name, ent in {**res["per_season"], **res["pooled"]}.items():
        out[name] = {sc: {m: {"brier": v["brier"], "logloss": v["logloss"], "n_events": v["n_events"],
                              "diff_vs_season": v["diff_vs_season"]} for m, v in ent[sc].items()} for sc in ("all_role_stats", "receiving_yards_only")}
    return out


def run(A, write=True):
    pool = F.build_pool(A)
    O = make_events(pool)
    res = report(O)
    res["n_pool_rows"] = int(len(pool))
    # sensitivity: roles assigned from the full roster (incl. did_not_play rows) by prior cumulative workload
    pool2 = F.build_pool(A, roster_rank=True)
    O2 = make_events(pool2)
    res["roster_role_sensitivity"] = {"description": "roles ranked among ALL listed rows for the team-week (did_not_play/unknown contribute 0 prior workload); only holders who played are scored (void otherwise)",
                                      "slot_changes": F.role_slot_changes(A), "n_pool_rows": int(len(pool2)), "scores": compact(report(O2))}
    if write:
        os.makedirs(P.RESULTS, exist_ok=True)
        with open(os.path.join(P.RESULTS, "baselines.json"), "w") as f:
            json.dump(res, f, indent=1)
        with open(os.path.join(P.RESULTS, "baselines.md"), "w") as f:
            f.write(markdown(res))
    return res, O
