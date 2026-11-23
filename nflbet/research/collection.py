"""Manual MoneyLine collection with a reviewable plan and an append-only response archive."""
from __future__ import annotations

import argparse
from contextlib import closing
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import sqlite3
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pandas as pd

from ..data import moneyline as ML
from .data_access import ro_connect

COST = {"odds": 3, "player-props": 4, "odds-history": 1}
STAGES = ("decision", "close", "history")


def timestamp(value):
    t = pd.Timestamp(value)
    if pd.isna(t) or t.tzinfo is None:
        raise ValueError("a timezone-aware timestamp is required")
    return t.tz_convert("UTC")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def plan(capture, stage, events, markets, books, cfg, balance, budget):
    if not capture or stage not in STAGES or not events or not markets or not books:
        raise ValueError("capture ID, stage, events, markets and books are required")
    if set(markets) - (ML.GAME_MARKETS.keys() | ML.PROP_MARKETS):
        raise ValueError("unknown market")
    if any(not isinstance(b, str) or not b.strip() for b in books):
        raise ValueError("blank sportsbook ID")
    if any(not re.fullmatch(r"[a-zA-Z0-9_-]+", eid) for eid in events):
        raise ValueError("invalid MoneyLine event ID")
    endpoints = []
    if stage == "history":
        endpoints.append("odds-history")
    else:
        if ML.GAME_MARKETS.keys() & set(markets):
            endpoints.append("odds")
        if ML.PROP_MARKETS & set(markets):
            endpoints.append("player-props")
    calls = [{"event_id": eid, "kickoff": timestamp(ko).isoformat(), "endpoint": endpoint,
              "estimated_credits": COST[endpoint]}
             for eid, ko in sorted(events.items()) for endpoint in endpoints]
    cost = sum(c["estimated_credits"] for c in calls)
    reserve = max(150, int(cfg["moneyline"]["credit_reserve"]))
    if not cost <= budget <= 60 or balance - cost < reserve:
        raise ValueError(f"estimated cost {cost}, budget {budget} (maximum 60), "
                         f"balance {balance}, required reserve {reserve}")
    age = float(cfg["data"]["odds_max_age_minutes"])
    window = float(cfg["paper"]["close_window_minutes"])
    if not (math.isfinite(age) and age > 0 and math.isfinite(window) and window > 0):
        raise ValueError("freshness and close windows must be finite and positive")
    return {"version": 1, "provider": ML.BASE, "capture": capture, "stage": stage,
            "markets": sorted(set(markets)), "books": sorted(set(books)), "balance": balance,
            "budget": budget, "reserve": reserve, "estimated_credits": cost, "calls": calls,
            "age_minutes": age, "close_minutes": window}


def plan_id(p):
    return sha256(canonical(p).encode()).hexdigest()


def in_window(stage, now, kickoff, close_minutes):
    minutes = (kickoff - now).total_seconds() / 60
    if stage == "history":
        return -48 * 60 <= minutes <= -3 * 60
    if stage == "close":
        return 0 < minutes <= close_minutes
    return minutes > 0


def request(call, key):
    endpoint = call["endpoint"]
    url = f"{ML.BASE}/events/{call['event_id']}/{endpoint}"
    if endpoint == "odds-history":
        url += "?limit=2000"
    req = Request(url, headers={"x-api-key": key, "Accept": "application/json",
                                "User-Agent": "nflbet-research/0.1"})
    try:
        with urlopen(req, timeout=60) as response:
            return response.status, response.headers, response.read()
    except HTTPError as response:
        with response:
            return response.code, response.headers, response.read()


def credits(headers, name):
    value = headers.get(name)
    return int(value) if value is not None and value.isascii() and value.isdecimal() else None


