"""Odds arithmetic, no-vig probabilities, expected value and settlement.

Conventions
-----------
* Decimal odds d include the stake: a winning 1-unit bet returns d, profit d - 1.
* American odds: +150 -> 2.50, -150 -> 1.6667. American odds in (-100, +100) are invalid.
* Outcome probabilities are (p_win, p_push); p_loss = 1 - p_win - p_push. A void is settled like a push
  (stake returned) and is handled at settlement, not in pricing, unless a void probability is supplied.

No-vig methods (``novig``)
--------------------------
multiplicative  p_i = q_i / sum(q)                   (proportional; default)
additive        p_i = q_i - (sum(q) - 1) / n
power           p_i = q_i ** k, k solved so sum = 1  (removes more margin from longshots)
shin            Shin (1993) insider-trading model, z solved so sum = 1
odds_ratio      odds-ratio scaling, c solved so sum = 1 (the method MoneyLine uses for its consensus fair)

where q_i = 1 / d_i are the raw implied probabilities. No-vig probabilities are a *benchmark*, never an
executable price: EV is always computed against an actual offered price.
"""
from __future__ import annotations

import math
from typing import Iterable, List, Sequence, Tuple

WIN, LOSS, PUSH, VOID = "win", "loss", "push", "void"


class OddsError(ValueError):
    pass


def american_to_decimal(american: float) -> float:
    a = float(american)
    if math.isnan(a) or -100 < a < 100:
        raise OddsError(f"invalid American odds: {american}")
    return 1 + (a / 100.0 if a > 0 else 100.0 / -a)


def decimal_to_american(dec: float) -> float:
    d = float(dec)
    if not d > 1:
        raise OddsError(f"invalid decimal odds: {dec}")
    return (d - 1) * 100.0 if d >= 2 else -100.0 / (d - 1)


def fmt_american(dec: float) -> str:
    try:
        a = decimal_to_american(dec)
    except OddsError:
        return "n/a"
    return f"+{a:.0f}" if a > 0 else f"{a:.0f}"


def implied_prob(dec: float) -> float:
    if not dec > 1:
        raise OddsError(f"invalid decimal odds: {dec}")
    return 1.0 / dec


def break_even(dec: float, p_push: float = 0.0) -> float:
    """Win probability at which EV = 0, given a push probability (stake returned on push)."""
    if not dec > 1:
        raise OddsError(f"invalid decimal odds: {dec}")
    return (1 - p_push) / dec


def overround(decs: Sequence[float]) -> float:
    return sum(1 / d for d in decs) - 1


def _solve(f, lo: float, hi: float, tol: float = 1e-12, it: int = 200) -> float:
    flo = f(lo)
    for _ in range(it):
        mid = (lo + hi) / 2
        fm = f(mid)
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
        if hi - lo < tol:
            break
    return (lo + hi) / 2


def novig(decs: Sequence[float], method: str = "multiplicative") -> List[float]:
    """Fair probabilities for a complete set of mutually exclusive outcomes."""
    if len(decs) < 2:
        raise OddsError("need at least two outcomes to remove the vig")
    q = [implied_prob(d) for d in decs]
    s = sum(q)
    if method == "multiplicative":
        return [x / s for x in q]
    if method == "additive":
        p = [x - (s - 1) / len(q) for x in q]
        if min(p) <= 0:  # additive can go negative for big longshots: fall back
            return [x / s for x in q]
        return p
    if method == "power":
        if abs(s - 1) < 1e-12:
            return list(q)
        k = _solve(lambda k: sum(x ** k for x in q) - 1, 1e-6, 50.0)
        p = [x ** k for x in q]
        t = sum(p)
        return [x / t for x in p]
    if method == "odds_ratio":
        # p_i / (1 - p_i) = (q_i / (1 - q_i)) / c, c solved so the probabilities sum to 1 (MoneyLine's method)
        if abs(s - 1) < 1e-12:
            return list(q)
        def probs_or(c: float) -> List[float]:
            return [x / (c + x * (1 - c)) for x in q]
        c = _solve(lambda c: sum(probs_or(c)) - 1, 1e-6, 1e6)
        p = probs_or(c)
        t = sum(p)
        return [x / t for x in p]
    if method == "shin":
        if abs(s - 1) < 1e-12:
            return list(q)

        def probs(z: float) -> List[float]:
            return [(math.sqrt(z * z + 4 * (1 - z) * x * x / s) - z) / (2 * (1 - z)) for x in q]

        z = _solve(lambda z: sum(probs(z)) - 1, 0.0, 0.5)
        p = probs(z)
        t = sum(p)
        return [x / t for x in p]
    raise OddsError(f"unknown no-vig method: {method}")


def expected_value(p_win: float, dec: float, p_push: float = 0.0) -> float:
    """Expected profit per 1 unit staked at decimal odds ``dec``."""
    check_probs(p_win, p_push)
    p_loss = 1 - p_win - p_push
    return p_win * (dec - 1) - p_loss


def fair_decimal(p_win: float, p_push: float = 0.0) -> float:
    """Decimal price with zero EV."""
    check_probs(p_win, p_push)
    if p_win <= 0:
        return float("inf")
    return 1 + (1 - p_win - p_push) / p_win


def min_acceptable_decimal(p_win: float, p_push: float = 0.0, min_ev: float = 0.0) -> float:
    """Worst decimal price that still gives EV >= min_ev."""
    check_probs(p_win, p_push)
    if p_win <= 0:
        return float("inf")
    return 1 + (min_ev + 1 - p_win - p_push) / p_win


def check_probs(p_win: float, p_push: float = 0.0) -> None:
    if not (0 <= p_win <= 1 and 0 <= p_push <= 1 and p_win + p_push <= 1 + 1e-9):
        raise OddsError(f"invalid probabilities: win={p_win}, push={p_push}")


def settle(result: str, stake: float, dec: float) -> float:
    """Profit (negative for a loss) for a settled bet. Push and void return the stake."""
    if result == WIN:
        return stake * (dec - 1)
    if result == LOSS:
        return -stake
    if result in (PUSH, VOID):
        return 0.0
    raise OddsError(f"unknown result: {result}")


def grade_line(value: float, point: float, side: str) -> str:
    """Grade an over/under (side 'over'/'under') or handicap ('cover': value + point vs 0)."""
    if side == "over":
        diff = value - point
    elif side == "under":
        diff = point - value
    elif side == "cover":
        diff = value + point
    else:
        raise OddsError(f"unknown side: {side}")
    if abs(diff) < 1e-9:
        return PUSH
    return WIN if diff > 0 else LOSS


def parlay_decimal(decs: Iterable[float]) -> float:
    d = 1.0
    for x in decs:
        d *= x
    return d


def settle_parlay(leg_results: Sequence[str], leg_decs: Sequence[float], stake: float) -> Tuple[str, float]:
    """Standard parlay settlement: any loss loses; push/void legs drop out (price 1.0)."""
    if any(r == LOSS for r in leg_results):
        return LOSS, -stake
    live = [d for r, d in zip(leg_results, leg_decs) if r == WIN]
    if not live:
        return PUSH, 0.0
    d = parlay_decimal(live)
    return WIN, stake * (d - 1)
