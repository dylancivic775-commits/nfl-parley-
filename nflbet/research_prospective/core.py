"""Pregame feature rows, model fitting and prediction records for upcoming games. All inputs are free local nflverse
files (see ``refresh``); nothing here touches a paid API."""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from nflbet.research_models import data as MD
from nflbet.research_models import models as MM
from nflbet.research_td import data as TD
from nflbet.research_td import models as TM
from nflbet.research_td import run as TR
from nflbet.research_data import fetch as RF

from .store import parse_utc

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "research" / "raw"
DATA_ROOT = ROOT / "data" / "research"
OUT_DIR = ROOT / "research" / "prospective"
STATUS = "research-only, not a production selection"
LABEL = "opinion, no proven edge"
QS = (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95)
# Pre-declared absolute threshold ladders, P(y >= t). Fixed here before any outcome exists; never tuned.
LADDERS = {"QB pass yds": (150, 175, 200, 225, 250, 275, 300),
           "WR/TE rec yds": (20, 30, 40, 50, 60, 70, 80, 100),
           "RB rush yds": (20, 30, 40, 50, 60, 80, 100)}
BLOCKING = ("Out", "Doubtful")
REFRESH_DATASETS = ("player_stats", "injuries", "schedules", "pbp", "players")
MODEL_STATUS = {
    "M1_trailing6": "baseline: stage-3 M1 trailing-six pooled-ratio estimator; research-only, no proven edge",
    "e_quantile_reg": "stage-3 candidate e (linear quantile regression): lower Brier than M1 on 2020-2023 walk-forward "
                      "data but NOT advanced by the frozen rule and never scored on the 2024 holdout; research "
                      "hypothesis only, no promotion, no proven edge",
    "research_td": "stage-4 accepted research-only TD model (frozen cfg); beat its pre-registered baseline on 2023/2024 "
                   "historical data; not a validated market edge; not a production model",
}


# ---------------------------------------------------------------- fingerprints
def _sha_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def code_fingerprint(files: List[Path], params: dict) -> str:
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(Path(f).name.encode()); h.update(_sha_file(f).encode())
    h.update(json.dumps(params, sort_keys=True, default=str).encode())
    return h.hexdigest()


def model_versions(td_cfg: "TM.Cfg") -> Dict[str, dict]:
    here = Path(__file__).resolve().parent
    mm = ROOT / "nflbet" / "research_models"
    tdp = ROOT / "nflbet" / "research_td"
    stat_files = [mm / "models.py", mm / "data.py", here / "core.py"]
    td_files = [tdp / "models.py", tdp / "data.py", tdp / "run.py", mm / "data.py", here / "core.py"]
    sp = {"qs": QS, "ladders": LADDERS, "window": MD.WINDOW, "markets": list(MD.MARKETS)}
    return {"M1_trailing6": {"version": code_fingerprint(stat_files, {**sp, "model": "M1"})},
            "e_quantile_reg": {"version": code_fingerprint(stat_files, {**sp, "model": "e", "qgrid": MM.QGRID.tolist()})},
            "research_td": {"version": code_fingerprint(td_files, {"cfg": td_cfg.key()})}}


def git_commit() -> dict:
    def g(*a):
        try:
            return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception:
            return ""
    return {"commit": g("rev-parse", "HEAD"), "dirty": bool(g("status", "--porcelain", "--", "nflbet", "research"))}


# ---------------------------------------------------------------- schedule
def kickoff_utc(gameday: str, gametime: str) -> datetime:
    """nflverse gametime is US Eastern wall-clock."""
    y, m, d = map(int, str(gameday).split("-"))
    hh, mm = map(int, str(gametime).split(":")[:2])
    return datetime(y, m, d, hh, mm, tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)


def upcoming_games(sched: pd.DataFrame, season: int, week: int, now: datetime) -> pd.DataFrame:
    s = sched[(sched.season == season) & (sched.week == week) & (sched.game_type == "REG")].copy()
    s["kickoff"] = [kickoff_utc(a, b) for a, b in zip(s.gameday, s.gametime)]
    return s[s.kickoff > now].reset_index(drop=True)


def load_schedule_full(root: Path = RAW) -> pd.DataFrame:
    return pd.read_csv(Path(root) / "schedules" / "schedules.csv")


