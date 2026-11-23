"""Append-only, hash-chained registry of every evaluated model variant.

Every predictor that is ever scored gets an entry the FIRST time it is evaluated (re-evaluating the same spec
adds no entry). Each line carries the SHA-256 of the previous line, so an edited or deleted entry breaks the chain
and ``verify`` reports it. The variant count is the multiplicity denominator for any later claim.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import List

import pandas as pd

from .data_access import ROOT

REGISTRY = ROOT / "research" / "variants.jsonl"
GENESIS = "0" * 64
# Variants tried before this registry existed (docs/IMPROVEMENT_LOG.md: E-001 .. E-005). They count toward
# multiplicity even though their specs predate the registry.
PRIOR_VARIANTS = 8


def canonical(spec: dict) -> str:
    return json.dumps(spec, sort_keys=True, separators=(",", ":"), default=str)


def spec_id(spec: dict) -> str:
    return hashlib.sha256(canonical(spec).encode()).hexdigest()[:16]


def _lines(path: Path) -> List[str]:
    return [l for l in path.read_text().splitlines() if l.strip()] if path.exists() else []


def entries(path: Path = REGISTRY) -> List[dict]:
    return [json.loads(l) for l in _lines(Path(path))]


def head(path: Path = REGISTRY) -> dict:
    """{"entries", "head"}: record both in every manifest so a later truncation (which leaves a valid chain) is
    detectable by comparing with an older manifest."""
    lines = _lines(Path(path))
    return {"entries": len(lines), "head": hashlib.sha256(lines[-1].encode()).hexdigest() if lines else GENESIS}


def verify(path: Path = REGISTRY) -> List[str]:
    """Problems with the chain (empty list = intact)."""
    problems, prev = [], GENESIS
    for i, line in enumerate(_lines(Path(path)), 1):
        e = json.loads(line)
        if e.get("prev") != prev:
            problems.append(f"line {i}: prev hash mismatch (entry edited, removed or reordered)")
        if e.get("variant_id") != spec_id(e.get("spec", {})):
            problems.append(f"line {i}: variant_id does not match its spec")
        prev = hashlib.sha256(line.encode()).hexdigest()
    return problems


def record(spec: dict, run_id: str, path: Path = REGISTRY) -> dict:
    """Register ``spec`` if new. Returns {"variant_id", "new", "total"}; total includes PRIOR_VARIANTS."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    problems = verify(path)
    if problems:
        raise RuntimeError("variant registry is corrupted: " + "; ".join(problems))
    vid = spec_id(spec)
    lines = _lines(path)
    known = {json.loads(l)["variant_id"] for l in lines}
    if vid not in known:
        prev = hashlib.sha256(lines[-1].encode()).hexdigest() if lines else GENESIS
        e = {"variant_id": vid, "spec": spec, "first_run": run_id,
             "registered_at": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ"), "prev": prev}
        with open(path, "a") as fh:
            fh.write(canonical(e) + "\n")
        known.add(vid)
    return {"variant_id": vid, "new": vid not in {json.loads(l)["variant_id"] for l in lines},
            "total": len(known) + PRIOR_VARIANTS}
