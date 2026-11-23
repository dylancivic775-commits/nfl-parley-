"""Read-only data access and content hashing for evaluation provenance."""
from __future__ import annotations

import hashlib
import sqlite3
import subprocess
from pathlib import Path
from typing import Optional

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]


def ro_connect(path) -> sqlite3.Connection:
    """Open a SQLite file READ-ONLY (``mode=ro``): any write raises. ``Store`` is never used here because it
    runs CREATE statements on open."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(p)
    return sqlite3.connect(f"file:{p.resolve()}?mode=ro", uri=True)


def read_sql(path, sql: str, params: tuple = ()) -> pd.DataFrame:
    con = ro_connect(path)
    try:
        return pd.read_sql_query(sql, con, params=params)
    finally:
        con.close()


def frame_sha256(df: pd.DataFrame, cols: Optional[list] = None) -> str:
    """Order-independent content hash of a frame (rows sorted on all columns, CSV bytes)."""
    if df is None or len(df) == 0:
        return hashlib.sha256(b"").hexdigest()
    x = df[cols] if cols else df
    x = x.reindex(sorted(x.columns), axis=1)
    x = x.astype(str).sort_values(list(x.columns)).reset_index(drop=True)
    return hashlib.sha256(x.to_csv(index=False).encode()).hexdigest()


def file_sha256(path) -> Optional[str]:
    p = Path(path)
    if not p.exists():
        return None
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_state() -> dict:
    """Commit, branch and whether tracked files differ from it (results from a dirty tree are not reproducible)."""
    def run(*a):
        try:
            return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception:
            return ""
    return {"commit": run("rev-parse", "HEAD"), "branch": run("rev-parse", "--abbrev-ref", "HEAD"),
            "dirty_tracked_files": [l[3:] for l in run("status", "--porcelain", "--untracked-files=no").splitlines()],
            # code that ran but is not in the commit (e.g. this framework before it is committed)
            "untracked_code_files": [l[3:] for l in run("status", "--porcelain", "--untracked-files=all", "--",
                                                        "nflbet", "tests", "config", "research").splitlines()
                                     if l.startswith("??")]}


def source_hashes() -> dict:
    """SHA-256 of every research module and the config: identifies the exact code that produced a run, committed
    or not."""
    files = sorted((ROOT / "nflbet" / "research").glob("*.py")) + [ROOT / "config" / "default.toml"]
    return {str(f.relative_to(ROOT)): file_sha256(f) for f in files}