# ---------------------------------------------------------------- refresh + freshness
def refresh(season: int, opener: Optional[Callable] = None, data_root: Path = DATA_ROOT, max_age_hours: float = 1.0):
    """Free nflverse GitHub-release downloads via research_data.fetch (no keys, no paid service). ``opener`` is
    injectable so tests never touch the network. Failures are recorded and never fatal."""
    kw = {"opener": opener} if opener is not None else {}
    recs = RF.fetch_all(list(REFRESH_DATASETS), first=season, last=season, root=Path(data_root),
                        max_age_hours=max_age_hours, **kw)
    return [{k: r.get(k) for k in ("dataset", "season", "url", "action", "status", "fetched_at", "sha256", "note")}
            for r in recs]


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def freshness_snapshot(raw_root: Path, season: int, week: int, sched: pd.DataFrame, now: datetime,
                       fetch_results=None) -> dict:
    raw_root = Path(raw_root)
    files = {"schedules": raw_root / "schedules" / "schedules.csv",
             "player_stats": raw_root / "player_stats" / f"player_stats_{season}.csv",
             "injuries": raw_root / "injuries" / f"injuries_{season}.csv",
             "pbp": raw_root / "pbp" / f"pbp_{season}.csv.gz",
             "players": raw_root / "players" / "players.csv"}
    fl = {}
    for k, p in files.items():
        if p.exists():
            st = p.stat()
            fl[k] = {"path": str(p.relative_to(raw_root)) if raw_root in p.parents else str(p), "bytes": st.st_size,
                     "mtime_utc": _iso(st.st_mtime), "sha256": _sha_file(p)}
        else:
            fl[k] = {"path": str(p), "missing": True}
    s = sched[(sched.season == season) & (sched.game_type == "REG")]
    done = s[s.home_score.notna()]
    out = {"as_of": now.isoformat(timespec="seconds"), "files": fl,
           "latest_completed_week_schedule": int(done.week.max()) if len(done) else None,
           "completed_games_target_week": int((done.week == week).sum()),
           "target_week_games": int((s.week == week).sum())}
    ps = files["player_stats"]
    if ps.exists():
        x = pd.read_csv(ps, usecols=["season_type", "week"])
        x = x[x.season_type == "REG"]
        out["latest_week_in_player_stats"] = int(x.week.max()) if len(x) else None
    ip = files["injuries"]
    if ip.exists():
        i = pd.read_csv(ip, usecols=lambda c: c in {"week", "date_modified", "report_status", "game_type"})
        out["injury_report"] = {"has_publication_timestamp": "date_modified" in i.columns,
                                "rows_target_week": int((i.week == week).sum()),
                                "latest_week": int(i.week.max()) if len(i) else None,
                                "note": "file carries no per-report publication time unless date_modified exists; the "
                                        "status is the last report in the file at the file mtime"}
    else:
        out["injury_report"] = {"available": False, "rows_target_week": 0}
    if fetch_results is not None:
        out["refresh"] = fetch_results
    return out


# ---------------------------------------------------------------- stat-distribution rows
def _placeholders(panel: pd.DataFrame, up: pd.DataFrame, season: int, week: int) -> pd.DataFrame:
    rows = []
    recent = panel[(panel.season == season) & (panel.week < week) & (panel.week >= week - 4)]
    recent = recent.sort_values(["season", "week"]).drop_duplicates("player_id", keep="last")
    for g in up.itertuples():
        for team, opp in ((g.home_team, g.away_team), (g.away_team, g.home_team)):
            r = recent[recent.team == team].copy()
            r["week"] = week; r["season"] = season; r["game_id"] = g.game_id; r["opponent_team"] = opp
            for c in ("attempts", "passing_yards", "carries", "rushing_yards", "targets", "receiving_yards"):
                r[c] = 0.0          # unknown outcome placeholder; every feature is shift(1) so it is never read
            rows.append(r)
    return pd.concat(rows, ignore_index=True) if rows else panel.iloc[0:0]


def stat_rows(panel: pd.DataFrame, inj: pd.DataFrame, up: pd.DataFrame, season: int, week: int) -> dict:
    """{market: (train_rows, target_rows)}; target rows are upcoming games (features from earlier games only)."""
    ph = _placeholders(panel, up, season, week)
    allp = pd.concat([panel, ph], ignore_index=True)
    d = MD.add_prior_features(allp, inj)
    ids = set(up.game_id)
    out = {}
    for m in MD.MARKETS:
        rows = MD.market_rows(d, inj, m)
        te = rows[rows.game_id.isin(ids)].reset_index(drop=True)
        tr = rows[~rows.game_id.isin(ids)].reset_index(drop=True)
        MD.assert_features(MD.feature_frame(te))
        out[m] = (tr, te)
    return out


def _f(x):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else float(x)


