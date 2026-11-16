"""MoneyLine consensus odds history -> closing lines (for CLV and the market-vs-model scorecard).

Source: GET /v1/events/{eventId}/odds-history (1 credit per event, verified 2026-11-16). Per the provider
docs, snapshots are taken every 20 min in the last 3 h before kickoff, every 60 min 3-24 h out, and history is
DELETED 48-72 h after kickoff, so it must be pulled soon after each game window.

Each snapshot row is a consensus across books: avgPrice, bestPrice/bestBook, bookCount and fairOdds (the
no-vig price of books quoting both sides; null for one-sided lines). Snapshots taken after kickoff are in-play
prices and are NEVER used: the close is the last snapshot strictly before kickoff, and only if it is within
``max_age_min`` of kickoff.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import pandas as pd

from .. import odds as O

GAME = {"moneyline", "spread", "total"}
PROPS = {"player_reception_yds", "player_receptions", "player_rush_yds", "player_pass_yds", "player_pass_tds"}


def base_market(market_type: str) -> tuple:
    """('player_reception_yds', True) for 'player_reception_yds_alternate'."""
    if market_type.endswith("_alternate"):
        return market_type[: -len("_alternate")], True
    return market_type, False


def fair_prob(fair_odds) -> Optional[float]:
    if fair_odds is None:
        return None
    try:
        return 1.0 / O.american_to_decimal(float(fair_odds))
    except (O.OddsError, ValueError):
        return None


def rows_from_payload(payload: dict) -> pd.DataFrame:
    """Flatten an odds-history response (the API 'data' object or the full body) to one row per market row."""
    data = payload.get("data", payload)
    out = []
    for snap in data.get("snapshots", []):
        for m in snap.get("markets", []):
            base, alt = base_market(m.get("marketType", ""))
            if base not in GAME | PROPS:
                continue
            out.append({"event_id": data.get("eventId") or snap.get("eventId"), "snapshot_at": snap["snapshotAt"],
                        "market": base, "alternate": int(alt), "outcome": str(m.get("outcome", "")),
                        "player": m.get("player") or "", "player_id": m.get("playerId") or "",
                        "point": m.get("point"), "avg_price": m.get("avgPrice"), "best_price": m.get("bestPrice"),
                        "best_book": m.get("bestBook"), "fair_odds": m.get("fairOdds"),
                        "book_count": m.get("bookCount")})
    df = pd.DataFrame(out)
    if not df.empty:
        df["snapshot_ts"] = pd.to_datetime(df["snapshot_at"], utc=True)
    return df


def closing_lines(rows: pd.DataFrame, kickoff: pd.Timestamp, max_age_min: float = 180) -> pd.DataFrame:
    """Last pre-kickoff snapshot per line. Lines whose last pre-kick quote is older than max_age_min are dropped
    (a close that old is not a close)."""
    if rows.empty:
        return rows
    kickoff = pd.Timestamp(kickoff)
    pre = rows[rows["snapshot_ts"] < kickoff]
    pre = pre[pre["snapshot_ts"] >= kickoff - pd.Timedelta(minutes=max_age_min)]
    if pre.empty:
        return pre
    key = ["market", "alternate", "player", "point", "outcome"]
    pre = pre.sort_values("snapshot_ts")
    close = pre.groupby(key, dropna=False).tail(1).copy()
    close["fair_prob"] = close["fair_odds"].map(fair_prob)
    close["minutes_before_kickoff"] = (kickoff - close["snapshot_ts"]).dt.total_seconds() / 60
    return close.reset_index(drop=True)


def save_raw(body: bytes, out_dir: str, event_id: str, kickoff: pd.Timestamp) -> Path:
    p = Path(out_dir)
    p.mkdir(parents=True, exist_ok=True)
    f = p / f"hist_{pd.Timestamp(kickoff).strftime('%Y-%m-%d')}_{event_id}.json.gz"
    with gzip.open(f, "wb") as fh:
        fh.write(body)
    return f


def load_raw(path: str) -> dict:
    with gzip.open(path, "rb") as fh:
        return json.loads(fh.read())


def events_due(store, now: pd.Timestamp, min_hours: float = 3.0, max_hours: float = 60.0) -> pd.DataFrame:
    """Events we priced that kicked off 3-60 h ago (history final, not yet deleted) and are not yet pulled."""
    ev = store.df("SELECT event_id, MAX(game_id) AS game_id, MAX(commence_time) AS commence_time, "
                  "MAX(home_team) AS home_team, MAX(away_team) AS away_team FROM odds_snapshots "
                  "WHERE is_demo = 0 GROUP BY event_id")
    if ev.empty:
        return ev
    ev["kickoff"] = pd.to_datetime(ev["commence_time"], utc=True)
    age = (now - ev["kickoff"]).dt.total_seconds() / 3600
    ev = ev[(age >= min_hours) & (age <= max_hours)]
    done = set(store.df("SELECT event_id FROM history_pulls WHERE status = 'ok'")["event_id"])
    return ev[~ev["event_id"].isin(done)]


def ingest(store, payload: dict, event_id: str, game_id: Optional[str], kickoff: pd.Timestamp,
           fetched_at: str, raw_path: str = "") -> int:
    rows = rows_from_payload(payload)
    close = closing_lines(rows, kickoff)
    n = 0
    with store.tx() as c:
        for r in close.itertuples():
            cur = c.execute(
                "INSERT OR REPLACE INTO closing_lines(event_id, game_id, kickoff, snapshot_at, minutes_before_kickoff, "
                "market, alternate, player, player_id, point, outcome, avg_price, best_price, best_book, fair_odds, "
                "fair_prob, book_count) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (event_id, game_id, pd.Timestamp(kickoff).strftime("%Y-%m-%dT%H:%M:%SZ"), r.snapshot_at,
                 float(r.minutes_before_kickoff), r.market, int(r.alternate), r.player, r.player_id,
                 None if pd.isna(r.point) else float(r.point), r.outcome, r.avg_price, r.best_price, r.best_book,
                 r.fair_odds, r.fair_prob, r.book_count))
            n += cur.rowcount
        c.execute("INSERT OR REPLACE INTO history_pulls(event_id, game_id, kickoff, fetched_at, snapshots, rows, "
                  "closing_rows, status, raw_path) VALUES (?,?,?,?,?,?,?,?,?)",
                  (event_id, game_id, pd.Timestamp(kickoff).strftime("%Y-%m-%dT%H:%M:%SZ"), fetched_at,
                   int(rows["snapshot_at"].nunique()) if not rows.empty else 0, int(len(rows)), int(len(close)),
                   "ok" if len(close) else "empty", raw_path))
    return n
