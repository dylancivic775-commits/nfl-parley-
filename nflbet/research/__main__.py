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
    variants = e.add_mutually_exclusive_group()
    variants.add_argument("--receiving-uncertainty", action="store_true")
    variants.add_argument("--receiving-hurdle", action="store_true")
    sources = e.add_mutually_exclusive_group()
    sources.add_argument("--week10-ref", help="Use archived Week 10 closes from this Git ref in place of the local DB")
    sources.add_argument("--market-archive", type=Path, help="Read consensus closes from the prospective market archive")
    e.add_argument("--event-map", type=Path, help="JSON mapping of provider event IDs to nflverse game IDs")
    e.add_argument("--holdout", action="store_true",
                   help="score ONLY the pre-registration's evaluation period, as holdout (needs --prereg, committed)")
    e.add_argument("--versions", default="champion:props-v1-raw-r5", help="prediction-log versions")
    c = sub.add_parser("clv-audit")
    c.add_argument("--ref", default="origin/odds-history")
    c.add_argument("--out", default=str(ROOT / "reports" / "research" / "clv_audit"))
    c.add_argument("--reps", type=int, default=4000)
    z = sub.add_parser("zero-opportunity")
    z.add_argument("--reps", type=int, default=4000)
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
        if bool(a.market_archive) != bool(a.event_map):
            ap.error("--market-archive and --event-map must be used together")
        if a.holdout and a.week10_ref:
            ap.error("archived Week 10 is development data")
        if a.holdout and not a.prereg:
            ap.error("--holdout needs --prereg")
    d = _load(cfg)
    if a.cmd == "clv-audit":
        from . import clv_audit
        r = clv_audit.run(a.out, d["games"], d.get("stats"), d.get("snaps"), ref=a.ref, reps=a.reps)
        print(r["report"])
        return 0
    if a.cmd == "zero-opportunity":
        from .zero_opportunity import run
        from .prereg import protected_start
        if d["snaps"] is None:
            ap.error("zero-opportunity requires cached nflverse snap counts")
        result = run(d["games"], d["stats"], d["snaps"], min_games=cfg["props"]["min_prior_games"], reps=a.reps,
                     protected_start=protected_start(ROOT / "research" / "preregistrations"))
        print(json.dumps(result, indent=2, default=float))
        return 0
    from . import datasets as DS
    from . import evaluate as EV
    from . import prereg as PG
    start = PG.protected_start(ROOT / "research" / "preregistrations")
    project_cutoff = pd.Timestamp("2026-11-17T00:00Z")
    start = min(start, project_cutoff) if start is not None else project_cutoff
    sets = []
    if "pseudo" in want and not a.holdout:
        sets.append(DS.pseudo_lines(d["stats"], [int(s) for s in a.seasons.split(",")], cfg["props"]["min_prior_games"],
                                    evaluation_before=start))
    prereg, committed = None, None
    if a.prereg:
        prereg, committed = PG.load(a.prereg), PG.git_binding(a.prereg)
    if a.holdout:
        errors = PG.validate(prereg)
        if errors:
            ap.error("; ".join(errors))
    per = prereg["evaluation_period"] if a.holdout else None
    lower, upper = (pd.Timestamp(per["start"]), pd.Timestamp(per["end"])) if per else (None, start)
    if "real_close" in want:
        if a.market_archive:
            from .market_dataset import dataset
            sets.append(dataset(a.market_archive, a.event_map, d["games"], d["stats"], d.get("snaps"),
                                start=lower, end=upper))
        elif a.week10_ref:
            from .week10 import dataset
            sets.append(dataset(a.week10_ref, d["games"], d["stats"], d.get("snaps")))
        else:
            sets.append(DS.real_closing_lines(ROOT / "data" / "nflbet.sqlite", d["games"], d["stats"], d.get("snaps"),
                                               start=lower, end=upper))
    if "prospective" in want:
        sets.append(DS.prospective_log(ROOT / "picks" / "predictions.csv", a.versions.split(","), d["games"], d["stats"],
                                       d.get("snaps"), ROOT / "data" / "rundown.sqlite",
                                       cfg["data"]["odds_max_age_minutes"], start=lower, end=upper))
    if a.holdout:
        sets = [DS.as_holdout(s, per["start"], per["end"]) for s in sets if s.kind != "pseudo"]
    else:
        sets = [DS.without_protected(s, start) for s in sets]
    challengers = []
    if a.receiving_uncertainty or a.receiving_hurdle:
        from . import receiving
        variant = receiving
        forecast = None
        notes = "The fitted NB and Gamma dispersion may already absorb some estimation uncertainty."
        if a.receiving_hurdle:
            from . import hurdle as variant
            from .data_access import frame_sha256
            if d["snaps"] is None:
                ap.error("receiving-hurdle requires cached offensive snap counts")
            forecast = variant.make_forecast(d["snaps"], d["stats"], d["games"])
            notes = "Exploratory zero-target hurdle conditional on participation. The development zero-rate diagnostic used this period."
        if a.holdout:
            registered = {entry["name"] for entry in prereg["variants"]}
            if variant.NAME not in registered or set(prereg["markets"]) - set(receiving.MARKETS):
                ap.error("the receiving challenger and its markets must match the pre-registration")
        for ds in sets:
            if a.holdout:
                ds.rows = ds.rows[ds.rows["market"].isin(prereg["markets"])].copy()
            if not a.holdout and ds.kind == "pseudo":
                # The handoff designates weeks 7–10 as the development check and later data as protected.
                game_ids = d["games"].loc[(d["games"]["season"] == 2026) & d["games"]["week"].between(7, 10), "game_id"]
                ds.rows = ds.rows[ds.rows["game_id"].isin(game_ids)].copy()
                ds.name = "pseudo_2026_weeks7_10"
            receiving.attach(ds, d["stats"], d["games"], cfg["props"]["min_prior_games"], variant.COLUMN, forecast)
            ds.notes.append(notes)
            if a.receiving_hurdle:
                ds.sources["snap_counts"] = frame_sha256(d["snaps"])
        challengers.append(variant.spec())
    r = EV.run(sets, cfg, a.out, reps=a.reps, prereg=prereg, stats=d["stats"], prereg_binding=committed,
               challengers=challengers)
    print(r["report"])
    print(f"written to {r['dir']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
