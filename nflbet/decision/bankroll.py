"""Stake sizing and exposure caps (paper trading by default).

Bankroll controls LIMIT exposure; they do not create an edge. Sizing never increases after losses.

* flat:   a fixed stake per bet.
* kelly:  kelly_fraction x full Kelly, computed from the CONSERVATIVE (uncertainty-adjusted) probability:
          f* = (p_win * (d - 1) - p_loss) / (d - 1), with pushes returning the stake. Zero if f* <= 0.
* Caps (fractions of bankroll): per bet, per game (all bets on one game, incl. parlay legs on it),
  per day, and total open (unsettled) exposure. Bets on the same game are correlated, so the per-game cap
  bounds them jointly instead of sizing each one independently.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class Exposure:
    by_game: Dict[str, float] = field(default_factory=lambda: defaultdict(float))
    by_day: Dict[str, float] = field(default_factory=lambda: defaultdict(float))
    open_total: float = 0.0


def kelly_fraction(p_win: float, p_push: float, dec: float) -> float:
    b = dec - 1
    if b <= 0:
        return 0.0
    p_loss = 1 - p_win - p_push
    f = (p_win * b - p_loss) / b
    return max(f, 0.0)


def base_stake(cfg: dict, p_win_cons: float, p_push: float, dec: float) -> float:
    bk = cfg["bankroll"]
    if bk["mode"] == "kelly":
        return bk["bankroll"] * bk["kelly_fraction"] * kelly_fraction(p_win_cons, p_push, dec)
    return float(bk["flat_stake"])


def apply_caps(cfg: dict, stake: float, games: List[str], day: str, exp: Exposure) -> tuple:
    """Return (allowed stake, reason if reduced). ``games`` lists every game the bet touches."""
    bk = cfg["bankroll"]
    B = bk["bankroll"]
    limits = [(B * bk["max_bet_fraction"], "per-bet cap"),
              (B * bk["max_daily_fraction"] - exp.by_day[day], "daily cap"),
              (B * bk["max_open_fraction"] - exp.open_total, "open-exposure cap")]
    for g in games:
        limits.append((B * bk["max_game_fraction"] - exp.by_game[g], f"per-game cap ({g})"))
    allowed, why = stake, ""
    for lim, name in limits:
        if lim < allowed:
            allowed, why = max(lim, 0.0), name
    return round(allowed, 2), why


def commit(exp: Exposure, stake: float, games: List[str], day: str) -> None:
    for g in games:
        exp.by_game[g] += stake
    exp.by_day[day] += stake
    exp.open_total += stake


def exposure_from_ledger(open_bets) -> Exposure:
    """Build current exposure from open paper bets (DataFrame with stake, legs JSON, created_at)."""
    import json
    exp = Exposure()
    for r in open_bets.itertuples():
        legs = json.loads(r.legs) if isinstance(r.legs, str) else r.legs
        games = sorted({l.get("game_id") for l in legs if l.get("game_id")})
        commit(exp, float(r.stake), games, str(r.created_at)[:10])
    return exp
