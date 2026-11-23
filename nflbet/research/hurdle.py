"""Research-only hurdle for zero targets conditional on taking offensive snaps."""
from dataclasses import replace

import pandas as pd

from ..decision.engine import norm_name
from ..models import props as P
from .data_access import file_sha256
from .receiving import MARKETS

NAME = "receiving-zero-target-hurdle-v1"
COLUMN = "p_" + NAME
PRIOR_GAMES = 8


def spec():
    return {"name": NAME, "role": "research-challenger", "kind": "column", "column": COLUMN,
            "preregister": {"source_sha256": file_sha256(__file__), "prior_games": PRIOR_GAMES,
                            "markets": list(MARKETS)}}


def history_index(snaps, stats, games):
    """Observed prior offensive appearances, including appearances with no stats row."""
    snap = snaps[snaps["offense_snaps"] > 0].copy()
    snap["name"] = snap["player"].map(norm_name)
    st = stats.assign(name=stats["player_display_name"].map(norm_name))
    keys = ["team", "name"]
    # Keep identities only when one stable ID exists on each side of this crosswalk.
    ambiguous_snap = snap.groupby(keys)["pfr_player_id"].transform("nunique") != 1
    ambiguous_stats = st.groupby(keys)["player_id"].transform("nunique") != 1
    snap, st = snap[~ambiguous_snap], st[~ambiguous_stats]
    keys = ["game_id", *keys]
    st = st[~st.duplicated(keys, keep=False)]
    snap = snap[~snap.duplicated(keys, keep=False)]
    x = snap[keys].merge(st[keys + ["targets"]], on=keys, how="left", validate="one_to_one")
    x = x.merge(games[["game_id", "kickoff", "result_available_at"]], on="game_id", validate="many_to_one")
    x["targets"] = x["targets"].fillna(0)
    return {k: v.sort_values("kickoff") for k, v in x.groupby(["team", "name"])}


def distribution(market, h, pos, params, usage):
    dist = P.build(market, h, pos, params)
    if usage is None or len(usage) == 0 or dist.pn[0] >= 1:
        return dist
    prior_zero = dist.pn[0]
    zero = ((usage["targets"] == 0).sum() + PRIOR_GAMES * prior_zero) / (len(usage) + PRIOR_GAMES)
    pmf = dist.pn.copy() * ((1 - zero) / (1 - prior_zero))
    pmf[0] = zero
    return replace(dist, pn=pmf, opp_mean=dist.opp_mean * ((1 - zero) / (1 - prior_zero)))


def make_forecast(snaps, stats, games):
    participation = history_index(snaps, stats, games)

    def forecast(market, h, pos, params, as_of):
        last = h.iloc[-1]
        usage = participation.get((last["team"], norm_name(last["player_display_name"])))
        if usage is not None:
            usage = P.history(usage[usage["kickoff"] < as_of], as_of)
        return distribution(market, h, pos, params, usage), None

    return forecast
