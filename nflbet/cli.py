"""nflbet command line.

  python -m nflbet.cli fetch-data                      download nflverse data (cached)
  python -m nflbet.cli backtest-games [--quick]        walk-forward game-market evaluation
  python -m nflbet.cli backtest-props                  predictive evaluation of prop distributions
  python -m nflbet.cli ingest-odds --api               FanDuel + comparison books from The Odds API
  python -m nflbet.cli ingest-odds --csv FILE          import a CSV of timestamped prices
  python -m nflbet.cli demo                            load clearly-labelled synthetic odds
  python -m nflbet.cli slate [--hours 120]             evaluate offers -> eligible/watchlist/pass, paper-track
  python -m nflbet.cli parlay --rec 12,15 [--quote +450] [--stake 5]
  python -m nflbet.cli settle                          settle paper bets from results
  python -m nflbet.cli status                          data freshness, ledger summary
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

import pandas as pd

from .config import load_config, setup_logging
from .storage import Store

log = logging.getLogger("nflbet")


def current_season(now: pd.Timestamp) -> int:
    return now.year if now.month >= 3 else now.year - 1


def _data(cfg, store, offline=False, props=True, now=None):
    from .data.nflverse import load_all
    now = now or pd.Timestamp.now(tz="UTC")
    cs = current_season(now)
    return load_all(cfg, list(range(min(cfg["props"]["first_season"], cs - 1) - 1, cs + 1)), store, offline, props)


def cmd_fetch(args, cfg, store):
    d = _data(cfg, store, offline=False)
    print(f"games: {len(d['games'])} rows through {d['games']['season'].max()}; "
          f"player-games: {len(d.get('stats', []))}; injury rows: {len(d.get('injuries', []))}")


def cmd_backtest_games(args, cfg, store):
    from .evaluation import backtest_games as B
    d = _data(cfg, store, args.offline, props=False)
    rep = B.run(d["games"], cfg, str(Path(cfg["general"]["reports_dir"]) / "backtest"), quick=args.quick)
    from .report import game_report_md
    md = game_report_md(rep)
    (Path(cfg["general"]["reports_dir"]) / "backtest" / "game_backtest.md").write_text(md)
    print(md)


def cmd_backtest_props(args, cfg, store):
    from .evaluation import backtest_props as BP
    d = _data(cfg, store, args.offline)
    rep = BP.run(d["stats"], cfg, str(Path(cfg["general"]["reports_dir"]) / "backtest"))
    from .report import prop_report_md
    md = prop_report_md(rep)
    (Path(cfg["general"]["reports_dir"]) / "backtest" / "prop_backtest.md").write_text(md)
    print(md)


def cmd_ingest(args, cfg, store):
    from .data import importers
    d = _data(cfg, store, args.offline, props=False)
    if args.csv:
        n, bad = importers.import_csv(store, args.csv, d["games"])
        print(f"imported {n} snapshot rows; rejected {len(bad)}")
        for b in bad[:10]:
            print("  rejected:", b["reason"], b["row"][:100])
    elif args.api:
        n = importers.import_odds_api(store, d["games"], props=not args.no_props)
        print(f"ingested {n} snapshot rows from The Odds API")
    elif args.moneyline:
        from .data.moneyline import MoneyLineError
        try:
            r = importers.import_moneyline(store, d["games"], cfg, props=not args.no_props, single=args.single)
        except MoneyLineError as e:
            print(f"MoneyLine pull skipped: {e}")
            warn_credits(cfg, None, str(e))
            return
        warn_credits(cfg, r["credits_remaining"])
        print(f"MoneyLine: inserted {r['inserted']} rows, rejected {r['rejected']}, credits spent {r['credits_spent']}, "
              f"remaining {r['credits_remaining']}" + (f", props skipped: {r['props_skipped']}" if r["props_skipped"] else ""))
    else:
        sys.exit("choose --moneyline, --api or --csv FILE")


def warn_credits(cfg, remaining, reason: str = "") -> None:
    """Discord warning when MoneyLine credits are low (or a pull was refused). Uses $DISCORD_WEBHOOK."""
    import os
    limit = cfg.get("alerts", {}).get("credit_warning_below", 150)
    if remaining is not None and remaining >= limit and not reason:
        return
    msg = (f"WARNING: MoneyLine credits low: {remaining if remaining is not None else 'unknown'} left "
           f"(warn below {limit}; pulls stop at the {cfg['moneyline']['credit_reserve']} reserve)."
           + (f" Pull refused: {reason}" if reason else ""))
    print(msg)
    hook = os.environ.get("DISCORD_WEBHOOK")
    if hook:
        from nfl_parlay_bot import send_webhook
        send_webhook(hook, msg)


def cmd_demo(args, cfg, store):
    from .data import demo, importers
    now = pd.Timestamp.now(tz="UTC")
    d = _data(cfg, store, args.offline)
    rows = demo.generate(d["games"], d.get("stats"), now, days=args.days)
    n, bad = importers.ingest_rows(store, rows, d["games"], "demo-fixture", "nflbet.data.demo", is_demo=True)
    print(f"DEMO: loaded {n} synthetic price rows (flagged is_demo). They are not a real market.")


def cmd_slate(args, cfg, store):
    from .decision.engine import Engine, latest_offers, load_artifacts
    from . import paper
    now = pd.Timestamp(args.now) if args.now else pd.Timestamp.now(tz="UTC")
    d = _data(cfg, store, args.offline, now=now)
    arts = load_artifacts(cfg["general"]["reports_dir"])
    if "game" not in arts:
        log.warning("no backtest artifact: run `backtest-games` first. Using market consensus only.")
    snaps = store.snapshots(as_of=now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    if snaps.empty:
        sys.exit("no odds snapshots. Run `ingest-odds --api`, `ingest-odds --csv FILE` or `demo`.")
    ct = pd.to_datetime(snaps["commence_time"], utc=True)
    snaps = snaps[(ct <= now + pd.Timedelta(hours=args.hours)) & (ct > now - pd.Timedelta(hours=4))]
    if snaps.empty:
        print(f"no priced games kicking off in the next {args.hours:g} hours: nothing to evaluate")
        return
    if not args.include_demo and not args.demo_only:
        real = snaps[snaps["is_demo"] == 0]
        if real.empty:
            sys.exit("only DEMO snapshots present; pass --demo-only to evaluate them (clearly labelled).")
        snaps = real
    if args.demo_only:
        snaps = snaps[snaps["is_demo"] == 1]
    offers = latest_offers(snaps, now)
    eng = Engine(cfg, d, arts, now, forward=paper.forward_evidence(store))
    cands = eng.run(offers)
    from .decision import role_check     # labels model picks only; never changes probabilities, EV or gates
    reports = store.role_reports(as_of=now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    roles = role_check.apply(cands, cfg, reports, d.get("stats"), d["games"], now)
    # lineup / inactives gate: blocks picks and alerts (Out/Doubtful/Questionable, QB unknown or changed, stale data)
    from .decision import lineup_gate as LG
    gate = LG.LineupGate(cfg, reports, d.get("stats"), d["games"], now) if LG.enabled(cfg) else None
    model_verdicts = LG.gate_model_picks(cands, gate) if gate else {}
    if gate:                                   # final labels after the gate
        roles = {k: sum(getattr(c, "role_status", "") == k for c in cands) for k in roles}
    counts = paper.record(store, cfg, cands, eng.model_version, now)
    counts["roles"] = roles
    print_slate(cands, counts, eng, args.verbose)
    model_blocks = [LG.block_line(LG.model_desc(cands[i]), v) for i, v in model_verdicts.items() if v.blocked]
    if model_blocks:
        print(f"\n--- LINEUP GATE: {len(model_blocks)} model picks blocked ---")
        print("\n".join(model_blocks))
    gap_lines, block_lines = [], []
    if cfg.get("market_gap", {}).get("enabled"):
        from .decision import market_gap
        mg = cfg["market_gap"]
        flags = market_gap.find(offers, cfg, now)
        # engine hard blockers first, fail-closed (no engine candidate = not validated); rejects stay in the run log
        from .decision import blockers as BK
        flags, rejected = BK.screen_flags(flags, cands)
        if rejected:
            print(f"\n--- ENGINE BLOCKERS: {len(rejected)} market-gap flag(s) rejected (not posted, not paper-tracked) ---")
            print("\n".join(BK.diagnostic_lines(rejected)))
        blocked = []
        if gate:
            ok, blocked = LG.gate_flags(flags, gate)
            flags = [f for f, _ in ok]
        n_new = market_gap.record(store, flags, now, bool(offers["is_demo"].any()) if len(offers) else False)
        gap_lines = market_gap.alert_lines(flags, now, mg["min_edge_pp"], mg.get("fees", {}))
        if gate:
            gap_lines = [LG.alert_with_source(line, v) for line, (_, v) in zip(gap_lines, ok)]
            soon, later = LG.split_by_window(blocked, now, gate.c["window_minutes"])
            block_lines = [LG.block_line(LG.flag_desc(f, mg.get("fees", {}), mg["min_edge_pp"]), v)
                           for f, v in soon[:25]]
            if later:
                block_lines.append(LG.held_line(len(later), gate.c["window_minutes"]))
        print(f"\n--- MARKET GAP ({len(flags)} flags, {n_new} new paper bets, {len(blocked)} blocked by lineup gate) ---")
        for line in gap_lines + block_lines:
            print(line)
    if args.webhook:
        if cfg.get("alerts", {}).get("post_model_slate", True):
            post_summary(args.webhook, cands, counts, only_if_picks=args.only_if_picks,
                         extra=gap_lines + block_lines + model_blocks)
        elif gap_lines or block_lines:
            from nfl_parlay_bot import send_webhook
            # your format: one line per bet; one line per block (with the reason and the lineup source)
            send_webhook(args.webhook, "\n".join(gap_lines + block_lines))


def _pick_line(c, tag):
    kick = pd.Timestamp(c.commence_time).tz_convert("America/New_York").strftime("%a %-I:%M%p")
    mn = f"{c.min_american:+.0f}" if c.min_american is not None else "n/a"
    role = getattr(c, "role_status", "")
    if role:
        tag = f"{tag} [{role}]"
    return (f"{tag} {c.label} | {c.matchup} {kick} | FD {c.price_american:+.0f} (take at {mn} or better) | "
            f"P {c.final_prob:.0%} vs mkt {c.market_prob:.0%} | EV {c.ev:+.1%}" if c.market_prob is not None else
            f"{tag} {c.label} | {c.matchup} {kick} | FD {c.price_american:+.0f} (take at {mn} or better) | EV {c.ev:+.1%}")


def summary_lines(cands, counts, now=None):
    """Discord text: takeable picks first (best conservative EV first, games not started), then context."""
    now = now or pd.Timestamp.now(tz="UTC")
    from .decision.blockers import engine_blockers
    live = lambda c: (pd.Timestamp(c.commence_time) > now and getattr(c, "role_status", "") != "ROLE_BLOCKED"
                      and not engine_blockers(c))           # a hard engine blocker is never posted as a pick
    elig = sorted([c for c in cands if c.status == "eligible" and live(c)], key=lambda c: -c.conservative_ev)
    watch = sorted([c for c in cands if c.status == "watchlist" and live(c)], key=lambda c: -c.conservative_ev)
    lines = [f"NFLBET SLATE - eligible {len(elig)}, leans {len(watch)}, pass {counts['pass']}"]
    if any(c.is_demo for c in cands):
        lines.insert(0, "DEMO DATA - NOT A MARKET")
    for c in elig[:10]:
        lines.append(_pick_line(c, "BET") + f" | stake {c.stake:g}")
    if watch:
        lines.append("LEANS - paper-tracked, NOT proven (no market has passed validation yet). Only take at the "
                     "price shown or better, singles, small equal stakes:")
        for c in watch[:10]:
            lines.append(_pick_line(c, "-"))
    if not elig and not watch:
        lines.append("Nothing to take right now.")
    reasons = {}
    for c in cands:
        if c.status == "pass" and c.reasons:
            key = c.reasons[0].split(":")[0]
            reasons[key] = reasons.get(key, 0) + 1
    if reasons:
        lines.append("Passed: " + ", ".join(f"{k} {v}" for k, v in sorted(reasons.items(), key=lambda kv: -kv[1])))
    stale = [c for c in cands if any(r.startswith("STALE") for r in c.reasons)]
    if stale and len(stale) >= 0.8 * len(cands):
        lines.append("Most prices are stale (odds provider has not re-checked FanDuel recently); "
                     "fresher pulls come closer to kickoff.")
    return lines, len(elig) + len(watch)


def post_summary(url, cands, counts, only_if_picks=False, extra=None):
    from nfl_parlay_bot import send_webhook
    lines, n_picks = summary_lines(cands, counts)
    if extra:
        lines = lines[:1] + extra + lines[1:]
        n_picks += len(extra) - 1
    if only_if_picks and n_picks == 0:
        print("[webhook] skipped: no picks to post")
        return
    send_webhook(url, "\n".join(lines))


def print_slate(cands, counts, eng, verbose=False):
    demo = any(c.is_demo for c in cands)
    if demo:
        print("=" * 78 + "\nDEMO DATA - synthetic prices, NOT a market. Nothing here is a recommendation.\n" + "=" * 78)
    print(f"model {eng.model_version} | game-market threshold: "
          f"{eng.game_threshold if eng.game_threshold is not None else 'none (no validated edge)'} | "
          f"supported prop markets: {sorted(eng.supported_props) or 'none'}")
    print(f"eligible {counts['eligible']}  watchlist {counts['watchlist']}  pass {counts['pass']}  "
          f"-> paper bets {counts['paper_bets']}, shadow {counts['shadow_bets']} (run {counts['run_id']})")
    if counts.get("roles"):
        print("role check (model picks): " + ", ".join(f"{k} {v}" for k, v in counts["roles"].items())
              + f"; blocked from paper tracking {counts.get('role_blocked', 0)}")
    print()
    for status in ("eligible", "watchlist"):
        sel = [c for c in cands if c.status == status]
        print(f"--- {status.upper()} ({len(sel)}) ---")
        if not sel:
            print("  none" + ("  <- NO BET is the correct output when nothing clears validation" if status == "eligible" else ""))
        for c in sel[:25]:
            fair = f"{c.fair_american:+.0f}" if c.fair_american is not None else "n/a"
            mn = f"{c.min_american:+.0f}" if c.min_american is not None else "n/a"
            mkt = f"{c.market_prob:.1%}" if c.market_prob is not None else "n/a"
            print(f"  {c.label:<42} {c.matchup:<11} FD {c.price_american:+.0f} @ {c.price_ingested_at[11:16]}Z | "
                  f"P {c.final_prob:.1%}±{c.prob_sd:.1%} mkt {mkt} | EV {c.ev:+.1%} cons {c.conservative_ev:+.1%} | "
                  f"fair {fair} min {mn}" + (f" | stake {c.stake:g}" if c.stake else "")
                  + (f" | {c.role_status}" if c.role_status else ""))
            for r in c.reasons:
                print(f"      why not eligible: {r}")
            for r in c.role_notes:
                print(f"      role: {r}")
            if verbose:
                for f in c.factors:
                    print(f"      + {f}")
                for r in c.risks:
                    print(f"      ! {r}")
    reasons = {}
    for c in cands:
        if c.status == "pass":
            key = (c.reasons[0] if c.reasons else "no reason").split(":")[0]
            reasons[key] = reasons.get(key, 0) + 1
    print("--- PASS reasons ---")
    for k, v in sorted(reasons.items(), key=lambda kv: -kv[1]):
        print(f"  {v:4d}  {k}")


def cmd_parlay(args, cfg, store):
    from .decision import parlays
    from . import paper
    ids = [int(x) for x in args.rec.split(",") if x.strip()]
    recs = store.df(f"SELECT * FROM recommendations WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))
    if len(recs) != len(ids):
        sys.exit("unknown recommendation id(s); see `status` or the dashboard")
    legs = []
    for r in recs.itertuples():
        f = json.loads(r.factors or "{}")
        legs.append({"game_id": r.game_id, "event_id": r.event_id, "market": r.market, "selection": r.selection,
                     "player": r.player, "point": r.point, "price_american": r.price_american,
                     "label": f.get("label", r.market), "final_prob": r.final_prob, "model_push": r.model_push,
                     "status": r.status, "reasons": r.reasons, "commence_time": r.commence_time})
    open_games = set(store.df("SELECT game_id FROM paper_bets WHERE status='open'")["game_id"].dropna())
    res = parlays.evaluate(legs, cfg, args.quote, open_games)
    print(json.dumps(res.__dict__, indent=2, default=str))
    if res.status == "supported" and args.stake:
        all_eligible = all(l["status"] == "eligible" for l in legs)
        if res.ev is None or res.ev < cfg["decision"]["min_ev"]:
            print(f"not recorded: EV {res.ev:+.1%} at the quoted price is below the {cfg['decision']['min_ev']:.0%} minimum")
        else:
            bid = paper.record_parlay(store, cfg, legs, args.quote, args.stake, res.ev, res.joint_prob,
                                      pd.Timestamp.now(tz="UTC"), bool(recs["is_demo"].any()), shadow=not all_eligible)
            print(f"paper parlay recorded (id {bid})" + ("" if all_eligible else
                  " as SHADOW: not every leg is eligible, so it does not count as a recommendation or use exposure"))


def cmd_settle(args, cfg, store):
    from . import paper
    d = _data(cfg, store, args.offline)
    print(paper.settle(store, d, pd.Timestamp.now(tz="UTC"), cfg["paper"]["close_window_minutes"]))


def cmd_autopilot(args, cfg, store):
    import os
    from .autopilot import decide
    from .data.nflverse import fetch, load_games
    now = pd.Timestamp(args.now) if args.now else pd.Timestamp.now(tz="UTC")
    games = load_games(fetch("games", cfg["general"]["raw_dir"], cfg["data"]["nflverse_base"],
                             max_age_hours=6, offline=args.offline))
    mode, why = decide(games, store, now, cfg["moneyline"].get("sunday_morning_pull", True),
                       cfg["moneyline"].get("single_game_max", 0))
    if mode == "skip":
        from .data.history import events_due
        due = events_due(store, now)
        if len(due):
            mode, why = "history", f"{len(due)} finished game(s) need consensus history before it is deleted (1 credit each)"
    print(f"autopilot: {mode} ({why})")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write(f"mode={mode}\n")


def cmd_price_prop(args, cfg, store):
    """One-off model probability for a player prop, with the same guards as the bot and a trust label."""
    from .decision.engine import load_artifacts, norm_name
    from .models import props as P
    now = pd.Timestamp.now(tz="UTC")
    d = _data(cfg, store, args.offline, now=now)
    st = d["stats"]
    supported_names = set((load_artifacts(cfg["general"]["reports_dir"]).get("props") or {}).get("supported_markets", []))
    market = args.market
    if market not in P.SPEC:
        sys.exit(f"market must be one of {sorted(P.SPEC)}")
    rows = st[st["player_display_name"].map(norm_name) == norm_name(args.player)]
    if rows.empty:
        sys.exit(f"{args.player}: not found in recent stats")
    team, pos = rows.iloc[-1]["team"], rows.iloc[-1]["position"]
    h = P.history(rows, now)
    dist = P.build(market, h, pos, P.fit_params(st, sorted(st["season"].unique())[:-1]))
    if dist is None:
        sys.exit(f"{market} is not modelled for position {pos}")
    pw, pp = dist.prob(args.side, args.line)
    p = pw / max(1 - pp, 1e-9)
    label = P.trust_label(market, supported_names, has_market_price=False)
    opp, stat = P.SPEC[market][0], P.SPEC[market][1]
    print(f"[{label}]")
    print(f"{args.player} ({pos} {team}) {args.side} {args.line:g} {market}: P = {p:.1%}   [{label}]")
    print(f"  model mean {dist.mean():.1f}; expected {opp} {dist.opp_mean:.1f}/game; last 6 {stat}: "
          f"{[int(x) for x in h[stat].tail(6)]}")
    warnings = []
    rc = P.role_check(h, opp)
    if rc:
        warnings.append(f"ROLE: {rc} - history mixes different roles; the bot would PASS this")
    if len(h) < cfg["props"]["min_prior_games"]:
        warnings.append(f"DATA: only {len(h)} recent games - the bot would PASS this")
    inj = d.get("injuries")
    if inj is not None:
        x = inj[(inj["full_name"].map(norm_name) == norm_name(args.player)) & (inj["season"] == rows.iloc[-1]["season"])]
        if len(x) and x.iloc[-1]["report_status"]:
            warnings.append(f"INJURY: latest report {x.iloc[-1]['report_status']} (week {x.iloc[-1]['week']})")
    for w in warnings:
        print("  !", w)
    print("  No price was used: compare against the sportsbook yourself, and treat as a lean at most.")


def _event_meta(store, raw_dir=None) -> dict:
    """event_id -> (game_id, kickoff) from our snapshots, falling back to a saved events list."""
    from .data.validate import match_games
    from .teams import to_abbr
    meta = {}
    ev = store.df("SELECT event_id, MAX(game_id) game_id, MAX(commence_time) commence_time FROM odds_snapshots "
                  "WHERE is_demo = 0 GROUP BY event_id")
    for r in ev.itertuples():
        meta[r.event_id] = (r.game_id, pd.Timestamp(r.commence_time))
    if raw_dir:
        import glob
        from .data.nflverse import load_games
        games = load_games(Path(cfg_raw_dir()) / "games.csv")
        for f in glob.glob(str(Path(raw_dir) / "events_*.json")):
            for e in json.load(open(f))["data"]:
                if e["eventId"] in meta:
                    continue
                rows = match_games([{"home_team": to_abbr(e["homeTeamName"]), "away_team": to_abbr(e["awayTeamName"]),
                                     "commence_time": e["startTime"]}], games)
                meta[e["eventId"]] = (rows[0]["game_id"], pd.Timestamp(e["startTime"]))
    return meta


_CFG_RAW = {}


def cfg_raw_dir():
    return _CFG_RAW["raw"]


def cmd_pull_history(args, cfg, store):
    """Pull MoneyLine consensus history for events whose window has finished (or ingest saved raw files)."""
    import glob
    from .data import history as H
    from .evaluation import clv
    from .timeutil import iso, utcnow
    _CFG_RAW["raw"] = cfg["general"]["raw_dir"]
    out_dir = args.raw_dir or str(Path(cfg["general"]["raw_dir"]).parent / "history" / "raw")
    meta = _event_meta(store, out_dir)
    done = []
    if args.from_dir:
        for f in sorted(glob.glob(str(Path(args.from_dir) / "hist_*.json.gz"))):
            eid = Path(f).name.split("_", 2)[2].replace(".json.gz", "")
            if eid not in meta:
                print(f"skip {eid}: unknown event"); continue
            gid, ko = meta[eid]
            n = H.ingest(store, H.load_raw(f), eid, gid, ko, iso(utcnow()), f)
            done.append(eid); print(f"ingested {gid or eid}: {n} closing rows")
    else:
        due = H.events_due(store, pd.Timestamp.now(tz="UTC"))
        if due.empty:
            print("history: nothing due (no priced events 3-60 h after kickoff without history)")
        from .budget import agent_request as AR
        for r in due.itertuples():
            try:                                  # paid fetch happens only in the Actions gateway (same limits)
                payload = AR.request_history(r.event_id)
                body = json.dumps(payload).encode()
                f = H.save_raw(body, out_dir, r.event_id, r.kickoff)
                n = H.ingest(store, payload, r.event_id, r.game_id, r.kickoff, iso(utcnow()), str(f))
                done.append(r.event_id); print(f"history {r.game_id}: {n} closing rows")
            except Exception as e:
                print(f"history {r.event_id} failed: {str(e)[:160]}")
    if done:
        print("CLV filled:", clv.apply(store, done))


def cmd_scorecard(args, cfg, store):
    from .data.nflverse import FILES, fetch, load_games, load_player_stats
    from .evaluation import scorecard
    d = cfg["data"]; raw = cfg["general"]["raw_dir"]
    games = load_games(fetch("games", raw, d["nflverse_base"], max_age_hours=d["cache_max_age_hours"], offline=args.offline))
    seasons = sorted(set(games.loc[games["played"], "season"]))[-9:]
    stats = load_player_stats([fetch("stats", raw, d["nflverse_base"], s, d["cache_max_age_hours"], offline=args.offline)
                               for s in seasons if s >= 2018], games)
    snaps = None
    try:
        snaps = pd.read_csv(fetch("snaps", raw, d["nflverse_base"], max(seasons), d["cache_max_age_hours"], offline=args.offline),
                            low_memory=False)
    except Exception as e:
        print(f"snap counts unavailable ({e}); players with no stat row will be excluded")
    res = scorecard.run(store, games, stats, snaps, str(Path(cfg["general"]["reports_dir"]) / "scorecard"),
                        args.label, reps=args.reps)
    print(res["markdown"])


def recent_usage(stats: pd.DataFrame, now: pd.Timestamp) -> dict:
    """norm name -> 'last 4: targets a/b/c/d, carries ...' (only nonzero opportunity columns)."""
    from .decision.engine import norm_name
    if stats is None or stats.empty:
        return {}
    st = stats[stats["kickoff"] < now].sort_values("kickoff")
    out = {}
    for name, g in st.groupby("player_display_name"):
        g = g.tail(4)
        if "season" in g and g["season"].iloc[-1] != st["season"].max():
            continue                                   # only players active this season
        parts = [f"{c} " + "/".join(str(int(v)) for v in g[c]) for c in ("targets", "carries") if g[c].sum() > 0]
        if parts:
            out[norm_name(name)] = "last 4: " + ", ".join(parts)
    return out


def cmd_rundown(args, cfg, store):
    """On-demand rundown: plan + credit cost, one single-game pull per game, cards. No paper bets, no posts."""
    from . import rundown as RD
    from .data import history as H, importers
    from .data.moneyline import MoneyLine, MoneyLineError, fetch_events
    from .decision import lineup_gate as LG
    from .decision.engine import Engine, latest_offers, load_artifacts
    from .storage import Store
    mc = cfg["moneyline"]
    now = pd.Timestamp.now(tz="UTC")
    rs = Store(args.db)
    if getattr(args, "import_pull", None):
        _import_pull(args.import_pull, rs, cfg, args)
    if args.no_pull:
        return _rundown_cards(args, cfg, rs, RD, now, pulled=None)
    api = MoneyLine(reserve=mc["credit_reserve"])
    end = now + pd.Timedelta(days=7 if args.game else 1)
    events = api.events_between(now.strftime("%Y-%m-%dT%H:%M:%SZ"), end.strftime("%Y-%m-%dT%H:%M:%SZ"))
    p = RD.plan(events, now, args.game or "", args.cap)
    print(f"PLAN: {len(p['games'])} game(s), about {p['credits']} credits "
          f"({RD.SCHEDULE_CREDITS} schedule + {RD.CREDITS_PER_GAME} per game: lines 3, props 4, injuries 2, line history 1); "
          f"cap {p['cap']}; credits left before pull: {api.remaining}")
    for g in p["games"]:
        print(f"  {g['label']} {RD._et(g['kickoff'])}")
    if p["skipped"]:
        print("  over the cap, skipped: " + ", ".join(f"{g['label']} {RD._et(g['kickoff'])}" for g in p["skipped"]))
    if not p["games"]:
        print("No games to cover." + (" No game matched." if args.game else " No games left today (ET)."))
        return
    if args.dry_run:
        return
    d = _data(cfg, store, args.offline, now=now)
    ids = [g["eventId"] for g in p["games"]]
    res = fetch_events(ids, mc["prop_markets"], set(mc["books"]), mc["credit_reserve"], props=True, injuries=True)
    importers.ingest_rows(rs, res["rows"], d["games"], "moneyline", "mlapi.bet/v1")
    rs.insert_role_rows(res["roles"])
    hist = {}
    for eid in ids:
        try:
            r = H.rows_from_payload(api.event_history(eid))
            if len(r):
                r["fair_prob"] = r["fair_odds"].map(H.fair_prob)
            hist[eid] = r
            if len(r):                                   # kept so a re-render (--no-pull) costs 0 credits
                rs.conn.execute("CREATE TABLE IF NOT EXISTS rundown_history (event_id TEXT, payload TEXT)")
                rs.conn.execute("DELETE FROM rundown_history WHERE event_id = ?", (eid,))
                rs.conn.execute("INSERT INTO rundown_history VALUES (?, ?)", (eid, r.to_json(date_format="iso")))
                rs.conn.commit()
        except MoneyLineError as e:
            print(f"line history skipped for {eid}: {e}")
            hist[eid] = pd.DataFrame()
    _export_pull(res, hist, ids)
    spent = (res.get("credits_spent") or 0) + api.spent
    left = min(x for x in (res.get("credits_remaining"), api.remaining) if x is not None) \
        if any(x is not None for x in (res.get("credits_remaining"), api.remaining)) else None
    return _rundown_cards(args, cfg, rs, RD, pd.Timestamp.now(tz="UTC"), pulled=(spent, left), games=p["games"],
                          hist=hist, d=d)


def _export_pull(res, hist, ids):
    """Actions gateway only: write the pull (rows only, never headers or keys) to the private file named by
    MONEYLINE_EXPORT_FILE; the workflow encrypts it and deletes the plaintext. A no-op everywhere else."""
    path = os.environ.get("MONEYLINE_EXPORT_FILE")
    if not path:
        return
    payload = {"request_id": os.environ.get("MONEYLINE_REQUEST_ID", ""), "events": list(ids), "rows": res["rows"],
               "roles": res["roles"], "history": {k: (v.to_json(date_format="iso") if len(v) else "") for k, v in hist.items()}}
    Path(path).write_text(json.dumps(payload, default=str), encoding="utf-8")


def _import_pull(path, rs, cfg, args):
    """Load a decrypted pull (see _export_pull) into the rundown scratch DB, once per request id."""
    from .data import importers
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    rid = payload.get("request_id") or ""
    rs.conn.execute("CREATE TABLE IF NOT EXISTS rundown_imports (request_id TEXT PRIMARY KEY)")
    if rid and rs.conn.execute("SELECT 1 FROM rundown_imports WHERE request_id = ?", (rid,)).fetchone():
        print(f"pull {rid} already imported")
        return
    d = _data(cfg, rs, args.offline, now=pd.Timestamp.now(tz="UTC"))
    importers.ingest_rows(rs, payload["rows"], d["games"], "moneyline", "gateway")
    rs.insert_role_rows(payload["roles"])
    for eid, js in payload.get("history", {}).items():
        if js:
            rs.conn.execute("CREATE TABLE IF NOT EXISTS rundown_history (event_id TEXT, payload TEXT)")
            rs.conn.execute("DELETE FROM rundown_history WHERE event_id = ?", (eid,))
            rs.conn.execute("INSERT INTO rundown_history VALUES (?, ?)", (eid, js))
    if rid:
        rs.conn.execute("INSERT INTO rundown_imports VALUES (?)", (rid,))
    rs.conn.commit()
    print(f"imported pull {rid or '(no id)'}: {len(payload['rows'])} price rows, {len(payload['roles'])} availability rows")


def _rundown_cards(args, cfg, rs, RD, now, pulled, games=None, hist=None, d=None):
    """Build the cards from what is stored in the rundown database (no API calls here)."""
    from io import StringIO
    from .teams import to_abbr
    from .decision import lineup_gate as LG
    from .decision.engine import Engine, latest_offers, load_artifacts
    d = d or _data(cfg, rs, args.offline, now=now)
    asof = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    snaps = rs.snapshots(as_of=asof)
    if games is None:                              # --no-pull: the games of the last pull still to kick off
        last = snaps["ingested_at"].max() if len(snaps) else None
        x = snaps[(snaps["ingested_at"] >= (pd.Timestamp(last) - pd.Timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))
                  & (pd.to_datetime(snaps["commence_time"], utc=True) > now)] if last else snaps.iloc[0:0]
        if args.game:
            ab = (to_abbr(args.game) or args.game).upper()
            x = x[x["home_team"].map(to_abbr).eq(ab) | x["away_team"].map(to_abbr).eq(ab)]
        games = [{"eventId": e.event_id, "kickoff": pd.Timestamp(e.commence_time), "home": to_abbr(e.home_team),
                  "away": to_abbr(e.away_team), "label": f"{to_abbr(e.away_team)} @ {to_abbr(e.home_team)}"}
                 for e in x.drop_duplicates("event_id").itertuples()]
        hist = {}
        try:
            for eid, js in rs.conn.execute("SELECT event_id, payload FROM rundown_history"):
                h = pd.read_json(StringIO(js))
                if len(h):
                    h["snapshot_ts"] = pd.to_datetime(h["snapshot_ts"], utc=True)
                hist[eid] = h
        except Exception:
            pass
        if not games:
            print("No stored pull for upcoming games: run the rundown without --no-pull.")
            return
        age = (now - pd.Timestamp(last)).total_seconds() / 60
        print(f"RE-RENDER from the pull at {RD._et(pd.Timestamp(last))} ({age:.0f} min ago), 0 credits."
              + (" Prices may have moved." if age > 30 else ""))
    ids = [g["eventId"] for g in games]
    snaps = snaps[snaps["event_id"].isin(ids) & (snaps["is_demo"] == 0)]
    offers = latest_offers(snaps, now)
    reports = rs.role_reports(as_of=asof)
    gate = LG.LineupGate(cfg, reports, d.get("stats"), d["games"], now)
    arts = load_artifacts(cfg["general"]["reports_dir"])
    eng = Engine(cfg, d, arts, now)
    cands = eng.run(offers) if len(offers) else []
    recent = recent_usage(d.get("stats"), now)
    if pulled:
        print(f"PULLED at {RD._et(now)}: {pulled[0]} credits spent, {pulled[1]} left.")
    print("Sources: MoneyLine prices (FanDuel/DraftKings + consensus), MoneyLine injury reports (UNOFFICIAL, not "
          "inactives), starting QBs from books' passing lines.\n")
    av_all, ignored = (RD.load_analysts(args.analysts, now) if args.analysts else (None, 0))
    from . import predlog as PL
    versions, mismatched = PL.live_versions(cfg, arts, getattr(eng, "prop_params", None))
    for m in mismatched:
        print(f"PREDICTION LOG: {m}")
    max_age = cfg["data"]["odds_max_age_minutes"]
    saved_l, saved_f, preds = [], [], []
    for g in games:
        o = offers[offers["event_id"] == g["eventId"]]
        gid = o["game_id"].dropna().iloc[0] if len(o) and o["game_id"].notna().any() else None
        if gid is None:
            print(f"=== {g['label']}: no prices returned ===\n")
            continue
        teams = [g["away"], g["home"]]
        flags, fpass = RD.gap_bets(o, cfg, now, gate, teams, g["eventId"], gid, cands)
        av = RD.analysts_for_game(av_all, g) if av_all is not None else None
        leans, lpass = RD.build_leans(cands, o, gate, hist.get(g["eventId"]), teams, g["eventId"], gid, recent, av)
        game_rows = PL.rows_for_game(cands, o, gate, av, teams, g["eventId"], gid, now,
                                     getattr(eng, "novig_method", "no-vig"), versions, max_age,
                                     analysts_checked=bool(args.analysts))
        RD.attach_qualification(leans, game_rows, max_age)
        print(RD.card(g, gate, o, flags, leans, fpass + lpass, hist.get(g["eventId"]), cfg, av, ignored,
                      analysts_checked=bool(args.analysts)))
        print("\n".join(PL.qualifying_lines(game_rows)) + "\n")
        saved_l.append((g, gid, leans)); saved_f.append((g, flags))
        preds += game_rows
    if not args.no_save:
        n = RD.save_picks(saved_l, saved_f, now)       # de-duplicated: a re-render never saves a pick twice
        print(f"saved {n} new pick(s) to {RD.PICKS_FILE}")
        written, skipped = PL.append(preds)
        clean = sum(1 for r in preds if r["evidence"] == "clean")
        champ = {v for v, s in PL.load_versions().items() if s.get("role") == "champion" and not s.get("retired")}
        q = sum(1 for r in preds if r["qualifies"] and r["evidence"] == "clean" and r["version"] in champ)
        print(f"prediction log: {written} new row(s), {skipped} already logged (original decisions kept); "
              f"{clean} clean evidence, {len(preds) - clean} not evidence (stale or pre-freeze odds); "
              f"{q} champion pick(s) qualify under {PL.QUAL_RULE}; none is validated")


def cmd_grade_picks(args, cfg, store):
    """Grade saved rundown picks from nflverse (0 MoneyLine credits)."""
    from . import rundown as RD
    from .data.nflverse import fetch
    if not RD.PICKS_FILE.exists():
        print("No saved picks yet.")
        return
    picks = pd.read_csv(RD.PICKS_FILE)
    d = _data(cfg, store, args.offline)
    snaps = None
    try:
        dc = cfg["data"]
        snaps = pd.read_csv(fetch("snaps", cfg["general"]["raw_dir"], dc["nflverse_base"],
                                  current_season(pd.Timestamp.now(tz="UTC")), dc["cache_max_age_hours"],
                                  offline=args.offline), low_memory=False)
    except Exception as e:
        print(f"snap counts unavailable ({e}): players with no stat line stay in review")
    print(RD.record_text(RD.grade_picks(picks, d["games"], d.get("stats"), snaps)))


def cmd_evaluate(args, cfg, store):
    """Grade the prospective prediction log from nflverse (0 credits) and report accuracy and returns separately."""
    from . import predlog as PL
    from .data.nflverse import fetch
    if not PL.PRED_FILE.exists():
        print("No prediction log yet: it fills when rundowns are run.")
        return
    raw = pd.read_csv(PL.PRED_FILE)
    max_age = cfg["data"]["odds_max_age_minutes"]
    specs = PL.load_versions()
    why = [PL.evidence_class(r, specs[r["version"]], max_age) if r["version"] in specs else "excluded: unknown version"
           for r in raw.to_dict("records")]
    excluded = pd.Series([w for w in why if w != "clean"]).value_counts().to_dict()
    d = PL.prospective(raw, max_age)
    data = _data(cfg, store, args.offline)
    snaps = None
    try:
        dc = cfg["data"]
        snaps = pd.read_csv(fetch("snaps", cfg["general"]["raw_dir"], dc["nflverse_base"],
                                  current_season(pd.Timestamp.now(tz="UTC")), dc["cache_max_age_hours"],
                                  offline=args.offline), low_memory=False)
    except Exception as e:
        print(f"snap counts unavailable ({e}): players with no stat line stay in review")
    g = PL.grade(d, data["games"], data.get("stats"), snaps)
    print(PL.report(PL.evaluate(g), int(g["result"].isin(["pending", "review"]).sum()),
                    int((g["result"] == "void").sum()), excluded))


def cmd_report_paper(args, cfg, store):
    from . import paper
    text = paper.breakdown_text(paper.paper_breakdown(store))
    print(text)
    if args.webhook:
        from nfl_parlay_bot import send_webhook
        send_webhook(args.webhook, text)


def cmd_status(args, cfg, store):
    log_ = store.df("SELECT source, MAX(ingested_at) AS last, SUM(rows) AS rows, MAX(is_demo) AS demo "
                    "FROM ingestion_log GROUP BY source")
    print("data provenance:\n", log_.to_string(index=False) if not log_.empty else "  nothing ingested")
    b = store.df("SELECT status, COALESCE(notes,'') LIKE 'shadow%' AS shadow, COUNT(*) n, SUM(stake) stake, "
                 "SUM(profit) profit FROM paper_bets GROUP BY 1, 2")
    print("\npaper ledger:\n", b.to_string(index=False) if not b.empty else "  empty")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nflbet", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config")
    ap.add_argument("--log", default="INFO")
    ap.add_argument("--offline", action="store_true", help="use cached data only")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fetch-data")
    p = sub.add_parser("backtest-games"); p.add_argument("--quick", action="store_true", help="skip hyperparameter search")
    sub.add_parser("backtest-props")
    p = sub.add_parser("ingest-odds"); p.add_argument("--api", action="store_true", help="The Odds API")
    p.add_argument("--moneyline", action="store_true", help="MoneyLine Sports API (mlapi.bet)"); p.add_argument("--csv")
    p.add_argument("--single", action="store_true",
                   help="MoneyLine single-game endpoints for games kicking off in the next 100 min (~7 credits a game)")
    p.add_argument("--no-props", action="store_true")
    p = sub.add_parser("demo"); p.add_argument("--days", type=float, default=7)
    p = sub.add_parser("slate"); p.add_argument("--hours", type=float, default=120)
    p.add_argument("--demo-only", action="store_true"); p.add_argument("--include-demo", action="store_true")
    p.add_argument("--now", help="evaluate as of this UTC time (ISO); defaults to now")
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--webhook", help="post the slate (picks first) to this Discord/Slack webhook")
    p.add_argument("--only-if-picks", action="store_true", help="with --webhook: post only when there are picks")
    p = sub.add_parser("parlay"); p.add_argument("--rec", required=True, help="comma-separated recommendation ids")
    p.add_argument("--quote", type=float, help="the sportsbook's actual parlay price (American)")
    p.add_argument("--stake", type=float, default=0.0)
    sub.add_parser("settle")
    p = sub.add_parser("price-prop", help="one-off model probability for a prop, with guards and a trust label")
    p.add_argument("--player", required=True); p.add_argument("--market", required=True,
                   help="receptions | receiving_yards | rushing_yards | passing_yards | passing_tds")
    p.add_argument("--side", required=True, choices=["over", "under"]); p.add_argument("--line", type=float, required=True)
    p = sub.add_parser("pull-history", help="pull consensus odds history for finished windows (1 credit/event)")
    p.add_argument("--from-dir", help="ingest saved raw history files instead of calling the API (0 credits)")
    p.add_argument("--raw-dir", help="where raw files are saved (default data/history/raw)")
    p = sub.add_parser("scorecard", help="model vs market log loss on every priced prop line")
    p.add_argument("--label", default="latest"); p.add_argument("--reps", type=int, default=10000)
    p = sub.add_parser("report-paper", help="paper results by market / side / line size")
    p.add_argument("--webhook", help="also post the table to this Discord/Slack webhook")
    p = sub.add_parser("autopilot", help="decide whether this scheduled run should pull odds")
    p.add_argument("--now", help="evaluate as of this UTC time (ISO)")
    sub.add_parser("status")
    p = sub.add_parser("rundown", help="on-demand betting rundown (single-game pulls, ~10 credits a game, cap 60)")
    p.add_argument("--game", help="one game: team abbreviation or name (default: today's remaining games, ET)")
    p.add_argument("--cap", type=int, default=60, help="credit cap per rundown (default 60)")
    p.add_argument("--dry-run", action="store_true", help="plan and credit cost only (1 credit for the schedule)")
    p.add_argument("--no-save", action="store_true", help="do not append the leans to picks/rundown_picks.csv")
    p.add_argument("--db", default="data/rundown.sqlite", help="scratch database for rundown pulls (not the paper ledger)")
    p.add_argument("--analysts", help="CSV of this week's analyst picks from the web search: "
                   "game,market,player,side,point,source,date,url,recycled")
    p.add_argument("--no-pull", action="store_true", help="re-render from the last pull (0 credits)")
    p.add_argument("--import-pull", help="decrypted pull file from the gateway workflow (with --no-pull; 0 credits)")
    sub.add_parser("grade-picks", help="grade saved rundown picks from nflverse (0 credits)")
    sub.add_parser("evaluate", help="prospective evaluation of frozen model versions from the prediction log (0 credits)")
    args = ap.parse_args(argv)
    setup_logging(args.log)
    cfg = load_config(args.config)
    store = Store(cfg["general"]["db_path"])
    {"fetch-data": cmd_fetch, "backtest-games": cmd_backtest_games, "backtest-props": cmd_backtest_props,
     "ingest-odds": cmd_ingest, "demo": cmd_demo, "slate": cmd_slate, "parlay": cmd_parlay,
     "settle": cmd_settle, "status": cmd_status, "autopilot": cmd_autopilot,
     "report-paper": cmd_report_paper, "pull-history": cmd_pull_history, "scorecard": cmd_scorecard, "price-prop": cmd_price_prop,
     "rundown": cmd_rundown, "grade-picks": cmd_grade_picks,
     "evaluate": cmd_evaluate}[args.cmd](args, cfg, store)


if __name__ == "__main__":
    main()
