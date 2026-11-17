"""E-005: temperature scaling of prop probabilities (0 credits; saved data only).

Reads reports/prop_research_{pseudo,real}.csv (regenerate with scripts/prop_research.py if missing).
Never touches the FINAL HOLDOUT (games after 2026-11-17T00:00Z): real rows are filtered to before that.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from nflbet.evaluation import metrics as M  # noqa: E402

HOLDOUT_START = pd.Timestamp("2026-11-17T00:00:00Z")
MKTS = ["player_receptions", "player_reception_yds", "player_rush_yds"]
A = np.round(np.arange(0.20, 1.2001, 0.02), 2)
B = np.round(np.arange(-0.5, 0.5001, 0.05), 2)


def ll(p, y):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6); y = np.asarray(y, float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def lg(p):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6); return np.log(p / (1 - p))


def sg(x):
    return 1 / (1 + np.exp(-x))


def fit_a(d):
    return float(min(A, key=lambda a: ll(sg(a * lg(d.p_cur)), d.y).mean()))


def fit_ab(d):
    return min(((a, b) for a in A for b in B), key=lambda ab: ll(sg(ab[0] * lg(d.p_cur) + ab[1]), d.y).mean())


def cmp(d, p, base):
    a, b = ll(p, d.y), ll(d[base], d.y)
    ci = M.cluster_bootstrap_diff(a, b, d.game_id, reps=4000)
    return {"n": int(len(d)), "games": int(d.game_id.nunique()), "ll": float(a.mean()), "ll_base": float(b.mean()),
            "diff": ci["mean"], "lo": ci["lo"], "hi": ci["hi"]}


def main():
    ps = pd.read_csv(ROOT / "reports/prop_research_pseudo.csv")
    rl = pd.read_csv(ROOT / "reports/prop_research_real.csv", parse_dates=["kickoff"])
    rl = rl[(rl.kickoff < HOLDOUT_START) & rl.market.isin(MKTS)]          # holdout never read
    fit = ps[(ps.season == 2025) | (ps.week <= 6)]
    test = ps[(ps.season == 2026) & (ps.week > 6)]
    a1 = {m: fit_a(fit[fit.market == m]) for m in MKTS}
    ab2 = {m: fit_ab(fit[fit.market == m]) for m in MKTS}
    out = {"V1_a": a1, "V2_ab": {m: list(v) for m, v in ab2.items()}, "results": []}

    def v1(d): return pd.Series(sg(d.market.map(a1) * lg(d.p_cur)), index=d.index)
    def v2(d): return pd.Series(sg(d.market.map(lambda m: ab2[m][0]) * lg(d.p_cur) + d.market.map(lambda m: ab2[m][1])), index=d.index)
    for name, d in (("DEV pseudo 2026 wk7-10", test), ("DEV real wk10", rl)):
        for vn, f in (("V1 a per market (pseudo fit)", v1), ("V2 Platt per market (pseudo fit)", v2)):
            p = f(d)
            r = {"set": name, "variant": vn, **cmp(d, p, "p_cur")}
            if "p_market" in d:
                m = cmp(d, p, "p_market"); r.update(vs_market=m["diff"], vs_market_lo=m["lo"], vs_market_hi=m["hi"],
                                                     ll_market=m["ll_base"])
            out["results"].append(r)
    # V3: a per market fit on real wk10, leave-one-game-out (real dev only)
    parts, a_used = [], []
    for g in rl.game_id.unique():
        tr, te = rl[rl.game_id != g], rl[rl.game_id == g]
        a3 = {m: fit_a(tr[tr.market == m]) for m in MKTS}
        a_used.append(a3)
        parts.append(pd.Series(sg(te.market.map(a3) * lg(te.p_cur)), index=te.index))
    p3 = pd.concat(parts).loc[rl.index]
    r = {"set": "DEV real wk10", "variant": "V3 a per market (real, leave-one-game-out)", **cmp(rl, p3, "p_cur")}
    m = cmp(rl, p3, "p_market"); r.update(vs_market=m["diff"], vs_market_lo=m["lo"], vs_market_hi=m["hi"], ll_market=m["ll_base"])
    out["results"].append(r)
    out["V3_a_mean"] = {mk: float(np.mean([a[mk] for a in a_used])) for mk in MKTS}
    (ROOT / "docs/results/e005_temperature.json").write_text(json.dumps(out, indent=2, default=float))
    print(json.dumps(out, indent=1, default=lambda x: round(float(x), 4)))


if __name__ == "__main__":
    main()
