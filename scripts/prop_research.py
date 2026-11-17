"""Prop-model research on saved data only (0 MoneyLine credits, no pulls, no posts).

Usage: python scripts/prop_research.py [LEDGER.sqlite]     -> docs/results/prop_research.md / .json

Two evaluation sets:
  REAL   every priced week-10 closing line (MoneyLine consensus no-vig) graded from nflverse. The only weeks with
         real market prices in saved data. Model vs market log loss here is the test that matters.
  PSEUDO model-only walk-forward on 2025 + 2026 weeks 1-10: each player-game is predicted from games public
         before kickoff, at a pseudo-line = the player's trailing 8-game median rounded to x.5 (as in
         backtest_props). No market, so it measures calibration and model-vs-model changes only.
         Played-but-no-stat games (snap counts > 0, no stat row) are graded as 0.
Splits: corrections are FIT on PSEUDO 2025 + 2026 weeks 1-6 and TESTED on PSEUDO 2026 weeks 7-10 and on REAL week 10.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nflbet.data.nflverse import load_games, load_player_stats, zero_rows  # noqa: E402
from nflbet.decision.engine import norm_name                              # noqa: E402
from nflbet.evaluation import metrics as M                                # noqa: E402
from nflbet.models import props as P                                      # noqa: E402

RAW = ROOT / "data" / "raw"
MARKETS = {"player_receptions": "receptions", "player_reception_yds": "receiving_yards",
           "player_rush_yds": "rushing_yards"}
ALL_REAL = {**MARKETS, "player_pass_yds": "passing_yards", "player_pass_tds": "passing_tds"}
FIT_WEEK_2026 = 6


def ll(p, y):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    y = np.asarray(y, float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def logit(p):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def sig(x):
    return 1 / (1 + np.exp(-x))


# ------------------------------------------------------------------------------------------------ data --

def load():
    games = load_games(RAW / "games.csv")
    stats = load_player_stats([RAW / f"stats_player_week_{s}.csv" for s in range(2018, 2027)], games)
    snaps = pd.concat([pd.read_csv(RAW / f"snap_counts_{s}.csv", low_memory=False) for s in (2024, 2025, 2026)])
    return games, stats, snaps


# ------------------------------------------------------------------------------------------ pseudo set --

def pseudo(stats, aug, params_by_season, seasons=(2025, 2026)):
    by_cur = {pid: g.sort_values("kickoff") for pid, g in stats[stats["season"] >= 2024].groupby("player_id")}
    by_aug = {pid: g.sort_values("kickoff") for pid, g in aug[aug["season"] >= 2024].groupby("player_id")}
    rows = []
    tgt = aug[aug["season"].isin(seasons) & aug["position"].isin(["WR", "TE", "RB"])]
    for r in tgt.itertuples():
        hc_all, hz_all = by_cur.get(r.player_id), by_aug.get(r.player_id)
        if hc_all is None:
            continue
        as_of = r.kickoff - pd.Timedelta(hours=1)
        hc, hz = P.history(hc_all, as_of), P.history(hz_all, as_of)
        if len(hc) < 4:
            continue
        params = params_by_season[r.season]
        for om, mk in MARKETS.items():
            opp, stat = P.SPEC[mk][0], P.SPEC[mk][1]
            if r.position not in P.SPEC[mk][3] or (mk == "rushing_yards" and r.position != "RB"):
                continue
            if hc[opp].tail(4).mean() < P.MIN_OPP[opp]:
                continue
            dc, dz = P.build(mk, hc, r.position, params), P.build(mk, hz, r.position, params)
            if dc is None or dz is None:
                continue
            line = float(np.floor(hc[stat].tail(8).median()) + 0.5)
            val = float(getattr(r, stat))
            rows.append({"set": "pseudo", "season": r.season, "week": r.week, "game_id": r.game_id,
                         "market": om, "player": r.player_display_name, "position": r.position, "point": line,
                         "actual": val, "y": float(val > line), "zero": float(val <= 0),
                         "p_cur": dc.sf(line), "p_z": dz.sf(line),
                         "p0_cur": 1 - dc.sf(0.5 if P.SPEC[mk][2] == "gamma" else 0),
                         "p0_z": 1 - dz.sf(0.5 if P.SPEC[mk][2] == "gamma" else 0)})
    return pd.DataFrame(rows)


# -------------------------------------------------------------------------------------------- real set --

def real(ledger, games, stats, aug, snaps, params):
    closes = pd.read_sql_query("SELECT * FROM closing_lines", sqlite3.connect(ledger))
    over = closes[closes["market"].isin(ALL_REAL) & (closes["outcome"] == "Over") & closes["fair_prob"].notna()]
    gidx = games.set_index("game_id")
    cur = stats.assign(nm=stats["player_display_name"].map(norm_name))
    au = aug.assign(nm=aug["player_display_name"].map(norm_name))
    by_cur = {k: g.sort_values("kickoff") for k, g in cur.groupby("nm")}
    by_aug = {k: g.sort_values("kickoff") for k, g in au.groupby("nm")}
    sn = snaps[snaps["offense_snaps"].fillna(0) > 0]
    snap_idx = set(zip(sn["player"].map(norm_name), sn["team"], sn["season"], sn["week"]))
    cache, rows = {}, []
    for r in over.itertuples():
        if r.game_id not in gidx.index:
            continue
        g = gidx.loc[r.game_id]
        nm = norm_name(r.player)
        hc_all, hz_all = by_cur.get(nm), by_aug.get(nm)
        if hc_all is None:
            continue
        hc_all = hc_all[hc_all["team"].isin([g.home_team, g.away_team])]
        hz_all = hz_all[hz_all["team"].isin([g.home_team, g.away_team])]
        if hc_all.empty:
            continue
        mk = ALL_REAL[r.market]
        as_of = g.kickoff - pd.Timedelta(minutes=1)
        key = (nm, mk, r.game_id)
        if key not in cache:
            hc, hz = P.history(hc_all, as_of), P.history(hz_all, as_of)
            pos = hc_all.iloc[-1]["position"]
            ok = len(hc) >= 4
            cache[key] = (P.build(mk, hc, pos, params) if ok else None, P.build(mk, hz, pos, params) if ok else None)
        dc, dz = cache[key]
        if dc is None or dz is None:
            continue
        stat = P.SPEC[mk][1]
        yr = hc_all[hc_all["game_id"] == r.game_id]
        team = hc_all.iloc[-1]["team"]
        if len(yr):
            val = float(yr.iloc[0][stat])
        elif (nm, team, g.season, g.week) in snap_idx:
            val = 0.0
        else:
            continue
        pt = float(r.point)
        if abs(val - pt) < 1e-9:
            continue
        def p_over(d):
            pw, pp = d.prob("over", pt)
            return pw / max(1 - pp, 1e-9)
        rows.append({"set": "real", "season": g.season, "week": g.week, "game_id": r.game_id,
                     "kickoff": g.kickoff, "market": r.market, "alternate": int(r.alternate), "player": r.player,
                     "point": pt, "actual": val, "y": float(val > pt), "zero": float(val <= 0),
                     "p_market": float(r.fair_prob), "p_cur": p_over(dc), "p_z": p_over(dz),
                     "p0_cur": 1 - dc.sf(0.5 if P.SPEC[mk][2] == "gamma" else 0),
                     "p0_z": 1 - dz.sf(0.5 if P.SPEC[mk][2] == "gamma" else 0)})
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------------------- corrections --

def apply_zi(p, pi, point):
    """Zero inflation: extra mass pi at 0 -> P(over a positive line) shrinks by (1 - pi)."""
    return np.where(np.asarray(point) > 0, (1 - pi) * np.asarray(p), np.asarray(p))


def fit_grid(fn, grid, d):
    best = min(grid, key=lambda v: ll(fn(d, v), d["y"]).mean())
    return float(best)


def calib(df, pcol, label):
    """Favored-side buckets 50-55, 55-60, ...: predicted vs actual hit rate, by market and side."""
    d = df.copy()
    d["side"] = np.where(d[pcol] >= 0.5, "over", "under")
    d["p_side"] = np.where(d["side"] == "over", d[pcol], 1 - d[pcol])
    d["hit"] = np.where(d["side"] == "over", d["y"], 1 - d["y"])
    d["bucket"] = pd.cut(d["p_side"], [0.5, .55, .6, .65, .7, .75, .8, 1.0001], right=False,
                         labels=["50-55", "55-60", "60-65", "65-70", "70-75", "75-80", "80+"])
    out = []
    for (mk, side, b), x in d.groupby(["market", "side", "bucket"], observed=True):
        n = len(x)
        if n < 15:
            continue
        pred, act = float(x["p_side"].mean()), float(x["hit"].mean())
        se = float(np.sqrt(max(act * (1 - act), 1e-4) / n))
        out.append({"set": label, "market": mk, "side": side, "bucket": str(b), "n": n, "predicted": pred,
                    "actual": act, "gap": pred - act, "se": se, "overconfident": bool(pred - act > 2 * se)})
    return out


def score(d, col, base="p_market"):
    a, b = ll(d[col], d["y"]), ll(d[base], d["y"])
    ci = M.cluster_bootstrap_diff(a, b, d["game_id"], reps=4000)
    return {"n": int(len(d)), "games": int(d["game_id"].nunique()), "ll": float(a.mean()), "ll_base": float(b.mean()),
            "diff": ci["mean"], "lo": ci["lo"], "hi": ci["hi"]}


def _t(rows, cols, fmt=None):
    fmt = fmt or {}
    L = ["| " + " | ".join(c for c, _ in cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        L.append("| " + " | ".join(fmt.get(k, "{}").format(r.get(k)) if r.get(k) is not None else "" for _, k in cols) + " |")
    return "\n".join(L)


def markdown(R):
    f3, f4, pc = "{:.3f}", "{:+.4f}", "{:.0%}"
    L = ["# Prop model research (saved data, 0 credits)", "",
         f"Real lines: {R['real_rows']} priced week-10 closing lines (12 games). Pseudo-lines: {R['pseudo_rows']} "
         f"model-only predictions, 2025 + 2026 weeks 1-10, with {R['zero_rows_added']} played-but-no-stat games "
         "graded as 0. Corrections are fit on pseudo 2025 + 2026 wk 1-6 and tested on pseudo 2026 wk 7-10 and real "
         "week 10. Log loss: lower is better. CIs are 95% game-clustered bootstraps.", "",
         "**No change beats the market.** Every variant's log loss on real week-10 lines is above the market's.", ""]
    L += ["## 1. Calibration (model's favoured side)", "", "`gap` = predicted - actual; **over** = overconfident by more than 2 SE.", ""]
    for setname in ("real wk10", "pseudo 2026 wk1-10"):
        L += [f"### {setname}", "", _t([c for c in R["calibration"] if c["set"] == setname],
              [("market", "market"), ("side", "side"), ("predicted %", "bucket"), ("n", "n"), ("predicted", "predicted"),
               ("actual", "actual"), ("gap", "gap"), ("overconfident", "overconfident")],
              {"predicted": f3, "actual": f3, "gap": "{:+.3f}"}), ""]
    L += ["## 2. Zero-catch games", "", _t(R["zeros"], [("set", "set"), ("market", "market"), ("n", "n"),
          ("actual zero rate", "actual_zero_rate"), ("model P(0) now", "model_p0_cur"),
          ("model P(0) zero-fill", "model_p0_zero_fill"), ("under hits", "unders_that_hit"),
          ("under hits at 0", "share_of_under_hits_at_zero")],
          {"actual_zero_rate": f3, "model_p0_cur": f3, "model_p0_zero_fill": f3, "share_of_under_hits_at_zero": pc}), "",
          f"Zero-inflation mass fitted on the fit weeks: {R['zero_inflation_pi_fit']}.", ""]
    L += ["## 3. Over-bias", "", _t(R["over_bias"], [("set", "set"), ("market", "market"), ("n", "n"),
          ("mean model P(over)", "mean_p_over_model"), ("market P(over)", "mean_p_over_market"),
          ("actual over rate", "actual_over_rate"), ("over-bias (pts)", "over_bias_pts")],
          {"mean_p_over_model": f3, "mean_p_over_market": f3, "actual_over_rate": f3, "over_bias_pts": "{:+.1f}"}), "",
          f"Logit shift fitted on the fit weeks: {R['logit_shift_fit']} (with zero-fill: {R['logit_shift_fit_zero_fill']}).", ""]
    L += ["## Proposals on held-out data", "", "`vs current` = variant - current model; `vs market` = variant - market (real lines only).", "",
          _t(R["proposals"], [("held-out set", "set"), ("market", "market"), ("variant", "variant"), ("n", "n"),
             ("games", "games"), ("LL", "ll"), ("LL current", "ll_current"), ("vs current", "diff"), ("lo", "lo"),
             ("hi", "hi"), ("LL market", "ll_market"), ("vs market", "vs_market_diff"), ("lo ", "vs_market_lo"),
             ("hi ", "vs_market_hi")],
             {"ll": "{:.4f}", "ll_current": "{:.4f}", "diff": f4, "lo": f4, "hi": f4, "ll_market": "{:.4f}",
              "vs_market_diff": f4, "vs_market_lo": f4, "vs_market_hi": f4}), ""]
    L += ["## 4. Blend weight (real week 10 only: no market lines exist for weeks 1-8)", "",
          "final = (1 - w) x market + w x model. `p_best` = zero-fill + over-bias shift.", "",
          _t(R["blend"], [("model", "model"), ("split", "split"), ("weight", "weight"), ("n test", "n_test"),
             ("games", "games_test"), ("LL test", "ll_test")], {"ll_test": "{:.4f}"}), ""]
    return "\n".join(L) + "\n"


def main():
    ledger = sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "data" / "nflbet.sqlite")
    games, stats, snaps = load()
    z = zero_rows(stats, snaps, games)
    aug = pd.concat([stats, z], ignore_index=True).sort_values(["kickoff", "player_id"]).reset_index(drop=True)
    seasons = sorted(stats["season"].unique())
    params = {s: P.fit_params(stats, [x for x in seasons if x < s]) for s in (2025, 2026)}
    ps = pseudo(stats, aug, params)
    rl = real(ledger, games, stats, aug, snaps, params[2026])
    R = {"zero_rows_added": int(len(z)), "pseudo_rows": int(len(ps)), "real_rows": int(len(rl))}

    fit = ps[(ps["season"] == 2025) | (ps["week"] <= FIT_WEEK_2026)]
    test = ps[(ps["season"] == 2026) & (ps["week"] > FIT_WEEK_2026)]
    r3 = rl[rl["market"].isin(MARKETS)]

    # 1) calibration ------------------------------------------------------------------------------------
    R["calibration"] = calib(rl, "p_cur", "real wk10") + calib(ps[ps["season"] == 2026], "p_cur", "pseudo 2026 wk1-10")

    # 2) zeros ---------------------------------------------------------------------------------------------
    zz = []
    for name, d in (("pseudo 2026 wk1-10", ps[ps["season"] == 2026]), ("real wk10", r3)):
        for mk in ("player_receptions", "player_reception_yds"):
            x = d[d["market"] == mk]
            if not len(x):
                continue
            u = x[x["y"] == 0]
            zz.append({"set": name, "market": mk, "n": int(len(x)), "actual_zero_rate": float(x["zero"].mean()),
                       "model_p0_cur": float(x["p0_cur"].mean()), "model_p0_zero_fill": float(x["p0_z"].mean()),
                       "unders_that_hit": int(len(u)), "share_of_under_hits_at_zero": float(u["zero"].mean()) if len(u) else None})
    R["zeros"] = zz
    grid_pi = np.round(np.arange(0, 0.31, 0.01), 2)
    pis = {}
    for mk in ("player_receptions", "player_reception_yds"):
        f = fit[fit["market"] == mk]
        pis[mk] = fit_grid(lambda d, v: apply_zi(d["p_cur"], v, d["point"]), grid_pi, f)
    R["zero_inflation_pi_fit"] = pis

    # 3) over-bias -----------------------------------------------------------------------------------------
    ob = []
    for name, d in (("pseudo fit (2025 + 2026 wk1-6)", fit), ("pseudo test (2026 wk7-10)", test), ("real wk10", r3)):
        for mk, x in d.groupby("market"):
            row = {"set": name, "market": mk, "n": int(len(x)), "mean_p_over_model": float(x["p_cur"].mean()),
                   "actual_over_rate": float(x["y"].mean())}
            row["over_bias_pts"] = 100 * (row["mean_p_over_model"] - row["actual_over_rate"])
            if "p_market" in x:
                row["mean_p_over_market"] = float(x["p_market"].mean())
            ob.append(row)
    R["over_bias"] = ob
    grid_b = np.round(np.arange(-1.0, 1.01, 0.02), 2)
    shifts = {mk: fit_grid(lambda d, v: sig(logit(d["p_cur"]) + v), grid_b, fit[fit["market"] == mk]) for mk in MARKETS}
    shifts_z = {mk: fit_grid(lambda d, v: sig(logit(d["p_z"]) + v), grid_b, fit[fit["market"] == mk]) for mk in MARKETS}
    R["logit_shift_fit"], R["logit_shift_fit_zero_fill"] = shifts, shifts_z

    def variants(d):
        out = {"current": d["p_cur"], "zero-fill history": d["p_z"]}
        out["zero inflation"] = pd.Series(apply_zi(d["p_cur"], d["market"].map(pis).fillna(0.0), d["point"]), index=d.index)
        out["over-bias shift"] = pd.Series(sig(logit(d["p_cur"]) + d["market"].map(shifts).fillna(0.0)), index=d.index)
        out["zero-fill + shift"] = pd.Series(sig(logit(d["p_z"]) + d["market"].map(shifts_z).fillna(0.0)), index=d.index)
        return out

    props = []
    for name, d in (("pseudo test (2026 wk7-10)", test), ("real wk10", r3)):
        vs = variants(d)
        for mk in list(MARKETS) + ["all 3 markets"]:
            idx = d.index if mk == "all 3 markets" else d.index[d["market"] == mk]
            if not len(idx):
                continue
            x = d.loc[idx].copy()
            for vname, p in vs.items():
                x["p"] = p.loc[idx]
                row = {"set": name, "market": mk, "variant": vname, **score(x, "p", "p_cur")}
                row["ll_current"] = row.pop("ll_base")
                if "p_market" in x:
                    row["ll_market"] = float(ll(x["p_market"], x["y"]).mean())
                    m = score(x, "p", "p_market")
                    row["vs_market_diff"], row["vs_market_lo"], row["vs_market_hi"] = m["diff"], m["lo"], m["hi"]
                props.append(row)
    R["proposals"] = props

    # 4) blend weight on real week 10 (no market lines exist for weeks 1-8) --------------------------------
    grid_w = np.round(np.arange(0, 1.001, 0.05), 2)
    bl = []
    vr = variants(r3)
    r3 = r3.assign(p_best=vr["zero-fill + shift"])
    cut = pd.Timestamp("2026-11-15T20:00:00Z")      # early Sunday + London games vs late Sunday + SNF
    for col in ("p_cur", "p_best"):
        blend = lambda d, w, c=col: (1 - w) * d["p_market"] + w * d[c]
        early, late = r3[r3["kickoff"] < cut], r3[r3["kickoff"] >= cut]
        w_fit = fit_grid(blend, grid_w, early)
        for w, tag in ((0.0, "market only"), (0.5, "current 50/50"), (w_fit, f"fitted on early games (w={w_fit:.2f})"),
                       (1.0, "model only")):
            bl.append({"model": col, "split": "fit early Sunday, test late Sunday + SNF", "weight": tag,
                       "n_test": int(len(late)), "games_test": int(late["game_id"].nunique()),
                       "ll_test": float(ll(blend(late, w), late["y"]).mean())})
        # leave-one-game-out: fit w on the other 11 games, score the held-out game
        lo = []
        for gid in r3["game_id"].unique():
            tr, te = r3[r3["game_id"] != gid], r3[r3["game_id"] == gid]
            w = fit_grid(blend, grid_w, tr)
            lo.append(pd.DataFrame({"ll": ll(blend(te, w), te["y"]), "w": w}))
        lo = pd.concat(lo)
        bl.append({"model": col, "split": "leave-one-game-out (12 folds)", "weight": f"refit per fold (mean w={lo['w'].mean():.2f})",
                   "n_test": int(len(lo)), "games_test": int(r3["game_id"].nunique()), "ll_test": float(lo["ll"].mean())})
        for w, tag in ((0.0, "market only"), (0.5, "current 50/50")):
            bl.append({"model": col, "split": "leave-one-game-out (12 folds)", "weight": tag, "n_test": int(len(r3)),
                       "games_test": int(r3["game_id"].nunique()), "ll_test": float(ll(blend(r3, w), r3["y"]).mean())})
    R["blend"] = bl

    out = ROOT / "docs" / "results"
    (out / "prop_research.json").write_text(json.dumps(R, indent=2, default=float))
    (out / "prop_research.md").write_text(markdown(R))
    ps.to_csv(ROOT / "reports" / "prop_research_pseudo.csv", index=False)
    rl.to_csv(ROOT / "reports" / "prop_research_real.csv", index=False)
    print(json.dumps({k: v for k, v in R.items() if k in ("zero_rows_added", "pseudo_rows", "real_rows",
                                                          "zero_inflation_pi_fit", "logit_shift_fit",
                                                          "logit_shift_fit_zero_fill")}, indent=1))


if __name__ == "__main__":
    main()
