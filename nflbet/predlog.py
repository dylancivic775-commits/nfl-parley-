"""Prospective prediction log: frozen, fingerprinted model versions, scored only on clean post-freeze evidence.

Every rundown appends one row per evaluated prop line and per frozen model version. Each row records:
  * timestamped odds: best FanDuel/DraftKings price, book, when MoneyLine last polled the book, and its age;
  * the model probability and the market benchmark: consensus no-vig probability, method and book count;
  * the frozen qualification rule's decision, each of its parts, and the engine's own blockers;
  * which external sources named the same selection at the same numerical line;
  * the fingerprint of the code, config, artifacts and fitted parameters that produced it.
Outcomes are graded later from nflverse (0 credits).

Rules that keep the evaluation clean:
  * Versions are defined in ``frozen_versions.json``, each with a FINGERPRINT. ``fingerprint()`` hashes:
    - the model and decision code;
    - the relevant config sections;
    - the backtest artifacts;
    - the fitted prop parameters.
    A version only logs when the live fingerprint matches its frozen one. Any change means a new version with a
    new freeze time.
  * Re-renders are idempotent: a row whose version, fingerprint, line and odds snapshot are already logged is
    not written again. The FIRST clean decision per line is the one that counts; later rows never replace it.
  * Clean evidence only: the fingerprint matches; the odds were polled at or after the freeze, before kickoff, and
    were no older than ``data.odds_max_age_minutes`` when logged. Anything else (e.g. the 2026-11-19 seed rows,
    kept in picks/predictions_seed_2026-11-19.csv) is not evidence.
  * Probability accuracy and betting returns are reported separately, with GAME-clustered intervals.
  * ``validated`` is always False here. A verified edge needs the promotion rule in docs/IMPROVEMENT_LOG.md,
    judged by a person.
"""
from __future__ import annotations

import csv
import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from . import odds as O
from .decision.engine import norm_name
from .decision.blockers import HARD_BLOCKERS, engine_blockers

PKG = Path(__file__).resolve().parent
PRED_FILE = Path("picks/predictions.csv")
VERSIONS_FILE = PKG / "frozen_versions.json"
QUAL_RULE = "qual-v3"   # qual-v2 + analysts must have been checked + injury report and QB lines <= max age
# Lineup freshness for qualification: the team's injury report and the QB-confirming passing lines must be no older
# than data.odds_max_age_minutes when the row is logged. The lineup gate's separate "no older than 90 min before
# kickoff" rule applies to ALERTS only and is deliberately not applied here (rundowns run hours before kickoff).
GAP_LIMIT = 0.12        # existing project gate: decision.max_model_market_gap (0.08) x 1.5 for props (engine.py)
BLOCKER_PREFIXES = HARD_BLOCKERS   # the engine's hard blockers: ONE list (decision/blockers.py) for card, log, alerts
FINGERPRINT_FILES = ["models/props.py", "decision/engine.py", "decision/blockers.py", "decision/lineup_gate.py",
                     "decision/role_check.py",
                     "data/nflverse.py", "odds.py", "teams.py", "rundown.py", "predlog.py"]
CONFIG_SECTIONS = ["decision", "props", "odds", "data", "model"]
COLS = ["created_at", "version", "fingerprint", "rule", "evidence", "event_id", "game_id", "kickoff", "market",
        "player", "side", "point", "best_book", "best_price", "fd_price", "odds_seen_at", "odds_age_min",
        "lineup_seen_at", "lineup_age_min", "analysts_checked", "model_p",
        "market_p", "market_method", "market_books", "breakeven", "model_ev", "market_ev", "gate_ok", "blockers",
        "status_ok", "status_reason", "sources", "n_sources", "qualifies", "validated"]
KEY = ["version", "fingerprint", "event_id", "market", "player", "side", "point", "best_book", "best_price",
       "odds_seen_at", "analysts_checked"]   # one unchecked and at most one analysts-checked row per odds snapshot


def load_versions() -> Dict[str, dict]:
    return json.loads(VERSIONS_FILE.read_text())


def _round(o):
    if isinstance(o, float):
        return round(o, 8)
    if isinstance(o, dict):
        return {str(k): _round(v) for k, v in sorted(o.items(), key=lambda kv: str(kv[0]))}
    if isinstance(o, (list, tuple)):
        return [_round(v) for v in o]
    return o


