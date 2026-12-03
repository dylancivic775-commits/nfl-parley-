"""MoneyLine authorization gateway: policy, atomic credit reservations, persistent audit ledger.

Every paid request made by ``nflbet.data.moneyline.MoneyLine._get`` must pass ``Gateway.authorize`` inside an active
``Gateway.session(game_key)``; without one the client raises. Everything fails closed: a missing/invalid policy, an
unreadable ledger, an unknown endpoint, an absent/stale/unverified balance, or any parse/IO error refuses the request.

Ledger: append-only JSONL (default ``results/credits/moneyline_audit.jsonl``), one record per event:
  balance    verified balance observation (header or owner attestation)
  reserve    credits reserved before a request (id, game, endpoint, max cost)
  reconcile  actual outcome of a reservation (actual cost, balance after, verified flag)
  refuse     a refused request and the reason
All reads and appends happen under an exclusive cross-process file lock (fcntl on POSIX, msvcrt on Windows).
"""
from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import os
import re
import sys
import threading
import tomllib
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, Optional

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_POLICY = ROOT / "config" / "moneyline_authorization.toml"
DEFAULT_LEDGER = ROOT / "results" / "credits" / "moneyline_audit.jsonl"

# Maximum possible credits per endpoint (verified against the live API 2026-11-14/16; see nflbet/data/moneyline.py).
# Anything not listed is refused.
ENDPOINT_COSTS = {
    "/events": 1,
    "/odds": 6,
    "/player-props": 8,
    "/events/{id}/odds": 3,
    "/events/{id}/player-props": 4,
    "/events/{id}/odds-history": 1,
    "/teams/{id}/injuries": 1,
}
_ID = re.compile(r"^/(events|teams)/[^/]+/([a-z-]+)$")


class GatewayError(RuntimeError):
    """A paid request was refused (or could not be verified); never retry around it."""


def endpoint_template(path: str) -> str:
    m = _ID.match(path)
    return f"/{m.group(1)}/{{id}}/{m.group(2)}" if m else path


def endpoint_cost(path: str) -> int:
    t = endpoint_template(path)
    if t not in ENDPOINT_COSTS:
        raise GatewayError(f"unknown endpoint cost for {path}; refusing")
    return ENDPOINT_COSTS[t]


def redact(text, *secrets) -> str:
    """Remove the API key (env or passed) and any x-api-key header text from ``text``."""
    t = str(text)
    for k in {os.environ.get("MONEYLINE_API_KEY", ""), *secrets}:
        if k and len(k) >= 4:
            t = t.replace(k, "[redacted]")
    return re.sub(r"(?i)(x-api-key['\"]?\s*[:=]\s*['\"]?)[^\s,'\"}]+", r"\1[redacted]", t)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


# ---------------------------------------------------------------- policy
@dataclass(frozen=True)
class Policy:
    max_credits_per_game: int
    min_reserve: int
    cache_max_age_minutes: float
    balance_max_age_hours: float
    reservation_ttl_minutes: float
    sha: str


def load_policy(path: Path) -> Policy:
    try:
        raw = Path(path).read_bytes()
        d = tomllib.loads(raw.decode("utf-8"))
    except Exception as e:                       # missing file, unreadable, bad TOML
        raise GatewayError(f"authorization policy unavailable ({type(e).__name__}); refusing") from None
    if d.get("revoked") is not False:
        raise GatewayError("authorization revoked (or `revoked` missing/not false)")
    if d.get("enabled") is not True:
        raise GatewayError("authorization disabled (`enabled` is not true)")
    if d.get("purchases_allowed") is not False:
        raise GatewayError("policy must set purchases_allowed = false; refusing")

    def num(k, lo):
        v = d.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < lo:
            raise GatewayError(f"policy field {k!r} missing or invalid")
        return v
    return Policy(int(num("max_credits_per_game", 1)), int(num("min_reserve", 0)), float(num("cache_max_age_minutes", 0)),
                  float(num("balance_max_age_hours", 0)), float(num("reservation_ttl_minutes", 0)),
                  hashlib.sha256(raw).hexdigest()[:16])


