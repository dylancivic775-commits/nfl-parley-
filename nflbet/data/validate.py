"""Validation for odds snapshot rows. Bad rows are rejected with a reason, never silently fixed."""
from __future__ import annotations

from typing import Dict, List, Tuple

import pandas as pd

from ..odds import OddsError, american_to_decimal
from ..teams import to_abbr
from ..timeutil import parse_utc

GAME_MARKETS = {"moneyline", "spread", "total"}
PROP_MARKETS = {"player_receptions", "player_reception_yds", "player_rush_yds", "player_pass_yds",
                "player_pass_tds"}
OUTCOMES = {"moneyline": {"home", "away"}, "spread": {"home", "away"}, "total": {"over", "under"}}
REQUIRED = ["event_id", "commence_time", "home_team", "away_team", "book", "market", "outcome",
            "price_american", "ingested_at"]


def validate_row(r: dict) -> Tuple[dict | None, str]:
    for k in REQUIRED:
        if r.get(k) in (None, "") or (isinstance(r.get(k), float) and pd.isna(r.get(k))):
            return None, f"missing {k}"
    out = dict(r)
    h, a = to_abbr(r["home_team"]), to_abbr(r["away_team"])
    if not h or not a:
        return None, f"unknown team {r['home_team']!r}/{r['away_team']!r}"
    if h == a:
        return None, "home and away are the same team"
    out["home_team"], out["away_team"] = h, a
    try:
        out["commence_time"] = parse_utc(r["commence_time"]).strftime("%Y-%m-%dT%H:%M:%SZ")
        ing = parse_utc(r["ingested_at"])
        out["ingested_at"] = ing.strftime("%Y-%m-%dT%H:%M:%SZ")
        fet = None
        pub = parse_utc(r.get("published_at")) if r.get("published_at") not in (None, "") else None
        out["published_at"] = pub.strftime("%Y-%m-%dT%H:%M:%SZ") if pub else None
        fet = parse_utc(r.get("provider_fetched_at")) if r.get("provider_fetched_at") not in (None, "") else None
        out["provider_fetched_at"] = fet.strftime("%Y-%m-%dT%H:%M:%SZ") if fet else None
    except ValueError as e:
        return None, f"bad timestamp: {e}"
    if pub and pub > ing + pd.Timedelta(minutes=2):  # small allowance for provider/local clock skew
        return None, "published_at is after ingested_at"
    if fet and fet > ing + pd.Timedelta(minutes=2):
        return None, "provider_fetched_at is after ingested_at"
    m = str(r["market"]).strip().lower()
    if m not in GAME_MARKETS | PROP_MARKETS:
        return None, f"unsupported market {m}"
    out["market"] = m
    o = str(r["outcome"]).strip().lower()
    allowed = OUTCOMES.get(m, {"over", "under"})
    if o not in allowed:
        return None, f"outcome {o} not valid for {m}"
    out["outcome"] = o
    try:
        price = float(r["price_american"])
        out["price_american"] = price
        out["price_decimal"] = american_to_decimal(price)
    except (OddsError, ValueError):
        return None, f"invalid American price {r['price_american']!r}"
    if abs(price) > 50000:
        return None, "implausible price"
    point = r.get("point")
    if point in ("", None) or (isinstance(point, float) and pd.isna(point)):
        point = None
    if m in ("spread", "total") or m in PROP_MARKETS:
        if point is None:
            return None, f"{m} requires a point"
        point = float(point)
        if m == "total" and not 20 <= point <= 80:
            return None, "implausible total"
        if m == "spread" and abs(point) > 30:
            return None, "implausible spread"
        if m in PROP_MARKETS and point < 0:
            return None, "negative prop line"
    out["point"] = point
    if m in PROP_MARKETS and not str(r.get("player") or "").strip():
        return None, "prop without player"
    out["player"] = str(r.get("player") or "").strip()
    out["book"] = str(r["book"]).strip().lower()
    sz = r.get("size_available")
    out["size_available"] = float(sz) if isinstance(sz, (int, float)) and not pd.isna(sz) else None
    return out, ""


def validate_rows(rows: List[dict]) -> Tuple[List[dict], List[Dict[str, str]]]:
    good, bad, seen = [], [], set()
    for r in rows:
        v, why = validate_row(r)
        if v is None:
            bad.append({"row": str(r)[:200], "reason": why})
            continue
        key = (v["event_id"], v["book"], v["market"], v["outcome"], v["player"], v["point"],
               v["published_at"], v["ingested_at"])
        if key in seen:
            bad.append({"row": str(r)[:200], "reason": "duplicate"})
            continue
        seen.add(key)
        good.append(v)
    return good, bad


def match_games(rows: List[dict], games: pd.DataFrame, tolerance_hours: float = 36) -> List[dict]:
    """Attach nflverse game_id by teams + kickoff. Rows that match no scheduled game keep game_id None."""
    idx: Dict[tuple, list] = {}
    for g in games.itertuples():
        idx.setdefault((g.home_team, g.away_team), []).append((g.kickoff, g.game_id))
    for r in rows:
        ct = pd.Timestamp(r["commence_time"])
        best = None
        for ko, gid in idx.get((r["home_team"], r["away_team"]), []):
            gap = abs((ko - ct).total_seconds()) / 3600
            if gap <= tolerance_hours and (best is None or gap < best[0]):
                best = (gap, gid)
        r["game_id"] = best[1] if best else None
    return rows
