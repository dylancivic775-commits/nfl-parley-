"""MoneyLine authorization gateway: policy, atomic credit reservations, persistent audit ledger.

Every paid request made by ``nflbet.data.moneyline.MoneyLine._get`` must pass ``Gateway.authorize`` inside an active
``Gateway.session(game_key)``; without one the client raises. Everything fails closed: a missing/invalid policy, an
unreadable ledger, an unknown endpoint, an absent/stale/unverified balance, or any parse/IO error refuses the request.

Runtime: paid calls are made ONLY inside GitHub Actions (workflow moneyline-gateway.yml, GITHUB_ACTIONS=true and
MONEYLINE_GATEWAY_RUNTIME=actions); the key exists only there. Locally the client refuses, whatever the ledger says.

Ledger: append-only JSONL (default ``ledger/moneyline_audit.jsonl``, a checkout of branch ops/moneyline-ledger), one record per event:
  attest     owner attestation of the balance (GitHub variables ATTESTED_BALANCE / ATTESTED_AT)
  alert      suspicious balance movement (rise, unexplained drop); refuses everything until a newer attestation
  cancel     a reservation whose write-ahead publication failed (no paid call was made)
  reserve    credits reserved before a request (id, game, endpoint, max cost)
  reconcile  actual outcome of a reservation (actual cost, balance after, verified flag)
  refuse     a refused request and the reason
All reads and appends happen under an exclusive cross-process file lock (fcntl on POSIX, msvcrt on Windows).
"""
from __future__ import annotations

import contextlib
import datetime as _dt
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
from typing import Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_POLICY = ROOT / "config" / "moneyline_authorization.toml"
DEFAULT_LEDGER = ROOT / "ledger" / "moneyline_audit.jsonl"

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


def in_actions_runtime() -> bool:
    """True only inside the GitHub Actions gateway workflow."""
    return os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("MONEYLINE_GATEWAY_RUNTIME") == "actions"


# ---------------------------------------------------------------- policy
@dataclass(frozen=True)
class Policy:
    """Repo policy (hash-pinned): enabled/revoked and operational parameters only. Spending LIMITS are not here: they come
    from GitHub environment variables (see Limits), so changing a limit never needs a code-hash update."""
    cache_max_age_minutes: float
    reservation_ttl_minutes: float
    tolerance: int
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
    return Policy(float(num("cache_max_age_minutes", 0)), float(num("reservation_ttl_minutes", 0)),
                  int(num("balance_tolerance_credits", 0)), hashlib.sha256(raw).hexdigest()[:16])


# ---------------------------------------------------------------- owner-controlled limits (GitHub environment variables)
HARD_CEILINGS = {"per_game": 100, "expanded": 200, "per_day": 1000, "reserve": 100000}
_EXPLAIN_APPROVAL = ("manual approval: the owner raises the GitHub environment variable (moneyline-paid) and re-runs; "
                     "there is no override input")


