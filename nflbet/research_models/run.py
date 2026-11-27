"""Stage runner: python -m nflbet.research_models.run {counts|tune|validate|holdout|exposed}.

Partitions (docs/research/evaluation_protocol.md): tune 2018-2022 (test seasons 2020-22, walk-forward by season),
validate 2023, primary holdout 2024 (ONE shot, frozen candidate only), exposed 2025 + 2026 weeks 1-11 (secondary
confirmation only, never selection). Outcomes of later partitions are not loaded by earlier stages. Every look is
appended to docs/research/stage3_look_log.jsonl; ``holdout`` refuses to run twice.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import data as D
from . import evaluate as E
from . import metrics as X
from . import models as M

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "research" / "stage3_results"
LOG = ROOT / "docs" / "research" / "stage3_look_log.jsonl"
FROZEN = OUT / "frozen_candidate.json"
BASE = "M1_trailing6"
CANDS = M.CANDIDATE_NAMES
STAGES = {"tune": ([2020, 2021, 2022], 2022, None), "validate": ([2023], 2023, None),
          "holdout": ([2024], 2024, None), "exposed": ([2025, 2026], 2026, 12)}
GROUPS = ["low", "mid", "high", "tail"]
N_BOOT = 2000
# pre-registered advancement thresholds (see the doc, written before validation was run)
MIN_NEW_STARTER_GAMES = 60
COVER80 = (0.75, 0.85)
ECE_TOL = 0.005


def _log(stage, **kw):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except Exception:
        head = ""
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"stage": stage, "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "git_head": head,
                            **kw}) + "\n")


def _prior_looks(stage):
    if not LOG.exists():
        return []
    return [json.loads(l) for l in LOG.read_text(encoding="utf-8").splitlines() if l.strip() and json.loads(l)["stage"] == stage]


def counts(stage):
    """Label-free sample sizes for a stage (rows exist by pre-game floors only; no outcome is inspected)."""
    seasons, max_s, cut = STAGES[stage]
    rows = D.build(max_season=max_s)
    out = {}
    for m, r in rows.items():
        t = r[r.season.isin(seasons)]
        if cut is not None:
            t = t[~((t.season == 2026) & (t.week >= cut))]
        out[m] = {"player_games": int(len(t)), "games": int(t.game_id.nunique()),
                  "new_starter_player_games": int(t.new_starter.sum())}
    out["ALL"] = {"player_games": sum(v["player_games"] for v in out.values()),
                  "games": int(pd.concat([r[r.season.isin(seasons)].game_id for r in rows.values()]).nunique()),
                  "new_starter_player_games": sum(v["new_starter_player_games"] for v in out.values())}
    return out


def diff_block(ev, cand, scope_mask=None, ci=0.95):
    meta = ev.meta
    base_mask = np.ones(len(meta), bool) if scope_mask is None else scope_mask
    res = {}
    for lab, m in [("all", base_mask)] + [(g, base_mask & (meta.group == g).to_numpy()) for g in GROUPS] + \
                  [(mk, base_mask & (meta.market == mk).to_numpy()) for mk in D.MARKETS]:
        if m.sum() == 0:
            continue
        b = X.paired_diff(meta, ev.P, cand, BASE, mask=m, n_boot=N_BOOT, ci=ci)
        l = X.paired_diff(meta, ev.P, cand, BASE, mask=m, metric="logloss", n_boot=N_BOOT, ci=ci)
        res[lab] = {"n_lines": b["n"], "games": b["clusters"], "dBrier": b["mean"], "dBrier_lo": b["lo"],
                    "dBrier_hi": b["hi"], "dBrier_se": b["se"], "dLogloss": l["mean"], "dLogloss_lo": l["lo"],
                    "dLogloss_hi": l["hi"]}
    return res


def summarise(ev, cands, extra_ci=None):
    meta = ev.meta
    res = {"n": {"lines": int(len(meta)), "player_games": int(len(ev.imeta)),
                 "games": int(ev.imeta.game_id.nunique())}, "scores": {}, "diffs": {}, "coverage": {}, "ece": {},
           "calib_by_k": {}, "qb_tail": {}}
    models = list(ev.P)
    for m in models:
        res["scores"][m] = {"brier": X.brier(ev.P[m], meta.hit), "logloss": X.logloss(ev.P[m], meta.hit),
                            "ece": X.ece(meta, ev.P, m)}
        for g in GROUPS:
            mk = (meta.group == g).to_numpy()
            res["scores"][m][f"brier_{g}"] = X.brier(ev.P[m][mk], meta.hit[mk])
            res["scores"][m][f"logloss_{g}"] = X.logloss(ev.P[m][mk], meta.hit[mk])
        for mkt in D.MARKETS:
            mk = (meta.market == mkt).to_numpy()
            res["scores"][m][f"brier_{mkt}"] = X.brier(ev.P[m][mk], meta.hit[mk])
    for c in cands:
        if c in ev.P:
            res["diffs"][c] = diff_block(ev, c)
            if c == "c_new_starter":
                res["diffs"][c]["new_starter_only"] = diff_block(ev, c, (meta.new_starter == 1).to_numpy())
            if extra_ci:
                res["diffs"][c]["all_bonf"] = X.paired_diff(meta, ev.P, c, BASE, n_boot=N_BOOT, ci=extra_ci)
    for m in models:
        res["calib_by_k"][m] = {}
        for mkt in D.MARKETS:
            for k in list(D.KS) + ["tail"]:
                mk = ((meta.market == mkt) & (meta.k == k)).to_numpy()
                res["calib_by_k"][m][f"{mkt}|{k}"] = {"n": int(mk.sum()), "mean_p": float(ev.P[m][mk].mean()),
                                                      "hit": float(meta.hit[mk].mean())}
    cov = X.coverage_table(ev.imeta, ev.cover, ev.width, by=("market",))
    res["coverage"] = cov.round(4).to_dict("records")
    allcov = X.coverage_table(ev.imeta.assign(a="all"), ev.cover, ev.width, by=("a",))
    res["coverage_all"] = allcov.round(4).to_dict("records")
    for m in models:
        mk = ((meta.market == "QB pass yds") & (meta.k == "tail")).to_numpy()
        res["qb_tail"][m] = {"n": int(mk.sum()), "events": int(meta.hit[mk].sum()), "mean_p": float(ev.P[m][mk].mean()),
                             "observed": float(meta.hit[mk].mean())}
    res["qb_tail_diff"] = {c: X.paired_diff(meta, ev.P, c, BASE, mask=((meta.market == "QB pass yds") &
                                            (meta.k == "tail")).to_numpy(), n_boot=N_BOOT) for c in cands if c in ev.P}
    res["fits"] = pd.DataFrame(ev.info).round(4).to_dict("records")
    return res


def advancement(val, tune):
    """Pre-registered rule. Returns {candidate: {passed, reasons}} and the winner (or None)."""
    out = {}
    for c in CANDS:
        d = val["diffs"][c]
        scope = d["new_starter_only"] if c == "c_new_starter" else d
        a = scope["all"] if "all" in scope else None
        t = tune["diffs"][c]["new_starter_only"]["all"] if c == "c_new_starter" else tune["diffs"][c]["all"]
        why = []
        if a is None:
            why.append("R5 scope empty")
        else:
            if not a["dBrier_hi"] < 0: why.append(f"R1 fail: dBrier CI upper {a['dBrier_hi']:+.5f} >= 0")
            if not a["dLogloss"] < 0: why.append(f"R2 fail: dLogloss {a['dLogloss']:+.5f} >= 0")
        cov80 = [r for r in val["coverage_all"] if r["model"] == c and r["level"] == 80]
        if cov80 and not COVER80[0] <= cov80[0]["coverage"] <= COVER80[1]:
            why.append(f"R3 fail: 80% coverage {cov80[0]['coverage']:.3f} outside {COVER80}")
        if val["scores"][c]["ece"] > val["scores"][BASE]["ece"] + ECE_TOL:
            why.append(f"R3 fail: ECE {val['scores'][c]['ece']:.4f} worse than M1 {val['scores'][BASE]['ece']:.4f}+{ECE_TOL}")
        if not t["dBrier"] < 0: why.append(f"R4 fail: tune dBrier {t['dBrier']:+.5f} >= 0")
        if c == "c_new_starter" and val["n"].get("new_starter_player_games", 0) < MIN_NEW_STARTER_GAMES:
            why.append(f"R5 fail: flagged player-games {val['n'].get('new_starter_player_games')} < {MIN_NEW_STARTER_GAMES}")
        out[c] = {"passed": not why, "reasons": why,
                  "val_dBrier": None if a is None else a["dBrier"]}
    passed = [c for c in CANDS if out[c]["passed"]]
    winner = min(passed, key=lambda c: out[c]["val_dBrier"]) if passed else None
    return out, winner


def power_table(tune_res, cnts):
    """Minimum detectable true dBrier (80% power, two-sided 5%) = 2.80 x SE; SE from the TUNE walk-forward paired
    differences (cluster bootstrap) scaled by sqrt(tune clusters / stage clusters). For (c) clusters ~ flagged
    player-games (flagged rows rarely share a game), otherwise games."""
    rows = []
    for c in CANDS:
        d = tune_res["diffs"][c]
        a = d["new_starter_only"]["all"] if c == "c_new_starter" else d["all"]
        r = {"candidate": c, "tune_dBrier_se": a["dBrier_se"], "tune_clusters": a["games"]}
        for stage, cnt in cnts.items():
            tgt = cnt["ALL"]["new_starter_player_games"] if c == "c_new_starter" else cnt["ALL"]["games"]
            r[f"mdd_{stage}"] = float(X.mdd(X.power_from_pilot(a["dBrier_se"], a["games"], max(tgt, 1))))
        rows.append(r)
    return rows


def diagnose_qb():
    """Descriptive diagnosis of near-zero QB games on the DEVELOPMENT window (2018-2022) only."""
    panel = D.load_panel(max_season=2022); inj = D.load_injuries(max_season=2022)
    d = D.add_prior_features(panel, inj)
    q = D.market_rows(d, inj, "QB pass yds")
    q["is_tail"] = q.y <= D.TAIL * q.mu
    q["is_exit"] = q.vol < M.LOW_FRAC * q.vol_prior
    # next appearance of the same QB (any row, same season): did he miss the following team week(s)?
    allq = panel[panel.position == "QB"].sort_values(["player_id", "season", "week"]).copy()
    allq["next_week"] = allq.groupby(["player_id", "season"]).week.shift(-1)
    q = q.merge(allq[["player_id", "season", "week", "next_week"]], on=["player_id", "season", "week"], how="left")
    q["missed_next"] = (q.next_week - q.week) > 1
    q["ended_season_here"] = q.next_week.isna()
    sch = pd.read_csv(D.RAW / "schedules" / "schedules.csv", usecols=["game_id", "roof"])
    q = q.merge(sch, on="game_id", how="left")
    fc = D.RAW.parent / "weather_forecast.csv"
    out = {"n_rows": int(len(q)), "tail_events": int(q.is_tail.sum()), "exit_games": int(q.is_exit.sum())}
    out["share_tail_in_exit_games"] = float(q[q.is_tail].is_exit.mean())
    out["p_tail_given_exit"] = float(q[q.is_exit].is_tail.mean()); out["p_tail_given_not_exit"] = float(q[~q.is_exit].is_tail.mean())
    out["tail_with_attempts_ge_half_expected"] = int((q.is_tail & ~q.is_exit).sum())
    out["by_season"] = q.groupby("season").agg(n=("is_tail", "size"), tail=("is_tail", "sum"), exit=("is_exit", "sum")).assign(
        tail_rate=lambda x: x['tail'] / x.n, exit_rate=lambda x: x['exit'] / x.n).round(4).reset_index().to_dict("records")
    out["exit_by_pregame_listing"] = q.assign(listed=q.inj.isin(["Questionable", "Doubtful", "Out"])).groupby("listed").agg(
        n=("is_exit", "size"), exits=("is_exit", "sum")).assign(rate=lambda x: x.exits / x.n).round(4).reset_index().to_dict("records")
    ex = q[q.is_exit]
    out["exit_games_followed_by_missed_week"] = {"n": int(len(ex)), "missed_next_week": int(ex.missed_next.sum()),
                                                  "no_later_game_that_season": int(ex.ended_season_here.sum())}
    q["indoor"] = q.roof.isin(["dome", "closed"])
    out["exit_by_roof"] = q.groupby("indoor").agg(n=("is_exit", "size"), exits=("is_exit", "sum")).assign(
        rate=lambda x: x.exits / x.n).round(4).reset_index().to_dict("records")
    if fc.exists():
        f = pd.read_csv(fc, usecols=["game_id", "forecast_wind_speed_10m"]).groupby("game_id", as_index=False).first()
        qq = q.merge(f, on="game_id", how="inner")
        qq["windy"] = qq.forecast_wind_speed_10m >= 15
        out["forecast_wind_coverage"] = {"qb_rows_with_forecast": int(len(qq)), "of": int(len(q)),
                                          "windy_rows": int(qq.windy.sum()), "windy_exits": int(qq[qq.windy].is_exit.sum()),
                                          "nonwindy_exits": int(qq[~qq.windy].is_exit.sum()),
                                          "nonwindy_rows": int((~qq.windy).sum())}
    return out


def _fmt(d): return f"{d['dBrier']:+.5f} [{d['dBrier_lo']:+.5f},{d['dBrier_hi']:+.5f}]  dLL {d['dLogloss']:+.5f} [{d['dLogloss_lo']:+.5f},{d['dLogloss_hi']:+.5f}]  n={d['n_lines']}"


def show(res, label):
    print(f"\n===== {label}: {res['n']} =====")
    print("-- scores (all lines)  brier / logloss / ECE | low mid high tail brier")
    for m, s in res["scores"].items():
        print(f"{m:18s} {s['brier']:.5f} {s['logloss']:.5f} {s['ece']:.4f} | " + " ".join(f"{s['brier_'+g]:.4f}" for g in GROUPS))
    print("-- paired dBrier / dLogloss vs M1 (negative = better), 95% game-cluster bootstrap CI")
    for c, d in res["diffs"].items():
        for lab in ("all", "low", "mid", "high", "tail") + tuple(D.MARKETS):
            if lab in d:
                print(f"{c:18s} {lab:14s} {_fmt(d[lab])}")
        if "new_starter_only" in d:
            for lab, v in d["new_starter_only"].items():
                print(f"{c:18s} NS:{lab:11s} {_fmt(v)}")
    print("-- interval coverage, all markets (target 50/80/90) and mean width")
    for r in res["coverage_all"]:
        print(f"{r['model']:18s} {r['level']}%  cov {r['coverage']:.3f} width {r['width']:.1f}")
    print("-- QB near-zero tail (y <= 0.2 mu): n, events, mean predicted, observed")
    for m, q in res["qb_tail"].items():
        print(f"{m:18s} n={q['n']} ev={q['events']} p={q['mean_p']:.4f} obs={q['observed']:.4f}")
    for c, q in res["qb_tail_diff"].items():
        print(f"  QB tail dBrier {c:18s} {q['mean']:+.5f} [{q['lo']:+.5f},{q['hi']:+.5f}] n={q['n']}")


def _save(name, obj):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(obj, indent=1, default=float), encoding="utf-8")


def _evaluate(stage, names=None):
    seasons, max_s, cut = STAGES[stage]
    rows = D.build(max_season=max_s)
    return E.run(rows, seasons, model_names=names, week_cut=cut), rows


def main(argv=None):
    stage = (argv or sys.argv[1:])[0]
    if stage == "counts":
        res = {s: counts(s) for s in ("validate", "holdout", "exposed")}
        print(json.dumps(res, indent=1)); _log("counts", note="label-free sample sizes"); return
    if stage == "diagnose":
        r = diagnose_qb(); print(json.dumps(r, indent=1, default=float)); _save("qb_diagnosis", r)
        _log("diagnose", note="development window 2018-2022 only"); return
    if stage == "power":
        cnts = {s: counts(s) for s in ("validate", "holdout", "exposed")}
        tune = json.loads((OUT / "tune.json").read_text())
        pt = power_table(tune, cnts)
        _save("power", {"counts": cnts, "power": pt})
        print(pd.DataFrame(pt).round(5).to_string(index=False)); _log("power", note="label-free counts + tune-based SE"); return
    if stage == "holdout":
        if _prior_looks("holdout"):
            sys.exit("REFUSED: the 2024 primary holdout has already been looked at (see look log). One shot only.")
        if not FROZEN.exists():
            sys.exit("REFUSED: no frozen candidate; nothing advanced from validation, so 2024 stays sealed.")
    ev, rows = _evaluate(stage, None if stage != "holdout" else
                         ["M0_blind", "M0b_league_rate", BASE, json.loads(FROZEN.read_text())["candidate"]])
    cands = [c for c in CANDS if c in ev.P]
    res = summarise(ev, cands, extra_ci=1 - 0.05 / len(CANDS) if stage == "validate" else None)
    if stage == "validate" or stage == "exposed":
        res["n"]["new_starter_player_games"] = int(ev.imeta.new_starter.sum())
    show(res, stage)
    _save(stage, res)
    extra = {}
    if stage == "validate":
        tune = json.loads((OUT / "tune.json").read_text())
        adv, winner = advancement(res, tune)
        for c, a in adv.items():
            print(f"ADVANCE? {c:18s} passed={a['passed']}  {'; '.join(a['reasons'])}")
        print("WINNER:", winner)
        extra = {"advancement": adv, "winner": winner}
        _save("validate_advancement", extra)
        if winner:
            FROZEN.write_text(json.dumps({"candidate": winner, "frozen_from": "validation 2023"}, indent=1))
    _log(stage, candidates_scored=len(cands), models=list(ev.P), **{k: v for k, v in extra.items() if k == "winner"})


if __name__ == "__main__":
    main()
