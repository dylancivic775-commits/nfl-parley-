"""Wager categories and per-category summary for the SGP research track. Local files only; no network.

verified_pregame: built_at known, before kickoff, no built_time_unknown flag (main log only).
unverified_time:  built_time_unknown flag (or no/unparseable built_at, or built_at not before kickoff) in main log.
live:             every row of the excluded file (after-kickoff wagers), never counted as pregame.
Any pregame performance aggregate must use verified_pregame only; categories are never merged.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import log

VERIFIED, UNVERIFIED, LIVE = "verified_pregame", "unverified_time", "live"
CATEGORIES = (VERIFIED, UNVERIFIED, LIVE)


def categorize(row: dict, *, excluded: bool = False) -> str:
    if excluded:
        return LIVE
    if "built_time_unknown" in (row.get("flags") or "").split(";") or not (row.get("built_at") or "").strip():
        return UNVERIFIED
    try:
        b, ko = log._ts(row["built_at"]), log._ts(row["kickoff"])
        if (b.tzinfo is None) == (ko.tzinfo is None) and b < ko:
            return VERIFIED
    except log.LogError:
        pass
    return UNVERIFIED


def load_all(main: Path = log.DEFAULT_LOG, excluded: Path = log.DEFAULT_EXCLUDED) -> list[dict]:
    """All wagers, each a dict with an added `category` key. Duplicate ids across the two files are rejected."""
    out = [dict(r, category=categorize(r)) for r in log._read(main)]
    out += [dict(r, category=LIVE) for r in log._read(excluded)]
    ids = [r["parlay_id"] for r in out]
    if len(ids) != len(set(ids)):
        raise log.LogError("parlay_id appears in both logs or twice")
    return out


def _stake(r: dict) -> float:
    return float(r["stake"] or 0)


def _returned(r: dict) -> float:
    """Gross return for a settled wager: stake*decimal odds on win, stake on void, else 0 (pending counts 0)."""
    res = r.get("parlay_result")
    if res == "win" and r.get("quoted_decimal_odds"):
        return _stake(r) * float(r["quoted_decimal_odds"])
    return _stake(r) if res == "void" else 0.0


def summarize(rows: list[dict]) -> dict:
    """Per-category counts, legs, stake, return, net. Categories stay separate; no combined total is produced."""
    res = {c: dict(wagers=0, legs=0, won=0, lost=0, other=0, stake=0.0, returned=0.0, net=0.0) for c in CATEGORIES}
    for r in rows:
        s = res[r["category"]]
        s["wagers"] += 1
        s["legs"] += len(json.loads(r["legs_json"]))
        s["won" if r["parlay_result"] == "win" else "lost" if r["parlay_result"] == "loss" else "other"] += 1
        s["stake"] += _stake(r)
        s["returned"] += _returned(r)
    for s in res.values():
        s["net"] = round(s["returned"] - s["stake"], 2)
        s["returned"] = round(s["returned"], 2)
    return res


def verified_pregame_summary(rows: list[dict]) -> dict:
    """The only figures that may be reported as pregame performance."""
    return summarize([r for r in rows if r["category"] == VERIFIED])[VERIFIED]


def format_summary(rows: list[dict]) -> str:
    s = summarize(rows)
    lines = [f"{'category':<17}{'wagers':>7}{'legs':>6}{'won':>5}{'lost':>5}{'other':>6}{'stake':>8}{'return':>9}{'net':>8}"]
    for c in CATEGORIES:
        v = s[c]
        lines.append(f"{c:<17}{v['wagers']:>7}{v['legs']:>6}{v['won']:>5}{v['lost']:>5}{v['other']:>6}"
                     f"{v['stake']:>8.2f}{v['returned']:>9.2f}{v['net']:>8.2f}")
    lines.append("Pregame performance = verified_pregame ONLY. Other categories are shown separately, never combined.")
    lines.append("Returns are stake x quoted decimal odds on wins (paper research; no edge established).")
    return "\n".join(lines)