# ---------------------------------------------------------------- cross-platform lock
_THREAD_LOCK = threading.RLock()


def _is_windows() -> bool:
    return os.name == "nt"


@contextlib.contextmanager
def file_lock(path: Path):
    """Exclusive lock on ``path`` (created if needed). Uses msvcrt on Windows (os.name == 'nt'), fcntl elsewhere."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _THREAD_LOCK:
        fh = open(path, "a+b")
        try:
            if _is_windows():
                msvcrt = sys.modules.get("msvcrt") or __import__("msvcrt")
                fh.seek(0)
                while True:                       # LK_LOCK retries ~10 s then raises; loop until acquired
                    try:
                        msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
                        break
                    except OSError:
                        continue
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if _is_windows():
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()


# ---------------------------------------------------------------- state from ledger
@dataclass
class Reservation:
    id: str
    game: str
    path: str
    cost: int


class _State:
    def __init__(self):
        self.balance: Optional[int] = None
        self.balance_ts: Optional[datetime] = None
        self.unverified = False
        self.outstanding: Dict[str, dict] = {}
        self.spent: Dict[str, int] = {}
        self.last_fetch: Dict[tuple, datetime] = {}


def _compute(lines, now: datetime, pol: Policy) -> _State:
    st = _State()
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
            t = r["type"]
            ts = _parse(r["ts"])
            if t == "balance":
                st.balance, st.balance_ts, st.unverified = int(r["balance"]), ts, False
            elif t == "reserve":
                st.outstanding[r["id"]] = {"game": r["game"], "path": r["path"], "cost": int(r["cost"]), "ts": ts}
            elif t == "reconcile":
                res = st.outstanding.pop(r["id"])
                st.spent[res["game"]] = st.spent.get(res["game"], 0) + int(r["actual"])
                if r.get("ok", True):
                    st.last_fetch[(res["game"], res["path"])] = ts
                if r.get("balance_after") is not None and r.get("verified"):
                    st.balance, st.balance_ts, st.unverified = int(r["balance_after"]), ts, False
                elif not r.get("verified"):
                    st.unverified = True
            elif t != "refuse":
                raise ValueError(f"unknown record type {t!r}")
        except Exception as e:
            raise GatewayError(f"audit ledger unreadable at line {n} ({type(e).__name__}); refusing") from None
    ttl = timedelta(minutes=pol.reservation_ttl_minutes)
    for rid, res in list(st.outstanding.items()):       # abandoned reservations: count as spent, balance unverified
        if now - res["ts"] > ttl:
            st.spent[res["game"]] = st.spent.get(res["game"], 0) + res["cost"]
            st.last_fetch[(res["game"], res["path"])] = res["ts"]
            st.unverified = True
            del st.outstanding[rid]
    return st


_ACTIVE: contextvars.ContextVar = contextvars.ContextVar("moneyline_gateway", default=None)


def current() -> Optional["_Session"]:
    return _ACTIVE.get()


class _Session:
    """One run. The first paid call must be the cheap (<= 1 credit) probe, and a later call is allowed only after
    that call returned a header-verified balance, so out-of-band spending is noticed at the start of every run."""
    PROBE_MAX_COST = 1

    def __init__(self, gw: "Gateway", game: str):
        self.gw, self.game = gw, game
        self.calls = 0
        self.verified = False

    def authorize(self, path: str) -> Reservation:
        if self.calls == 0 and endpoint_cost(path) > self.PROBE_MAX_COST:
            self.gw.refuse(self.game, path, "first paid call of a run must be the 1-credit probe (schedule/history/injuries)")
        if self.calls > 0 and not self.verified:
            self.gw.refuse(self.game, path, "first call of this run returned no verified balance; refusing further calls")
        res = self.gw.authorize(path, self.game)
        self.calls += 1
        return res

    def reconcile(self, res: Reservation, remaining=None, cost=None, ok=True, note: str = "") -> dict:
        rec = self.gw.reconcile(res, remaining, cost, ok, note)
        self.verified = bool(rec.get("verified"))
        return rec


class Gateway:
    def __init__(self, policy_path: Optional[Path] = None, ledger_path: Optional[Path] = None,
                 clock: Callable[[], datetime] = _utcnow):
        self.policy_path = Path(policy_path or DEFAULT_POLICY)
        self.ledger = Path(ledger_path or DEFAULT_LEDGER)
        self.lock_path = self.ledger.with_name(self.ledger.name + ".lock")
        self.clock = clock

    # --- io (callers hold the lock)
    def _read(self):
        try:
            return self.ledger.read_text(encoding="utf-8").splitlines() if self.ledger.exists() else []
        except Exception as e:
            raise GatewayError(f"audit ledger unreadable ({type(e).__name__}); refusing") from None

    def _append(self, rec: dict, pol: Optional[Policy] = None) -> None:
        rec = {"ts": _iso(self.clock()), **rec}
        if pol:
            rec["policy"] = pol.sha
        try:
            self.ledger.parent.mkdir(parents=True, exist_ok=True)
            with open(self.ledger, "a", encoding="utf-8") as f:
                f.write(redact(json.dumps(rec, sort_keys=True)) + "\n")
                f.flush()
                os.fsync(f.fileno())
        except OSError as e:
            raise GatewayError(f"audit ledger not writable ({type(e).__name__}); refusing") from None

    def refuse(self, game, path, why):
        """Record and raise a refusal (takes the lock; do not call while holding it)."""
        with file_lock(self.lock_path):
            self._refuse(game, path, why)

    def _refuse(self, game, path, why, pol=None):
        try:
            self._append({"type": "refuse", "game": game, "path": path, "reason": why}, pol)
        except GatewayError:
            pass
        raise GatewayError(redact(why))

    # --- public
    @contextlib.contextmanager
    def session(self, game_key: str):
        if not game_key or not isinstance(game_key, str):
            raise GatewayError("a game key is required")
        tok = _ACTIVE.set(_Session(self, game_key))
        try:
            yield _ACTIVE.get()
        finally:
            _ACTIVE.reset(tok)

    def _checks(self, st: _State, pol: Policy, game: str, cost: int, path: str, now: datetime) -> Optional[str]:
        if st.balance is None or st.balance_ts is None:
            return "no verified credit balance (run: moneyline_gateway.py attest-balance N, owner only)"
        if st.unverified:
            return "last request's consumption could not be verified; need a verified balance (attest-balance)"
        if now - st.balance_ts > timedelta(hours=pol.balance_max_age_hours):
            return "verified balance is stale; need a fresh verified balance (attest-balance)"
        out_total = sum(r["cost"] for r in st.outstanding.values())
        if st.balance - (out_total + cost) < pol.min_reserve:
            return (f"would breach the {pol.min_reserve}-credit reserve (balance {st.balance}, outstanding {out_total}, "
                    f"cost {cost})")
        out_game = sum(r["cost"] for r in st.outstanding.values() if r["game"] == game)
        total = st.spent.get(game, 0) + out_game + cost
        if total > pol.max_credits_per_game:
            return f"would exceed {pol.max_credits_per_game} credits for game {game} ({total - cost} used/reserved + {cost})"
        last = st.last_fetch.get((game, path))
        if last and now - last <= timedelta(minutes=pol.cache_max_age_minutes):
            return f"duplicate request: {path} for {game} fetched {int((now - last).total_seconds() // 60)} min ago; use the cache"
        for r in st.outstanding.values():
            if r["game"] == game and r["path"] == path:
                return f"duplicate request: {path} for {game} already in flight; use the cache"
        return None

    def authorize(self, path: str, game: str) -> Reservation:
        """Atomically verify every limit and reserve the endpoint's maximum cost, or raise GatewayError."""
        pol = None
        try:
            with file_lock(self.lock_path):
                now = self.clock()
                try:
                    pol = load_policy(self.policy_path)
                    cost = endpoint_cost(path)
                    st = _compute(self._read(), now, pol)
                except GatewayError as e:
                    self._refuse(game, path, str(e), pol)
                why = self._checks(st, pol, game, cost, path, now)
                if why:
                    self._refuse(game, path, why, pol)
                res = Reservation(uuid.uuid4().hex[:12], game, path, cost)
                self._append({"type": "reserve", "id": res.id, "game": game, "path": path, "cost": cost,
                              "balance_before": st.balance}, pol)
                return res
        except GatewayError:
            raise
        except Exception as e:
            raise GatewayError(f"gateway error ({type(e).__name__}); refusing") from None

    def preflight(self, game: str, paths) -> None:
        """Check (without reserving) that these endpoints could all be authorized for ``game``. Raises GatewayError."""
        with file_lock(self.lock_path):
            now = self.clock()
            pol = load_policy(self.policy_path)
            st = _compute(self._read(), now, pol)
            total = 0
            for p in paths:
                total += endpoint_cost(p)
                why = self._checks(st, pol, game, total, p, now)
                if why:
                    raise GatewayError(why)

    def reconcile(self, res: Reservation, remaining=None, cost=None, ok: bool = True, note: str = "") -> dict:
        """Record the outcome. ``remaining``/``cost``: X-Credits-Remaining / X-Credits-Cost header values (or None)."""
        with file_lock(self.lock_path):
            pol = load_policy_safe(self.policy_path)
            lines = self._read()
            st = _compute(lines, self.clock(), pol) if pol else None
            prev = st.balance if st else None
            try:
                rem = int(float(remaining)) if remaining is not None else None
            except (TypeError, ValueError):
                rem = None
            try:
                hdr_cost = int(float(cost)) if cost is not None else None
            except (TypeError, ValueError):
                hdr_cost = None
            verified = rem is not None
            if hdr_cost is not None and verified:
                actual = hdr_cost
            elif verified and prev is not None:
                actual = max(prev - rem, 0)
            else:
                actual, verified = res.cost, False        # unknown: assume the maximum, block until re-verified
            rec = {"type": "reconcile", "id": res.id, "game": res.game, "path": res.path, "reserved": res.cost,
                   "actual": actual, "balance_after": rem, "verified": verified, "ok": ok and verified, "note": note}
            if actual > res.cost:
                rec["overrun"] = True
            self._append(rec, pol)
            return rec

    def attest_balance(self, balance: int, who: str = "owner") -> None:
        """Record an owner-attested balance (used when no verified balance exists)."""
        if isinstance(balance, bool) or not isinstance(balance, int) or balance < 0:
            raise GatewayError("balance must be a non-negative integer")
        with file_lock(self.lock_path):
            self._append({"type": "balance", "balance": balance, "source": f"attested:{who}"},
                         load_policy_safe(self.policy_path))

    def status(self, game: Optional[str] = None) -> dict:
        with file_lock(self.lock_path):
            now = self.clock()
            try:
                pol = load_policy(self.policy_path)
                policy_state = "active"
            except GatewayError as e:
                pol, policy_state = None, str(e)
            st = _compute(self._read(), now, pol or Policy(1, 0, 0, 0, 15, ""))
            return {"policy": policy_state, "balance": st.balance, "balance_ts": st.balance_ts and _iso(st.balance_ts),
                    "unverified": st.unverified, "outstanding": len(st.outstanding),
                    "spent_by_game": dict(st.spent),
                    "limits": pol and {"max_per_game": pol.max_credits_per_game, "min_reserve": pol.min_reserve}}

    def cache_fresh(self, game: str, paths) -> bool:
        """True if every endpoint was fetched for ``game`` within the cache window."""
        with file_lock(self.lock_path):
            now = self.clock()
            pol = load_policy(self.policy_path)
            st = _compute(self._read(), now, pol)
            return all((game, p) in st.last_fetch and now - st.last_fetch[(game, p)] <= timedelta(minutes=pol.cache_max_age_minutes)
                       for p in paths)


def load_policy_safe(path) -> Optional[Policy]:
    try:
        return load_policy(path)
    except GatewayError:
        return None
