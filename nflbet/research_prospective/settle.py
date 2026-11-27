"""Settlement: append separate outcome records referencing prediction hashes. predictions.jsonl is opened read-only; an
outcome is only written for a game that is complete in the free data (scores present and the game present in the
stats/play files), never before kickoff, and at most once per prediction hash."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import pandas as pd

from . import store
from .core import RAW, OUT_DIR, _sha_file, load_schedule_full
from nflbet.research_models import data as MD
from nflbet.research_td import data as TD

YCOL = {"QB pass yds": "passing_yards", "WR/TE rec yds": "receiving_yards", "RB rush yds": "rushing_yards"}


def load_actuals(raw_root: Path, season: int):
    stats = pd.read_csv(Path(raw_root) / "player_stats" / f"player_stats_{season}.csv",
                        usecols=["player_id", "season", "week", "season_type", "team", "passing_yards",
                                 "receiving_yards", "rushing_yards"])
    stats = stats[stats.season_type == "REG"].drop_duplicates(["player_id", "season", "week"])
    pbp = TD.load_pbp(Path(raw_root), season)
    pbp = pbp[pbp.season == season]
    pl, tm = TD.plays_to_counts(pbp)
    return stats, pl, set(tm.game_id)


def settle(pred_path: Path = OUT_DIR / "predictions.jsonl", out_path: Path = OUT_DIR / "outcomes.jsonl",
           now: Optional[datetime] = None, raw_root: Path = RAW, sched: pd.DataFrame = None, actuals=None) -> dict:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    preds = store.read(pred_path)
    store.verify(pred_path)                       # never settle against a broken prediction chain
    done = {o["prediction_hash"] for o in store.read(out_path)}
    todo = [p for p in preds if p["hash"] not in done and store.parse_utc(p["game"]["kickoff_utc"]) < now]
    if not todo:
        return {"settled": 0, "pending": 0}
    sched = sched if sched is not None else load_schedule_full(raw_root)
    complete = set(sched[sched.home_score.notna() & sched.away_score.notna()].game_id)
    seasons = sorted({p["game"]["season"] for p in todo})
    stats, pl, td_games = actuals if actuals is not None else load_actuals(raw_root, seasons[0])
    src = {}
    if actuals is None:
        src = {"player_stats_sha256": _sha_file(Path(raw_root) / "player_stats" / f"player_stats_{seasons[0]}.csv"),
               "pbp_sha256": _sha_file(Path(raw_root) / "pbp" / f"pbp_{seasons[0]}.csv.gz")}
    out, pending = [], 0
    for p in todo:
        g = p["game"]; pid = p["player"]["player_id"]
        if g["game_id"] not in complete:
            pending += 1; continue
        if p["kind"] == "stat_dist":
            wk = stats[(stats.season == g["season"]) & (stats.week == g["week"])]
            if not (wk.team == p["player"]["team"]).any():
                pending += 1; continue            # stats for this team-week not published yet: do not guess
            r = wk[wk.player_id == pid]
            actual = {"y": float(r[YCOL[p["market"]]].iloc[0]) if len(r) else None,
                      "market": p["market"], "no_stat_row": bool(len(r) == 0)}
        else:
            if g["game_id"] not in td_games:
                pending += 1; continue
            r = pl[(pl.game_id == g["game_id"]) & (pl.player_id == pid)]
            td = float(r.td.sum()) if len(r) else 0.0
            ptd = float(r.pass_td.sum()) if len(r) else 0.0
            actual = {"rush_rec_td": td, "pass_td": ptd, "in_play_counts": bool(len(r))}
        out.append({"kind": "outcome", "prediction_kind": p["kind"], "prediction_hash": p["hash"],
                    "game_id": g["game_id"], "player_id": pid, "created_at": now.isoformat(timespec="seconds"),
                    "actual": actual, "source": src,
                    "blocked_at_prediction": p["qualification"]["blocked"]})
    store.append(out_path, out, check_kickoff=False)
    return {"settled": len(out), "pending": pending}
