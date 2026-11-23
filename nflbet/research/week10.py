"""Reconstruct the previously inspected Week 10 development closes from archived raw data."""
import pandas as pd

from ..data import history as H
from ..teams import to_abbr
from .clv_audit import load_history_from_git
from .datasets import closing_dataset


def dataset(ref, games, stats, snaps):
    archive = load_history_from_git(ref)
    events = {e["eventId"]: e for e in archive["events"]}
    frames = []
    for name, (_, payload) in archive["files"].items():
        event = events[name.removesuffix(".json.gz").split("_", 2)[-1]]
        kickoff = pd.Timestamp(event["startTime"])
        matched = games[(games["home_team"] == to_abbr(event["homeTeamName"])) &
                        (games["away_team"] == to_abbr(event["awayTeamName"])) &
                        (games["kickoff"] == kickoff)]
        if len(matched) != 1:
            continue
        rows = H.rows_from_payload(payload)
        close = H.closing_lines(rows, kickoff)
        if len(close):
            frames.append(close.assign(game_id=matched.iloc[0]["game_id"]))
    if not frames:
        raise ValueError("no Week 10 history files matched nflverse games")
    ds = closing_dataset(pd.concat(frames, ignore_index=True), games, stats, snaps)
    ds.sources["odds_history_commit"] = archive["commit"]
    return ds
