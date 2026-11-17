"""SQLite store. Snapshots are append-only: a new price is a new row, never an update.

Tables
------
ingestion_log      one row per fetch/import (source, location, sha256, row count, is_demo)
odds_snapshots     one row per (book, market, outcome, player, point) price observation
recommendations    every evaluated candidate (eligible, watchlist or pass) with reasons
paper_bets         paper ledger, including parlays (legs as JSON), and settlement
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, List, Optional

import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS ingestion_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    location TEXT,
    ingested_at TEXT NOT NULL,
    rows INTEGER,
    sha256 TEXT,
    is_demo INTEGER NOT NULL DEFAULT 0,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS odds_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ingestion_id INTEGER REFERENCES ingestion_log(id),
    source TEXT NOT NULL,
    is_demo INTEGER NOT NULL DEFAULT 0,
    event_id TEXT NOT NULL,
    game_id TEXT,
    commence_time TEXT NOT NULL,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    book TEXT NOT NULL,
    market TEXT NOT NULL,
    outcome TEXT NOT NULL,
    player TEXT NOT NULL DEFAULT '',
    point REAL,
    price_american REAL NOT NULL,
    price_decimal REAL NOT NULL,
    published_at TEXT,
    ingested_at TEXT NOT NULL,
    provider_fetched_at TEXT         -- when the provider last polled the book (freshness), if supplied
);
-- NULL point/published_at must still deduplicate (plain UNIQUE treats NULLs as distinct)
CREATE UNIQUE INDEX IF NOT EXISTS ux_odds_dedupe ON odds_snapshots(
    source, event_id, book, market, outcome, player, COALESCE(point, -99999), COALESCE(published_at, ''), ingested_at);
CREATE INDEX IF NOT EXISTS ix_odds_event ON odds_snapshots(event_id, market, book);
CREATE INDEX IF NOT EXISTS ix_odds_game ON odds_snapshots(game_id);
CREATE TABLE IF NOT EXISTS recommendations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    model_version TEXT NOT NULL,
    is_demo INTEGER NOT NULL DEFAULT 0,
    game_id TEXT,
    event_id TEXT,
    commence_time TEXT,
    matchup TEXT,
    market TEXT,
    selection TEXT,
    player TEXT,
    point REAL,
    book TEXT,
    price_american REAL,
    price_published_at TEXT,
    price_ingested_at TEXT,
    model_prob REAL,
    model_push REAL,
    prob_sd REAL,
    market_prob REAL,
    final_prob REAL,
    conservative_prob REAL,
    ev REAL,
    conservative_ev REAL,
    fair_american REAL,
    min_american REAL,
    status TEXT NOT NULL,
    reasons TEXT,
    factors TEXT,
    stake REAL
);
CREATE TABLE IF NOT EXISTS paper_bets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    recommendation_id INTEGER,
    run_id TEXT,
    model_version TEXT,
    is_demo INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL,              -- single | parlay
    game_id TEXT,
    commence_time TEXT,
    description TEXT NOT NULL,
    legs TEXT NOT NULL,              -- JSON list of legs
    book TEXT,
    price_american REAL NOT NULL,
    stake REAL NOT NULL,
    final_prob REAL,
    ev REAL,
    status TEXT NOT NULL DEFAULT 'open',   -- open | settled
    result TEXT,                     -- win | loss | push | void
    profit REAL,
    settled_at TEXT,
    closing_price_american REAL,     -- for CLV, when a timestamped closing snapshot exists
    notes TEXT
);
CREATE TABLE IF NOT EXISTS history_pulls (
    event_id TEXT PRIMARY KEY,
    game_id TEXT,
    kickoff TEXT,
    fetched_at TEXT,
    snapshots INTEGER,
    rows INTEGER,
    closing_rows INTEGER,
    status TEXT,                     -- ok | empty (history already deleted / no pre-kick snapshot) | error
    raw_path TEXT
);
CREATE TABLE IF NOT EXISTS closing_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL,
    game_id TEXT,
    kickoff TEXT,
    snapshot_at TEXT,                -- last consensus snapshot strictly before kickoff
    minutes_before_kickoff REAL,
    market TEXT NOT NULL,
    alternate INTEGER NOT NULL DEFAULT 0,
    player TEXT NOT NULL DEFAULT '',
    player_id TEXT,
    point REAL,
    outcome TEXT NOT NULL,           -- provider outcome: Over/Under or team name
    avg_price REAL,
    best_price REAL,
    best_book TEXT,
    fair_odds REAL,                  -- consensus no-vig price (null for one-sided lines)
    fair_prob REAL,
    book_count INTEGER
);
CREATE TABLE IF NOT EXISTS role_reports (    -- injury / availability observations for the pre-pick role check
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT,
    team TEXT NOT NULL,
    player TEXT NOT NULL,            -- '__report__' marks that a team injury report was fetched
    position TEXT,
    status TEXT,                     -- report status (Out, Doubtful, ...) or prop availability (active, unknown, ...)
    source TEXT NOT NULL,            -- injury_report | props
    markets TEXT,                    -- props: market types offered for the player (passing lines name the starter)
    last_changed_at TEXT,            -- provider observation time of the status change (injury reports)
    fetched_at TEXT,
    ingested_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_role_team ON role_reports(team, source, ingested_at);
CREATE UNIQUE INDEX IF NOT EXISTS ux_closing ON closing_lines(event_id, market, alternate, player, COALESCE(point, -99999), outcome);
"""


