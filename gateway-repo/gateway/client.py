"""Minimal MoneyLine client for the gateway repo. Every paid HTTP call goes through ``budget`` (reserve, write-ahead
publish, reconcile). It refuses unless running inside this repo's Actions workflow AND inside a gateway session.
Returns RAW API JSON; normalisation happens in the research repo after decryption."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import List, Optional

from . import budget as gw

BASE = "https://mlapi.bet/v1"


class MoneyLineError(RuntimeError):
    pass


class MoneyLine:
    def __init__(self, key: Optional[str] = None, timeout: int = 60):
        self.key = key or os.environ.get("MONEYLINE_API_KEY", "")
        if not self.key:
            raise MoneyLineError("MONEYLINE_API_KEY is not set (it is a secret of the gateway repo's environment).")
        self.timeout = timeout
        self.remaining: Optional[int] = None
        self.spent = 0

    def _get(self, path: str, **params) -> dict:
        if not gw.in_actions_runtime():
            raise MoneyLineError(f"paid MoneyLine calls run only in the gateway workflow; refusing {path}")
        session = gw.current()
        if session is None:
            raise MoneyLineError(f"no active MoneyLine gateway authorization; refusing {path}")
        url = f"{BASE}{path}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"x-api-key": self.key, "Accept": "application/json",
                                                   "User-Agent": "nflbet-gateway/1"})
        try:
            retries = session.max_retries()           # owner variable MAX_RETRIES; every attempt re-reserves
        except gw.GatewayError as e:
            raise MoneyLineError(f"gateway limits invalid: {e}") from None
        for attempt in range(1 + retries):
            try:
                res = session.authorize(path)         # atomic reservation, published write-ahead
            except gw.GatewayError as e:
                raise MoneyLineError(f"gateway refused {path}: {e}") from None
            reconciled = False
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    rem, cost = r.headers.get("X-Credits-Remaining"), r.headers.get("X-Credits-Cost")
                    try:                              # parse the body FIRST, then reconcile exactly once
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
            except Exception as e:                    # network error: consumption unknown -> reserved cost, unverified
                if not reconciled:
                    session.reconcile(res, None, None, ok=False, note=type(e).__name__)
                raise MoneyLineError(f"{path}: {type(e).__name__}") from None
        raise MoneyLineError(f"{path}: rate limited")

    # the endpoints a single-game research pull needs (all in budget.ENDPOINT_COSTS)
    def event_odds(self, event_id: str) -> dict:
        return self._get(f"/events/{event_id}/odds")["data"]

    def event_props(self, event_id: str) -> dict:
        return self._get(f"/events/{event_id}/player-props")["data"]

    def event_history(self, event_id: str) -> dict:
        return self._get(f"/events/{event_id}/odds-history", limit=2000)

    def team_injuries(self, team_id: str) -> dict:
        return self._get(f"/teams/{team_id}/injuries")

    def events_between(self, start: str, end: str) -> List[dict]:
        return self._get("/events", league="nfl", **{"from": start, "to": end}, limit=50)["data"]