@dataclass(frozen=True)
class Limits:
    per_game: int
    expanded: int
    per_day: int
    reserve: int
    reasons: tuple = ()
    min_refresh_minutes: int = 60
    max_retries: int = 1
    balance_max_age_minutes: int = 60
    max_runs_per_day: int = 50

    def as_dict(self) -> dict:
        return {"per_game": self.per_game, "expanded": self.expanded, "per_day": self.per_day, "reserve": self.reserve,
                "reasons": list(self.reasons), "min_refresh_min": self.min_refresh_minutes, "max_retries": self.max_retries,
                "balance_max_age_min": self.balance_max_age_minutes, "runs_per_day": self.max_runs_per_day}

    @classmethod
    def from_env(cls, env=None) -> "Limits":
        """Parse the owner's variables; ANY missing/invalid/out-of-bounds value raises (fail closed)."""
        env = os.environ if env is None else env

        def integer(name, lo, hi, default=None):
            v = env.get(name)
            if v is None or str(v) == "":
                if default is None:
                    raise GatewayError(f"limit variable {name} is missing; refusing")
                return default
            if not re.fullmatch(r"[0-9]{1,6}", str(v)):
                raise GatewayError(f"limit variable {name} is not a non-negative integer; refusing")
            n = int(v)
            if not lo <= n <= hi:
                raise GatewayError(f"limit variable {name}={n} outside the sane range {lo}..{hi}; refusing")
            return n
        per_game = integer("MAX_CREDITS_PER_GAME", 1, HARD_CEILINGS["per_game"])
        expanded = integer("EXPANDED_MAX_CREDITS_PER_GAME", 1, HARD_CEILINGS["expanded"])
        per_day = integer("MAX_CREDITS_PER_DAY", 1, HARD_CEILINGS["per_day"])
        reserve = integer("MIN_RESERVE", 0, HARD_CEILINGS["reserve"])
        if expanded < per_game or per_day < expanded:
            raise GatewayError("limit variables inconsistent (need per-game <= expanded <= per-day); refusing")
        raw = env.get("EXPANSION_REASONS")
        reasons = tuple(x.strip().lower() for x in str(raw or "").split(",") if x.strip())
        if not reasons or any(not re.fullmatch(r"[a-z_]{2,40}", x) for x in reasons):
            raise GatewayError("limit variable EXPANSION_REASONS missing or malformed; refusing")
        return cls(per_game, expanded, per_day, reserve, reasons,
                   integer("MIN_MINUTES_BETWEEN_REFRESH", 1, 1440, 60), integer("MAX_RETRIES", 0, 3, 1),
                   integer("BALANCE_MAX_AGE_MINUTES", 1, 1440, 60), integer("MAX_RUNS_PER_DAY", 1, 500, 50))


REFRESH_REASONS = ("near_kickoff_refresh", "injury_update", "qb_change")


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
        self.suspicious: Optional[str] = None
        self.suspicious_ts: Optional[datetime] = None
        self.last_attest_at: Optional[datetime] = None
        self.closed: set = set()
        self.outstanding: Dict[str, dict] = {}
        self.spent: Dict[str, int] = {}
        self.last_fetch: Dict[tuple, datetime] = {}
        self.spent_day: Dict[str, int] = {}
        self.limits_seen: Optional[dict] = None
        self.req_paths: set = set()
        self.rid_by_id: Dict[str, tuple] = {}


def _compute(lines, now: datetime, pol: Policy) -> _State:
    st = _State()
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
            t = r["type"]
            ts = _parse(r["ts"])
            if r.get("limits"):
                st.limits_seen = r["limits"]
            if t == "attest":
                at = _parse(r["attested_at"])
                st.balance, st.balance_ts, st.unverified = int(r["balance"]), at, False
                st.last_attest_at = at
                if st.suspicious and st.suspicious_ts and at > st.suspicious_ts:
                    st.suspicious = None            # only a NEWER owner attestation clears suspicion
            elif t == "alert":
                st.suspicious, st.suspicious_ts = str(r.get("reason", "alert")), ts
            elif t == "reserve":
                st.outstanding[r["id"]] = {"game": r["game"], "path": r["path"], "cost": int(r["cost"]), "ts": ts,
                                           "rid": r.get("request_id")}
                if r.get("request_id"):
                    st.req_paths.add((r["request_id"], r["path"]))
                    st.rid_by_id[r["id"]] = (r["request_id"], r["path"])
            elif t == "cancel":
                st.outstanding.pop(r["id"], None)
                st.closed.add(r["id"])
                st.req_paths.discard(st.rid_by_id.get(r["id"]))
            elif t == "reconcile":
                if r["id"] in st.closed:            # duplicate reconcile of a closed id: never count twice
                    continue
                res = st.outstanding.pop(r["id"])
                st.closed.add(r["id"])
                st.spent[res["game"]] = st.spent.get(res["game"], 0) + int(r["actual"])
                day = res["ts"].date().isoformat()
                st.spent_day[day] = st.spent_day.get(day, 0) + int(r["actual"])
                if r.get("ok", True):
                    st.last_fetch[(res["game"], res["path"])] = ts
                if r.get("balance_after") is not None and r.get("verified"):
                    st.balance, st.balance_ts, st.unverified = int(r["balance_after"]), ts, False
                elif not r.get("verified"):
                    st.unverified = True
            elif t not in ("refuse", "run"):
                raise ValueError(f"unknown record type {t!r}")
        except Exception as e:
            raise GatewayError(f"audit ledger unreadable at line {n} ({type(e).__name__}); refusing") from None
    ttl = timedelta(minutes=pol.reservation_ttl_minutes)
    for rid, res in list(st.outstanding.items()):       # abandoned reservations: count as spent, balance unverified
        if now - res["ts"] > ttl:
            st.spent[res["game"]] = st.spent.get(res["game"], 0) + res["cost"]
            d0 = res["ts"].date().isoformat()
            st.spent_day[d0] = st.spent_day.get(d0, 0) + res["cost"]
            st.last_fetch[(res["game"], res["path"])] = res["ts"]
            if st.balance_ts is None or res["ts"] >= st.balance_ts:     # a later verified balance/attestation supersedes it
                st.unverified = True
            del st.outstanding[rid]
    return st


