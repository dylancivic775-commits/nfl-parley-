"""Parlay evaluation with explicit safeguards. Straight bets are the default.

Rules
-----
* 2-3 legs only.
* Same-game parlays are refused while ``allow_same_game`` is false (no validated joint model exists).
  Legs from the same game are correlated; multiplying their marginals would be wrong.
* Legs from different games are treated as independent. That is an assumption, not a fact (shared
  weather/slate effects are ignored); it is reported with the result.
* Each leg must be a supported, non-stale candidate with a computed probability.
* EV needs the sportsbook's ACTUAL parlay quote. Without it only the fair price is reported; we never infer
  a book's parlay (especially SGP) payout from the legs.
* Overlap with open singles on the same games is reported and counted against per-game exposure.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from .. import odds as O


@dataclass
class ParlayResult:
    status: str                      # supported | unsupported
    reasons: List[str] = field(default_factory=list)
    joint_prob: Optional[float] = None
    fair_american: Optional[float] = None
    quote_american: Optional[float] = None
    ev: Optional[float] = None
    assumptions: List[str] = field(default_factory=list)
    overlapping_games: List[str] = field(default_factory=list)


def evaluate(legs: List[dict], cfg: dict, quote_american: Optional[float] = None,
             open_games: Optional[set] = None) -> ParlayResult:
    """legs: dicts with game_id, final_prob (P win | no push), model_push, status, market, label."""
    pc = cfg["parlay"]
    res = ParlayResult("unsupported")
    if not pc["enabled"]:
        res.reasons.append("parlays disabled in config")
        return res
    if not 2 <= len(legs) <= pc["max_legs"]:
        res.reasons.append(f"parlays must have 2-{pc['max_legs']} legs")
        return res
    games = [l.get("game_id") for l in legs]
    if len(set(games)) < len(games) and not pc["allow_same_game"]:
        res.reasons.append("same-game legs: correlated, and no validated joint model exists (SGP disabled)")
        return res
    for l in legs:
        if l.get("final_prob") is None:
            res.reasons.append(f"no probability for leg {l.get('label')}")
        if l.get("status") == "pass":
            res.reasons.append(f"leg failed checks: {l.get('label')} ({l.get('reasons')})")
    if res.reasons:
        return res
    # P(all legs win) with independence across games. A pushed leg drops out of a real parlay; ignoring
    # that makes this slightly conservative for whole-number lines.
    p = 1.0
    for l in legs:
        p *= l["final_prob"] * (1 - (l.get("model_push") or 0.0))
    res.joint_prob = p
    res.fair_american = O.decimal_to_american(1 / p) if p > 0 else None
    res.assumptions.append("legs from different games treated as independent")
    res.overlapping_games = sorted(set(games) & (open_games or set()))
    if quote_american is None:
        if pc["require_quote"]:
            res.reasons.append("no sportsbook parlay quote supplied: EV not computed (fair price only)")
        return res
    dec = O.american_to_decimal(quote_american)
    res.quote_american = quote_american
    res.ev = p * dec - 1
    res.status = "supported"
    return res