def stat_predictions(panel, inj, up, season, week, versions, now_iso, kick) -> List[dict]:
    recs = []
    for market, (tr, te) in stat_rows(panel, inj, up, season, week).items():
        if te.empty or len(tr) < 400:
            continue
        m1 = MM.M1Trailing6().fit(tr); eq = MM.QuantReg().fit(tr)
        preds = {"M1_trailing6": m1.predict(te), "e_quantile_reg": eq.predict(te)}
        qv = {n: {q: np.asarray(p.quant(q), float) for q in QS} for n, p in preds.items()}
        ladder = LADDERS[market]
        sf = {n: {t: np.clip(p.sf(np.full(len(te), float(t))), 0, 1) for t in ladder} for n, p in preds.items()}
        for i, r in te.iterrows():
            blocked = r.inj in BLOCKING
            outs = None if blocked else {n: {"status": MODEL_STATUS[n], "version": versions[n]["version"],
                                              "quantiles": {str(q): _f(qv[n][q][i]) for q in QS},
                                              "p_ge": {str(t): _f(sf[n][t][i]) for t in ladder}} for n in preds}
            recs.append({"kind": "stat_dist", "market": market, "created_at": now_iso, "game": kick[r.game_id],
                         "player": {"player_id": r.player_id, "team": r.team, "opponent": r.opponent_team},
                         "model_id": "M1_trailing6+e_quantile_reg",
                         "model_version": {n: versions[n]["version"] for n in preds},
                         "config": {"ladder": list(ladder), "quantiles": list(QS), "window": MD.WINDOW,
                                    "train_rows": int(len(tr)), "train_max_season": int(tr.season.max())},
                         "inputs_summary": {"mu_trailing6": _f(r.mu), "vol_prior": _f(r.vol_prior), "n6": _f(r.n6),
                                            "injury_status_latest": r.inj, "role_change": int(r.role_change),
                                            "new_starter": int(r.new_starter)},
                         "outputs": outs, "uncertainty": "quantiles 5-95 in outputs" if outs else None,
                         "qualification": _qual(blocked, r.inj)})
    return recs


def _qual(blocked: bool, inj: str) -> dict:
    return {"status": STATUS, "label": LABEL, "blocked": bool(blocked),
            "blocked_reason": f"latest report status {inj}" if blocked else None,
            "latest_injury_status": inj}


# ---------------------------------------------------------------- TD
def td_cfg() -> "TM.Cfg":
    cfg, _ = TR._cfg_from_frozen()
    return cfg


def add_td_placeholders(tg: pd.DataFrame, up: pd.DataFrame, season: int, week: int) -> pd.DataFrame:
    nxt = tg.groupby("team").tidx.max() + 1
    rows = []
    for g in up.itertuples():
        for team, opp, home in ((g.home_team, g.away_team, 1), (g.away_team, g.home_team, 0)):
            sp, tot = float(g.spread_line), float(g.total_line)
            imp = (tot + sp) / 2 if home else (tot - sp) / 2     # same formula as research_td.data.team_games
            rows.append({"game_id": g.game_id, "team": team, "season": season, "week": week,
                         "tidx": int(nxt.get(team, 0)), "opp": opp, "home": home, "spread_line": sp,
                         "total_line": tot, "imp": imp})
    ph = pd.DataFrame(rows)
    return pd.concat([tg, ph], ignore_index=True)


def td_predictions(base, panel, inj, up, season, week, cfg, versions, now_iso, kick) -> List[dict]:
    pl, tg, scale = base
    ph_ids = set(up.game_id)
    tg2 = add_td_placeholders(tg, up, season, week)
    dd = TD.assemble(pl, tg2, cfg.W, cfg.c, scale, panel=panel, inj=inj)
    res = TR.predict_season(dd, season, cfg)
    ver = versions["research_td"]["version"]
    cfgd = {"cfg_key": cfg.key(), "train_seasons": f"< {season}", "frozen_from": "docs/research/stage4_results/frozen_candidate.json"}
    recs = []
    meta, P = res["any"]
    sel = meta.game_id.isin(ph_ids).to_numpy()
    for i in np.flatnonzero(sel):
        r = meta.iloc[i]
        blocked = r.inj in BLOCKING
        outs = None if blocked else {"status": MODEL_STATUS["research_td"], "version": ver,
                                     "p_anytime_td": {"research_td": _f(P["cand"][i]),
                                                      "B3_share_only": _f(P["B3_share_only"][i]),
                                                      "B2_pos_role_rate": _f(P["B2_pos_role_rate"][i]),
                                                      "B1_trailing_rate": _f(P["B1_trailing_rate"][i])},
                                     "mu_td": _f(r.mu)}
        recs.append({"kind": "td_anytime", "created_at": now_iso, "game": kick[r.game_id],
                     "player": {"player_id": r.player_id, "team": r.team, "position": r.position},
                     "model_id": "research_td", "model_version": ver, "config": cfgd,
                     "inputs_summary": {"injury_status_latest": r.inj, "role_rank": _f(r.role),
                                        "opp_share_out": _f(r.opp_share_out), "n_present": _f(r.n_present)},
                     "outputs": outs, "uncertainty": "negative-binomial mixing (research_td r_base/r_role)" if outs else None,
                     "qualification": _qual(blocked, r.inj)})
    m1, Q1 = res["pass1"]; m2, Q2 = res["pass2"]
    for i in np.flatnonzero(m1.game_id.isin(ph_ids).to_numpy()):
        r = m1.iloc[i]
        blocked = r.inj in BLOCKING
        outs = None if blocked else {"status": MODEL_STATUS["research_td"], "version": ver,
                                     "p_pass_td_1plus": {k: _f(v[i]) for k, v in Q1.items()},
                                     "p_pass_td_2plus": {k: _f(v[i]) for k, v in Q2.items()}}
        recs.append({"kind": "qb_pass_td", "created_at": now_iso, "game": kick[r.game_id],
                     "player": {"player_id": r.player_id, "team": r.team, "position": "QB"},
                     "model_id": "research_td", "model_version": ver, "config": cfgd,
                     "inputs_summary": {"injury_status_latest": r.inj},
                     "outputs": outs, "uncertainty": "negative-binomial team mixing" if outs else None,
                     "qualification": _qual(blocked, r.inj)})
    return recs


