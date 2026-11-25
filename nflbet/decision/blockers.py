"""The decision engine's HARD blockers, applied in one place to everything that can be shown, saved or posted as a bet:
the rundown card's opinion list and price-gap bets, the prediction log's qualifying rows, and the workflow slate's
Discord alerts (market-gap and model picks).

Hard blockers are ``Candidate.reasons`` prefixes: STALE, STARTED, DATA, INJURY (which covers INJURY/ROLE) and ROLE.
Validation notes (UNVALIDATED, PAPER-ONLY) are NOT blockers: they mark a line as an opinion with no proven edge.

Market-gap flags come from a market-only rule, so they need not match an engine candidate exactly. They are screened
FAIL-CLOSED; a flag is rejected when:
* the exact line (event, market, player, side, point) has a hard blocker on any engine candidate;
* the flag is a player prop and the player has a player-level blocker (INJURY, INJURY/ROLE, DATA) on ANY of his lines
  (this covers a point or book the engine did not price);
* the flag is a player prop and the engine has no candidate for that player in that event;
* the flag is a game line and the event has a game-level INJURY blocker; or the engine has no candidate for the same
  market and side in that event; or any candidate for that market and side carries a hard blocker (a different
  point or book does not escape the engine's verdict on that market).
For player props, STALE and STARTED are matched on the exact line only, because ``market_gap.find`` checks the
flagged offer's own freshness and kickoff; for game lines every hard blocker on the same market and side counts. Screening only ever removes flags. It never adds one, and it never changes a price or
probability.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import pandas as pd

from .engine import norm_name

HARD_BLOCKERS = ("STALE", "STARTED", "DATA", "INJURY", "ROLE")
PLAYER_LEVEL = ("INJURY", "ROLE", "DATA")   # about the player (or, for game lines, the team), not one price
NO_PLAYER = "no engine candidate for this player: injury/role not checked"
NO_GAME = "no engine candidate for this game market and side: not validated"


def engine_blockers(c) -> List[str]:
    """The candidate's hard blockers (empty list if none)."""
    return [r for r in (c.reasons or []) if str(r).startswith(HARD_BLOCKERS)]


def line_key(event_id, market: str, player, side: str, point) -> tuple:
    pt = None if point is None or pd.isna(point) else round(float(point), 3)
    return str(event_id), market, norm_name(player or ""), side, pt


def blocked_lines(cands, event_id) -> Dict[tuple, List[str]]:
    """{line key: hard blockers} for this event. If ANY candidate for a line (and side) is blocked, the line is."""
    out: Dict[tuple, List[str]] = {}
    for c in cands:
        if c.event_id != event_id:
            continue
        b = engine_blockers(c)
        if b:
            out.setdefault(line_key(c.event_id, c.market, c.player, c.selection, c.point), []).extend(b)
    return out


def blocked_players(cands, event_id) -> Dict[str, List[str]]:
    """{normalised player: player-level blockers from ANY of his lines in this event}; key "" holds game-level
    INJURY blockers from game-line candidates (e.g. a QB the team model cannot price)."""
    out: Dict[str, List[str]] = {}
    for c in cands:
        if c.event_id != event_id:
            continue
        prop = c.market.startswith("player_")
        for r in engine_blockers(c):
            if (prop and r.startswith(PLAYER_LEVEL)) or (not prop and r.startswith("INJURY")):
                out.setdefault(norm_name(c.player) if prop else "", []).append(r)
    return out


class _Event:
    def __init__(self, cands, event_id):
        mine = [c for c in cands if c.event_id == event_id]
        self.lines = blocked_lines(mine, event_id)
        self.players = blocked_players(mine, event_id)
        self.known_players = {norm_name(c.player) for c in mine if c.market.startswith("player_")}
        self.game_sides: Dict[tuple, List[str]] = {}       # (market, side) -> hard blockers, for game lines
        for c in mine:
            if not c.market.startswith("player_"):
                self.game_sides.setdefault((c.market, c.selection), []).extend(engine_blockers(c))


def flag_rejection(f, ev: "_Event") -> Optional[str]:
    """Why a market-gap flag must not be shown or posted, or None. ``f`` has event_id, market, player, selection,
    point."""
    prop = f.market.startswith("player_")
    blk = ev.lines.get(line_key(f.event_id, f.market, f.player if prop else "", f.selection, f.point))
    if blk:
        return f"engine blocker: {blk[0]}"
    who = norm_name(f.player) if prop else ""
    if who in ev.players:
        return f"engine blocker ({'player' if prop else 'game'}): {ev.players[who][0]}"
    if prop and who not in ev.known_players:
        return NO_PLAYER
    if not prop:
        side = ev.game_sides.get((f.market, f.selection))
        if side is None:
            return NO_GAME
        if side:
            return f"engine blocker (game line): {side[0]}"
    return None


def screen_flags(flags, cands) -> Tuple[list, List[tuple]]:
    """(flags that pass, [(flag, reason)] rejected). Fail-closed; see the module docstring."""
    events: Dict[str, _Event] = {}
    ok, rejected = [], []
    for f in flags:
        ev = events.get(f.event_id)
        if ev is None:
            ev = events[f.event_id] = _Event(cands, f.event_id)
        why = flag_rejection(f, ev)
        (rejected.append((f, why)) if why else ok.append(f))
    return ok, rejected


def diagnostic_lines(rejected: List[tuple]) -> List[str]:
    """Log lines for rejected flags (kept in the run log, never posted as bets)."""
    return [f"  REJECTED {getattr(f, 'label', '') or f.market} ({getattr(f, 'matchup', '')}, "
            f"{getattr(f, 'app', '')} {getattr(f, 'price_american', float('nan')):+.0f}): {why}" for f, why in rejected]