class Store:
    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(odds_snapshots)")}
        if "size_available" not in cols:      # dollars available at the price (exchanges), when reported
            self.conn.execute("ALTER TABLE odds_snapshots ADD COLUMN size_available REAL")
            self.conn.commit()
        if "provider_fetched_at" not in cols:  # migrate databases created before this column existed
            self.conn.execute("ALTER TABLE odds_snapshots ADD COLUMN provider_fetched_at TEXT")
            self.conn.commit()
        # CLV columns (closing consensus no-vig probability for the same line and side)
        # role check label (ROLE_CHECKED / ROLE_FLAGGED / ROLE_UNVERIFIED / ROLE_BLOCKED) and its notes
        for table, extra in (("recommendations", ("close_fair_prob REAL", "clv_price_pp REAL", "clv_move_pp REAL",
                                                  "role_status TEXT", "role_notes TEXT")),
                             ("paper_bets", ("close_fair_prob REAL", "clv_price_pp REAL", "clv_move_pp REAL",
                                             "role_status TEXT"))):
            have = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            for col in extra:
                if col.split()[0] not in have:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
        self.conn.commit()

    @contextmanager
    def tx(self):
        try:
            yield self.conn
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def log_ingestion(self, source: str, location: str, ingested_at: str, rows: int,
                      sha256: str = "", is_demo: bool = False, notes: str = "") -> int:
        with self.tx() as c:
            cur = c.execute(
                "INSERT INTO ingestion_log(source, location, ingested_at, rows, sha256, is_demo, notes) "
                "VALUES (?,?,?,?,?,?,?)", (source, location, ingested_at, rows, sha256, int(is_demo), notes))
            return int(cur.lastrowid)

    def insert_snapshots(self, rows: Iterable[dict], ingestion_id: Optional[int] = None) -> int:
        cols = ["source", "is_demo", "event_id", "game_id", "commence_time", "home_team", "away_team",
                "book", "market", "outcome", "player", "point", "price_american", "price_decimal",
                "published_at", "ingested_at", "provider_fetched_at", "size_available"]
        n = 0
        with self.tx() as c:
            for r in rows:
                vals = [r.get(k) for k in cols]
                vals[1] = int(bool(vals[1]))
                vals[10] = vals[10] or ""
                cur = c.execute(
                    f"INSERT OR IGNORE INTO odds_snapshots(ingestion_id, {', '.join(cols)}) "
                    f"VALUES (?, {', '.join('?' * len(cols))})", [ingestion_id] + vals)
                n += cur.rowcount
        return n

    def snapshots(self, game_ids: Optional[List[str]] = None, as_of: Optional[str] = None) -> pd.DataFrame:
        """All snapshots ingested at or before ``as_of`` (ISO UTC). Leakage guard: never returns later rows."""
        q = "SELECT * FROM odds_snapshots WHERE 1=1"
        params: list = []
        if as_of:
            q += " AND ingested_at <= ?"
            params.append(as_of)
        if game_ids:
            q += f" AND game_id IN ({','.join('?' * len(game_ids))})"
            params += list(game_ids)
        return pd.read_sql_query(q, self.conn, params=params)

    def insert(self, table: str, row: dict) -> int:
        keys = list(row)
        vals = [json.dumps(v) if isinstance(v, (list, dict)) else v for v in row.values()]
        with self.tx() as c:
            cur = c.execute(f"INSERT INTO {table}({', '.join(keys)}) VALUES ({', '.join('?' * len(keys))})", vals)
            return int(cur.lastrowid)

    def update(self, table: str, row_id: int, **fields) -> None:
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self.tx() as c:
            c.execute(f"UPDATE {table} SET {sets} WHERE id = ?", list(fields.values()) + [row_id])

    def insert_role_rows(self, rows: Iterable[dict]) -> int:
        cols = ["event_id", "team", "player", "position", "status", "source", "markets", "last_changed_at",
                "fetched_at", "ingested_at"]
        n = 0
        with self.tx() as c:
            for r in rows:
                c.execute(f"INSERT INTO role_reports({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                          [r.get(k) for k in cols])
                n += 1
        return n

    def role_reports(self, as_of: Optional[str] = None) -> pd.DataFrame:
        q, params = "SELECT * FROM role_reports", ()
        if as_of:
            q, params = q + " WHERE ingested_at <= ?", (as_of,)
        return pd.read_sql_query(q, self.conn, params=params)

    def df(self, query: str, params: tuple = ()) -> pd.DataFrame:
        return pd.read_sql_query(query, self.conn, params=params)
