"""Research sensitivity test for uncertainty in fitted receiving parameters."""
from dataclasses import replace
from functools import lru_cache

import numpy as np
import pandas as pd
from scipy import stats as st

from ..decision.engine import norm_name
from ..models import props as P
from .data_access import file_sha256

NAME = "receiving-param-uncertainty-v1"
MARKETS = ("player_reception_yds", "player_receptions")
DRAWS = 16
COLUMN = "p_" + NAME


def spec():
    return {"name": NAME, "kind": "column", "role": "research-challenger", "column": COLUMN,
            "preregister": {"markets": list(MARKETS), "draws": DRAWS, "source_sha256": file_sha256(__file__)}}


def distribution(market, history, position, params):
    baseline = P.build(market, history, position, params)
    mu = baseline.opp_mean
    k = params.nb_k.get("targets", 5.0)
    weights = 0.5 ** (np.arange(len(history))[::-1] / P.HALF_LIFE_GAMES)
    # Conditional NB variance divided by effective sample size of the regularized mean.
    inv_n = (weights @ weights + P.K0_GAMES) / (weights.sum() + P.K0_GAMES) ** 2
    var_mu = (mu + mu**2 / k) * inv_n
    if mu > 0 and var_mu > 0:
        means = st.gamma.ppf((np.arange(DRAWS) + 0.5) / DRAWS, mu**2 / var_mu, scale=var_mu / mu)
        means *= mu / means.mean()
        pmf = np.mean([P._nb_pmf(m, k, len(baseline.pn) - 1) for m in means], axis=0)
        baseline = replace(baseline, pn=pmf)
    concentration = history["targets"].sum() + P.SPEC[market][-1]
    if market == "receiving_yards":
        baseline = replace(baseline, game_var=baseline.game_var + baseline.unit_var / concentration)
    return baseline, concentration


def probability(dist, concentration, line):
    if dist.kind == "binom" and concentration is not None:
        n = np.arange(len(dist.pn))
        a, b = dist.eff * concentration, (1 - dist.eff) * concentration
        over = dist.pn @ st.betabinom.sf(np.floor(line), n, a, b)
        push = dist.pn @ st.betabinom.pmf(line, n, a, b) if float(line).is_integer() else 0
    else:
        over, push = dist.prob("over", line)
    return float(np.clip(over / max(1 - push, 1e-9), 0, 1))


def attach(ds, stats, games, min_games, column=COLUMN, forecast=None):
    """Add the challenger only to the two predeclared markets and supported forecast timestamps."""
    if forecast is None:
        def forecast(market, h, pos, params, as_of):
            return distribution(market, h, pos, params)
    ds.rows = ds.rows[ds.rows["market"].isin(MARKETS)].copy()
    rows = ds.rows
    if rows.empty:
        rows[column] = np.nan
        return
    data = stats.assign(name_key=stats["player_display_name"].map(norm_name)).sort_values("kickoff")
    by_name = {name: counts for name, counts in data.groupby("name_key")}
    game_index = games.set_index("game_id")

    @lru_cache(maxsize=None)
    def fitted(season):
        train = data[data["season"] < season]
        return P.fit_params(train, train["season"].unique()) if len(train) else None

    @lru_cache(maxsize=None)
    def at(game_id, player_name, market, as_of):
        game = game_index.loc[game_id]
        player = by_name.get(player_name)
        if player is None:
            return None
        if ds.kind != "pseudo":
            player = player[player["team"].isin([game.home_team, game.away_team])]
        prior = player[player["kickoff"] < as_of]
        h = P.history(prior, as_of)
        if len(h) < min_games or h["player_id"].nunique() != 1:
            return None
        pos = h.iloc[-1]["position"]
        params = fitted(int(game.season))
        if params is None or pos not in P.SPEC[market][3]:
            return None
        return forecast(market, h, pos, params, as_of)

    forecasts = []
    for row in rows.itertuples():
        if ds.kind == "pseudo":
            as_of = row.kickoff - pd.Timedelta(hours=1)
        elif ds.kind == "real_close":
            as_of = row.kickoff - pd.Timedelta(minutes=1)
        else:
            as_of = getattr(row, "decision_at", None)
        model = None if pd.isna(as_of) or as_of >= row.kickoff or row.game_id not in game_index.index else at(
            row.game_id, norm_name(row.player), P.ODDS_MARKET[row.market], as_of)
        forecasts.append(probability(*model, float(row.point)) if model else np.nan)
    rows[column] = forecasts
