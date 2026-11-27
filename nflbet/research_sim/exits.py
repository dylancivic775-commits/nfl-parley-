"""Early-exit / backup-substitution process, estimated from pbp (fit seasons only; research only).

Slots: QB (trailing-attempt leader), RB1 (trailing-carry leader), WR1 (trailing-target leader), all defined from the
previous WINDOW team games exactly as the simulator input builder does (index 0 of the rusher / receiver lists).
Involvement of a slot player = a pass attempt (QB), a carry (RB1), a target (WR1). An EXIT is detected when the starter
has no involvement for the rest of the game although the team had at least M relevant plays left, where M makes a
rotation-only gap implausible: (1 - s)^M <= 0.02 for trailing share s, M >= 4. Pregame inactive/DNP = exit at time 0.
Exit time = fraction of the game elapsed at the starter's last involvement. The detection rule is conservative (late exits
of low-share starters are not detectable), so rates are lower bounds. After an exit the starter's weight is removed and
the remaining weights renormalise (backup share = renormalised trailing share), the QB backup takes all passes."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data import WINDOW

SLOTS = {"QB": ("passer_player_id", 1, "att"), "RB1": ("rusher_player_id", 0, "car"),
         "WR1": ("receiver_player_id", 1, "tgt")}
P_GAP = 0.02
MIN_M = 4


def min_gap(share: float) -> int:
    s = float(np.clip(share, 0.05, 0.9))
    return int(max(MIN_M, np.ceil(np.log(P_GAP) / np.log(1.0 - s))))


def starter_table(scrim: pd.DataFrame, pg: pd.DataFrame, max_season: int, out_set: frozenset = frozenset()
                  ) -> pd.DataFrame:
    """One row per (game, team, slot) with the pregame-identified starter (earlier games only) and the outcome. Players
    in out_set {(season, week, player_id)} (final pregame report Out/Doubtful) are removed first, exactly as the
    simulator input builder does, so announced absences are not double counted as exits."""
    s = scrim[scrim.season <= max_season]
    tgm = s.groupby(["game_id", "posteam"]).agg(season=("season", "first"), week=("week", "first")).reset_index()
    tgm = tgm.sort_values(["season", "week", "game_id"])
    pgd = {k: v for k, v in pg.groupby(["game_id", "team"])}
    plays = {k: v.sort_values("play_id") for k, v in s.groupby(["game_id", "posteam"])}
    rows = []
    for team, g in tgm.groupby("posteam", sort=False):
        ids = list(g.game_id)
        sw = dict(zip(g.game_id, zip(g.season, g.week)))
        for i, gid in enumerate(ids):
            prev = [pgd[(x, team)] for x in ids[max(0, i - WINDOW):i] if (x, team) in pgd]
            if not prev:
                continue
            c = pd.concat(prev).groupby("player_id")[["car", "tgt", "att"]].sum()
            se, wk = sw[gid]
            c = c.loc[[p for p in c.index if (se, wk, p) not in out_set]]
            gp = plays[(gid, team)]
            for slot, (col, is_pass, vol) in SLOTS.items():
                if c[vol].sum() <= 0:
                    continue
                st = c[vol].idxmax()
                share = float(c.loc[st, vol] / c[vol].sum())
                rel = gp[(gp.is_pass == is_pass) & (gp[col].notna() if slot != "QB" else True)]
                who = rel[col].values
                n_rel = len(who)
                hit = np.nonzero(who == st)[0]
                last = int(hit[-1]) if len(hit) else -1
                after = n_rel - 1 - last
                if last >= 0:
                    elapsed = 1.0 - float(rel.game_seconds_remaining.iloc[last]) / 3600.0
                else:
                    elapsed = 0.0
                rows.append((gid, team, slot, st, share, n_rel, len(hit), after, min_gap(share), elapsed,
                             int(after >= min_gap(share))))
    return pd.DataFrame(rows, columns=["game_id", "team", "slot", "starter", "share", "n_rel", "n_inv", "after",
                                       "M", "t_last", "exit"])


def fit_exits(st: pd.DataFrame) -> dict:
    """{slot: {p_exit, n, times (elapsed fractions of exiters), p_dnp}} from a starter table of fit seasons."""
    out = {}
    for slot, x in st.groupby("slot"):
        ex = x[x.exit == 1]
        out[slot] = {"p_exit": float(x.exit.mean()), "n": int(len(x)), "n_exit": int(len(ex)),
                     "p_dnp": float((x.n_inv == 0).mean()), "times": np.sort(ex.t_last.values.astype(float))}
    return out