# ---------------------------------------------------------------- orchestration
def run_predict(season: int, week: int, as_of: Optional[datetime] = None, raw_root: Path = RAW,
                out_dir: Path = OUT_DIR, do_refresh: bool = True, opener=None, data_root: Path = DATA_ROOT) -> dict:
    from . import store
    now = as_of or datetime.now(timezone.utc)
    now = now.astimezone(timezone.utc).replace(microsecond=0)
    fetch_res = refresh(season, opener, data_root) if do_refresh else None
    sched = load_schedule_full(raw_root)
    up = upcoming_games(sched, season, week, now)
    fresh = freshness_snapshot(raw_root, season, week, sched, now, fetch_res)
    run_id = f"{now.strftime('%Y%m%dT%H%M%SZ')}_{season}w{week:02d}"
    out_dir = Path(out_dir)
    if up.empty:
        return {"run_id": run_id, "n_records": 0, "skipped": "no games with kickoff strictly after as-of", "freshness": fresh}
    ret = None
    for c in ("spread_line", "total_line"):
        up[c] = pd.to_numeric(up[c], errors="coerce")
    snap_t = max([r.get("fetched_at") or "" for r in (fetch_res or []) if r.get("dataset") == "schedules"] or [""]) or \
        fresh["files"]["schedules"].get("mtime_utc")
    kick = {}
    for g in up.itertuples():
        kick[g.game_id] = {"game_id": g.game_id, "season": season, "week": week, "home_team": g.home_team,
                           "away_team": g.away_team, "kickoff_utc": g.kickoff.isoformat(timespec="seconds"),
                           "market_snapshot": {"spread_line_home_favoured_positive": _f(g.spread_line),
                                               "total_line": _f(g.total_line),
                                               "source": "nflverse schedules games.csv (free; not a sportsbook pull)",
                                               "retrieved_at": snap_t, "note": "line may be stale/consensus; no odds API used"}}
    cfg = td_cfg()
    versions = model_versions(cfg)
    panel = MD.load_panel(raw_root, season)
    inj = MD.load_injuries(raw_root, season)
    now_iso = now.isoformat(timespec="seconds")
    recs = stat_predictions(panel, inj, up, season, week, versions, now_iso, kick)
    base = TD.load_base(raw_root, season)
    recs += td_predictions(base, panel, inj, up, season, week, cfg, versions, now_iso, kick)
    for r in recs:
        r["run_id"] = run_id
    pred_path = out_dir / "predictions.jsonl"
    before = len(store.read(pred_path))
    written = store.append(pred_path, recs)
    man = {"run_id": run_id, "store": "predictions.jsonl", "created_at": now_iso, "season": season, "week": week,
           "git": git_commit(), "n_records": len(written), "first_index": before,
           "last_index": before + len(written) - 1,
           "first_hash": written[0]["hash"] if written else None, "last_hash": written[-1]["hash"] if written else None,
           "games": sorted(kick), "model_versions": {k: v["version"] for k, v in versions.items()},
           "counts_by_kind": {k: sum(1 for r in written if r["kind"] == k) for k in {r["kind"] for r in written}},
           "n_blocked": sum(1 for r in written if r["qualification"]["blocked"]),
           "status": STATUS, "freshness": fresh}
    (out_dir / "manifests").mkdir(parents=True, exist_ok=True)
    (out_dir / "manifests" / f"{run_id}.json").write_text(json.dumps(man, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return man
