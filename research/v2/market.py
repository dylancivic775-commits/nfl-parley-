"""Stage 5 market math (research only; no prices are fetched, everything is owner-supplied).

* implied probability / break-even from American or decimal odds
* two-sided no-vig fair probability: proportional and power methods (a range between them)
* one-sided fair probability: a RANGE assuming a 4.5%-8% overround, never a point claim
* EV per unit stake, conservative EV (model probability minus a calibration margin)
* profit-boost calculator that uses the actual promotion terms (boost %, max stake, min odds, eligibility)
* alt-line probability curves from workload.prob_at_least (asserted monotone non-increasing)
"""
import math
import numpy as np

try:
    from . import workload as W
except ImportError:
    import workload as W

OVERROUND_LO, OVERROUND_HI = 0.045, 0.08   # assumed book margin range for one-sided ladders (documented assumption, not measured)


def implied(american):
    """Implied probability (break-even win probability) of American odds."""
    a = float(american)
    if a == 0 or math.isnan(a):
        raise ValueError("invalid American odds")
    return 100.0 / (a + 100.0) if a > 0 else -a / (-a + 100.0)


def decimal_odds(american):
    return 1.0 / implied(american)


def profit_per_unit(american):
    return decimal_odds(american) - 1.0


def from_decimal(d):
    """Decimal odds -> American (rounded)."""
    if d <= 1:
        raise ValueError("decimal odds must exceed 1")
    return round((d - 1) * 100) if d >= 2 else round(-100 / (d - 1))


def novig_two_sided(a1, a2):
    """Fair probability of side 1 from a two-sided market.
    Returns dict(proportional, power, lo, hi, mid, overround).  The power method solves p1^k + p2^k = 1."""
    i1, i2 = implied(a1), implied(a2)
    s = i1 + i2
    if s <= 1.0:
        raise ValueError("two-sided prices sum to <= 1 (no overround): check inputs")
    prop = i1 / s
    lo_k, hi_k = 1.0, 20.0
    for _ in range(80):                                   # bisection on k (monotone: larger k, smaller sum)
        k = 0.5 * (lo_k + hi_k)
        if i1 ** k + i2 ** k > 1.0:
            lo_k = k
        else:
            hi_k = k
    pw = i1 ** (0.5 * (lo_k + hi_k))
    lo, hi = min(prop, pw), max(prop, pw)
    return {"proportional": prop, "power": pw, "lo": lo, "hi": hi, "mid": 0.5 * (lo + hi), "overround": s - 1.0}


def fair_one_sided(american, lo=OVERROUND_LO, hi=OVERROUND_HI):
    """Fair-probability RANGE for a one-sided price assuming the market's overround is lo..hi (proportional removal).
    The true overround of a ladder rung is unknown, so only the range [lo_p, hi_p] and its midpoint are returned."""
    i = implied(american)
    f_hi, f_lo = i / (1.0 + lo), i / (1.0 + hi)
    return {"lo": f_lo, "hi": f_hi, "mid": 0.5 * (f_lo + f_hi), "assumed_overround": [lo, hi], "note": "range from an assumed overround, not a measured fair price"}


def ev(p, american):
    """Expected profit per 1 unit staked at American odds when the win probability is p (pushes/voids excluded)."""
    return float(p) * decimal_odds(american) - 1.0


def break_even(american):
    return implied(american)


def boost_ev(p, american, boost_pct, max_stake=None, min_odds=None, eligible=True, stake=None):
    """Profit-boost EV using the actual promotion terms.
    Boost applies to NET WINNINGS: payout profit = (d-1)*(1+boost_pct/100).  Returns EV per unit, whether the promo applies,
    and the dollar EV at the stake actually usable (min(stake, max_stake)).  If the bet is not eligible (odds below min_odds,
    eligibility False) the unboosted EV is returned with applies=False so a boost is never credited when it would not apply.
    min_odds is an American price: the bet qualifies only if its odds are at least that good (e.g. -200 admits -150 but not -300)."""
    d = decimal_odds(american)
    base = float(p) * d - 1.0
    reasons = []
    if not eligible:
        reasons.append("promo not available/eligible for this bet")
    if min_odds is not None and decimal_odds(american) < decimal_odds(min_odds):
        reasons.append(f"odds {american} are worse than the promo minimum {min_odds}")
    if boost_pct is None or boost_pct <= 0:
        reasons.append("no boost")
    applies = not reasons
    if not applies:
        return {"applies": False, "ev_per_unit": base, "boosted_odds_decimal": d, "boosted_american": from_decimal(d), "usable_stake": stake, "dollar_ev": None if stake is None else base * stake, "reasons": reasons}
    bd = 1.0 + (d - 1.0) * (1.0 + boost_pct / 100.0)
    e = float(p) * bd - 1.0
    use = None if stake is None else (min(stake, max_stake) if max_stake is not None else stake)
    if use is None and max_stake is not None:
        use = max_stake
    return {"applies": True, "ev_per_unit": e, "boosted_odds_decimal": bd, "boosted_american": from_decimal(bd), "breakeven_boosted": 1.0 / bd,
            "usable_stake": use, "dollar_ev": None if use is None else e * use,
            "reasons": ([] if max_stake is not None else ["max stake not supplied: dollar EV not computed"])}


def alt_curve(samples, thresholds):
    """P(Y >= L) for the supplied thresholds from workload.prob_at_least; asserts monotone non-increasing in L."""
    thr = np.asarray(sorted(thresholds), float)
    p = W.prob_at_least(samples, thr)
    assert np.all(np.diff(p) <= 1e-12), "alt-line curve is not monotone non-increasing"
    return dict(zip(thr.tolist(), p.tolist()))


def p_under(samples, line):
    """P(Y < line) for an Under at a half-point line (e.g. 235.5 -> P(Y <= 235)); consistent with p_over = 1 - p_under."""
    return float((np.asarray(samples) < line).mean())


def p_over(samples, line):
    return float((np.asarray(samples) > line).mean())