_ACTIVE: contextvars.ContextVar = contextvars.ContextVar("moneyline_gateway", default=None)


def current() -> Optional["_Session"]:
    return _ACTIVE.get()


class _Session:
    """One run. If the verified balance is stale at the start, the first paid call must be the cheap (<= 1 credit) probe
    and later calls need its header-verified balance; a fresh balance (younger than BALANCE_MAX_AGE_MINUTES) is reused
    from the previous response headers with no separate probe."""
    PROBE_MAX_COST = 1

    def __init__(self, gw: "Gateway", game: str, expand_reason: Optional[str] = None, request_id: Optional[str] = None):
        self.gw, self.game, self.reason, self.request_id = gw, game, expand_reason, request_id
        self.calls = 0
        self.verified = True
        self.need_probe = False

    def authorize(self, path: str) -> Reservation:
        first = self.calls == 0
        if first:
            self.need_probe = not self.gw.balance_is_fresh()
            self.verified = not self.need_probe
            if self.need_probe and endpoint_cost(path) > self.PROBE_MAX_COST:
                self.gw.refuse(self.game, path, "balance is stale: the first paid call of a run must be the 1-credit probe "
                                                "(schedule/history/injuries)")
        elif self.need_probe and not self.verified:
            self.gw.refuse(self.game, path, "first call of this run returned no verified balance; refusing further calls")
        res = self.gw.authorize(path, self.game, expand_reason=self.reason, first=first, request_id=self.request_id)
        self.calls += 1
        return res

    def reconcile(self, res: Reservation, remaining=None, cost=None, ok=True, note: str = "") -> dict:
        rec = self.gw.reconcile(res, remaining, cost, ok, note)
        self.verified = bool(rec.get("verified"))
        return rec

    def max_retries(self) -> int:
        return self.gw.limits_now().max_retries


def _dummy_policy() -> Policy:
    return Policy(0, 15, 0, "")


