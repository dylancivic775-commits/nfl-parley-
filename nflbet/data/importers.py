"""Load odds snapshots from the Odds API, a CSV file, or demo fixtures into the store.

CSV format (header required; times must include a zone, e.g. 2026-11-15T18:00:00Z):
  event_id,commence_time,home_team,away_team,book,market,outcome,player,point,price_american,
  published_at,ingested_at
market: moneyline|spread|total|player_receptions|player_reception_yds|player_rush_yds|player_pass_yds|
        player_pass_tds
outcome: home|away (moneyline, spread), over|under (total, props). Spread point is for that outcome.
"""
from __future__ import annotations

import csv
import hashlib
import logging
from pathlib import Path
from typing import List, Tuple

import pandas as pd

from ..storage import Store
from ..timeutil import iso, utcnow
from .validate import match_games, validate_rows

log = logging.getLogger(__name__)


def ingest_rows(store: Store, rows: List[dict], games: pd.DataFrame, source: str, location: str,
                is_demo: bool = False) -> Tuple[int, List[dict]]:
    for r in rows:
        r["source"] = source
        r["is_demo"] = is_demo
    good, bad = validate_rows(rows)
    good = match_games(good, games)
    unmatched = [r for r in good if r["game_id"] is None]
    for r in unmatched:
        bad.append({"row": f"{r['event_id']} {r['away_team']}@{r['home_team']}",
                    "reason": "no scheduled game within 36h of commence_time"})
    good = [r for r in good if r["game_id"] is not None]
    sha = hashlib.sha256(repr(rows).encode()).hexdigest()
    ing_id = store.log_ingestion(source, location, iso(utcnow()), len(good), sha, is_demo,
                                 notes=f"{len(bad)} rejected")
    n = store.insert_snapshots(good, ing_id)
    for b in bad[:20]:
        log.warning("rejected odds row: %s (%s)", b["reason"], b["row"])
    return n, bad


def import_csv(store: Store, path: str, games: pd.DataFrame, is_demo: bool = False) -> Tuple[int, List[dict]]:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return ingest_rows(store, rows, games, "demo-fixture" if is_demo else f"csv:{Path(path).name}",
                       str(path), is_demo)


def import_odds_api(store: Store, games: pd.DataFrame, props: bool = True, hours: float = 96) -> int:
    from .odds_api import OddsApi
    api = OddsApi()
    rows = api.current_game_odds()
    total, _ = ingest_rows(store, rows, games, "the-odds-api", "odds:featured")
    if props:
        now = pd.Timestamp.now(tz="UTC")
        for ev in api.events():
            ct = pd.Timestamp(ev["commence_time"])
            if now < ct <= now + pd.Timedelta(hours=hours):
                n, _ = ingest_rows(store, api.current_props(ev["id"]), games, "the-odds-api",
                                   f"odds:props:{ev['id']}")
                total += n
    log.info("odds api credits remaining: %s", api.remaining)
    return total


def events_in_window(store: Store, now: pd.Timestamp, within_min: float) -> pd.DataFrame:
    """Events we know of (from earlier pulls) kicking off in (now, now + within_min]."""
    ev = store.df("SELECT event_id, MAX(commence_time) AS commence_time FROM odds_snapshots WHERE is_demo = 0 "
                  "GROUP BY event_id")
    if ev.empty:
        return ev
    ev["kickoff"] = pd.to_datetime(ev["commence_time"], utc=True)
    return ev[(ev["kickoff"] > now) & (ev["kickoff"] <= now + pd.Timedelta(minutes=within_min))]


def import_moneyline(store: Store, games: pd.DataFrame, cfg: dict, props: bool = True, single: bool = False,
                     within_min: float = 100) -> dict:
    from .moneyline import MoneyLine, fetch, fetch_events
    mc = cfg["moneyline"]
    books = set(mc["books"])
    if single:
        now = pd.Timestamp.now(tz="UTC")
        ev = events_in_window(store, now, within_min)
        ids = list(ev["event_id"]) if len(ev) else []
        if not ids:   # no earlier pull knows the event: look it up (1 credit)
            api = MoneyLine(reserve=mc["credit_reserve"])
            for e in api.events_between(now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                        (now + pd.Timedelta(minutes=within_min)).strftime("%Y-%m-%dT%H:%M:%SZ")):
                if pd.Timestamp(e["startTime"]) > now:
                    ids.append(e["eventId"])
        rc, lg = cfg.get("role_check", {}), cfg.get("lineup_gate", {})
        res = fetch_events(ids, mc["prop_markets"], books, mc["credit_reserve"], props=props,
                           injuries=bool((rc.get("enabled", True) and rc.get("injury_reports_single", True))
                                         or lg.get("enabled", False)))
    else:
        lg = cfg.get("lineup_gate", {})
        res = fetch(mc["prop_markets"] if props else [], books, mc["credit_reserve"],
                    lineup_within_min=lg.get("window_minutes", 100) if lg.get("enabled", False) else None)
    horizon = pd.Timestamp.now(tz="UTC") + pd.Timedelta(days=mc.get("max_days_ahead", 8))
    res["rows"] = [r for r in res["rows"] if pd.Timestamp(r["commence_time"]) <= horizon]
    # props: keep only lines that one of the user's books quotes (others cannot benchmark an actionable price)
    mine = set(mc.get("prop_lines_for_books", [cfg["odds"]["primary_book"]]))
    fd = {(r["event_id"], r["market"], r["player"], r["point"]) for r in res["rows"]
          if r["book"] in mine and r["market"].startswith("player_")}
    res["rows"] = [r for r in res["rows"] if not r["market"].startswith("player_")
                   or (r["event_id"], r["market"], r["player"], r["point"]) in fd]
    n, bad = ingest_rows(store, res["rows"], games, "moneyline", "mlapi.bet/v1")
    roles = store.insert_role_rows(res.get("roles", []))
    return {"inserted": n, "role_rows": roles, "rejected": len(bad), "credits_spent": res["credits_spent"],
            "credits_remaining": res["credits_remaining"], "props_skipped": res["skipped"]}
