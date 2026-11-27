"""Append-only, hash-chained JSONL store. Each record carries ``prev_hash`` and ``hash`` = sha256 of the canonical JSON
of the record without ``hash``. ``verify`` recomputes every line, checks the links and (optionally) the per-run
manifests, so rewriting, reordering, inserting or truncating earlier lines is detected."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

GENESIS = "0" * 64


class KickoffError(ValueError):
    pass


class ChainError(ValueError):
    pass


def canon(rec: dict) -> str:
    return json.dumps(rec, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def rec_hash(rec: dict) -> str:
    return hashlib.sha256(canon({k: v for k, v in rec.items() if k != "hash"}).encode()).hexdigest()


def parse_utc(s: str) -> datetime:
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def read(path: Path) -> List[dict]:
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def head(path: Path) -> str:
    r = read(path)
    return r[-1]["hash"] if r else GENESIS


def append(path: Path, records: List[dict], check_kickoff: bool = True) -> List[dict]:
    """Append records, linking each to the previous hash. Predictions (``check_kickoff``) refuse any record whose game
    kickoff is <= its created_at; nothing is written if any record is refused. Existing lines are never touched."""
    p = Path(path)
    existing = read(p)
    if existing:
        verify(p)                         # never extend a broken chain
    prev = existing[-1]["hash"] if existing else GENESIS
    out = []
    for r in records:
        r = dict(r)
        if check_kickoff:
            if parse_utc(r["game"]["kickoff_utc"]) <= parse_utc(r["created_at"]):
                raise KickoffError(f"refusing {r['game']['game_id']}: kickoff {r['game']['kickoff_utc']} <= "
                                   f"created_at {r['created_at']}")
        r["prev_hash"] = prev
        r["hash"] = rec_hash(r)
        prev = r["hash"]
        out.append(r)
    if out:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8", newline="\n") as f:
            for r in out:
                f.write(canon(r) + "\n")
    return out


def verify(path: Path, manifest_dir: Optional[Path] = None) -> dict:
    """Raise ChainError on any inconsistency. Returns {"n": records, "head": hash}."""
    recs = read(path)
    prev = GENESIS
    for i, r in enumerate(recs):
        if r.get("prev_hash") != prev:
            raise ChainError(f"line {i + 1}: prev_hash mismatch (earlier line removed, reordered or inserted)")
        if rec_hash(r) != r.get("hash"):
            raise ChainError(f"line {i + 1}: hash mismatch (record modified)")
        prev = r["hash"]
    if manifest_dir is not None and Path(manifest_dir).exists():
        by_hash = {r["hash"]: i for i, r in enumerate(recs)}
        for m in sorted(Path(manifest_dir).glob("*.json")):
            mm = json.loads(m.read_text(encoding="utf-8"))
            if mm.get("store") != Path(path).name:
                continue
            if mm["n_records"] == 0:
                continue
            if by_hash.get(mm["last_hash"]) != mm["last_index"]:
                raise ChainError(f"manifest {m.name}: last_hash not at index {mm['last_index']} (truncated or rewritten)")
            if by_hash.get(mm["first_hash"]) != mm["first_index"]:
                raise ChainError(f"manifest {m.name}: first_hash not at index {mm['first_index']}")
    return {"n": len(recs), "head": prev}
