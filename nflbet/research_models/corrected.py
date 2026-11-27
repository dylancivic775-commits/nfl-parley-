"""STAGE3-FIX: corrected, comparable, exploratory selection among the frozen stage-3 candidates.

Pre-registered in docs/research/evaluation_protocol.md ("Stage 3 correction"). Research only. Models are the frozen stage-3
configs (not retuned). Selection uses fit 2018-2022 -> score 2023 (exposed / exploratory); 2020-22 walk-forward is a
development-consistency check. Seasons after 2023 are REFUSED (no new look at 2024 / 2025-26). Not imported by production.
Run: python -m nflbet.research_models.corrected
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
import time
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

from . import data as D
from . import evaluate as E
from . import metrics as X
from . import models as M

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "research" / "stage3_results"
LOG = ROOT / "docs" / "research" / "stage3_corrected_look_log.jsonl"
BASE = "M1_trailing6"
CANDS = M.CANDIDATE_NAMES
MAX_SELECTION_SEASON = 2023
FAMILY_ALPHA = 0.05
MAX_CARRIED = 2
N_BOOT = 2000
LOW_K = (0.5, 0.8)


def assert_selection_window(seasons) -> None:
    """No selection look may touch 2024 or later (2024, 2025-26 are exposed; prospective data is never used here)."""
    bad = [s for s in seasons if int(s) > MAX_SELECTION_SEASON]
    if bad:
        raise ValueError(f"REFUSED: seasons {bad} are beyond {MAX_SELECTION_SEASON}; 2024 and 2025-26 are exposed and "
                         "may not be used for selection (see evaluation_protocol.md, Stage 3 correction)")


def assert_identical_rows(ev, names) -> None:
    """Every model must have exactly one finite probability for every line of the shared row set."""
    n = len(ev.meta)
    for m in names:
        p = np.asarray(ev.P.get(m, []), float)
        if len(p) != n:
            raise ValueError(f"model {m} scored {len(p)} lines, row set has {n}")
        if not np.isfinite(p).all():
            raise ValueError(f"model {m} has non-finite probabilities")


def paired_cluster_test(d, clusters) -> dict:
    """Mean of per-line differences d with game-cluster ratio-estimator SE (linearised), two-sided normal p."""
    d = np.asarray(d, float)
    S, C = X.cluster_sums(d, clusters)
    G = len(S)
    tot = C.sum()
    mean = S.sum() / tot
    resid = S - mean * C
    var = (G / (G - 1.0)) * float((resid ** 2).sum()) / tot ** 2 if G > 1 else float("nan")
    se = math.sqrt(var) if var == var else float("nan")
    z = mean / se if se and se > 0 else 0.0
    p = math.erfc(abs(z) / math.sqrt(2.0)) if se and se > 0 else 1.0
    return {"mean": float(mean), "se": float(se), "z": float(z), "p": float(p), "clusters": int(G), "n": int(tot)}


def holm(pvals: dict) -> dict:
    """Holm step-down adjusted p-values (monotone, capped at 1)."""
    items = sorted(pvals.items(), key=lambda kv: kv[1])
    m = len(items)
    out, run_max = {}, 0.0
    for i, (k, p) in enumerate(items):
        run_max = max(run_max, min(1.0, (m - i) * p))
        out[k] = run_max
    return out


def _line_diffs(ev, cand, metric="brier"):
    h = ev.meta.hit.to_numpy()
    if metric == "brier":
        return (ev.P[cand] - h) ** 2 - (ev.P[BASE] - h) ** 2
    return X.logloss_terms(ev.P[cand], h) - X.logloss_terms(ev.P[BASE], h)


def _block(ev, cand, mask, with_boot=True):
    g = ev.meta.game_id.to_numpy()[mask]
    b = paired_cluster_test(_line_diffs(ev, cand)[mask], g)
    l = paired_cluster_test(_line_diffs(ev, cand, "logloss")[mask], g)
    out = {"n_lines": b["n"], "games": b["clusters"], "dBrier": b["mean"], "dBrier_se": b["se"], "p": b["p"],
           "dLogloss": l["mean"], "dLogloss_se": l["se"]}
    if with_boot:
        bb = X.paired_diff(ev.meta, ev.P, cand, BASE, mask=mask, n_boot=N_BOOT)
        out.update(dBrier_lo=bb["lo"], dBrier_hi=bb["hi"])
        ll = X.paired_diff(ev.meta, ev.P, cand, BASE, mask=mask, metric="logloss", n_boot=N_BOOT)
        out.update(dLogloss_lo=ll["lo"], dLogloss_hi=ll["hi"])
    return out


def ladder_mask(ev):
    return (ev.meta.group != "tail").to_numpy()


def analyse(ev, dev_primary=None):
    """Primary comparison on the identical ladder rows plus secondary/subgroup tables for one evaluated stage."""
    names = [BASE] + [c for c in CANDS if c in ev.P]
    assert_identical_rows(ev, names)
    meta = ev.meta
    lad = ladder_mask(ev)
    res = {"n": {"ladder_lines": int(lad.sum()), "player_games": int(len(ev.imeta)), "games": int(meta.game_id.nunique())},
           "scores": {}, "primary": {}, "by_market": {}, "low_outcome": {}, "subgroups": {}, "coverage": {}}
    for m in names:
        res["scores"][m] = {"brier_ladder": X.brier(ev.P[m][lad], meta.hit[lad]),
                            "logloss_ladder": X.logloss(ev.P[m][lad], meta.hit[lad]),
                            "ece_ladder": X.ece(meta, ev.P, m, mask=lad)}
    cov = X.coverage_table(ev.imeta.assign(a="all"), ev.cover, ev.width, by=("a",))
    res["coverage"] = cov.round(4).to_dict("records")
    # tail-event rows keyed by player-game for the low-outcome subgroup
    tailrows = meta[meta.group == "tail"][["game_id", "player_id", "market", "hit"]].rename(columns={"hit": "tail_hit"})
    mm = meta[["game_id", "player_id", "market"]].merge(tailrows, how="left", on=["game_id", "player_id", "market"])
    low_game = (mm.tail_hit.fillna(0) == 1).to_numpy()
    ns = (meta.new_starter == 1).to_numpy()
    lowk = meta.k.isin(LOW_K).to_numpy()
    tail = (meta.group == "tail").to_numpy()
    for c in names[1:]:
        res["primary"][c] = _block(ev, c, lad)
        res["by_market"][c] = {mk: _block(ev, c, lad & (meta.market == mk).to_numpy(), False) for mk in D.MARKETS}
        lo = {}
        for lab, mk in (("low_k_lines", lad & lowk), ("near_zero_tail_event", tail)):
            for m in (BASE, c):
                p, h = ev.P[m][mk], meta.hit[mk]
                lo[f"{lab}|{m}"] = {"n": int(mk.sum()), "mean_p": float(p.mean()), "observed": float(h.mean()),
                                    "brier": X.brier(p, h), "ece": X.ece(meta, ev.P, m, mask=mk) if mk.sum() > 50 else None}
            lo[f"{lab}|paired"] = _block(ev, c, mk, False)
        res["low_outcome"][c] = lo
        res["subgroups"][c] = {"new_starter_flagged_ladder_lines": _block(ev, c, lad & ns, False) if (lad & ns).any() else None,
                               "low_outcome_games_ladder_lines(outcome-defined, descriptive)":
                                   _block(ev, c, lad & low_game, False) if (lad & low_game).any() else None}
    adj = holm({c: res["primary"][c]["p"] for c in names[1:]})
    for c in names[1:]:
        res["primary"][c]["p_holm"] = adj[c]
    return res


def select(val, dev, alpha=FAMILY_ALPHA, max_carried=MAX_CARRIED):
    """Pre-registered selection (S1 Holm, S2 dLogLoss<0, S3 dev dBrier<0); ranked by primary dBrier; best <= max_carried."""
    out = {}
    for c in CANDS:
        v = val["primary"][c]; d = dev["primary"][c]
        why = []
        if not (v["p_holm"] < alpha and v["dBrier"] < 0): why.append(f"S1 fail: dBrier {v['dBrier']:+.5f}, Holm p {v['p_holm']:.4f}")
        if not v["dLogloss"] < 0: why.append(f"S2 fail: dLogloss {v['dLogloss']:+.5f}")
        if not d["dBrier"] < 0: why.append(f"S3 fail: dev dBrier {d['dBrier']:+.5f}")
        out[c] = {"selected": not why, "reasons": why, "val_dBrier": v["dBrier"]}
    sel = sorted([c for c in CANDS if out[c]["selected"]], key=lambda c: out[c]["val_dBrier"])
    return out, sel[:max_carried], sel


def _log(**kw):
    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except Exception:
        head = ""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"stage": "corrected_selection", "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "git_head": head, **kw}) + "\n")


def evaluate(test_seasons):
    assert_selection_window(test_seasons)
    rows = D.build(max_season=max(test_seasons))
    return E.run(rows, list(test_seasons))


def main():
    dev_ev = evaluate([2020, 2021, 2022])
    val_ev = evaluate([2023])
    dev = analyse(dev_ev); val = analyse(val_ev)
    sel_detail, carried, passed = select(val, dev)
    res = {"validation_2023": val, "development_2020_22": dev, "selection": sel_detail, "passed_all": passed,
           "carried_forward": carried, "status": "exposed / exploratory; research-only, no proven edge"}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "corrected_selection.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
    _log(seasons_scored=[2020, 2021, 2022, 2023], candidates=len(CANDS), passed=passed, carried=carried)
    print(json.dumps({"selection": sel_detail, "carried": carried}, indent=1, default=float))


if __name__ == "__main__":
    main()
