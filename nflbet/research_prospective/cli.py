"""python -m nflbet.research_prospective {predict,settle,verify}"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from . import store
from .core import OUT_DIR, run_predict
from .a4_addendum import append_a4
from .settle import settle


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nflbet.research_prospective")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("predict")
    p.add_argument("--season", type=int, required=True)
    p.add_argument("--week", type=int, required=True)
    p.add_argument("--as-of", default=None, help="ISO UTC time (tests only); default is the live clock")
    p.add_argument("--no-refresh", action="store_true", help="skip the free nflverse download")
    sub.add_parser("settle")
    sub.add_parser("verify")
    a = ap.parse_args(argv)
    if a.cmd == "predict":
        asof = store.parse_utc(a.as_of) if a.as_of else datetime.now(timezone.utc)
        m = run_predict(a.season, a.week, asof, do_refresh=not a.no_refresh)
        print(json.dumps({k: v for k, v in m.items() if k != "freshness"}, indent=1, default=str))
        if m.get("n_records"):   # STAGE3-FIX addendum: research-only a4 records, same as-of, separate fingerprint
            print(json.dumps(append_a4(a.season, a.week, asof), indent=1, default=str))
    elif a.cmd == "settle":
        print(json.dumps(settle()))
    else:
        try:
            r = store.verify(OUT_DIR / "predictions.jsonl", OUT_DIR / "manifests")
            o = store.verify(OUT_DIR / "outcomes.jsonl")
        except store.ChainError as e:
            print("VERIFY FAILED:", e); sys.exit(1)
        print("OK", json.dumps({"predictions": r, "outcomes": o}))


if __name__ == "__main__":
    main()
