"""Append-only paper ledger (JSONL) with a SHA-256 hash chain and a kickoff lock.  Research only; no wagers.

Entry types: prediction | settlement | correction.
* Every entry carries seq, prev_hash and hash = sha256(prev_hash + canonical_json(entry without hash)).
* New predictions for a game are REFUSED at or after its kickoff (recorded_at >= kickoff_utc).
* Nothing is ever edited. Settlements (once per prediction, after kickoff) and clearly labelled corrections are appended as new entries.
* verify(path) recomputes the chain and checks the lock invariants; any edit, deletion or reordering breaks it.
CLI: python ledger.py verify <path> | python ledger.py show <path>"""
import hashlib, json, os, sys
from datetime import datetime, timezone

try:
    from . import paths as P
except ImportError:
    import paths as P

GENESIS = "0" * 64
DEFAULT_PATH = os.path.join(P.OUT, "ledger.jsonl")          # not committed (data/ is git-ignored)
SNAPSHOT_DIR = os.path.join(P.HERE, "ledger")               # committed snapshots
PRED_FIELDS = ["game_id", "kickoff_utc", "sportsbook", "odds_timestamp", "player", "team", "market", "selection", "side", "line", "odds_american",
               "p_model", "p_champion", "p_conservative", "breakeven", "market_fair_lo", "market_fair_mid", "market_fair_hi", "ev", "ev_conservative",
               "boost_ev", "classification", "policy_tags", "evidence_grade", "model_version", "data_cutoff", "notes"]
TYPES = ("prediction", "settlement", "correction")


class LedgerError(Exception):
    pass


def utcnow():
    return datetime.now(timezone.utc)


def parse_ts(s):
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def iso(d):
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canon(d):
    return json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def entry_hash(prev, body):
    return hashlib.sha256((prev + canon(body)).encode()).hexdigest()


def read(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                out.append(json.loads(ln))
    return out


def _clean(v):
    if isinstance(v, float) and v != v:
        return None
    if hasattr(v, "item"):
        v = v.item()
        return None if isinstance(v, float) and v != v else v
    return v


def _append(path, etype, fields, now):
    es = read(path)
    prev = es[-1]["hash"] if es else GENESIS
    body = {"seq": len(es), "type": etype, "recorded_at": iso(now), "prev_hash": prev, **fields}
    e = dict(body); e["hash"] = entry_hash(prev, body)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(canon(e) + "\n")
    return e


def add_prediction(path, rec, now=None):
    """Append a prediction.  Refused if now >= the game's kickoff (the lock) or if required fields are missing."""
    now = now or utcnow()
    for k in ("game_id", "kickoff_utc", "market", "selection", "model_version", "data_cutoff"):
        if not rec.get(k):
            raise LedgerError(f"missing field {k}")
    if now >= parse_ts(rec["kickoff_utc"]):
        raise LedgerError(f"kickoff lock: game {rec['game_id']} kicked off at {rec['kickoff_utc']}; new predictions are refused")
    fields = {k: _clean(rec.get(k)) for k in PRED_FIELDS}
    fields["policy_tags"] = sorted(rec.get("policy_tags") or [])
    fields["entry_id"] = f"{rec['game_id']}|{rec.get('player') or ''}|{rec['market']}|{rec['selection']}"
    if any(e["type"] == "prediction" and e["entry_id"] == fields["entry_id"] for e in read(path)):
        raise LedgerError(f"duplicate prediction {fields['entry_id']}: predictions cannot be edited (corrections are appended instead)")
    return _append(path, "prediction", fields, now)


def add_settlement(path, entry_id, actual, outcome, now=None, note=""):
    """Settlement record for an existing prediction; only after kickoff; at most one per prediction (later changes are corrections)."""
    now = now or utcnow()
    es = read(path)
    pred = [e for e in es if e["type"] == "prediction" and e["entry_id"] == entry_id]
    if not pred:
        raise LedgerError(f"unknown prediction {entry_id}")
    if now < parse_ts(pred[0]["kickoff_utc"]):
        raise LedgerError("settlement before kickoff refused")
    if outcome not in ("win", "loss", "push", "void"):
        raise LedgerError("outcome must be win|loss|push|void")
    if any(e["type"] == "settlement" and e["ref"] == entry_id for e in es):
        raise LedgerError("already settled; append a labelled correction instead")
    return _append(path, "settlement", {"ref": entry_id, "game_id": pred[0]["game_id"], "actual": _clean(actual), "outcome": outcome, "note": note}, now)


def add_correction(path, ref, reason, fields, now=None):
    """Clearly labelled correction appended as a NEW entry (the original is never touched).  `reason` is required."""
    if not reason or not str(reason).strip():
        raise LedgerError("a correction needs a reason")
    es = read(path)
    if not any(e.get("entry_id") == ref or e.get("ref") == ref for e in es):
        raise LedgerError(f"unknown reference {ref}")
    return _append(path, "correction", {"ref": ref, "label": "CORRECTION", "reason": reason, "fields": fields}, now or utcnow())


def verify(path):
    """Return (ok, problems).  Checks hash chain, seq, timestamps, kickoff lock and settlement/reference rules."""
    es = read(path); bad = []; prev = GENESIS; preds = {}; settled = set(); last_t = None
    for i, e in enumerate(es):
        h = e.get("hash"); body = {k: v for k, v in e.items() if k != "hash"}
        if e.get("seq") != i: bad.append(f"seq {i}: expected {i}, got {e.get('seq')}")
        if e.get("prev_hash") != prev: bad.append(f"seq {i}: prev_hash mismatch (chain broken)")
        if entry_hash(prev, body) != h: bad.append(f"seq {i}: hash mismatch (entry altered)")
        if e.get("type") not in TYPES: bad.append(f"seq {i}: bad type")
        t = parse_ts(e["recorded_at"])
        if last_t and t < last_t: bad.append(f"seq {i}: recorded_at goes backwards")
        last_t = t
        if e["type"] == "prediction":
            if t >= parse_ts(e["kickoff_utc"]): bad.append(f"seq {i}: prediction recorded at/after kickoff")
            preds[e["entry_id"]] = e
        elif e["type"] == "settlement":
            p = preds.get(e["ref"])
            if p is None: bad.append(f"seq {i}: settlement for unknown prediction")
            elif t < parse_ts(p["kickoff_utc"]): bad.append(f"seq {i}: settlement before kickoff")
            if e["ref"] in settled: bad.append(f"seq {i}: duplicate settlement")
            settled.add(e["ref"])
        elif e["type"] == "correction":
            if e.get("label") != "CORRECTION" or not e.get("reason"): bad.append(f"seq {i}: unlabelled correction")
        prev = h
    return (not bad), bad


def summary(path):
    es = read(path)
    c = {t: sum(e["type"] == t for e in es) for t in TYPES}
    return {"entries": len(es), **c, "head": es[-1]["hash"] if es else GENESIS}


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "verify":
        ok, bad = verify(sys.argv[2]); print("OK" if ok else "FAILED", summary(sys.argv[2]))
        for b in bad: print(" -", b)
        sys.exit(0 if ok else 1)
    if len(sys.argv) >= 3 and sys.argv[1] == "show":
        for e in read(sys.argv[2]): print(e["seq"], e["type"], e["recorded_at"], e.get("entry_id") or e.get("ref"), e.get("classification", ""), e["hash"][:10])
        sys.exit(0)
    print(__doc__); sys.exit(2)
