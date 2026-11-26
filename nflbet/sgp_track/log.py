"""Prospective log of manually built parlays (one row per parlay, legs stored as JSON).

CLI: python -m nflbet.sgp_track add|settle|seed|list   (see __main__.py)
"""
from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LOG = ROOT / "research" / "sgp_track" / "sgp_log.csv"
LEGACY_CSV = ROOT / "research" / "manual_parlays" / "manual_parlays.csv"
FIELDS = ["parlay_id", "game", "kickoff", "built_at", "legs_json", "quoted_decimal_odds", "stake",
          "pregame_info", "pregame_info_ts", "reasoning", "flags", "parlay_result", "settled_at", "source_ref"]
LEG_RESULTS = {"win", "loss", "void", "pending"}


class LogError(ValueError):
    pass


def _ts(s: str) -> datetime:
    try:
        return datetime.fromisoformat(str(s).strip())
    except ValueError as e:
        raise LogError(f"unparseable time {s!r}") from e


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def parlay_result(leg_results: list[str]) -> str:
    """loss if any leg lost; pending if any leg unsettled; void if all void; else win (voided legs drop out,
    so the real payout would be re-priced by the book; this log records only the outcome)."""
    if any(r == "loss" for r in leg_results):
        return "loss"
    if any(r == "pending" for r in leg_results):
        return "pending"
    if all(r == "void" for r in leg_results):
        return "void"
    return "win"


def add(path: Path, *, parlay_id: str, game: str, kickoff: str, built_at: str | None, legs: list[dict],
        quoted_decimal_odds: float | None, stake: float | None = None, pregame_info: str = "",
        pregame_info_ts: str = "", reasoning: str = "", source_ref: str = "", legacy: bool = False) -> dict:
    """Append one parlay. Rejects built_at after kickoff; flags (does not reject) missing quoted odds."""
    if not legs:
        raise LogError("a parlay needs at least one leg")
    for l in legs:
        if not l.get("player") or not l.get("market") or l.get("line") in (None, ""):
            raise LogError(f"leg needs player, market, line: {l}")
    if any(r["parlay_id"] == parlay_id for r in _read(path)):
        raise LogError(f"duplicate parlay_id {parlay_id}")
    flags = []
    ko = _ts(kickoff)
    if built_at:
        b = _ts(built_at)
        if (b.tzinfo is None) != (ko.tzinfo is None):
            raise LogError("built_at and kickoff must both carry a timezone offset, or both be naive same-zone")
        if b >= ko:
            raise LogError(f"built_at {built_at} is not before kickoff {kickoff}; entry rejected (not prospective)")
    elif legacy:
        flags.append("built_time_unknown")
    else:
        raise LogError("built_at is required")
    if not quoted_decimal_odds or quoted_decimal_odds <= 1:
        flags.append("NO_QUOTED_ODDS")
        quoted_decimal_odds = None
    if not pregame_info_ts:
        flags.append("pregame_info_timestamp_missing")
    if any(l.get("price") in (None, "") for l in legs):
        flags.append("leg_prices_unknown")
    norm = [{"leg": i + 1, "player": l["player"], "market": l["market"], "line": l["line"],
             "side": l.get("side", "over"), "price": l.get("price") or None,
             "result": l.get("result", "pending"), "actual": l.get("actual")} for i, l in enumerate(legs)]
    for l in norm:
        if l["result"] not in LEG_RESULTS:
            raise LogError(f"bad leg result {l['result']}")
    res = parlay_result([l["result"] for l in norm])
    row = {"parlay_id": parlay_id, "game": game, "kickoff": kickoff, "built_at": built_at or "",
           "legs_json": json.dumps(norm), "quoted_decimal_odds": quoted_decimal_odds or "", "stake": stake or "",
           "pregame_info": pregame_info, "pregame_info_ts": pregame_info_ts, "reasoning": reasoning,
           "flags": ";".join(flags), "parlay_result": res, "settled_at": "", "source_ref": source_ref}
    rows = _read(path)
    rows.append(row)
    _write(path, rows)
    return row


def settle(path: Path, parlay_id: str, results: dict[int, str], actuals: dict[int, str] | None = None,
           settled_at: str = "") -> dict:
    """Set per-leg results (leg number -> win/loss/void); parlay result is derived. Re-settling is allowed."""
    rows = _read(path)
    for r in rows:
        if r["parlay_id"] == parlay_id:
            legs = json.loads(r["legs_json"])
            for n, v in results.items():
                if v not in LEG_RESULTS:
                    raise LogError(f"bad result {v}")
                if not 1 <= n <= len(legs):
                    raise LogError(f"no leg {n}")
                legs[n - 1]["result"] = v
            for n, a in (actuals or {}).items():
                legs[n - 1]["actual"] = a
            r["legs_json"] = json.dumps(legs)
            r["parlay_result"] = parlay_result([l["result"] for l in legs])
            r["settled_at"] = settled_at if r["parlay_result"] != "pending" else ""
            _write(path, rows)
            return r
    raise LogError(f"unknown parlay_id {parlay_id}")


def seed_observation_1(path: Path, legacy_csv: Path = LEGACY_CSV) -> dict:
    """Observation #1: the 2026-11-26 CHI@DET parlay, read (never modified) from the preserved case-study CSV."""
    rows = [r for r in _read(legacy_csv) if r["parlay_id"].startswith("MP-2026-11-26-CHIDET")]
    if not rows:
        raise LogError("legacy parlay rows not found")
    legs = [{"player": r["player"], "market": r["market"], "line": r["line"], "side": r["side"],
             "price": None if r["leg_price"] == "unknown" else r["leg_price"],
             "result": r["leg_result"], "actual": r["actual"]} for r in rows]
    views = "; ".join(f"{r['player']}: {r['model_pregame_view']}" for r in rows if r["model_pregame_view"])
    return add(path, parlay_id=rows[0]["parlay_id"], game=rows[0]["game"], kickoff=rows[0]["kickoff_et"],
               built_at=None, legs=legs, quoted_decimal_odds=float(rows[0]["decimal_odds"]),
               stake=float(rows[0]["stake"]), pregame_info=views, pregame_info_ts="",
               reasoning="Game-script alt-line parlay; see docs/case_studies/2026-11-26_CHI-DET_manual_sgp.md. "
                         "First observation only; establishes nothing about profitability.",
               source_ref="research/manual_parlays/manual_parlays.csv", legacy=True)
