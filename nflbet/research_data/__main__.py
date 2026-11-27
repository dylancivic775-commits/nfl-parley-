"""CLI: python -m nflbet.research_data {fetch,weather,weather-status,availability}. Free public sources only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from .fetch import DEFAULT_ROOT, fetch_all


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nflbet.research_data")
    ap.add_argument("cmd", choices=["fetch", "weather", "weather-status", "availability"])
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--max-age-hours", type=float, default=24)
    ap.add_argument("--first", type=int, default=2018)
    ap.add_argument("--last", type=int, default=2026)
    ap.add_argument("--doc", default="docs/research/data_availability.md")
    ap.add_argument("--min-interval", type=float, default=2.0, help="weather: min seconds between requests")
    ap.add_argument("--max-failures", type=int, default=3, help="weather: consecutive failed requests before stop")
    ap.add_argument("--max-requests", type=int, default=None, help="weather: cap on network requests this run")
    ap.add_argument("--max-runtime", type=float, default=None, help="weather: stop starting requests after N s")
    ap.add_argument("--json", action="store_true", help="weather-status: full JSON")
    a = ap.parse_args(argv)
    root = Path(a.root)
    if a.cmd == "fetch":
        for r in fetch_all(first=a.first, last=a.last, root=root, max_age_hours=a.max_age_hours):
            print(r["dataset"], r["season"], r["status"], r["action"])
    elif a.cmd == "weather":
        from .weather import backfill_forecasts
        s = pd.read_csv(root / "raw" / "schedules" / "schedules.csv", low_memory=False)
        res = backfill_forecasts(s, root, sleep=a.min_interval, max_requests=a.max_requests,
                                 max_failures=a.max_failures, max_runtime_s=a.max_runtime)
        res["table"].to_csv(root / "weather_forecast.csv", index=False)
        (root / "weather_coverage.json").write_text(json.dumps(res["coverage"], indent=1))
        print({k: v for k, v in res["coverage"].items() if k != "missing"})
    elif a.cmd == "weather-status":
        from .weather import format_status, status_report
        s = pd.read_csv(root / "raw" / "schedules" / "schedules.csv", low_memory=False)
        rep = status_report(s, root)
        print(json.dumps(rep, indent=1, default=str) if a.json else format_status(rep))
    else:
        from .availability import write_doc
        print(write_doc(Path(a.doc), root, last=a.last))


if __name__ == "__main__":
    main()
