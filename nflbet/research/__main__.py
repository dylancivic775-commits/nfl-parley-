"""python -m nflbet.research <command>   (offline; 0 credits; read-only on all production data)

  evaluate       baseline comparison over the evaluation datasets -> reports/research/<run_id>/
  clv-audit      reconstruct the week-10 price-gap CLV from raw odds history -> reports/research/clv_audit/
  prereg-template   print a blank pre-registration (JSON)
  prereg-check FILE validate a pre-registration
  registry-verify   check the variant registry's hash chain
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from .data_access import ROOT


def _load(cfg, offline: bool = True):
    """The same nflverse frames production uses (cli._data), read from the local cache, plus snap counts."""
    from ..cli import _data, current_season
    d = _data(cfg, None, offline=offline)
    raw = Path(cfg["general"]["raw_dir"])
    cs = current_season(pd.Timestamp.now(tz="UTC"))
    snaps = []
    for s in (cs - 1, cs):
        f = raw / f"snap_counts_{s}.csv"
        if f.exists():
            snaps.append(pd.read_csv(f, low_memory=False))
    d["snaps"] = pd.concat(snaps, ignore_index=True) if snaps else None
    return d


def main(argv=None) -> int:
    from ..config import load_config
    ap = argparse.ArgumentParser(prog="python -m nflbet.research")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("evaluate")
    e.add_argument("--datasets", default="pseudo,real_close,prospective")
    e.add_argument("--seasons", default="2024,2025,2026", help="pseudo-line seasons")
    e.add_argument("--reps", type=int, default=2000)
    e.add_argument("--out", default=str(ROOT / "reports" / "research"))
    e.add_argument("--prereg", help="pre-registration JSON (required with --holdout)")
    e.add_argument("--holdout", action="store_true",
                   help="score ONLY the pre-registration's evaluation period, as holdout (needs --prereg, committed)")
    e.add_argument("--versions", default="champion:props-v1-raw-r5", help="prediction-log versions")
    c = sub.add_parser("clv-audit")
    c.add_argument("--ref", default="origin/odds-history")
    c.add_argument("--out", default=str(ROOT / "reports" / "research" / "clv_audit"))
    c.add_argument("--reps", type=int, default=4000)
    sub.add_parser("prereg-template")
    pc = sub.add_parser("prereg-check")
    pc.add_argument("file")
    sub.add_parser("registry-verify")
    a = ap.parse_args(argv)
    cfg = load_config()

    if a.cmd == "prereg-template":
        from .prereg import template
        print(json.dumps(template(), indent=2))
        return 0
    if a.cmd == "prereg-check":
        from .prereg import load, validate
        errs = validate(load(a.file), pd.Timestamp.now(tz="UTC"))
        print("valid" if not errs else "\n".join(errs))
        return 0 if not errs else 1
    if a.cmd == "registry-verify":
        from .registry import REGISTRY, entries, verify
        probs = verify()
        print(f"{len(entries())} registered variants (+8 pre-registry); chain {'intact' if not probs else 'BROKEN'}")
        print("\n".join(probs))
        return 0 if not probs else 1

    known = {"pseudo", "real_close", "prospective"}
    if a.cmd == "evaluate":
        want = set(x for x in a.datasets.split(",") if x)
        bad = want - known
        if bad or not want:
            ap.error(f"unknown dataset(s): {', '.join(sorted(bad)) or '(none given)'}; choose from {sorted(known)}")
        if a.holdout and not a.prereg:
            ap.error("--holdout needs --prereg")
    d = _load(cfg)
    if a.cmd == "clv-audit":
        from . import clv_audit
        r = clv_audit.run(a.out, d["games"], d.get("stats"), d.get("snaps"), ref=a.ref, reps=a.reps)
        print(r["report"])
        return 0
    from . import datasets as DS
    from . import evaluate as EV
    from . import prereg as PG
    sets = []
    if "pseudo" in want:
        sets.append(DS.pseudo_lines(d["stats"], [int(s) for s in a.seasons.split(",")], cfg["props"]["min_prior_games"]))
    if "real_close" in want:
        sets.append(DS.real_closing_lines(ROOT / "data" / "nflbet.sqlite", d["games"], d["stats"], d.get("snaps")))
    if "prospective" in want:
        sets.append(DS.prospective_log(ROOT / "picks" / "predictions.csv", a.versions.split(","), d["games"], d["stats"],
                                       d.get("snaps"), ROOT / "data" / "rundown.sqlite",
                                       cfg["data"]["odds_max_age_minutes"]))
    prereg, committed = None, None
    if a.prereg:
        prereg, committed = PG.load(a.prereg), PG.git_binding(a.prereg)
    if a.holdout:
        per = prereg["evaluation_period"]
        sets = [DS.as_holdout(s, per["start"], per["end"]) for s in sets if s.kind != "pseudo"]
    else:
        start = PG.protected_start(ROOT / "research" / "preregistrations")
        sets = [DS.without_protected(s, start) for s in sets]
    r = EV.run(sets, cfg, a.out, reps=a.reps, prereg=prereg, stats=d["stats"], prereg_binding=committed)
    print(r["report"])
    print(f"written to {r['dir']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