def fingerprint(cfg: dict, artifacts: dict, prop_params, version_spec: dict) -> str:
    """Hash of the model/decision code, config, backtest artifacts, fitted prop parameters and the version spec."""
    h = hashlib.sha256()
    for f in FINGERPRINT_FILES:
        h.update(f.encode()); h.update((PKG / f).read_bytes())
    h.update(json.dumps(_round({k: cfg.get(k) for k in CONFIG_SECTIONS}), sort_keys=True, default=str).encode())
    h.update(json.dumps(_round(artifacts or {}), sort_keys=True, default=str).encode())
    pp = dataclasses.asdict(prop_params) if prop_params is not None else None
    h.update(json.dumps(_round(pp), sort_keys=True, default=str).encode())
    h.update(json.dumps(_round({k: v for k, v in version_spec.items()
                                if k not in ("fingerprint", "freeze", "note", "retired")}),
                        sort_keys=True).encode())
    return h.hexdigest()[:16]


def live_versions(cfg: dict, artifacts: dict, prop_params) -> tuple:
    """({version: fingerprint} for versions whose frozen fingerprint matches now, [mismatch messages]).
    A RETIRED version (``"retired"`` set in its spec) never logs again and is not reported as a mismatch. Its spec,
    stored fingerprint and freeze time are kept so that its historical rows are still scored as evidence."""
    ok, bad = {}, []
    for v, spec in load_versions().items():
        if spec.get("retired"):
            continue
        fp = fingerprint(cfg, artifacts, prop_params, spec)
        if fp == spec.get("fingerprint"):
            ok[v] = fp
        else:
            bad.append(f"{v}: live fingerprint {fp} != frozen {spec.get('fingerprint')} (code, config, artifacts or "
                       "fitted parameters changed: freeze a NEW version; nothing logged under this one)")
    return ok, bad


def apply_version(spec: dict, market: str, p: float) -> float:
    a = (spec.get("temp_a") or {}).get(market)
    if a is None or p is None:
        return p
    p = min(max(p, 1e-6), 1 - 1e-6)
    return float(1 / (1 + np.exp(-a * np.log(p / (1 - p)))))


def _blockers(c) -> List[str]:
    return engine_blockers(c)


def lineup_seen(gate, player: str, event_id: str, game_id: str) -> Optional[pd.Timestamp]:
    """Older of the player's team injury-report fetch and its QB passing-line capture (None if either is missing)."""
    team = gate.player_team(player, event_id, game_id)
    if team is None:
        return None
    _, rep_at = gate.injury_report(team)
    _, qb_at = gate.starter(team, event_id)
    return min(rep_at, qb_at) if rep_at is not None and qb_at is not None else None


