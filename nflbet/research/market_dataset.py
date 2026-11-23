"""Adapt captured consensus closes to the existing evaluator's closing-line schema."""
from contextlib import closing
import json

import pandas as pd

from ..data.history import fair_prob
from ..models.props import ODDS_MARKET
from .collection import timestamp
from .data_access import file_sha256, ro_connect
from .datasets import closing_dataset
from .market_replay import replay


def dataset(archive, event_map, games, stats, snaps, *, start=None, end=None):
    mapping = json.loads(event_map.read_text())
    if not isinstance(mapping, dict) or len(set(mapping.values())) != len(mapping):
        raise ValueError("event map must map provider event IDs to distinct nflverse game IDs")
    index = games.set_index("game_id")
    with closing(ro_connect(archive)) as db:
        captured = replay(db)
    records = []
    for r in captured["consensus_closes"]:
        kickoff = timestamp(r["kickoff"])
        if (start is not None and kickoff < start) or (end is not None and kickoff >= end):
            continue
        if r["market"] not in ODDS_MARKET:
            continue
        game_id = mapping.get(r["event_id"])
        if game_id not in index.index:
            raise ValueError(f"missing nflverse game mapping for {r['event_id']}")
        if index.loc[game_id, "kickoff"] != kickoff:
            raise ValueError(f"kickoff mismatch for {r['event_id']}")
        records.append({"game_id": game_id, "market": r["market"], "alternate": int(r["alternate"]),
                        "player": r["player"], "point": float(r["point"]), "outcome": r["side"].title(),
                        "avg_price": float(r["avg_price"]) if r["avg_price"] is not None else None,
                        "fair_prob": fair_prob(r["fair_odds"]), "book_count": r["book_count"],
                        "minutes_before_kickoff": (kickoff - timestamp(r["poll"])).total_seconds() / 60})
    columns = ["game_id", "market", "alternate", "player", "point", "outcome", "avg_price", "fair_prob", "book_count",
               "minutes_before_kickoff"]
    closes = pd.DataFrame(records, columns=columns)
    # The existing scorer resolves by player name. Exclude any identity collision before using it.
    key = ["game_id", "market", "alternate", "player", "point", "outcome"]
    closes = closes.dropna(subset=["player"])
    closes = closes[~closes.duplicated(key, keep=False)]
    ds = closing_dataset(closes, games, stats, snaps)
    ds.name = "captured_consensus_close"
    ds.notes = ["Retrospective consensus closing-line accuracy. Sportsbook-specific decision/close matching is in replay.",
                "Prices are provider closing averages. CLV is undefined when the forecast is evaluated at the close."]
    ds.leakage_notes[0] = "Consensus no-vig snapshot selected inside the collection plan's pre-kickoff close window."
    ds.sources.update(archive=file_sha256(archive), event_map=file_sha256(event_map))
    return ds
