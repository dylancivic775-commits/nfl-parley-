"""Rebuild exact MoneyLine quotes and match decision and closing snapshots offline."""
from collections import Counter
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import math

from ..data import history as H
from ..data import moneyline as ML
from ..odds import OddsError, american_to_decimal
from .collection import plan_id, timestamp

KEY = ("event_id", "book", "market", "player_id", "side", "point", "alternate")


def exact_point(value, market):
    if market == "moneyline" and value is None:
        return None
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("line point must be finite")
    # Keep precision and produce the same key for 52.5 and 52.50.
    if not number:
        return "0"
    whole, dot, fraction = format(number, "f").partition(".")
    fraction = fraction.rstrip("0")
    return whole + dot + fraction if fraction else whole


def offers(event, endpoint):
    if endpoint == "odds":
        for book in event.get("bookmakers", []):
            for market in book.get("markets", []):
                for outcome in market.get("outcomes", []):
                    name = outcome.get("name")
                    side = "home" if name == event.get("homeTeamName") else "away" if name == event.get("awayTeamName") else name
                    yield book.get("bookmakerId"), market, {}, side, outcome.get("point"), outcome, {}
    else:
        for player in event.get("players", []):
            for market in player.get("markets", []):
                for line in market.get("lines", []):
                    for offer in line.get("offers", []):
                        yield offer.get("bookmakerId"), market, player, offer.get("selection"), line.get("point"), offer, line


def quote_key(row):
    return tuple(row[k] for k in KEY)


def put_unique(rows, bad, key, row, counts):
    old = rows.get(key)
    if old is None and key not in bad:
        rows[key] = row
    elif old == row:
        counts["identical_duplicate"] += 1
    else:
        counts["conflicting_duplicate"] += 1
        bad.add(key)
        rows.pop(key, None)


def live_rows(body, p, call, received, counts):
    data = body.get("data", {})
    events = data if isinstance(data, list) else [data]
    kickoff = timestamp(call["kickoff"])
    if not received < kickoff:
        counts["received_at_or_after_kickoff"] += 1
        return []
    if p["stage"] == "close" and (kickoff - received).total_seconds() > p["close_minutes"] * 60:
        counts["outside_close_window"] += 1
        return []
    rows, bad = {}, set()
    for ev in events:
        if not isinstance(ev, dict) or ev.get("eventId") != call["event_id"]:
            counts["unexpected_or_missing_event_id"] += 1
            continue
        try:
            poll = timestamp(ev.get("fetchedAt"))
            if timestamp(ev.get("startTime")) != kickoff:
                counts["kickoff_mismatch"] += 1
                continue
        except (ValueError, TypeError):
            counts["missing_or_invalid_timestamp"] += 1
            continue
        if not 0 <= (received - poll).total_seconds() <= p["age_minutes"] * 60:
            counts["stale_or_future_poll"] += 1
            continue
        if p["stage"] == "close" and (kickoff - poll).total_seconds() > p["close_minutes"] * 60:
            counts["poll_outside_close_window"] += 1
            continue
        for book, market, player, side, point, offer, line in offers(ev, call["endpoint"]):
            mk, suffix_alt = H.base_market(market.get("marketType") or "")
            if mk not in p["markets"] or book not in p["books"]:
                continue
            if offer.get("sourceType") not in (None, "sportsbook", "exchange"):
                continue
            if any(level.get("isStale") for level in (market, line, offer)):
                counts["provider_stale"] += 1
                continue
            side = str(side).lower()
            prop = mk in ML.PROP_MARKETS
            player_id = player.get("playerId")
            if prop and (not isinstance(player_id, str) or not player_id.strip() or
                         player.get("resolutionStatus") not in (None, "resolved")):
                counts["missing_or_unresolved_player_id"] += 1
                continue
            allowed_sides = {"over", "under"} if prop or mk == "total" else {"home", "away"}
            if side not in allowed_sides:
                counts["invalid_side"] += 1
                continue
            if prop and market.get("format") != "over_under":
                counts["invalid_prop_format"] += 1
                continue
            flags = [level["isAlternate"] for level in (market, line, offer) if "isAlternate" in level]
            if any(type(flag) is not bool for flag in flags) or (not flags and not suffix_alt):
                counts["missing_or_invalid_line_type"] += 1
                continue
            try:
                point = exact_point(point, mk)
                price = float(offer["price"])
                if not math.isfinite(price) or american_to_decimal(price) <= 1:
                    raise ValueError("invalid price")
            except (KeyError, InvalidOperation, OddsError, TypeError, ValueError):
                counts["invalid_line_or_price"] += 1
                continue
            row = {"event_id": call["event_id"], "kickoff": kickoff.isoformat(), "book": book,
                   "market": mk, "player_id": player_id if prop else None, "player": player.get("playerName"),
                   "side": side, "point": point, "alternate": suffix_alt or any(flags), "price": price,
                   "poll": poll.isoformat(), "received": received.isoformat(),
                   "published_at": offer.get("lastUpdate") or market.get("lastUpdate")}
            put_unique(rows, bad, quote_key(row), row, counts)
    return list(rows.values())