def collect(p, approval, archive, *, fetch=request, clock=lambda: pd.Timestamp.now(tz="UTC")):
    """Each request is durably claimed before calling. An ambiguous attempt cannot be retried in-place."""
    pid = plan_id(p)
    if approval != pid:
        raise ValueError("approval must match the reviewed plan SHA-256")
    key = os.environ.get("MONEYLINE_API_KEY")
    if not key:
        raise ValueError("MONEYLINE_API_KEY is required for approved collection")
    for call in p["calls"]:
        if not in_window(p["stage"], clock(), timestamp(call["kickoff"]), p["close_minutes"]):
            raise ValueError(f"{call['event_id']} is outside the {p['stage']} collection window")

    archive = Path(archive)
    archive.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(archive)) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS plans (id TEXT PRIMARY KEY, spec TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS attempts (
                plan_id TEXT NOT NULL, seq INTEGER NOT NULL, started_at TEXT NOT NULL,
                received_at TEXT, code INTEGER, spent INTEGER, remaining INTEGER, sha256 TEXT, body BLOB,
                PRIMARY KEY (plan_id, seq)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_inflight ON attempts ((1)) WHERE received_at IS NULL;
        """)
        with db:
            db.execute("INSERT OR IGNORE INTO plans VALUES (?, ?)", (pid, canonical(p)))
        balance, spent = p["balance"], 0
        for seq, call in enumerate(p["calls"]):
            started = clock()
            if not in_window(p["stage"], started, timestamp(call["kickoff"]), p["close_minutes"]):
                raise ValueError(f"{call['event_id']} collection window elapsed")
            estimate = call["estimated_credits"]
            # Read the latest local account observation while holding the write lock, then claim the call.
            db.execute("BEGIN IMMEDIATE")
            with db:
                previous = db.execute("SELECT remaining FROM attempts ORDER BY rowid DESC LIMIT 1").fetchone()
                if previous is not None:
                    if previous[0] is None:
                        raise ValueError("last request has no confirmed remaining balance; reconcile before continuing")
                    balance = min(balance, previous[0])
                if spent + estimate > p["budget"] or balance - estimate < p["reserve"]:
                    raise ValueError("next request exceeds credit budget or reserve")
                try:
                    db.execute("INSERT INTO attempts (plan_id, seq, started_at) VALUES (?, ?, ?)",
                               (pid, seq, started.isoformat()))
                except sqlite3.IntegrityError as e:
                    raise ValueError("request was already attempted or another request is in flight") from e

            # No automatic retries. A failed or interrupted request may already have consumed credits.
            status, headers, body = fetch(call, key)
            received = clock()
            actual = credits(headers, "X-Credits-Cost")
            remaining = credits(headers, "X-Credits-Remaining")
            with db:
                db.execute("""UPDATE attempts SET received_at=?, code=?, spent=?, remaining=?, sha256=?, body=?
                              WHERE plan_id=? AND seq=?""",
                           (received.isoformat(), status, actual, remaining, sha256(body).hexdigest(), body, pid, seq))
            if status != 200:
                raise ValueError(f"{call['event_id']} {call['endpoint']} returned HTTP {status}")
            if actual is None or remaining is None:
                raise ValueError("provider omitted credit accounting; collection stopped")
            if actual > estimate or remaining < p["reserve"]:
                raise ValueError("provider credit use differed from the approved bounds; collection stopped")
            if json.loads(body).get("success", True) is not True:
                raise ValueError("provider reported failure")
            spent += actual
            balance = remaining
    return pid


def main(argv=None):
    from ..config import load_config
    from .market_replay import json_value, replay

    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    for mode in ("plan", "collect"):
        cmd = sub.add_parser(mode)
        cmd.add_argument("--capture", required=True, help="Unique ID for this manual capture")
        cmd.add_argument("--stage", required=True, choices=STAGES)
        cmd.add_argument("--events", type=Path, required=True, help="JSON object of event ID to kickoff timestamp")
        cmd.add_argument("--markets", default="player_reception_yds,player_receptions")
        cmd.add_argument("--books", default="fanduel,draftkings")
        cmd.add_argument("--balance", required=True, type=int, help="Current verified MoneyLine credit balance")
        cmd.add_argument("--budget", required=True, type=int, help="Maximum credits approved for this capture")
        if mode == "collect":
            cmd.add_argument("--approve", required=True)
            cmd.add_argument("--archive", required=True, type=Path)
    cmd = sub.add_parser("replay")
    cmd.add_argument("archive", type=Path)
    cmd.add_argument("--out", required=True, type=Path)
    args = ap.parse_args(argv)
    try:
        if args.command == "replay":
            with closing(ro_connect(args.archive)) as db:
                result = replay(db)
            with args.out.open("x") as fh:
                json.dump(result, fh, indent=2, allow_nan=False, default=json_value)
            print(args.out)
            return 0
        events = json.loads(args.events.read_text())
        if not isinstance(events, dict):
            raise ValueError("events must be a JSON object")
        p = plan(args.capture, args.stage, events, args.markets.split(","), args.books.split(","),
                 load_config(), args.balance, args.budget)
        if args.command == "plan":
            print(json.dumps({**p, "approval_sha256": plan_id(p)}, indent=2))
        else:
            print(collect(p, args.approve, args.archive))
    except (ValueError, OSError, sqlite3.Error, URLError) as e:
        ap.exit(1, f"{e}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
