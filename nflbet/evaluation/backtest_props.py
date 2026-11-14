"""Walk-forward PREDICTIVE evaluation of player-prop distributions.

There are no free historical player-prop odds, so this is NOT a betting backtest and says nothing about
profitability. It answers: are the distributions calibrated, and do they beat a naive hit-rate baseline?

For each season S, dispersion/priors are fitted on seasons < S. Each player-game is predicted from
games public before kickoff. A "pseudo-line" stands in for the sportsbook line: the player's trailing
median (last 8 games) rounded to x.5. Pseudo-lines are not real lines (books shade them), so Brier
scores here are a calibration check, not an edge estimate.

Selection caveat: only player-games that appear in the stats file are scored (the player recorded at
least one stat). A receiver who played but drew zero targets is under-represented, which biases the
evaluation slightly toward "over". Sportsbooks void props when a player does not play, so DNPs are
correctly excluded.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

from ..models import props as P
from . import metrics as M

log = logging.getLogger(__name__)


def pseudo_line(h: pd.DataFrame, stat: str) -> float:
    med = float(h[stat].tail(8).median())
    return np.floor(med) + 0.5


def evaluate_season(stats: pd.DataFrame, season: int, params: P.PropParams, min_games: int) -> pd.DataFrame:
    rows = []
    hist_src = stats[(stats["season"] >= season - 1) & (stats["season"] <= season)].sort_values("kickoff")
    by_player = {pid: g for pid, g in hist_src.groupby("player_id")}
    target = stats[stats["season"] == season]
    for r in target.itertuples():
        g = by_player[r.player_id]
        as_of = r.kickoff - pd.Timedelta(hours=1)
        h = P.history(g, as_of)
        if len(h) < min_games:
            continue
        for market, (opp, stat, kind, positions, shift, K) in P.SPEC.items():
            if r.position not in positions:
                continue
            if h[opp].tail(4).mean() < P.MIN_OPP[opp]:
                continue
            d = P.build(market, h, r.position, params)
            if d is None:
                continue
            line = pseudo_line(h, stat)
            y_val = float(getattr(r, stat))
            p_over = d.sf(line)
            base = (float((h[stat].tail(8) > line).sum()) + 0.5) / (min(len(h), 8) + 1.0)
            # randomised PIT for discrete outcomes
            hi, lo = d.cdf(y_val), d.cdf(y_val - 1)
            pit = lo + (hi - lo) * np.random.default_rng(len(rows)).random()
            rows.append({"season": season, "week": r.week, "cluster": f"{season}-{r.week}",
                         "player_id": r.player_id, "player": r.player_display_name, "position": r.position,
                         "market": market, "line": line, "y": y_val, "over": float(y_val > line),
                         "p_over": p_over, "p_base": base, "pred_mean": d.mean(),
                         "naive_mean": float(h[stat].tail(8).mean()), "pit": pit,
                         # central-interval coverage from the PIT (randomised for discrete outcomes)
                         "in50": float(0.25 < pit <= 0.75), "in80": float(0.10 < pit <= 0.90)})
    return pd.DataFrame(rows)


def summarise(df: pd.DataFrame) -> Dict[str, dict]:
    out = {}
    for mk, x in df.groupby("market"):
        ll_m = -(x["over"] * np.log(x["p_over"].clip(1e-6)) + (1 - x["over"]) * np.log((1 - x["p_over"]).clip(1e-6)))
        ll_b = -(x["over"] * np.log(x["p_base"].clip(1e-6)) + (1 - x["over"]) * np.log((1 - x["p_base"]).clip(1e-6)))
        out[mk] = {
            "n": int(len(x)), "players": int(x["player_id"].nunique()),
            "over_rate": float(x["over"].mean()), "mean_p_over": float(x["p_over"].mean()),
            "model": {"brier": M.brier(x["p_over"], x["over"]), "log_loss": float(ll_m.mean()),
                      "ece": M.ece(x["p_over"], x["over"])},
            "naive_hit_rate": {"brier": M.brier(x["p_base"], x["over"]), "log_loss": float(ll_b.mean()),
                               "ece": M.ece(x["p_base"], x["over"])},
            "model_minus_naive_logloss": M.cluster_bootstrap_diff(ll_m, ll_b, x["cluster"], reps=500),
            "mae_model_mean": float((x["y"] - x["pred_mean"]).abs().mean()),
            "mae_naive_mean": float((x["y"] - x["naive_mean"]).abs().mean()),
            "coverage_50": float(x["in50"].mean()), "coverage_80": float(x["in80"].mean()),
            "pit_hist": np.histogram(x["pit"], bins=10, range=(0, 1))[0].tolist(),
            "calibration": M.calibration_table(x["p_over"], x["over"]).to_dict("records"),
        }
    return out


def run(stats: pd.DataFrame, cfg: dict, out_dir: str, seasons: List[int] | None = None) -> dict:
    pc = cfg["props"]
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    first = pc["first_season"]
    all_seasons = sorted(stats["season"].unique())
    seasons = seasons or [s for s in all_seasons if s >= first + 1]
    frames = []
    params_used = {}
    for s in seasons:
        train = [x for x in all_seasons if x < s]
        if not train:
            continue
        params = P.fit_params(stats, train)
        params_used[str(s)] = {"nb_k": params.nb_k, "unit_var": params.unit_var,
                               "game_var": params.game_var}
        log.info("props season %s (params from %s)", s, train)
        frames.append(evaluate_season(stats, s, params, pc["min_prior_games"]))
    df = pd.concat(frames, ignore_index=True)
    df.to_csv(out / "prop_predictions.csv", index=False)
    test = pc["test_seasons"]
    report = {"type": "predictive evaluation only (no historical prop odds; not a profit backtest)",
              "line_basis": "pseudo-line = trailing 8-game median rounded to x.5",
              "params_by_season": params_used,
              "development": summarise(df[~df["season"].isin(test) & (df["season"] < max(test) + 1)]),
              "test": summarise(df[df["season"].isin(test)]),
              "forward": summarise(df[df["season"] > max(test)]) if (df["season"] > max(test)).any() else {}}
    # A market is supported for recommendations only if, on DEVELOPMENT seasons (never test), the model
    # beats the naive hit rate in log loss with the clustered 95% CI below zero, and ECE <= 0.04.
    supported = []
    for mk, v in report["development"].items():
        d = v["model_minus_naive_logloss"]
        if d["hi"] < 0 and v["model"]["ece"] <= 0.04:
            supported.append(mk)
    report["supported_markets"] = sorted(supported)
    report["support_rule"] = "development seasons: log-loss CI vs naive entirely below 0 and ECE <= 0.04"
    with open(out / "prop_backtest.json", "w") as f:
        json.dump(report, f, indent=2, default=float)
    return report
