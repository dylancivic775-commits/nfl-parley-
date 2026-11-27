"""STAGE3-FIX addendum: research-only prospective predictions of stage-3 candidate a4 (EB-MSE tier shrinkage), selected by the
corrected exploratory procedure (evaluation_protocol.md, "Stage 3 correction"). Written as SEPARATE hash-chained records
appended after the standard run, with their own model fingerprint. ``core.py`` is intentionally untouched, so the M1 and e
fingerprints and every existing prediction record are unchanged. Same rows, same ladders, same record schema as M1/e."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import numpy as np

from nflbet.research_models import data as MD
from nflbet.research_models import models as MM

from . import core, store

A4 = "a4_eb_mse_tier"
A4_STATUS = ("stage-3 candidate a4 (EB-MSE tier shrinkage): selected by the corrected exploratory procedure on 2023 "
             "(exposed / exploratory); not validated; research hypothesis only, no promotion, no proven edge")


def a4_version() -> str:
    here = Path(__file__).resolve()
    mm = core.ROOT / "nflbet" / "research_models"
    params = {"model": "a4", "qs": core.QS, "ladders": core.LADDERS, "window": MD.WINDOW, "markets": list(MD.MARKETS),
              "shrink": {"tiers": True, "method": "mse"}}
    return core.code_fingerprint([mm / "models.py", mm / "data.py", here], params)


def a4_predictions(panel, inj, up, season, week, now_iso, kick) -> List[dict]:
    ver = a4_version()
    recs = []
    for market, (tr, te) in core.stat_rows(panel, inj, up, season, week).items():
        if te.empty or len(tr) < 400:
            continue
        pred = MM.Shrink(True, "mse").fit(tr).predict(te)
        ladder = core.LADDERS[market]
        qv = {q: np.asarray(pred.quant(q), float) for q in core.QS}
        sf = {t: np.clip(pred.sf(np.full(len(te), float(t))), 0, 1) for t in ladder}
        for i, r in te.iterrows():
            blocked = r.inj in core.BLOCKING
            outs = None if blocked else {A4: {"status": A4_STATUS, "version": ver,
                                              "quantiles": {str(q): core._f(qv[q][i]) for q in core.QS},
                                              "p_ge": {str(t): core._f(sf[t][i]) for t in ladder}}}
            recs.append({"kind": "stat_dist", "market": market, "created_at": now_iso, "game": kick[r.game_id],
                         "player": {"player_id": r.player_id, "team": r.team, "opponent": r.opponent_team},
                         "model_id": A4, "model_version": {A4: ver},
                         "config": {"ladder": list(ladder), "quantiles": list(core.QS), "window": MD.WINDOW,
                                    "train_rows": int(len(tr)), "train_max_season": int(tr.season.max())},
                         "inputs_summary": {"mu_trailing6": core._f(r.mu), "vol_prior": core._f(r.vol_prior),
                                            "n6": core._f(r.n6), "injury_status_latest": r.inj,
                                            "role_change": int(r.role_change), "new_starter": int(r.new_starter)},
                         "outputs": outs, "uncertainty": "quantiles 5-95 in outputs" if outs else None,
                         "qualification": core._qual(blocked, r.inj)})
    return recs


def append_a4(season: int, week: int, as_of: datetime, raw_root: Path = core.RAW, out_dir: Path = core.OUT_DIR) -> dict:
    """Append a4 records for the games that the standard run covered (same as-of time, kickoff strictly later)."""
    now = as_of.astimezone(timezone.utc).replace(microsecond=0)
    sched = core.load_schedule_full(raw_root)
    up = core.upcoming_games(sched, season, week, now)
    run_id = f"{now.strftime('%Y%m%dT%H%M%SZ')}_{season}w{week:02d}_a4"
    if up.empty:
        return {"run_id": run_id, "n_records": 0, "skipped": "no games with kickoff strictly after as-of"}
    kick = {g.game_id: {"game_id": g.game_id, "season": season, "week": week, "home_team": g.home_team,
                        "away_team": g.away_team, "kickoff_utc": g.kickoff.isoformat(timespec="seconds"),
                        "market_snapshot": None} for g in up.itertuples()}
    panel = MD.load_panel(raw_root, season); inj = MD.load_injuries(raw_root, season)
    now_iso = now.isoformat(timespec="seconds")
    recs = a4_predictions(panel, inj, up, season, week, now_iso, kick)
    for r in recs:
        r["run_id"] = run_id
    path = Path(out_dir) / "predictions.jsonl"
    before = len(store.read(path))
    written = store.append(path, recs)
    man = {"run_id": run_id, "store": "predictions.jsonl", "created_at": now_iso, "season": season, "week": week,
           "git": core.git_commit(), "n_records": len(written), "first_index": before, "last_index": before + len(written) - 1,
           "first_hash": written[0]["hash"] if written else None, "last_hash": written[-1]["hash"] if written else None,
           "games": sorted(kick), "model_versions": {A4: a4_version()}, "status": core.STATUS,
           "counts_by_kind": {"stat_dist": len(written)}, "n_blocked": sum(1 for r in written if r["qualification"]["blocked"])}
    (Path(out_dir) / "manifests").mkdir(parents=True, exist_ok=True)
    (Path(out_dir) / "manifests" / f"{run_id}.json").write_text(json.dumps(man, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return man