def rows_for_game(cands, offers, gate, av, teams, event_id, game_id, now: pd.Timestamp, novig_method: str,
                  versions: Dict[str, str], max_age_min: float, analysts_checked: bool = False) -> List[dict]:
    from . import rundown as RD
    specs = load_versions()
    out = []
    created = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    for c in cands:
        if c.event_id != event_id or not c.market.startswith("player_") or c.model_prob is None or c.market_prob is None:
            continue
        book, price = RD.best_price(offers, c.market, c.player, c.selection, c.point)
        if book is None:
            continue
        x = offers[(offers["book"] == book) & (offers["market"] == c.market) & (offers["outcome"] == c.selection)
                   & (offers["player"].fillna("") == c.player)
                   & (offers["point"].astype(float) - float(c.point)).abs().lt(1e-9)]
        seen = None
        if len(x):
            r = x.iloc[0]
            cand = [t for t in (r.get("provider_fetched_at"), r.get("ingested_at")) if isinstance(t, str) and t]
            seen = min(cand, key=lambda t: pd.Timestamp(t)) if cand else None     # older of poll and receipt
        age = (now - pd.Timestamp(seen)).total_seconds() / 60 if seen else None
        blockers = _blockers(c)
        why = RD.status_drop(gate, event_id, game_id, c.player, teams)
        lseen = lineup_seen(gate, c.player, event_id, game_id)
        lage = (now - lseen).total_seconds() / 60 if lseen is not None else None
        if why is None and (lage is None or lage > max_age_min):
            why = ("injury report / QB lines missing" if lage is None
                   else f"injury report / QB lines {lage:.0f} min old (max {max_age_min:g})")
        sources = RD.analysts_matching(av, c.market, c.player, c.selection, c.point)
        dec = O.american_to_decimal(price)
        method = (f"median of {c.market_books} other books' {novig_method} no-vig" if c.market_books
                  else "FanDuel's own no-vig (fewer than 3 other books)")
        for v, fp in versions.items():
            spec = specs[v]
            mp = apply_version(spec, c.market, c.model_prob)
            gate_ok = abs(mp - c.market_prob) <= GAP_LIMIT
            model_ev = mp * dec - 1
            fresh = age is not None and age <= max_age_min
            q = (model_ev > 0 and gate_ok and not blockers and why is None and analysts_checked
                 and len(sources) >= 1 and fresh)
            out.append({"created_at": created, "version": v, "fingerprint": fp, "rule": QUAL_RULE,
                        "evidence": "", "event_id": event_id, "game_id": game_id, "kickoff": c.commence_time,
                        "market": c.market, "player": c.player, "side": c.selection, "point": float(c.point),
                        "best_book": book, "best_price": float(price), "fd_price": c.price_american,
                        "odds_seen_at": seen, "odds_age_min": None if age is None else round(age, 1),
                        "lineup_seen_at": None if lseen is None else lseen.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "lineup_age_min": None if lage is None else round(lage, 1),
                        "analysts_checked": bool(analysts_checked),
                        "model_p": round(mp, 6), "market_p": round(c.market_prob, 6), "market_method": method,
                        "market_books": c.market_books, "breakeven": round(1 / dec, 6),
                        "model_ev": round(model_ev, 6), "market_ev": round(c.market_prob * dec - 1, 6),
                        "gate_ok": gate_ok, "blockers": " | ".join(blockers), "status_ok": why is None,
                        "status_reason": why or "", "sources": "; ".join(sources), "n_sources": len(sources),
                        "qualifies": q, "validated": False})
            out[-1]["evidence"] = evidence_class(out[-1], spec, max_age_min)
    return out


def qualifying_lines(rows: List[dict]) -> List[str]:
    """Card section: the CHAMPION's qualifying rows (the only version picks may use), or 'none'."""
    champ = {v for v, s in load_versions().items() if s.get("role") == "champion" and not s.get("retired")}
    q = [r for r in rows if r["version"] in champ and r["qualifies"] and r["evidence"] == "clean"]
    head = f"QUALIFYING ({QUAL_RULE}, champion only; opinion, no proven edge; not validated):"
    if not q:
        return [head, "  none"]
    return [head] + [f"  {r['player']} {r['side']} {r['point']:g} {r['market'].replace('player_', '').replace('_', ' ')} | "
                     f"{r['best_book']} {r['best_price']:+.0f} | model EV {r['model_ev']:+.1%}, market EV "
                     f"{r['market_ev']:+.1%} | sources: {r['sources']}" for r in q]


def _missing(x) -> bool:
    if x is None:
        return True
    if isinstance(x, str):
        return x.strip() == "" or x.strip().lower() in ("nan", "nat", "none")
    try:
        return bool(pd.isna(x))
    except (TypeError, ValueError):
        return False


def evidence_class(r: dict, spec: dict, max_age_min: float) -> str:
    """'clean' only if: fingerprint matches; odds polled at/after the freeze and before kickoff; odds no older than
    max_age_min when logged; logged before kickoff. Otherwise the reason it is not evidence."""
    if _missing(r.get("fingerprint")) or r.get("fingerprint") != spec.get("fingerprint"):
        return "excluded: fingerprint mismatch"
    for k in ("odds_seen_at", "kickoff", "created_at"):        # NaN/NaT/empty read back from CSV are missing
        if _missing(r.get(k)):
            return f"excluded: no {k.replace('_', ' ')}"
        try:
            if pd.isna(pd.Timestamp(r[k])):
                return f"excluded: no {k.replace('_', ' ')}"
        except (ValueError, TypeError):
            return f"excluded: bad {k.replace('_', ' ')}"
    freeze, seen = pd.Timestamp(spec["freeze"]), pd.Timestamp(r["odds_seen_at"])
    ko, created = pd.Timestamp(r["kickoff"]), pd.Timestamp(r["created_at"])
    if seen < freeze:
        return "excluded: odds polled before the freeze"
    if seen >= ko or created >= ko:
        return "excluded: at or after kickoff"
    if _missing(r.get("odds_age_min")) or float(r["odds_age_min"]) > max_age_min:
        return f"excluded: odds older than {max_age_min:g} min when logged"
    return "clean"


