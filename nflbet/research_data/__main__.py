"""CLI: python -m nflbet.research_data {fetch,weather,availability}. Free public sources only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from .fetch import DEFAULT_ROOT, fetch_all


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nflbet.research_data")
    ap.add_argument("cmd", choices=["fetch", "weather", "availability"])
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--max-age-hours", type=float, default=24)
    ap.add_argument("--first", type=int, default=2018)
    ap.add_argument("--last", type=int, default=2026)
    ap.add_argument("--doc", default="docs/research/data_availability.md")
    a = ap.parse_args(argv)
    root = Path(a.root)
    if a.cmd == "fetch":
        for r in fetch_all(first=a.first, last=a.last, root=root, max_age_hours=a.max_age_hours):
            print(r["dataset"], r["season"], r["status"], r["action"])
    elif a.cmd == "weather":
        from .weather import backfill_forecasts
        s = pd.read_csv(root / "raw" / "schedules" / "schedules.csv", low_memory=False)
        res = backfill_forecasts(s, root)
        res["table"].to_csv(root / "weather_forecast.csv", index=False)
        (root / "weather_coverage.json").write_text(json.dumps(res["coverage"], indent=1))
        print(res["coverage"])
    else:
        from .availability import write_doc
        print(write_doc(Path(a.doc), root, last=a.last))


if __name__ == "__main__":
    main()
