"""CLI: python -m nflbet.sgp_track {add,settle,seed,list,analyze,summary}. Local files only; no network."""
import argparse
import json
import sys
from pathlib import Path

from . import log


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="nflbet.sgp_track")
    p.add_argument("--log", type=Path, default=log.DEFAULT_LOG)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--id", required=True); a.add_argument("--game", required=True)
    a.add_argument("--kickoff", required=True, help="ISO, e.g. 2026-12-06T13:00")
    a.add_argument("--built-at", default=None, help="when the slip was built, ISO")
    a.add_argument("--built-time-unknown", action="store_true",
                   help="built time unreadable: row is kept but flagged built_time_unknown (pregame NOT verified)")
    a.add_argument("--legs", required=True, help='JSON list: [{"player","market","line","side","price"}]')
    a.add_argument("--odds", type=float, default=None, help="quoted combined decimal odds")
    a.add_argument("--stake", type=float); a.add_argument("--pregame-info", default="")
    a.add_argument("--pregame-info-ts", default=""); a.add_argument("--reasoning", default="")
    s = sub.add_parser("settle")
    s.add_argument("--id", required=True)
    s.add_argument("--results", required=True, help='JSON {"1":"win","2":"loss","3":"void"}')
    s.add_argument("--actuals", default="{}", help='JSON {"1":"310"}'); s.add_argument("--settled-at", default="")
    x = sub.add_parser("add-excluded", help="record an after-kickoff wager in the separate excluded/live file")
    x.add_argument("--excluded-log", type=Path, default=log.DEFAULT_EXCLUDED)
    x.add_argument("--id", required=True); x.add_argument("--game", required=True)
    x.add_argument("--kickoff", required=True); x.add_argument("--built-at", required=True)
    x.add_argument("--legs", required=True); x.add_argument("--odds", type=float, default=None)
    x.add_argument("--stake", type=float); x.add_argument("--reasoning", default="")
    x.add_argument("--legacy-ok", action="store_true", help=argparse.SUPPRESS)
    t = sub.add_parser("tag")
    t.add_argument("--id", required=True); t.add_argument("--tags", required=True,
                   help='JSON {"1":{"source":"manual","model_view":"..."}}')
    sub.add_parser("seed")
    sub.add_parser("list")
    sub.add_parser("analyze")
    m = sub.add_parser("summary", help="counts, stake and return by wager category")
    m.add_argument("--excluded-log", type=Path, default=log.DEFAULT_EXCLUDED)
    ns = p.parse_args(argv)
    try:
        if ns.cmd == "add":
            r = log.add(ns.log, parlay_id=ns.id, game=ns.game, kickoff=ns.kickoff, built_at=ns.built_at,
                        legs=json.loads(ns.legs), quoted_decimal_odds=ns.odds, stake=ns.stake,
                        pregame_info=ns.pregame_info, pregame_info_ts=ns.pregame_info_ts, reasoning=ns.reasoning,
                        legacy=ns.built_time_unknown and not ns.built_at)
        elif ns.cmd == "settle":
            r = log.settle(ns.log, ns.id, {int(k): v for k, v in json.loads(ns.results).items()},
                           {int(k): v for k, v in json.loads(ns.actuals).items()}, ns.settled_at)
        elif ns.cmd == "add-excluded":
            r = log.add_excluded(ns.excluded_log, reason="after kickoff", parlay_id=ns.id, game=ns.game,
                                 kickoff=ns.kickoff, built_at=ns.built_at, legs=json.loads(ns.legs),
                                 quoted_decimal_odds=ns.odds, stake=ns.stake, reasoning=ns.reasoning)
        elif ns.cmd == "tag":
            r = log.tag_legs(ns.log, ns.id, {int(k): v for k, v in json.loads(ns.tags).items()})
        elif ns.cmd == "seed":
            r = log.seed_observation_1(ns.log)
        elif ns.cmd == "analyze":
            from . import analysis
            print(analysis.run_all()); return 0
        elif ns.cmd == "summary":
            from . import summary
            print(summary.format_summary(summary.load_all(ns.log, ns.excluded_log))); return 0
        else:
            for row in log._read(ns.log):
                print(row["parlay_id"], row["parlay_result"], row["flags"])
            return 0
    except log.LogError as e:
        print(f"REJECTED: {e}", file=sys.stderr)
        return 2
    print(r["parlay_id"], r["parlay_result"], "flags=" + r["flags"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
