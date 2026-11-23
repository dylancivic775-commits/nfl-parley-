"""Availability rules for three independent research-only feature experiments."""
from collections import defaultdict

from .collection import timestamp

FAMILIES = ("teammate_absence", "starting_qb", "prior_participation")


def available(events, event_id, prediction_at, kickoff, family):
    """Return latest known, independently sourced facts per subject.

    Records carry event_id (the event being predicted), subject_id (player or team),
    source, published_at, observed_at and value. Participation records additionally
    identify the prior game and its kickoff. Equal-time conflicts are excluded.
    """
    if family not in FAMILIES:
        raise ValueError("unknown pregame feature family")
    decision, start = timestamp(prediction_at), timestamp(kickoff)
    if decision >= start:
        raise ValueError("prediction must precede kickoff")
    candidates = defaultdict(list)
    for record in events:
        if record.get("event_id") != event_id or record.get("family") != family:
            continue
        if not all(record.get(k) for k in ("subject_id", "source", "published_at", "observed_at")):
            continue
        try:
            published, observed = timestamp(record["published_at"]), timestamp(record["observed_at"])
            if not published <= observed <= decision:
                continue
            prior_game = None
            if family == "prior_participation":
                prior_game = record.get("prior_game_id")
                if not prior_game or prior_game == event_id or timestamp(record.get("prior_kickoff")) >= published:
                    continue
        except (ValueError, TypeError):
            continue
        if "value" not in record or record["value"] is None:
            continue
        key = (record["subject_id"], prior_game) if prior_game else record["subject_id"]
        candidates[key].append((published, record))
    out = {}
    for subject, items in candidates.items():
        latest = max(stamp for stamp, _ in items)
        versions = [record for stamp, record in items if stamp == latest]
        if all(r["value"] == versions[0]["value"] for r in versions):
            out[subject] = min(versions, key=lambda r: (timestamp(r["observed_at"]), r["source"]))
    return out
