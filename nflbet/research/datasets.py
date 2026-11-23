"""Evaluation datasets, each with provenance (sources, content hashes, dates, training cutoff, leakage notes).

Every dataset is a line-level frame framed on the OVER side, with standard columns:

    game_id, kickoff (UTC), market (odds key), player, point, alternate, y (1 = over won, 0 = under won;
    pushes and voids excluded), p_model (production prop model, raw), p_naive (player's smoothed hit rate over
    his last 8 games at this line), p_market (consensus no-vig P(over), NaN if none),
    price_over / price_under (American price available at decision time, NaN if none),
    close_over (consensus no-vig P(over) at the close, NaN if no close or if the decision WAS the close)

Datasets
--------
pseudo         pseudo-lines (trailing 8-game median rounded to x.5), 2024+ seasons. No market and no prices:
               development checks of the model against the naive baseline only, never evidence vs the market.
real_close     week-10 2026 consensus closing lines from MoneyLine history. Market and model priced at the close
               (no CLV possible). Development data: earlier experiments were already scored on it.
prospective    the frozen prediction log (picks/predictions.csv), clean evidence rows only, decision of record
               per line, graded from nflverse, closes from the stored rundown odds history. These rows have
               already been looked at, so for any NEW variant they are development data, not holdout.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from io import StringIO
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from .. import odds as O
from ..data import history as H
from ..decision.engine import norm_name
from ..models import props as P
from .data_access import file_sha256, frame_sha256, read_sql

COLS = ["game_id", "kickoff", "market", "player", "point", "alternate", "y", "p_model", "p_naive", "p_market",
        "price_over", "price_under", "close_over"]
INTERNAL_TO_ODDS = {v: k for k, v in P.ODDS_MARKET.items()}
NAIVE_WINDOW = 8


@dataclass
class EvalDataset:
    name: str
    kind: str                       # pseudo | real_close | prospective
    role: str                       # development | holdout
    rows: pd.DataFrame
    training_cutoff: str
    leakage_notes: List[str]
    sources: Dict[str, Optional[str]] = field(default_factory=dict)   # source -> sha256
    notes: List[str] = field(default_factory=list)

    @property
    def has_market(self) -> bool:
        return self.rows["p_market"].notna().any() if len(self.rows) else False

    def provenance(self) -> dict:
        r = self.rows
        return {"name": self.name, "kind": self.kind, "role": self.role, "lines": int(len(r)),
                "games": int(r["game_id"].nunique()) if len(r) else 0,
                "eval_start": str(r["kickoff"].min()) if len(r) else None,
                "eval_end": str(r["kickoff"].max()) if len(r) else None,
                "markets": sorted(r["market"].unique().tolist()) if len(r) else [],
                "training_cutoff": self.training_cutoff, "leakage_notes": self.leakage_notes,
                "sources": self.sources, "rows_sha256": frame_sha256(r),
                "notes": self.notes}


def as_holdout(ds: "EvalDataset", start, end) -> "EvalDataset":
    """The rows of ``ds`` for games kicking off in [start, end), relabelled role="holdout" (scored only under a
    pre-registration; see evaluate.run)."""
    r = ds.rows[(ds.rows["kickoff"] >= pd.Timestamp(start)) & (ds.rows["kickoff"] < pd.Timestamp(end))]
    return EvalDataset(name=ds.name + "_holdout", kind=ds.kind, role="holdout", rows=r.reset_index(drop=True),
                       training_cutoff=ds.training_cutoff, leakage_notes=ds.leakage_notes, sources=ds.sources,
                       notes=ds.notes + [f"holdout window {start} to {end}"])


def without_protected(ds: "EvalDataset", start) -> "EvalDataset":
    """Drop games reserved as holdout (kickoff >= ``start``) from a development dataset, and say so."""
    if start is None:
        return ds
    keep = ds.rows["kickoff"] < pd.Timestamp(start)
    n = int((~keep).sum())
    if n:
        ds.rows = ds.rows[keep].reset_index(drop=True)
        ds.notes = ds.notes + [f"{n} lines on/after {start} withheld: reserved as pre-registered holdout"]
    return ds


def naive_prob(values: np.ndarray, point: float) -> float:
    """Smoothed hit rate of the last NAIVE_WINDOW values above ``point`` (same formula as the prop backtest)."""
    v = np.asarray(values, float)[-NAIVE_WINDOW:]
    return float(((v > point).sum() + 0.5) / (len(v) + 1.0))


def _std(df: pd.DataFrame) -> pd.DataFrame:
    for c in COLS:
        if c not in df:
            df[c] = np.nan
    extras = [c for c in ("decision_at",) if c in df]
    out = df[COLS + extras].copy()
    out["kickoff"] = pd.to_datetime(out["kickoff"], utc=True)
    return out.sort_values(["kickoff", "game_id", "market", "player", "point"]).reset_index(drop=True)


def _player_history_index(stats: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    st = stats.copy()
    st["nm"] = st["player_display_name"].map(norm_name)
    return {k: g.sort_values("kickoff") for k, g in st.groupby("nm")}


def _naive_for(by_name, player: str, teams, market: str, point: float, as_of) -> float:
    hist = by_name.get(norm_name(player))
    if hist is None:
        return np.nan
    hist = hist[hist["team"].isin(teams)]
    h = P.history(hist, as_of)                       # raises LeakageError on any post-as_of row
    stat = P.SPEC[P.ODDS_MARKET[market]][1]
    return naive_prob(h[stat].to_numpy(), point) if len(h) else np.nan


# ------------------------------------------------------------------------------------------ pseudo-lines --

def pseudo_lines(stats: pd.DataFrame, seasons: List[int], min_prior_games: int, evaluation_before=None) -> EvalDataset:
    from ..evaluation import backtest_props as BP
    if evaluation_before is not None:
        stats = stats[stats["kickoff"] < evaluation_before]
    all_seasons = sorted(stats["season"].unique())
    frames = []
    for s in seasons:
        train = [x for x in all_seasons if x < s]
        if not train or s not in all_seasons:
            continue
        params = P.fit_params(stats, train)
        frames.append(BP.evaluate_season(stats, s, params, min_prior_games))
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if len(df):
        keys = stats[["player_id", "season", "week", "game_id", "kickoff"]].drop_duplicates(["player_id", "season", "week"])
        df = df.merge(keys, on=["player_id", "season", "week"], how="left")
        df = df.assign(market=df["market"].map(INTERNAL_TO_ODDS), point=df["line"], alternate=0, y=df["over"],
                       p_model=df["p_over"], p_naive=df["p_base"])
    return EvalDataset(
        name=f"pseudo_{min(seasons)}_{max(seasons)}", kind="pseudo", role="development", rows=_std(df),
        training_cutoff="per season S: dispersion/priors fitted on seasons < S; player history = games public "
                        "before kickoff - 1 h (props.history raises LeakageError otherwise)",
        leakage_notes=["pseudo-line = trailing 8-game median, computed from pre-game history only",
                       "selection: only player-games with a stat row are scored (zero-target games missing)"],
        sources={"stats_rows": frame_sha256(stats[["player_id", "game_id", "targets", "carries", "attempts"]])},
        notes=["no market and no prices: model vs naive only; NEVER evidence of edge vs sportsbooks"])


# -------------------------------------------------------------------------------------- real closing lines --

def real_closing_lines(db_path, games: pd.DataFrame, stats: pd.DataFrame, snaps: Optional[pd.DataFrame],
                       start=None, end=None) -> EvalDataset:
    closes = read_sql(db_path, "SELECT * FROM closing_lines")
    if start is not None or end is not None:
        kickoff = pd.to_datetime(closes["kickoff"], utc=True)
        if start is not None:
            closes = closes[kickoff >= start]
        if end is not None:
            closes = closes[kickoff.loc[closes.index] < end]
    return closing_dataset(closes, games, stats, snaps)


def closing_dataset(closes, games, stats, snaps):
    from ..evaluation import scorecard as SC
    lines = SC.build_lines(closes, games, stats, snaps)
    if len(lines):
        px = closes[closes["market"].isin(SC.PROP_MARKETS)][["game_id", "market", "alternate", "player", "point",
                                                              "outcome", "avg_price"]]
        for side, col in (("Over", "price_over"), ("Under", "price_under")):
            p = px[px["outcome"] == side].drop(columns="outcome").rename(columns={"avg_price": col})
            p = p.drop_duplicates(["game_id", "market", "alternate", "player", "point"])
            lines = lines.merge(p, on=["game_id", "market", "alternate", "player", "point"], how="left")
        by_name = _player_history_index(stats)
        gidx = games.set_index("game_id")
        lines["p_naive"] = [_naive_for(by_name, r.player, [gidx.loc[r.game_id].home_team, gidx.loc[r.game_id].away_team],
                                       r.market, r.point, pd.Timestamp(r.kickoff) - pd.Timedelta(minutes=1))
                            for r in lines.itertuples()]
    seasons = sorted(stats["season"].unique())
    return EvalDataset(
        name="real_close_2026wk10", kind="real_close", role="development", rows=_std(lines),
        training_cutoff=f"prop params fitted on seasons < {max(seasons)} (as scorecard.build_lines); history = "
                        "games public before kickoff - 1 min",
        leakage_notes=["market = consensus no-vig at the last pre-kickoff snapshot (<= 180 min old)",
                       "prices = closing AVERAGE price across books (best single-book price not used)",
                       "outcome: no stat row but offensive snaps = 0; no snaps = did not play (void)"],
        sources={"closing_lines_rows": frame_sha256(closes)},
        notes=["decision = the close, so CLV is not defined here (close_over left empty)",
               "CONTAMINATED for new variants: experiments E-001..E-005 were scored on these lines"])


# ------------------------------------------------------------------------------------- prospective log --

def _rundown_closes(rundown_db) -> pd.DataFrame:
    """Closing lines from the odds history stored by rundown pulls (read-only)."""
    try:
        h = read_sql(rundown_db, "SELECT event_id, payload FROM rundown_history")
    except Exception:
        return pd.DataFrame()
    frames = []
    for eid, js in h.itertuples(index=False):
        r = pd.read_json(StringIO(js))
        if r.empty or "fair_odds" not in r:
            continue
        r["snapshot_ts"] = pd.to_datetime(r["snapshot_ts"], utc=True)
        r["event_id"] = eid
        frames.append(r)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def prospective_log(pred_csv, versions: List[str], games: pd.DataFrame, stats: pd.DataFrame,
                    snaps: Optional[pd.DataFrame], rundown_db, max_age_min: float, start=None, end=None) -> EvalDataset:
    from .. import predlog as PL
    raw = pd.read_csv(pred_csv)
    kickoff = pd.to_datetime(raw["kickoff"], utc=True)
    if start is not None:
        raw = raw[kickoff >= start]
    if end is not None:
        raw = raw[kickoff.loc[raw.index] < end]
    d = PL.prospective(raw, max_age_min)                      # clean evidence, decision of record per line
    d = d[d["version"].isin(versions)].copy()
    g = PL.grade(d, games, stats, snaps) if len(d) else d.assign(result=[])
    g = g[g["result"].isin([O.WIN, O.LOSS])].copy()
    hist = _rundown_closes(rundown_db)
    # A close is only OBSERVED if the stored history was pulled after kickoff (it then contains snapshots at or after
    # kickoff). Rundown pulls happen before kickoff, so their history ends early and its last snapshot is NOT a close.
    observed = set()
    if len(hist):
        last = hist.groupby("event_id")["snapshot_ts"].max()
        kick = g.drop_duplicates("event_id").set_index("event_id")["kickoff"].map(lambda k: pd.Timestamp(k))
        observed = {e for e in last.index if e in kick.index and last[e] >= kick[e]}
    gidx = games.set_index("game_id")
    by_name = _player_history_index(stats)
    rows = []
    for (eid, mk, pl, pt), x in g.groupby(["event_id", "market", "player", "point"]):
        ko = pd.Timestamp(x.iloc[0]["kickoff"])
        gid = x.iloc[0]["game_id"]
        over, under = x[x["side"] == "over"], x[x["side"] == "under"]
        ref = over.iloc[0] if len(over) else under.iloc[0]
        flip = ref["side"] == "under"
        won = ref["result"] == O.WIN
        y = float((not won) if flip else won)
        pm, pk = float(ref["model_p"]), float(ref["market_p"])
        close = np.nan
        decided = pd.Timestamp(ref["created_at"])
        if len(hist) and eid in observed:
            hc = H.closing_lines(hist[hist["event_id"] == eid], ko)
            if len(hc):
                m = hc[(hc["market"] == mk) & (hc["alternate"] == 0) & (hc["outcome"] == "Over")
                       & (hc["player"].map(norm_name) == norm_name(pl))
                       & ((hc["point"].astype(float) - float(pt)).abs() < 1e-9)]
                if len(m) and pd.notna(m.iloc[0]["fair_prob"]) and (m.iloc[0]["snapshot_ts"] > decided):
                    close = float(m.iloc[0]["fair_prob"])
        teams = [gidx.loc[gid].home_team, gidx.loc[gid].away_team] if gid in gidx.index else []
        rows.append({"game_id": gid, "kickoff": ko, "market": mk, "player": pl, "point": float(pt), "alternate": 0,
                     "y": y, "p_model": 1 - pm if flip else pm, "p_market": 1 - pk if flip else pk,
                     "price_over": float(over.iloc[0]["best_price"]) if len(over) else np.nan,
                     "price_under": float(under.iloc[0]["best_price"]) if len(under) else np.nan,
                     "close_over": close, "decision_at": decided,
                     "p_naive": _naive_for(by_name, pl, teams, mk, float(pt), decided) if decided < ko else np.nan})
    df = pd.DataFrame(rows)
    n_ev = int(g["event_id"].nunique()) if len(g) else 0
    n_obs = len({e for e in g["event_id"].unique()} & observed) if len(g) else 0
    return EvalDataset(
        name="prospective_" + "+".join(v.split(":")[-1] for v in versions), kind="prospective", role="development",
        rows=_std(df),
        training_cutoff="frozen production version(s) as logged: prop params fitted on seasons through the "
                        "previous season at logging time",
        leakage_notes=["clean evidence only (fingerprint match, odds polled after freeze, <= 45 min old, pre-kickoff)",
                       "decision of record = first clean analysts-checked row per line (predlog.prospective)",
                       "price = best FanDuel/DraftKings price at decision time; close = consensus no-vig at the last "
                       "pre-kickoff stored snapshot (<= 180 min)"],
        sources={"predictions_csv": file_sha256(pred_csv), "rundown_history_rows": frame_sha256(hist[["event_id", "snapshot_ts"]]) if len(hist) else None},
        notes=["already viewed during development (nflbet evaluate, Phase 1/2 audits): development data for any NEW "
               "variant; only games after a new pre-registration's freeze are holdout",
               f"closing line observed for {n_obs} of {n_ev} games: stored odds history must be pulled AFTER kickoff "
               "to contain the close; histories pulled at rundown time end before kickoff, so CLV is undefined for "
               "those games",
               "prices exist only for the side(s) the logged version evaluated; bets of OTHER predictors are therefore "
               "restricted to those sides, so their ROI/CLV here is conditional on the logging version's choices"])
