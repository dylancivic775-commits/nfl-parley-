"""The Odds API (v4) adapter -> normalised snapshot rows.

Requires ODDS_API_KEY. Endpoints used (as documented by the provider at the time of writing; the docs at
the-odds-api.com could NOT be re-checked from the build sandbox, so confirm before relying on them):

  GET /v4/sports/americanfootball_nfl/events                     (free; event list)
  GET /v4/sports/americanfootball_nfl/odds                       (featured markets: h2h, spreads, totals)
  GET /v4/sports/americanfootball_nfl/events/{id}/odds           (player props, one event per call)
  GET /v4/historical/sports/americanfootball_nfl/odds?date=...   (PAID plans only; snapshot at/before date)
  GET /v4/historical/sports/americanfootball_nfl/events/{id}/odds?date=...  (PAID; historical props)

Cost is charged per market per region; historical calls cost more. The ``x-requests-remaining`` header is
tracked and calls stop before the budget is exhausted.

Normalisation: each bookmaker's ``last_update`` (market-level when present) becomes ``published_at``;
the time the response arrived becomes ``ingested_at``. For historical calls, ``ingested_at`` is the
snapshot's own ``timestamp`` (the time the provider captured it), never the time we downloaded it, so a
backtest sees exactly what was visible then.
"""
from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, List, Optional

from ..timeutil import iso, utcnow

log = logging.getLogger(__name__)
BASE = "https://api.the-odds-api.com/v4"
SPORT = "americanfootball_nfl"
MARKET_MAP = {"h2h": "moneyline", "spreads": "spread", "totals": "total",
              "player_receptions": "player_receptions", "player_reception_yds": "player_reception_yds",
              "player_rush_yds": "player_rush_yds", "player_pass_yds": "player_pass_yds",
              "player_pass_tds": "player_pass_tds"}
PROP_KEYS = "player_receptions,player_reception_yds,player_rush_yds,player_pass_yds,player_pass_tds"


class OddsApiError(RuntimeError):
    pass


class OddsApi:
    def __init__(self, key: Optional[str] = None, min_remaining: int = 10):
        self.key = key or os.environ.get("ODDS_API_KEY", "")
        if not self.key:
            raise OddsApiError("ODDS_API_KEY is not set (see .env.example). Use CSV import or --demo instead.")
        self.remaining: Optional[float] = None
        self.min_remaining = min_remaining

    def _get(self, path: str, **params):
        if self.remaining is not None and self.remaining < self.min_remaining:
            raise OddsApiError(f"credit budget nearly exhausted ({self.remaining:g} left)")
        params["apiKey"] = self.key
        url = f"{BASE}{path}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"User-Agent": "nflbet-research/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                rem = r.headers.get("x-requests-remaining")
                if rem is not None:
                    self.remaining = float(rem)
                return json.load(r)
        except urllib.error.HTTPError as e:
            # Never echo the URL: it contains the key.
            raise OddsApiError(f"HTTP {e.code} on {path}: {e.read().decode(errors='replace')[:200]}") from None

    def current_game_odds(self, regions: str = "us,eu") -> List[dict]:
        data = self._get(f"/sports/{SPORT}/odds", regions=regions, markets="h2h,spreads,totals",
                         oddsFormat="american")
        return normalise(data, ingested_at=iso(utcnow()), source="the-odds-api")

    def current_props(self, event_id: str, regions: str = "us", markets: str = PROP_KEYS) -> List[dict]:
        data = self._get(f"/sports/{SPORT}/events/{event_id}/odds", regions=regions, markets=markets,
                         oddsFormat="american")
        return normalise([data], ingested_at=iso(utcnow()), source="the-odds-api")

    def events(self) -> List[dict]:
        return self._get(f"/sports/{SPORT}/events")

    def historical_game_odds(self, date_iso: str, regions: str = "us") -> List[dict]:
        wrapped = self._get(f"/historical/sports/{SPORT}/odds", regions=regions,
                            markets="h2h,spreads,totals", oddsFormat="american", date=date_iso)
        return normalise(wrapped.get("data", []), ingested_at=wrapped["timestamp"],
                         source="the-odds-api-historical")


def normalise(events: List[dict], ingested_at: str, source: str) -> List[dict]:
    """Convert provider JSON into flat snapshot rows (validated later by data.validate)."""
    rows: List[dict] = []
    for ev in events:
        home, away = ev.get("home_team"), ev.get("away_team")
        for bk in ev.get("bookmakers", []):
            for mk in bk.get("markets", []):
                market = MARKET_MAP.get(mk.get("key"))
                if not market:
                    continue
                published = mk.get("last_update") or bk.get("last_update")
                for o in mk.get("outcomes", []):
                    name = o.get("name", "")
                    if market in ("moneyline", "spread"):
                        outcome = "home" if name == home else "away" if name == away else None
                    else:
                        outcome = name.lower()
                    if outcome is None:
                        continue
                    rows.append({
                        "source": source, "is_demo": False, "event_id": ev["id"],
                        "commence_time": ev["commence_time"], "home_team": home, "away_team": away,
                        "book": bk["key"], "market": market, "outcome": outcome,
                        "player": o.get("description", "") if market.startswith("player_") else "",
                        "point": o.get("point"), "price_american": o.get("price"),
                        "published_at": published, "ingested_at": ingested_at,
                    })
    return rows