def _key(r) -> tuple:
    return tuple("" if r.get(k) is None or (isinstance(r.get(k), float) and np.isnan(r.get(k))) else
                 (f"{float(r[k]):g}" if k in ("point", "best_price") else str(r[k])) for k in KEY)


def append(rows: List[dict], path: Optional[Path] = None) -> tuple:
    """Append rows not already logged (same version, fingerprint, line and odds snapshot). Returns (written, skipped)."""
    path = Path(path or PRED_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        with open(path, newline="") as fh:
            header = next(csv.reader(fh), [])
        if header != COLS:               # older schema: move it aside, never write mixed-width rows
            stamp = pd.Timestamp.now(tz="UTC").strftime("%Y%m%dT%H%M%S")
            path.rename(path.with_name(f"{path.stem}_schema-old_{stamp}{path.suffix}"))
    have = set()
    if path.exists():
        have = {_key(r) for r in pd.read_csv(path, dtype=str).to_dict("records")}
    new = [r for r in rows if _key(r) not in have]
    first = not path.exists()
    with open(path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        if first:
            w.writeheader()
        for r in new:
            w.writerow(r)
    return len(new), len(rows) - len(new)


# ----------------------------------------------------------------------------------------------- evaluation --

def prospective(df: pd.DataFrame, max_age_min: float = 45) -> pd.DataFrame:
    """Clean evidence only; the FIRST clean row per (version, line) is the decision of record."""
    if df.empty:
        return df
    specs = load_versions()
    d = df.copy()
    d["evidence_now"] = [evidence_class(r, specs.get(r["version"], {}), max_age_min) if r["version"] in specs
                         else "excluded: unknown version" for r in d.to_dict("records")]
    d = d[d["evidence_now"] == "clean"].copy()
    d["created"] = pd.to_datetime(d["created_at"], utc=True)
    # Decision of record per line: the FIRST clean row made with the analysts checked, if any (a row made without
    # them cannot qualify and is not a qualification decision); otherwise the first clean row (accuracy only).
    d["checked"] = d["analysts_checked"].astype(str).str.lower().eq("true") if "analysts_checked" in d else False
    key = ["version", "event_id", "market", "player", "side", "point"]
    return d.sort_values(["checked", "created"], ascending=[False, True]).groupby(key, dropna=False).head(1)


def grade(d: pd.DataFrame, games: pd.DataFrame, stats, snaps) -> pd.DataFrame:
    from .grading import resolve
    res = [resolve({"game_id": r.game_id, "market": r.market, "selection": r.side, "point": float(r.point),
                    "player": r.player}, games, stats, snaps) for r in d.itertuples()]
    return d.assign(result=res)


def _ll(p, y):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def _cluster_mean_ci(x, cluster, reps: int = 4000, seed: int = 0):
    df = pd.DataFrame({"x": np.asarray(x, float), "c": np.asarray(cluster)})
    g = df.groupby("c")["x"].agg(["sum", "count"])
    if len(g) < 2:
        return float(df["x"].mean()), float("nan"), float("nan")
    s, n = g["sum"].to_numpy(), g["count"].to_numpy()
    idx = np.random.default_rng(seed).integers(0, len(g), size=(reps, len(g)))
    m = s[idx].sum(1) / n[idx].sum(1)
    return float(df["x"].mean()), float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))


MIN_LINES, MIN_GAMES = 300, 8