class Gateway:
    def __init__(self, policy_path: Optional[Path] = None, ledger_path: Optional[Path] = None,
                 clock: Callable[[], datetime] = _utcnow, publisher: Optional[Callable[[Path, str], None]] = None,
                 limits: Optional[Limits] = None):
        self.policy_path = Path(policy_path or DEFAULT_POLICY)
        self.ledger = Path(ledger_path or DEFAULT_LEDGER)
        self.lock_path = self.ledger.with_name(self.ledger.name + ".lock")
        self.clock = clock
        self.publisher = publisher       # write-ahead: called (and must succeed) before every paid request
        self._limits = limits            # tests only; production reads the owner's variables on every operation

    def limits_now(self) -> Limits:
        return self._limits or Limits.from_env()

    # --- io (callers hold the lock)
    def _read(self):
        try:
            return self.ledger.read_text(encoding="utf-8").splitlines() if self.ledger.exists() else []
        except Exception as e:
            raise GatewayError(f"audit ledger unreadable ({type(e).__name__}); refusing") from None

    def _append(self, rec: dict, pol: Optional[Policy] = None, lim: Optional[Limits] = None) -> None:
        rec = {"ts": _iso(self.clock()), **rec}
        if pol:
            rec["policy"] = pol.sha
        if lim:
            rec["limits"] = lim.as_dict()           # effective limits recorded with every entry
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

    def _refuse(self, game, path, why, pol=None, lim=None):
        try:
            self._append({"type": "refuse", "game": game, "path": path, "reason": why}, pol, lim)
        except GatewayError:
            pass
        raise GatewayError(redact(why))

    # --- public
    @contextlib.contextmanager
    def session(self, game_key: str, expand_reason: Optional[str] = None, request_id: Optional[str] = None):
        if not game_key or not isinstance(game_key, str):
            raise GatewayError("a game key is required")
        tok = _ACTIVE.set(_Session(self, game_key, expand_reason, request_id))
        try:
            yield _ACTIVE.get()
        finally:
            _ACTIVE.reset(tok)

    def balance_is_fresh(self) -> bool:
        with file_lock(self.lock_path):
            try:
                lim = self.limits_now()
                st = _compute(self._read(), self.clock(), load_policy(self.policy_path))
            except GatewayError:
                return False
            return (st.balance_ts is not None and not st.unverified and not st.suspicious
                    and self.clock() - st.balance_ts <= timedelta(minutes=lim.balance_max_age_minutes))

    def _checks(self, st: _State, pol: Policy, lim: Limits, game: str, cost: int, path: str, now: datetime,
                this_cost: Optional[int] = None, reason: Optional[str] = None, first: bool = True,
                request_id: Optional[str] = None, after_probe: bool = False) -> Optional[str]:
        """``cost``: total this run would add so far (cumulative for preflight); ``this_cost``: this request alone."""
        this_cost = cost if this_cost is None else this_cost
        reason = (reason or "").strip().lower() or None
        if request_id and (request_id, path) in st.req_paths:
            return (f"request_id {request_id} already used {path}: a re-run or duplicate makes no paid call (idempotent); "
                    "the ledger already accounts for it")
        if st.suspicious:
            return (f"suspicious balance activity ({st.suspicious}); refused until the owner sets a newer "
                    "ATTESTED_BALANCE/ATTESTED_AT")
        if st.balance is None or st.balance_ts is None:
            return "no verified credit balance (owner sets ATTESTED_BALANCE / ATTESTED_AT in the GitHub environment)"
        if st.unverified:
            return "last request's consumption could not be verified; the owner must set a newer ATTESTED_BALANCE/ATTESTED_AT"
        if now - st.balance_ts > timedelta(minutes=lim.balance_max_age_minutes) and this_cost > 1 and not after_probe:
            return "verified balance is stale; only the 1-credit probe may run until it re-verifies the balance"
        out_total = sum(r["cost"] for r in st.outstanding.values())
        if st.balance - (out_total + cost) < lim.reserve:
            return (f"would breach the {lim.reserve}-credit reserve (balance {st.balance}, outstanding {out_total}, "
                    f"cost {cost})")
        today = now.date().isoformat()
        out_today = sum(r["cost"] for r in st.outstanding.values() if r["ts"].date().isoformat() == today)
        day_total = st.spent_day.get(today, 0) + out_today + cost
        if day_total > lim.per_day:
            return (f"would exceed the daily maximum of {lim.per_day} credits ({day_total - cost} used/reserved today + {cost}); "
                    f"{_EXPLAIN_APPROVAL}")
        out_game = sum(r["cost"] for r in st.outstanding.values() if r["game"] == game)
        total = st.spent.get(game, 0) + out_game + cost
        if reason is not None and reason not in lim.reasons:
            return f"expansion reason {reason!r} is not allowlisted ({', '.join(lim.reasons)})"
        if total > lim.per_game:
            if reason is None:
                return (f"would exceed the standard {lim.per_game} credits for game {game} ({total - cost} used/reserved + {cost}); "
                        f"pass an allowlisted expand_reason ({', '.join(lim.reasons)}) for up to {lim.expanded}; {_EXPLAIN_APPROVAL}")
            if total > lim.expanded:
                return (f"would exceed the expanded {lim.expanded} credits for game {game} ({total - cost} used/reserved + "
                        f"{cost}); {_EXPLAIN_APPROVAL}")
        pulls = [t for (g, _), t in st.last_fetch.items() if g == game]
        last_any = max(pulls) if pulls else None
        if reason is not None and first and last_any is not None:       # run-level redundancy test for an expansion request
            age = (now - last_any).total_seconds() / 60
            need = lim.min_refresh_minutes if reason in REFRESH_REASONS else pol.cache_max_age_minutes
            if age < need:
                return (f"redundant expansion: {game} was pulled {int(age)} min ago; reason {reason!r} needs at least "
                        f"{int(need)} min since the last pull; use the cache")
        last = st.last_fetch.get((game, path))
        if last and reason is None and now - last <= timedelta(minutes=pol.cache_max_age_minutes):
            return f"duplicate request: {path} for {game} fetched {int((now - last).total_seconds() // 60)} min ago; use the cache"
        for r in st.outstanding.values():
            if r["game"] == game and r["path"] == path:
                return f"duplicate request: {path} for {game} already in flight; use the cache"
        return None

    def authorize(self, path: str, game: str, expand_reason: Optional[str] = None, first: bool = True,
                  request_id: Optional[str] = None) -> Reservation:
        """Atomically verify every limit, reserve the endpoint's maximum cost and (if a publisher is set) publish the
        reservation BEFORE returning; the caller may only make the paid request after this returns."""
        pol = lim = None
        try:
            with file_lock(self.lock_path):
                now = self.clock()
                try:
                    pol = load_policy(self.policy_path)
                    lim = self.limits_now()
                    cost = endpoint_cost(path)
                    st = _compute(self._read(), now, pol)
                except GatewayError as e:
                    self._refuse(game, path, str(e), pol, lim)
                why = self._checks(st, pol, lim, game, cost, path, now, reason=expand_reason, first=first, request_id=request_id)
                if why:
                    self._refuse(game, path, why, pol, lim)
                res = Reservation(uuid.uuid4().hex[:12], game, path, cost)
                self._append({"type": "reserve", "id": res.id, "game": game, "path": path, "cost": cost,
                              "balance_before": st.balance, "expand_reason": expand_reason, "request_id": request_id}, pol, lim)
                if self.publisher:
                    try:
                        self.publisher(self.ledger, f"reserve {res.id} {game} {path}")
                    except Exception as e:
                        self._append({"type": "cancel", "id": res.id, "reason": f"write-ahead publish failed: {type(e).__name__}"}, pol, lim)
                        raise GatewayError("could not publish the reservation (write-ahead); no paid call made") from None
                return res
        except GatewayError:
            raise
        except Exception as e:
            raise GatewayError(f"gateway error ({type(e).__name__}); refusing") from None

    def preflight(self, game: str, paths, lines: Optional[List[str]] = None, expand_reason: Optional[str] = None) -> None:
        """Check (without reserving) that these endpoints could all be authorized for ``game``. Raises GatewayError."""
        with file_lock(self.lock_path):
            now = self.clock()
            pol = load_policy(self.policy_path)
            lim = self.limits_now()
            st = _compute(self._read() if lines is None else lines, now, pol)
            total = 0
            probe_first = False
            for i, p in enumerate(paths):
                c = endpoint_cost(p)
                total += c
                why = self._checks(st, pol, lim, game, total, p, now, this_cost=c, reason=expand_reason,
                                   first=(i == 0), after_probe=probe_first)
                if why:
                    raise GatewayError(why)
                # A rundown's initial schedule probe must reconcile a fresh balance before
                # later calls are authorized. Preflight still budgets the full plan upfront.
                if i == 0:
                    probe_first = p == "/events"

    def reconcile(self, res: Reservation, remaining=None, cost=None, ok: bool = True, note: str = "") -> dict:
        """Record the outcome exactly once per reservation. ``remaining``/``cost``: X-Credits-Remaining / X-Credits-Cost.
        A balance rise, or a drop that the cost header does not explain, raises a 'suspicious' alert."""
        with file_lock(self.lock_path):
            pol = load_policy_safe(self.policy_path)
            try:
                lim = self.limits_now()
            except GatewayError:
                lim = None
            st = _compute(self._read(), self.clock(), pol or _dummy_policy())
            if res.id in st.closed:
                return {"type": "reconcile", "id": res.id, "duplicate": True, "verified": False}
            prev = st.balance
            try:
                rem = int(float(remaining)) if remaining is not None else None
            except (TypeError, ValueError):
                rem = None
            try:
                hdr_cost = int(float(cost)) if cost is not None else None
            except (TypeError, ValueError):
                hdr_cost = None
            tol = pol.tolerance if pol else 0
            verified = rem is not None
            why = None
            if hdr_cost is not None and verified:
                actual = hdr_cost
            elif verified and prev is not None:
                actual = max(prev - rem, 0)
            else:
                actual, verified = res.cost, False        # unknown: assume the maximum, block until re-verified
            if verified and prev is not None:
                if rem > prev:
                    why = f"balance rose {prev} -> {rem}: a charge or top-up happened"
                elif hdr_cost is not None and abs(rem - (prev - hdr_cost)) > tol:
                    why = f"balance {rem} does not match previous {prev} minus cost {hdr_cost}"
                elif hdr_cost is None and (prev - rem) > res.cost + tol:
                    why = f"balance fell {prev - rem} (> reserved {res.cost}) with no cost header"
                elif hdr_cost is not None and hdr_cost > res.cost:
                    why = f"cost {hdr_cost} exceeds the table maximum {res.cost}"
            rec = {"type": "reconcile", "id": res.id, "game": res.game, "path": res.path, "reserved": res.cost,
                   "actual": actual, "balance_after": rem, "verified": verified, "ok": ok and verified, "note": note}
            if actual > res.cost:
                rec["overrun"] = True
            self._append(rec, pol, lim)
            if why:
                self._append({"type": "alert", "id": res.id, "reason": why, "prev": prev, "balance_after": rem}, pol, lim)
                rec["suspicious"] = why
            if self.publisher:                         # best effort; the next reservation must publish anyway
                try:
                    self.publisher(self.ledger, f"reconcile {res.id}")
                except Exception:
                    pass
            return rec

    def attest_balance(self, balance: int, at: Optional[str] = None, who: str = "env") -> bool:
        """Record an owner attestation (GitHub variables ATTESTED_BALANCE / ATTESTED_AT). Idempotent: only an attestation
        newer than the last recorded one is appended. Returns True if appended. Not exposed to agents."""
        if isinstance(balance, bool) or not isinstance(balance, int) or balance < 0:
            raise GatewayError("balance must be a non-negative integer")
        try:
            when = _parse(at) if at else self.clock()
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
        except ValueError:
            raise GatewayError("ATTESTED_AT is not an ISO timestamp") from None
        if when > self.clock() + timedelta(minutes=5):
            raise GatewayError("ATTESTED_AT is in the future")
        with file_lock(self.lock_path):
            pol = load_policy_safe(self.policy_path)
            st = _compute(self._read(), self.clock(), pol or _dummy_policy())
            if st.last_attest_at and when <= st.last_attest_at:
                return False
            self._append({"type": "attest", "balance": balance, "attested_at": _iso(when), "source": who}, pol)
            return True

    def _state(self, lines=None):
        now = self.clock()
        try:
            pol = load_policy(self.policy_path)
            policy_state = "active"
        except GatewayError as e:
            pol, policy_state = None, str(e)
        st = _compute(self._read() if lines is None else lines, now, pol or _dummy_policy())
        return st, pol, policy_state, now

    def status(self, lines: Optional[List[str]] = None) -> dict:
        with file_lock(self.lock_path):
            st, pol, policy_state, now = self._state(lines)
            today = now.date().isoformat()
            return {"policy": policy_state, "balance": st.balance, "balance_ts": st.balance_ts and _iso(st.balance_ts),
                    "unverified": st.unverified, "suspicious": st.suspicious, "outstanding": len(st.outstanding),
                    "spent_by_game": dict(st.spent), "spent_today": st.spent_day.get(today, 0),
                    "limits_last_recorded": st.limits_seen}

    def last_pull(self, game: str, lines: Optional[List[str]] = None) -> Optional[datetime]:
        with file_lock(self.lock_path):
            st, _, _, _ = self._state(lines)
            ts = [t for (g, _), t in st.last_fetch.items() if g == game]
            return max(ts) if ts else None

    def cache_fresh(self, game: str, paths, lines: Optional[List[str]] = None) -> bool:
        """True if every endpoint was fetched for ``game`` within the cache window."""
        with file_lock(self.lock_path):
            now = self.clock()
            pol = load_policy(self.policy_path)
            st = _compute(self._read() if lines is None else lines, now, pol)
            return all((game, p) in st.last_fetch and now - st.last_fetch[(game, p)] <= timedelta(minutes=pol.cache_max_age_minutes)
                       for p in paths)

    def has_request(self, request_id: str, lines: Optional[List[str]] = None) -> bool:
        """True if the ledger shows a (non-cancelled) reservation for this dispatch request id."""
        with file_lock(self.lock_path):
            rows = self._read() if lines is None else lines
        return request_seen(rows, request_id)

    def check_run_rate(self, request_id: str, lines: Optional[List[str]] = None) -> None:
        """Refuse when more than MAX_RUNS_PER_DAY other runs are recorded today in the ledger."""
        with file_lock(self.lock_path):
            rows = self._read() if lines is None else lines
            lim = self.limits_now()
            n = runs_today(rows, self.clock(), exclude=request_id)
        if n >= lim.max_runs_per_day:
            raise GatewayError(f"dispatch-rate guard: {n} runs already recorded today (MAX_RUNS_PER_DAY={lim.max_runs_per_day}); refusing")

    def record_run(self, request_id: str, game: str, dry_run: bool) -> None:
        """Record (and, with a publisher, publish) that this run started; counted by the dispatch-rate guard."""
        with file_lock(self.lock_path):
            pol = load_policy_safe(self.policy_path)
            self._append({"type": "run", "request_id": request_id, "game": game, "dry_run": bool(dry_run)}, pol, self.limits_now())
            if self.publisher:
                try:
                    self.publisher(self.ledger, f"run {request_id}")
                except Exception:
                    raise GatewayError("could not publish the run record; refusing") from None


