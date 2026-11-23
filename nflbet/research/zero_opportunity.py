"""Development diagnostics conditional on a player having offensive snaps."""
import numpy as np
import pandas as pd

from ..decision.engine import norm_name
from ..models import props as P
from .data_access import frame_sha256
from .metrics import cluster_mean_ci, score


def run(games, stats, snaps, *, min_games=4, reps=4000, protected_start=None):
    from .datasets import naive_prob

    # This cohort is predeclared development. Snap rows determine the realized sample and labels only.
    games = games[(games["season"] == 2026) & games["week"].between(7, 10) &
                  (games["kickoff"] < pd.Timestamp("2026-11-17T00:00Z"))].set_index("game_id")
    if protected_start is not None:
        games = games[games["kickoff"] < protected_start]
    past = stats[stats["season"] < 2026]
    params = P.fit_params(past, past["season"].unique())
    stats = stats.assign(name=stats["player_display_name"].map(norm_name)).sort_values("kickoff")
    eligible = snaps[(snaps["game_id"].isin(games.index)) & (snaps["offense_snaps"] > 0) &
                     (snaps["position"].isin(["WR", "TE", "RB", "FB"]))]
    eligible = eligible.assign(name=eligible["player"].map(norm_name))
    keys = ["game_id", "team", "name"]
    eligible = eligible[~eligible.duplicated(keys, keep=False)]
    history = {key: values for key, values in stats.groupby(["team", "name"])}
    rows = []
    for r in eligible.itertuples():
        game = games.loc[r.game_id]
        data = history.get((r.team, r.name))
        if data is None or data["player_id"].nunique() != 1:
            continue
        h = P.history(data, game.kickoff - pd.Timedelta(hours=1))
        if len(h) < min_games or h["targets"].tail(4).mean() < P.MIN_OPP["targets"]:
            continue
        actual = data[data["game_id"] == r.game_id]
        if len(actual) > 1:
            continue
        rec = P.build("receptions", h, h.iloc[-1]["position"], params)
        yards = P.build("receiving_yards", h, h.iloc[-1]["position"], params)
        if rec is None or yards is None:
            continue
        zero = {"targets": rec.pn[0], "receptions": rec.cdf(0), "receiving_yards": yards.cdf(0.5) - yards.cdf(-0.5)}
        for stat, prob in zero.items():
            val = actual.iloc[0][stat] if len(actual) else 0
            rows.append({"game_id": r.game_id, "stat": stat, "zero": float(val == 0), "p_model": prob,
                         "p_naive": naive_prob((h[stat].to_numpy() == 0).astype(float), 0.5)})
    result = {"conditional_on_offensive_snaps": True, "development_only": True, "lines_sha256": None, "metrics": {}}
    if not rows:
        return result
    data = pd.DataFrame(rows)
    result["lines_sha256"] = frame_sha256(data)
    for stat, group in data.groupby("stat"):
        y, p = group["zero"], group["p_model"]
        result["metrics"][stat] = {"n": len(group), "games": group["game_id"].nunique(),
                                   "observed_zero_rate": y.mean(), "expected_zero_rate": p.mean(),
                                   "observed_minus_expected": cluster_mean_ci(y - p, group["game_id"], reps),
                                   "model": score(p, y), "naive": score(group["p_naive"], y)}
    return result