def evaluate(graded: pd.DataFrame) -> Dict[str, list]:
    """Probability accuracy (over side of each line) and betting returns (qualifying picks), per version."""
    from .evaluation import metrics as M
    out = {"accuracy": [], "returns": []}
    done = graded[graded["result"].isin([O.WIN, O.LOSS])]
    for v, x in done.groupby("version"):
        ov = x[x["side"] == "over"]
        ov = ov.assign(y=(ov["result"] == O.WIN).astype(float))
        for mk, z in list(ov.groupby("market")) + [("all", ov)]:
            if z.empty:
                continue
            a, b = _ll(z["model_p"].astype(float), z["y"]), _ll(z["market_p"].astype(float), z["y"])
            ci = M.cluster_bootstrap_diff(a, b, z["game_id"], reps=4000) if z["game_id"].nunique() > 1 else \
                {"mean": float((a - b).mean()), "lo": float("nan"), "hi": float("nan")}
            out["accuracy"].append({"version": v, "market": mk, "lines": len(z), "games": z["game_id"].nunique(),
                                    "players": z["player"].nunique(), "ll_model": float(a.mean()),
                                    "ll_market": float(b.mean()), "diff": ci["mean"], "lo": ci["lo"], "hi": ci["hi"],
                                    "enough": len(z) >= MIN_LINES and z["game_id"].nunique() >= MIN_GAMES})
        for name, zz in ((f"qualifying picks ({QUAL_RULE})", x[x["qualifies"].astype(str) == "True"]),
                         ("all positive-model-EV lines (raw candidates)", x[x["model_ev"].astype(float) > 0])):
          for mk, z in ([("all", zz)] if zz.empty else list(zz.groupby("market")) + [("all", zz)]):
            if z.empty:
                out["returns"].append({"version": v, "set": name, "market": mk, "bets": 0, "games": 0})
                continue
            dec = z["best_price"].astype(float).map(O.american_to_decimal)
            profit = np.where(z["result"] == O.WIN, dec - 1, -1.0)
            m, lo, hi = _cluster_mean_ci(profit, z["game_id"])
            out["returns"].append({"version": v, "set": name, "market": mk, "bets": len(z), "games": z["game_id"].nunique(),
                                   "roi": m, "lo": lo, "hi": hi,
                                   "expected_roi_at_market": float(z["market_ev"].astype(float).mean()),
                                   "expected_roi_by_model": float(z["model_ev"].astype(float).mean()),
                                   "enough": z["game_id"].nunique() >= MIN_GAMES})
    return out


def report(ev: Dict[str, list], pending: int, voids: int, excluded: Dict[str, int] = None) -> str:
    L = ["PROSPECTIVE EVALUATION (clean evidence only: fingerprint match, odds polled after the freeze, fresh, pre-kickoff)",
         f"graded lines exclude {pending} pending and {voids} void. CIs: 95% game-clustered bootstrap."]
    for why, n in sorted((excluded or {}).items()):
        L.append(f"  not evidence: {n} row(s) {why.replace('excluded: ', '')}")
    L += ["", "Probability accuracy: log loss, model minus market (negative = model more accurate):"]
    if not ev["accuracy"]:
        L.append("  no graded lines yet")
    for r in ev["accuracy"]:
        flag = "" if r["enough"] else f"  [too little data: need {MIN_LINES}+ lines and {MIN_GAMES}+ games]"
        L.append(f"  {r['version']} | {r['market']}: {r['lines']} lines, {r['games']} games | model {r['ll_model']:.4f} "
                 f"vs market {r['ll_market']:.4f} | diff {r['diff']:+.4f} [{r['lo']:+.4f}, {r['hi']:+.4f}]{flag}")
    L += ["", "Betting returns at the posted price (1 unit each; separate from accuracy):"]
    if not ev["returns"]:
        L.append("  no graded bets yet")
    for r in ev["returns"]:
        if not r["bets"]:
            L.append(f"  {r['version']} | {r['set']} | {r.get('market', 'all')}: 0 bets")
            continue
        flag = "" if r["enough"] else f"  [too little data: need {MIN_GAMES}+ games]"
        L.append(f"  {r['version']} | {r['set']} | {r['market']}: {r['bets']} bets, {r['games']} games | ROI {r['roi']:+.1%} "
                 f"[{r['lo']:+.1%}, {r['hi']:+.1%}] | expected at market {r['expected_roi_at_market']:+.1%}, "
                 f"by model {r['expected_roi_by_model']:+.1%}{flag}")
    L += ["", "No version is validated: a verified edge needs prospective evidence judged by a person (see the log)."]
    return "\n".join(L)
