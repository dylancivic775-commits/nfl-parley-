"""MoneyLine Sports API adapter (https://www.moneylineapp.com/docs, base https://mlapi.bet/v1).

Verified against the live API on 2026-11-14:
  GET /v1/odds?league=nfl&limit=100                    all NFL events, all books, main game lines   (6 credits)
  GET /v1/player-props?league=nfl&market=<m>&limit=100 one prop market, all books, current week   (8 credits)
  GET /v1/events/{id}/odds-history                     consensus snapshots (avg/best/fair), not per-book
Every paid call is gated by nflbet.budget.gateway (policy config/moneyline_authorization.toml).
Auth: ``x-api-key`` header. Credits remaining arrive in ``X-Credits-Remaining``; rate limit 10/min on the
free plan. The key is read from MONEYLINE_API_KEY (in cloud sessions a network proxy injects it instead).

Timestamps
  * ``lastUpdate`` (per book/market/offer) = when that price last CHANGED  -> published_at
  * ``fetchedAt`` (per event)              = when MoneyLine last polled the books -> provider_fetched_at
  * time this client received the response                               -> ingested_at
Freshness is judged on the older of provider_fetched_at and ingested_at, never on lastUpdate (an unchanged
line can be hours old and still current).

Only books listed in config ``moneyline.books`` are stored (FanDuel + comparison books), main lines only
(``isAlternate`` false), and offers flagged ``isStale`` are dropped.
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, Iterable, List, Optional

from ..timeutil import iso, utcnow

log = logging.getLogger(__name__)
BASE = "https://mlapi.bet/v1"
GAME_MARKETS = {"moneyline": "moneyline", "spread": "spread", "total": "total"}
PROP_MARKETS = {"player_receptions", "player_reception_yds", "player_rush_yds", "player_pass_yds", "player_pass_tds"}


class MoneyLineError(RuntimeError):
    pass


class MoneyLine:
    def __init__(self, key: Optional[str] = None, reserve: int = 150, timeout: int = 60):
        self.key = key or os.environ.get("MONEYLINE_API_KEY", "")
        if not self.key:
            raise MoneyLineError("MONEYLINE_API_KEY is not set (it exists only in the GitHub Actions gateway workflow).")
        self.reserve = reserve
        self.timeout = timeout
        self.remaining: Optional[int] = None
        self.spent = 0

    def _get(self, path: str, cost_hint: int, **params) -> dict:
        if self.remaining is not None and self.remaining - cost_hint < self.reserve:
            raise MoneyLineError(f"credit reserve reached ({self.remaining} left, reserve {self.reserve}); skipping {path}")
        from ..budget import gateway as gw
        if not gw.in_actions_runtime():           # paid calls run only in the GitHub Actions gateway workflow
            raise MoneyLineError(f"paid MoneyLine calls run only in the GitHub Actions gateway workflow; refusing {path} "
                                 "(use: scripts/moneyline_gateway.py request --game TEAM)")
        session = gw.current()
        if session is None:                       # bypass guard: no paid request outside an active gateway session
            raise MoneyLineError(f"no active MoneyLine gateway authorization; refusing {path}")
        url = f"{BASE}{path}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"x-api-key": self.key, "Accept": "application/json",
                                                   "User-Agent": "nflbet-research/0.1"})
        try:
            retries = session.max_retries()       # owner variable MAX_RETRIES (default 1); every attempt re-reserves
        except gw.GatewayError as e:
            raise MoneyLineError(f"gateway limits invalid: {e}") from None
        for attempt in range(1 + retries):
            try:
                res = session.authorize(path)     # atomic reservation (published write-ahead) of the maximum cost
            except gw.GatewayError as e:
                raise MoneyLineError(f"gateway refused {path}: {e}") from None
            reconciled = False
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    rem, cost = r.headers.get("X-Credits-Remaining"), r.headers.get("X-Credits-Cost")
                    try:                          # parse the body FIRST, then reconcile exactly once
                        body, parsed = json.load(r), True
                    except Exception:
                        body, parsed = None, False
                    session.reconcile(res, rem, cost, ok=parsed, note="" if parsed else "invalid JSON body")
                    reconciled = True
                    if rem is not None:
                        self.remaining = int(float(rem))
                    self.spent += int(float(cost or 0))
                if not parsed:
                    raise MoneyLineError(f"{path}: response was not valid JSON")
                if not body.get("success", True):
                    raise MoneyLineError(f"{path}: {gw.redact(str(body)[:200], self.key)}")
                return body
            except urllib.error.HTTPError as e:
                if not reconciled:
                    session.reconcile(res, e.headers.get("X-Credits-Remaining") if e.headers else None,
                                      e.headers.get("X-Credits-Cost") if e.headers else None, ok=False, note=f"HTTP {e.code}")
                if e.code == 429 and attempt < retries:
                    time.sleep(15 * (attempt + 1))
                    continue
                raise MoneyLineError(f"HTTP {e.code} on {path}: {gw.redact(e.read().decode(errors='replace')[:200], self.key)}") from None
            except (gw.GatewayError, MoneyLineError):
                raise
            except Exception as e:                # network error: consumption unknown -> reserved cost, unverified
                if not reconciled:
                    session.reconcile(res, None, None, ok=False, note=type(e).__name__)
                raise MoneyLineError(f"{path}: {type(e).__name__}") from None
        raise MoneyLineError(f"{path}: rate limited")

    def game_odds(self) -> List[dict]:
        return self._get("/odds", 6, league="nfl", limit=100)["data"]

    def player_props(self, market: str) -> List[dict]:
        return self._get("/player-props", 8, league="nfl", market=market, limit=100)["data"]

    # single-game endpoints (verified 2026-11-16): every game market for 3 credits, every prop market for 4
    def event_odds(self, event_id: str) -> dict:
        return self._get(f"/events/{event_id}/odds", 3)["data"]

    def event_props(self, event_id: str) -> dict:
        return self._get(f"/events/{event_id}/player-props", 4)["data"]

    def event_history(self, event_id: str) -> dict:
        return self._get(f"/events/{event_id}/odds-history", 1, limit=2000)

    def team_injuries(self, team_id: str) -> dict:
        return self._get(f"/teams/{team_id}/injuries", 1)

    def events_between(self, start: str, end: str) -> List[dict]:
        return self._get("/events", 1, league="nfl", **{"from": start, "to": end}, limit=50)["data"]


SIZE_KEYS = ("size", "available", "availableSize", "liquidity", "maxStake", "volume")


def size_of(o: dict):
    """Dollars available at this price, if the provider ever reports it (it does not as of 2026-11-16)."""
    for k in SIZE_KEYS:
        v = o.get(k)
        if isinstance(v, (int, float)):
            return float(v)
    return None


def _ts(s):
    from datetime import datetime, timezone
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return datetime.max.replace(tzinfo=timezone.utc)


def _keep(book: str, books: Optional[set]) -> bool:
    return books is None or book in books


def normalise_games(events: Iterable[dict], ingested_at: str, books: Optional[set] = None) -> List[dict]:
    rows = []
    for ev in events:
        home, away = ev.get("homeTeamName"), ev.get("awayTeamName")
        base = {"source": "moneyline", "is_demo": False, "event_id": ev["eventId"], "commence_time": ev["startTime"],
                "home_team": home, "away_team": away, "ingested_at": ingested_at,
                "provider_fetched_at": ev.get("fetchedAt")}
        for bk in ev.get("bookmakers", []):
            if not _keep(bk.get("bookmakerId"), books):
                continue
            for mk in bk.get("markets", []):
                market = GAME_MARKETS.get(mk.get("marketType"))
                if not market or mk.get("isAlternate") or mk.get("isStale"):
                    continue
                for o in mk.get("outcomes", []):
                    name = o.get("name", "")
                    if market == "total":
                        outcome = name.lower()
                    else:
                        outcome = "home" if name == home else "away" if name == away else None
                    if outcome is None:
                        continue
                    rows.append({**base, "book": bk["bookmakerId"], "market": market, "outcome": outcome, "player": "",
                                 "point": o.get("point"), "price_american": o.get("price"),
                                 "published_at": mk.get("lastUpdate") or bk.get("lastUpdate"),
                                 "size_available": size_of(o)})
    return rows


def normalise_props(events: Iterable[dict], ingested_at: str, books: Optional[set] = None) -> List[dict]:
    rows = []
    for ev in events:
        base = {"source": "moneyline", "is_demo": False, "event_id": ev["eventId"], "commence_time": ev["startTime"],
                "home_team": ev.get("homeTeamName"), "away_team": ev.get("awayTeamName"),
                "ingested_at": ingested_at, "provider_fetched_at": ev.get("fetchedAt")}
        for p in ev.get("players", []):
            if p.get("resolutionStatus") not in (None, "resolved"):
                continue
            for mk in p.get("markets", []):
                m = mk.get("marketType")
                if m not in PROP_MARKETS or mk.get("isAlternate") or mk.get("format") != "over_under":
                    continue
                for ln in mk.get("lines", []):
                    for o in ln.get("offers", []):
                        if not _keep(o.get("bookmakerId"), books) or o.get("sourceType") not in (None, "sportsbook", "exchange"):
                            continue
                        sel = (o.get("selection") or "").lower()
                        if sel not in ("over", "under"):
                            continue
                        rows.append({**base, "book": o["bookmakerId"], "market": m, "outcome": sel,
                                     "player": p.get("playerName", ""), "point": ln.get("point"),
                                     "price_american": o.get("price"), "published_at": o.get("lastUpdate"),
                                     "size_available": size_of(o)})
    return rows


def rows_from_raw(raw: dict, books: Optional[set], prop_markets: List[str]) -> Dict[str, object]:
    """Normalise a RAW gateway pull (decrypted JSON from the private gateway repo) exactly as ``fetch_events`` does for a
    live pull: price rows, availability rows and the line history frame. No API calls."""
    from ..decision.role_check import rows_from_injuries, rows_from_props
    from ..teams import to_abbr
    out: Dict[str, object] = {"rows": [], "roles": [], "history": {}, "event_ids": [], "skipped": list(raw.get("skipped", []))}
    if raw.get("no_game") or not raw.get("event_odds"):
        return out
    when = raw.get("fetched_at") or iso(utcnow())
    ev = raw["event_odds"]
    eid = (raw.get("event") or {}).get("eventId") or ev.get("eventId")
    out["event_ids"] = [eid]
    out["rows"] += normalise_games([ev], when, books)
    p = raw.get("event_props")
    if p and prop_markets:
        p = p[0] if isinstance(p, list) else p
        for k in ("eventId", "startTime", "homeTeamName", "awayTeamName", "fetchedAt"):
            p.setdefault(k, ev.get(k))
        keep = set(prop_markets)
        out["rows"] += [r for r in normalise_props([p], when, books) if r["market"] in keep]
        out["roles"] += rows_from_props([p], when)
    for ab, payload in (raw.get("injuries") or {}).items():
        out["roles"] += rows_from_injuries(payload, ab, eid, when)
    if raw.get("history"):
        out["history"][eid] = raw["history"]
    return out


def fetch_events(event_ids: List[str], prop_markets: List[str], books: Optional[set], reserve: int = 150,
                 props: bool = True, injuries: bool = False) -> Dict[str, object]:
    """Single-game pulls: 3 credits (all game lines) + 4 credits (all props) per game. Cheaper than the bulk
    pulls (6 + 8 per prop market) for windows of up to ~4 games. ``injuries`` adds both teams' injury reports
    (1 credit each) for the pre-pick role check. ``roles`` holds availability rows from the props payload
    (all markets, so passing lines name the starting QB) plus the injury reports."""
    from ..decision.role_check import rows_from_injuries, rows_from_props
    from ..teams import to_abbr
    api = MoneyLine(reserve=reserve)
    out: Dict[str, object] = {"rows": [], "skipped": [], "roles": []}
    keep = set(prop_markets)
    for eid in event_ids:
        try:
            ev = api.event_odds(eid)
            out["rows"] += normalise_games([ev], iso(utcnow()), books)
            if props and keep:
                p = api.event_props(eid)
                p = p[0] if isinstance(p, list) else p
                for k in ("eventId", "startTime", "homeTeamName", "awayTeamName", "fetchedAt"):
                    p.setdefault(k, ev.get(k))
                out["rows"] += [r for r in normalise_props([p], iso(utcnow()), books) if r["market"] in keep]
                out["roles"] += rows_from_props([p], iso(utcnow()))
        except MoneyLineError as e:
            log.warning("event %s skipped: %s", eid, e)
            out["skipped"].append(eid)
            continue
        if injuries:
            from ..decision.role_check import team_id
            for name in (ev.get("awayTeamName"), ev.get("homeTeamName")):
                ab = to_abbr(name)
                if not ab:
                    continue
                try:
                    out["roles"] += rows_from_injuries(api.team_injuries(team_id(ab)), ab, eid, iso(utcnow()))
                except MoneyLineError as e:
                    log.warning("injury report %s skipped: %s", ab, e)
        time.sleep(1)
    out["credits_spent"], out["credits_remaining"] = api.spent, api.remaining
    return out


def fetch(prop_markets: List[str], books: Optional[set], reserve: int = 150,
          lineup_within_min: Optional[float] = None) -> Dict[str, object]:
    """Pull game lines (always) and the requested prop markets (while credits allow).

    ``lineup_within_min``: for games kicking off within that many minutes, also pull both teams' injury reports
    (1 credit per team) and the passing-yards market once (8 credits; names each game's starting QB)."""
    from ..decision.role_check import rows_from_injuries, rows_from_props, team_id
    from ..teams import to_abbr
    api = MoneyLine(reserve=reserve)
    out: Dict[str, object] = {"rows": [], "skipped": [], "roles": []}
    now = iso(utcnow())
    events = api.game_odds()
    out["rows"] += normalise_games(events, now, books)
    if lineup_within_min:
        t0 = utcnow()
        soon = [e for e in events if 0 < (_ts(e.get("startTime")) - t0).total_seconds() / 60 <= lineup_within_min]
        for ev in soon:
            for name in (ev.get("awayTeamName"), ev.get("homeTeamName")):
                ab = to_abbr(name)
                if not ab:
                    continue
                try:
                    out["roles"] += rows_from_injuries(api.team_injuries(team_id(ab)), ab, ev["eventId"], iso(utcnow()))
                except MoneyLineError as e:
                    log.warning("injury report %s skipped: %s", ab, e)
        if soon and "player_pass_yds" not in prop_markets:
            try:
                out["roles"] += rows_from_props(api.player_props("player_pass_yds"), iso(utcnow()))
            except MoneyLineError as e:
                log.warning("passing lines (starting QBs) skipped: %s", e)
    for m in prop_markets:
        try:
            payload = api.player_props(m)
            out["rows"] += normalise_props(payload, iso(utcnow()), books)
            out["roles"] += rows_from_props(payload, iso(utcnow()))   # availability only (no extra credits)
        except MoneyLineError as e:
            log.warning("props %s skipped: %s", m, e)
            out["skipped"].append(m)
    out["credits_spent"], out["credits_remaining"] = api.spent, api.remaining
    return out