def _rows(lines):
    for ln in lines:
        if not ln.strip():
            continue
        try:
            yield json.loads(ln)
        except ValueError:
            continue


def request_seen(lines, request_id: str) -> bool:
    if not request_id:
        return False
    live = set()
    for r in _rows(lines):
        if r.get("type") == "reserve" and r.get("request_id") == request_id:
            live.add(r.get("id"))
        elif r.get("type") == "cancel":
            live.discard(r.get("id"))
    return bool(live)


def runs_today(lines, now: datetime, exclude: Optional[str] = None) -> int:
    today = now.date().isoformat()
    return sum(1 for r in _rows(lines) if r.get("type") == "run" and str(r.get("ts", ""))[:10] == today
               and r.get("request_id") != exclude)


def request_spend(lines, request_id: str):
    """(paid calls, credits) the ledger attributes to a dispatch request id."""
    ids = {r["id"] for r in _rows(lines) if r.get("type") == "reserve" and r.get("request_id") == request_id}
    credits = sum(int(r.get("actual", 0)) for r in _rows(lines) if r.get("type") == "reconcile" and r.get("id") in ids)
    return len(ids), credits


def load_policy_safe(path) -> Optional[Policy]:
    try:
        return load_policy(path)
    except GatewayError:
        return None


class GitPublisher:
    """Write-ahead publisher: commit the ledger (and any pulls/ data) in ``repo_dir`` and push to ``branch``.
    Raises on failure so that no paid call follows an unpublished reservation. ``run(args, cwd) -> returncode``."""

    def __init__(self, repo_dir, branch: str = "ops/moneyline-ledger", run: Optional[Callable] = None, extra=("pulls",)):
        self.dir, self.branch, self.extra = Path(repo_dir), branch, extra
        self.run = run or self._run

    @staticmethod
    def _run(args, cwd):
        import subprocess
        return subprocess.run(args, cwd=str(cwd), capture_output=True, timeout=120).returncode

    def __call__(self, ledger_path: Path, message: str) -> None:
        g = ["git", "-c", "user.name=moneyline-gateway", "-c", "user.email=moneyline-gateway@users.noreply.github.com"]
        add = [str(Path(ledger_path).name)] + [e for e in self.extra if (self.dir / e).exists()]
        if self.run(g + ["add", "--"] + add, self.dir) != 0:
            raise GatewayError("git add failed")
        if self.run(g + ["diff", "--cached", "--quiet"], self.dir) != 0:          # something staged
            if self.run(g + ["commit", "-q", "-m", f"moneyline ledger: {message}"], self.dir) != 0:
                raise GatewayError("git commit failed")
        push = g + ["push", "-q", "origin", f"HEAD:refs/heads/{self.branch}"]
        if self.run(push, self.dir) != 0:
            if self.run(g + ["pull", "-q", "--rebase", "origin", self.branch], self.dir) != 0 or self.run(push, self.dir) != 0:
                raise GatewayError("git push of the ledger failed")