def history_rows(body, p, call, received, counts):
    """Provider snapshots have consensus and best-price fields, without a full sportsbook quote grid."""
    kickoff = timestamp(call["kickoff"])
    data = body.get("data", body)
    if not isinstance(data, dict) or data.get("eventId") != call["event_id"] or received <= kickoff:
        counts["invalid_history_event_or_receipt"] += 1
        return []
    rows, bad = {}, set()
    for snap in data.get("snapshots", []):
        try:
            snapshot = timestamp(snap.get("snapshotAt"))
        except (ValueError, TypeError):
            counts["invalid_history_poll"] += 1
            continue
        if not 0 < (kickoff - snapshot).total_seconds() <= p["close_minutes"] * 60:
            continue
        for market in snap.get("markets", []):
            mk, alternate = H.base_market(market.get("marketType") or "")
            if mk not in p["markets"]:
                continue
            player_id = market.get("playerId")
            if mk in ML.PROP_MARKETS and (not isinstance(player_id, str) or not player_id.strip()):
                counts["missing_or_unresolved_player_id"] += 1
                continue
            try:
                point = exact_point(market.get("point"), mk)
            except (ValueError, InvalidOperation):
                counts["invalid_line_or_price"] += 1
                continue
            side = str(market.get("outcome", "")).lower()
            if not side or (mk not in ("moneyline", "spread") and side not in ("over", "under")):
                counts["invalid_side"] += 1
                continue
            row = {"event_id": call["event_id"], "kickoff": kickoff.isoformat(), "market": mk,
                   "player_id": player_id, "player": market.get("player"), "point": point,
                   "alternate": alternate, "side": side, "poll": snapshot.isoformat(),
                   "received": received.isoformat(), "fair_odds": market.get("fairOdds"),
                   "best_book": market.get("bestBook"), "best_price": market.get("bestPrice"),
                   "avg_price": market.get("avgPrice"), "book_count": market.get("bookCount")}
            key = (mk, player_id, point, alternate, side, row["poll"])
            put_unique(rows, bad, key, row, counts)
    return sorted(rows.values(), key=lambda r: r["poll"])


def in_close_window(received, call, p):
    return 0 < (timestamp(call["kickoff"]) - received).total_seconds() <= p["close_minutes"] * 60


def replay(db):
    quotes, history, audit = [], [], []
    latest_close = {}
    for pid, spec in db.execute("SELECT id, spec FROM plans ORDER BY rowid"):
        p = json.loads(spec, parse_float=float)
        if plan_id(p) != pid:
            raise ValueError(f"plan hash mismatch for {pid}")
        attempts = {r[0]: r[1:] for r in db.execute(
            "SELECT seq, received_at, code, sha256, body FROM attempts WHERE plan_id=?", (pid,))}
        for seq, call in enumerate(p["calls"]):
            counts = Counter()
            flags = {"plan_id": pid, "seq": seq, "stage": p["stage"], "capture": p["capture"]}
            provenance = {**flags, **call}
            received, status, digest, raw = attempts.get(seq, (None, None, None, None))
            if raw is not None and sha256(raw).hexdigest() != digest:
                raise ValueError(f"raw response hash mismatch for {pid}/{seq}")
            provenance.update(raw_sha256=digest, received_at=received, status=status)
            rows = []
            if status == 200:
                try:
                    body = json.loads(raw, parse_float=Decimal)
                except (ValueError, TypeError):
                    body = None
                if isinstance(body, dict) and body.get("success", True) is True:
                    if p["stage"] == "close":
                        candidate = (timestamp(received), pid, seq)
                        if in_close_window(candidate[0], call, p):
                            supported = ML.GAME_MARKETS if call["endpoint"] == "odds" else ML.PROP_MARKETS
                            for book in p["books"]:
                                for market in p["markets"]:
                                    if market in supported:
                                        scope = (call["event_id"], call["kickoff"], book, market)
                                        latest_close[scope] = max(candidate, latest_close.get(scope, candidate))
                    parse = history_rows if p["stage"] == "history" else live_rows
                    rows = [{**row, **flags, "raw_sha256": digest}
                            for row in parse(body, p, call, timestamp(received), counts)]
                else:
                    counts["provider_failure"] += 1
            elif seq not in attempts:
                counts["missing_request"] += 1
            elif status is None:
                counts["unknown_request_outcome"] += 1
            else:
                counts["http_error"] += 1
            if p["stage"] == "history":
                history.extend(rows)
                expected = {(None, mk) for mk in p["markets"]}
                seen = {(None, r["market"]) for r in rows}
            else:
                quotes.extend(rows)
                supported = ML.GAME_MARKETS if call["endpoint"] == "odds" else ML.PROP_MARKETS
                expected = {(b, mk) for b in p["books"] for mk in p["markets"] if mk in supported}
                seen = {(r["book"], r["market"]) for r in rows}
            audit.append({**provenance, "rows": len(rows), "issues": dict(counts),
                          "missing_book_markets": sorted(expected - seen)})

    # The last close response supersedes earlier offers, including lines it removed.
    closes = {}
    for row in quotes:
        scope = (row["event_id"], row["kickoff"], row["book"], row["market"])
        candidate = (timestamp(row["received"]), row["plan_id"], row["seq"])
        if latest_close.get(scope) == candidate:
            closes[quote_key(row), row["kickoff"]] = row
    matches = []
    for row in quotes:
        if row["stage"] != "decision":
            continue
        close = closes.get((quote_key(row), row["kickoff"]))
        if close and (timestamp(close["poll"]) <= timestamp(row["poll"]) or
                      timestamp(close["received"]) <= timestamp(row["received"])):
            close = None
        matches.append({"decision": row, "close": close})
    snapshots = {}
    for row in sorted(history, key=lambda r: (timestamp(r["poll"]), timestamp(r["received"]))):
        key = tuple(row[k] for k in ("event_id", "kickoff", "market", "player_id", "side", "point", "alternate"))
        snapshots[key] = row
    return {"responses": audit, "quotes": quotes, "consensus_history": history, "consensus_closes": list(snapshots.values()),
            "matches": matches, "missing_closes": sum(m["close"] is None for m in matches)}


def json_value(value):
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")
