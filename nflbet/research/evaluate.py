"""Run predictors over evaluation datasets and write results, a run manifest and a markdown report.

Comparisons inside a dataset are always on the SAME rows: lines where every predictor that the dataset supports is
defined. Selection is never by ROI: ROI and CLV are reported descriptively, and nothing in this module ranks or
picks a winner.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from . import metrics as RM
from . import predictors as PR
from . import prereg as PG
from . import registry as RG
from .data_access import ROOT, file_sha256, git_state, source_hashes
from .datasets import EvalDataset

FEATURE_CONSTANTS = ("SPEC", "ODDS_MARKET", "HALF_LIFE_GAMES", "K0_GAMES", "MAX_HISTORY", "MIN_OPP", "NMAX")
CONFIG_SECTIONS = ("decision", "props", "odds", "data", "model")


def _normal(o):
    """Deterministic JSON-able form: sets sorted (their iteration order varies between processes), dict keys as
    strings, tuples as lists."""
    if isinstance(o, dict):
        return {str(k): _normal(v) for k, v in sorted(o.items(), key=lambda kv: str(kv[0]))}
    if isinstance(o, (set, frozenset)):
        return sorted((_normal(x) for x in o), key=lambda x: json.dumps(x, sort_keys=True, default=str))
    if isinstance(o, (list, tuple)):
        return [_normal(x) for x in o]
    return o


def feature_config(cfg: dict) -> dict:
    """What the production prop model is built from (constants + config sections), and a process-stable hash."""
    from ..models import props as P
    from .registry import spec_id
    feat = _normal({k: getattr(P, k) for k in FEATURE_CONSTANTS})
    conf = _normal({k: cfg.get(k) for k in CONFIG_SECTIONS})
    return {"props_constants": feat, "config_sections": conf, "hash": spec_id({"f": feat, "c": conf})}


def model_identity(cfg: dict, stats: Optional[pd.DataFrame]) -> dict:
    """Production champion as frozen, plus a live check that the model scored here IS that champion: the live
    fingerprint (code, config, artifacts, params fitted on seasons < latest) must equal the frozen one."""
    from .. import predlog as PL
    from ..decision.engine import load_artifacts
    from ..models import props as P
    specs = PL.load_versions()
    champ = [(v, s) for v, s in specs.items() if s.get("role") == "champion" and not s.get("retired")]
    out = {"frozen_versions_sha256": file_sha256(PL.VERSIONS_FILE),
           "active_versions": {v: s.get("fingerprint") for v, s in specs.items() if not s.get("retired")},
           "retired_versions": {v: s.get("fingerprint") for v, s in specs.items() if s.get("retired")}}
    if champ and stats is not None and len(stats):
        v, s = champ[0]
        seasons = sorted(stats["season"].unique())
        params = P.fit_params(stats, seasons[:-1])
        live = PL.fingerprint(cfg, load_artifacts(cfg["general"]["reports_dir"]), params, s)
        out.update({"champion": v, "champion_frozen_fingerprint": s.get("fingerprint"),
                    "champion_live_fingerprint": live, "champion_verified": live == s.get("fingerprint"),
                    "params_fitted_on_seasons": [int(x) for x in seasons[:-1]]})
    return out


def _available(ds: EvalDataset, spec: dict) -> bool:
    if spec["kind"] == "column":
        return spec["column"] in ds.rows
    if spec["kind"] == "naive":
        return True
    return spec.get("w", 1.0) == 1.0 or ds.has_market


def evaluate_dataset(ds: EvalDataset, specs: List[dict], prod_name: str, reps: int, min_ev: float) -> dict:
    use = [s for s in specs if _available(ds, s)]
    need = ["p_model", "p_naive"] + (["p_market"] if ds.has_market else [])
    need += [s["column"] for s in use if s["kind"] == "column"]
    rows = ds.rows.dropna(subset=need).reset_index(drop=True)
    res = {"provenance": ds.provenance(), "compared_lines": int(len(rows)),
           "dropped_lines_missing_a_predictor": int(len(ds.rows) - len(rows)),
           "predictors": [s["name"] for s in use], "min_ev_for_bets": min_ev, "by_market": {}}
    groups = [(m, rows[rows["market"] == m]) for m in sorted(rows["market"].unique())] + [("ALL", rows)]
    has_prices = rows[["price_over", "price_under"]].notna().any(axis=None)
    for mk, x in groups:
        if x.empty:
            continue
        x = x.reset_index(drop=True)
        y, cl = x["y"].to_numpy(float), x["game_id"].to_numpy()
        P = {s["name"]: PR.predict(s, x) for s in use}
        games = int(x["game_id"].nunique())
        out = {"lines": int(len(x)), "games": games, "sufficient_sample": RM.sufficient(len(x), games),
               "predictors": {}}
        for s in use:
            p = P[s["name"]]
            r = {"role": s["role"], **RM.score(p, y)}
            if mk == "ALL" or len(x) >= 100:
                r["reliability"] = RM.reliability(p, y)
            for base in ("market", prod_name, "naive", "model"):
                if base in P and base != s["name"]:
                    r[f"vs_{base}"] = RM.diff_ci(p, P[base], y, cl, reps)
            if has_prices:
                r["bets"] = RM.bet_summary(RM.select_bets(x, p, min_ev), reps)
            out["predictors"][s["name"]] = r
        res["by_market"][mk] = out
    return res


def run(datasets: List[EvalDataset], cfg: dict, out_dir, reps: int = 2000, prereg: Optional[dict] = None,
        registry_path=RG.REGISTRY, stats: Optional[pd.DataFrame] = None, verify_model: bool = True,
        prereg_binding: Optional[dict] = None, challengers=()) -> dict:
    if not datasets:
        raise ValueError("no datasets to evaluate")
    created = pd.Timestamp.now(tz="UTC")
    holdout = any(ds.role == "holdout" for ds in datasets)
    implemented = [s["name"] for s in [*PR.specs(cfg), *challengers]]
    for ds in datasets:                                   # holdout guard BEFORE anything is computed or written
        if ds.role == "holdout":
            why = PG.holdout_allowed(prereg, ds.rows["kickoff"].min() if len(ds.rows) else None, implemented,
                                     prereg_binding)
            if why:
                raise PermissionError(f"refusing to score holdout dataset {ds.name}: " + "; ".join(why))
    ident = model_identity(cfg, stats) if verify_model else {"skipped": True}
    if holdout and not ident.get("champion_verified"):
        raise PermissionError("refusing holdout: the production champion's live fingerprint is not verified against "
                              "the frozen one (changed code/config, or verification skipped)")
    fp = ident.get("champion_live_fingerprint") if ident.get("champion_verified") else "unverified"
    specs = PR.specs(cfg, fp) + [{**s, "model_fingerprint": fp} for s in challengers]
    if holdout:          # reference predictors + exactly the registered variants; nothing else is scored
        named = {v["name"] for v in prereg["variants"]}
        specs = [s for s in specs if s["role"] in PG.REFERENCE_ROLES or s["name"] in named]
        registered = {v["name"]: v.get("spec") for v in prereg["variants"]}
        for spec in specs:
            if spec["kind"] == "column":
                declared = registered[spec["name"]]
                if declared != spec["preregister"]:
                    raise PermissionError("registered challenger specification does not match the implementation")
                if any(spec["column"] not in ds.rows for ds in datasets):
                    raise PermissionError("registered challenger probabilities are missing from a holdout dataset")
    prod = PR.production_name(cfg)
    run_id = created.strftime("%Y%m%dT%H%M%SZ") + "-" + RG.spec_id({"d": [d.provenance()["rows_sha256"] for d in datasets],
                                                                     "s": specs})[:6]
    reg = {s["name"]: RG.record({k: v for k, v in s.items() if k != "role"}, run_id, registry_path) for s in specs}
    min_ev = float(cfg["decision"]["min_ev"])
    results = {ds.name: evaluate_dataset(ds, specs, prod, reps, min_ev) for ds in datasets}
    manifest = {
        "run_id": run_id, "created_at": created.strftime("%Y-%m-%dT%H:%M:%SZ"), "git": git_state(),
        "framework": "nflbet.research (Phase 2.0)", "bootstrap": {"reps": reps, "cluster": "game_id"},
        "model": ident,
        "research_source_sha256": source_hashes(),
        "feature_config": feature_config(cfg),
        "predictors": [{**s, "variant_id": reg[s["name"]]["variant_id"]} for s in specs],
        "variants_registered_total": max(r["total"] for r in reg.values()),
        "registry_sha256": file_sha256(registry_path), "registry_head": RG.head(registry_path),
        "datasets": [ds.provenance() for ds in datasets],
        "prereg": {"id": prereg.get("id"), **{k: str(v) for k, v in (prereg_binding or {}).items()}}
        if prereg else None,
        "champion_vs_challengers": {"production": prod,
                                    "challengers": [s["name"] for s in specs if s["role"] == "research-challenger"],
                                    "note": "challengers are research only; nothing here changes production"},
    }
    out = Path(out_dir) / run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str))
    (out / "results.json").write_text(json.dumps(results, indent=2, default=float))
    md = report_md(manifest, results)
    (out / "report.md").write_text(md)
    return {"run_id": run_id, "dir": str(out), "manifest": manifest, "results": results, "report": md}


# ------------------------------------------------------------------------------------------------ report --

def _f(x, fmt="{:+.4f}"):
    return "–" if x is None or (isinstance(x, float) and not np.isfinite(x)) else fmt.format(x)


def _ci(d):
    if not d:
        return "–"
    return f"{_f(d['mean'])} [{_f(d['lo'])}, {_f(d['hi'])}]"


def report_md(manifest: dict, results: dict) -> str:
    m = manifest["model"]
    L = [f"# Research evaluation {manifest['run_id']}", "",
         f"- Commit `{manifest['git']['commit'][:10]}` on `{manifest['git']['branch']}`; tracked files changed vs commit: "
         f"{len(manifest['git']['dirty_tracked_files'])}; **uncommitted code files: "
         f"{len(manifest['git']['untracked_code_files'])}** (exact research code identified by `research_source_sha256` "
         "in manifest.json)",
         f"- Production champion: `{m.get('champion', 'n/a')}`; frozen fingerprint `{m.get('champion_frozen_fingerprint')}`; "
         f"live `{m.get('champion_live_fingerprint')}`; **verified: {m.get('champion_verified')}**. This identifies the "
         "model used for pseudo and real-close predictions; prospective rows carry the probabilities of the version "
         "that LOGGED them (see that dataset's name)",
         f"- Feature configuration hash `{manifest['feature_config']['hash']}`; variants registered to date "
         f"(incl. 8 pre-registry): **{manifest['variants_registered_total']}**",
         f"- Intervals: 95% game-clustered bootstrap, {manifest['bootstrap']['reps']} resamples. `Δ` = log loss of the row's "
         "predictor minus the named baseline (negative = better). Evidence rule: ≥ 300 lines and ≥ 50 games.",
         "- ROI and CLV are descriptive only. Nothing here selects a strategy, and nothing here is evidence of profit "
         "unless the dataset is a pre-registered holdout.", ""]
    for name, r in results.items():
        p = r["provenance"]
        L += [f"## {name} ({p['kind']}, role: {p['role']})", "",
              f"{p['lines']} lines, {p['games']} games, {p['eval_start'][:10] if p['eval_start'] else '–'} to "
              f"{p['eval_end'][:10] if p['eval_end'] else '–'}; compared on {r['compared_lines']} lines "
              f"({r['dropped_lines_missing_a_predictor']} dropped: a predictor undefined). Training cutoff: {p['training_cutoff']}.", ""]
        for n in p["notes"]:
            L.append(f"> {n}")
        L.append("")
        for mk, x in r["by_market"].items():
            suff = "sufficient" if x["sufficient_sample"] else "**insufficient sample** (descriptive only)"
            L += [f"### {mk}: {x['lines']} lines, {x['games']} games, {suff}", "",
                  "| predictor | role | log loss | Brier | ECE | MAE | calib. slope | Δ vs market | Δ vs production blend | Δ vs naive | Δ vs raw model |",
                  "|---|---|---|---|---|---|---|---|---|---|---|"]
            for pn, s in x["predictors"].items():
                L.append(f"| {pn} | {s['role']} | {s['log_loss']:.4f} | {s['brier']:.4f} | {s['ece']:.3f} | {s['mae']:.3f} | "
                         f"{_f(s['slope'], '{:.2f}')} | {_ci(s.get('vs_market'))} | "
                         f"{_ci(s.get('vs_' + manifest['champion_vs_challengers']['production']))} | {_ci(s.get('vs_naive'))} | {_ci(s.get('vs_model'))} |")
            bet_rows = [(pn, s["bets"]) for pn, s in x["predictors"].items() if "bets" in s]
            if bet_rows:
                L += ["", f"Bets where the predictor's EV ≥ {r['min_ev_for_bets']:.0%} at the available price "
                      "(one side per line, 1 unit):", "",
                      "| predictor | bets | games | mean predicted EV | realised ROI [CI] | CLV pts [CI] (n) |", "|---|---|---|---|---|---|"]
                for pn, b in bet_rows:
                    if not b["bets"]:
                        L.append(f"| {pn} | 0 | 0 | – | – | – |")
                        continue
                    L.append(f"| {pn} | {b['bets']} | {b['games']} | {b['mean_pred_ev']:+.1%} | {b['roi']:+.1%} "
                             f"[{_f(b['roi_lo'], '{:+.1%}')}, {_f(b['roi_hi'], '{:+.1%}')}] | "
                             f"{_f(b['clv_pp'], '{:+.2f}')} [{_f(b['clv_lo'], '{:+.2f}')}, {_f(b['clv_hi'], '{:+.2f}')}] "
                             f"({b['clv_bets']}) |")
            L.append("")
    return "\n".join(L) + "\n"
