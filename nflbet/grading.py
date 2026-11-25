"""Grading of a prop or game-line pick when nflverse may not have every row yet.

A missing stat row is NOT evidence that the player did not play:
  * the game is not marked played               -> pending
  * the game has no player-stat rows at all yet  -> pending (stats not posted)
  * the player has a stat row                    -> graded on it
  * no stat row, and the game's snap counts are posted:
      - the player took at least one snap (offense, defense or special teams) -> played: graded as 0
      - the player is absent from that game's snap counts, AND his name appears in the season's snap file
        (so a name mismatch cannot cause it)                                    -> void (non-participation confirmed)
  * anything else (no snap counts for the game, a name we cannot match, or a name shared by two different
    players: by pfr_player_id, else by team)                                     -> review (stays ungraded)
A row in the snap file with all-zero snaps counts as not playing (nflverse lists players with snaps).
"""
from __future__ import annotations

from typing import Optional

import pandas as pd

from . import odds as O
from .decision.engine import norm_name

PENDING, REVIEW = "pending", "review"
SNAP_COLS = ("offense_snaps", "defense_snaps", "st_snaps")


def resolve(leg: dict, games: pd.DataFrame, stats: Optional[pd.DataFrame], snaps: Optional[pd.DataFrame]) -> str:
    from .paper import grade_leg
    g = grade_leg(leg, games, stats)
    if g is None:
        return PENDING
    if g != "review":
        return g
    gid, player = leg["game_id"], norm_name(leg.get("player") or "")
    if stats is None or not (stats["game_id"] == gid).any():
        return PENDING                                    # the game's player stats are not posted yet
    if snaps is None or snaps.empty or not (snaps["game_id"] == gid).any():
        return REVIEW                                     # cannot confirm participation either way
    names = snaps["player"].map(lambda n: norm_name(n) if isinstance(n, str) else "")
    same = snaps.loc[names == player]
    if ("pfr_player_id" in same and same["pfr_player_id"].dropna().nunique() > 1) or \
            ("pfr_player_id" not in same and "team" in same and same["team"].nunique() > 1):
        return REVIEW          # two different players share this name (a traded player keeps one id): can't tell
    here = snaps[(snaps["game_id"] == gid) & (names == player)]
    cols = [c for c in SNAP_COLS if c in snaps]
    if len(here) and here[cols].fillna(0).sum(axis=1).gt(0).any():
        return O.grade_line(0.0, float(leg["point"]), leg["selection"])   # played, recorded nothing
    if (names == player).any():
        return O.VOID                                     # known name, absent from this game's snaps: did not play
    return REVIEW                                         # name never seen in snap counts: possible mismatch
