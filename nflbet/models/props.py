"""Player-prop distributions: opportunity x efficiency, never a plain normal.

Market          opportunity N           production given N
--------------  ----------------------  ---------------------------------------------------------
receptions      targets ~ NegBin        Binomial(N, catch_rate)
receiving_yards targets ~ NegBin        shifted Gamma: Y + c*N ~ Gamma(mean N*(ypt+c), var N*v)
rushing_yards   carries ~ NegBin        shifted Gamma (c = 3 allows losses on carries)
passing_yards   attempts ~ NegBin       shifted Gamma
passing_tds     attempts ~ NegBin       Poisson(N * td_rate)

* Opportunity mean: recency-weighted average of the player's last games (half-life 4 games),
  partially pooled toward the position average with weight k0 games.
* Efficiency: player's rate pooled toward the position rate with K pseudo-opportunities (beta/gamma style).
* Dispersion (NegBin size k, per-opportunity variance v) is fitted by method of moments on TRAINING
  seasons only (``fit_params``).
* Only games whose stats were public before ``as_of`` are used (raises LeakageError otherwise).

No player-specific opponent, weather or injury adjustments are applied: none has been validated. Role
changes (teammate injuries, depth-chart moves) are detected and cause a PASS rather than a guessed number.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import pandas as pd
from scipy import stats as st

from .team_strength import LeakageError

SPEC = {
    # market: (opportunity col, stat col, kind, positions, shift c, K efficiency prior weight)
    "receptions": ("targets", "receptions", "binom", {"WR", "TE", "RB"}, 0.0, 40.0),
    "receiving_yards": ("targets", "receiving_yards", "gamma", {"WR", "TE", "RB"}, 1.0, 40.0),
    "rushing_yards": ("carries", "rushing_yards", "gamma", {"RB", "QB", "WR"}, 3.0, 60.0),
    "passing_yards": ("attempts", "passing_yards", "gamma", {"QB"}, 1.0, 150.0),
    "passing_tds": ("attempts", "passing_tds", "poisson", {"QB"}, 0.0, 300.0),
}
ODDS_MARKET = {"player_receptions": "receptions", "player_reception_yds": "receiving_yards",
               "player_rush_yds": "rushing_yards", "player_pass_yds": "passing_yards",
               "player_pass_tds": "passing_tds"}
HALF_LIFE_GAMES = 4.0
K0_GAMES = 2.0
MAX_HISTORY = 12
MIN_OPP = {"targets": 2.0, "carries": 5.0, "attempts": 15.0}   # mean opportunity needed to model a player
NMAX = {"targets": 30, "carries": 45, "attempts": 75}


@dataclass
class PropParams:
    nb_k: Dict[str, float]           # opportunity col -> NegBin size
    unit_var: Dict[str, float]       # market -> per-opportunity variance of production (gamma kinds)
    pos_opp: Dict[tuple, float]      # (position, opp col) -> mean opportunity of regular players
    pos_eff: Dict[tuple, float]      # (position, market) -> pooled efficiency rate
    game_var: Dict[str, float] = None  # market -> tau^2: game-level efficiency variance (Var += n^2 tau^2)


@dataclass
class PropDist:
    market: str
    opp_mean: float
    eff: float
    n_games: int
    pn: np.ndarray                   # P(N = n), n = 0..NMAX
    kind: str
    shift: float
    unit_var: float
    game_var: float = 0.0

    def sf(self, line: float) -> float:
        """P(Y > line)."""
        n = np.arange(len(self.pn))
        if self.kind == "binom":
            cond = st.binom.sf(np.floor(line), n, self.eff)
        elif self.kind == "poisson":
            cond = st.poisson.sf(np.floor(line), n * self.eff)
        else:
            mean = n * (self.eff + self.shift)
            var = np.maximum(n * self.unit_var + n ** 2 * self.game_var, 1e-9)
            shape = np.where(n > 0, mean ** 2 / var, 1.0)
            scale = np.where(n > 0, var / np.maximum(mean, 1e-9), 1.0)
            cond = np.where(n > 0, st.gamma.sf(line + self.shift * n, shape, scale=scale), float(line < 0))
        return float(np.clip((self.pn * cond).sum(), 0.0, 1.0))

    def cdf(self, x: float) -> float:
        return 1.0 - self.sf(x)

    def prob(self, side: str, line: float) -> tuple:
        """(p_win, p_push) for over/under at ``line``. Integer lines on discrete stats can push."""
        whole = float(line).is_integer()
        if self.kind in ("binom", "poisson"):
            over = self.sf(line)
            push = max(self.sf(line - 1) - over, 0.0) if whole else 0.0
        elif whole:  # yards are integers; continuity correction around the whole-number line
            over = self.sf(line + 0.5)
            push = max(self.sf(line - 0.5) - over, 0.0)
        else:
            over, push = self.sf(line), 0.0
        under = max(1.0 - over - push, 0.0)
        return (over, push) if side == "over" else (under, push)

    def mean(self) -> float:
        return float(self.opp_mean * self.eff)


def _nb_pmf(mu: float, k: float, nmax: int) -> np.ndarray:
    n = np.arange(nmax + 1)
    p = k / (k + mu)
    pm = st.nbinom.pmf(n, k, p)
    pm[-1] += max(1 - pm.sum(), 0.0)   # put the tail on the last cell
    return pm


def history(stats_p: pd.DataFrame, as_of: pd.Timestamp) -> pd.DataFrame:
    """One player's past games known before as_of (most recent last)."""
    h = stats_p[stats_p["result_available_at"] <= as_of]
    if (h["result_available_at"] > as_of).any():
        raise LeakageError("future stats in history")
    h = h[h["kickoff"] >= as_of - pd.Timedelta(days=500)]
    return h.tail(MAX_HISTORY)


def opportunity_mean(h: pd.DataFrame, col: str, prior: float) -> float:
    x = h[col].to_numpy(float)
    if len(x) == 0:
        return prior
    w = 0.5 ** (np.arange(len(x))[::-1] / HALF_LIFE_GAMES)
    return float(((w * x).sum() + K0_GAMES * prior) / (w.sum() + K0_GAMES))


def efficiency(h: pd.DataFrame, market: str, prior: float) -> float:
    opp, stat, kind, _, _, K = SPEC[market]
    n, y = h[opp].sum(), h[stat].sum()
    e = (y + K * prior) / (n + K)
    if kind == "binom":
        e = float(np.clip(e, 0.05, 0.98))
    return float(e)


def build(market: str, h: pd.DataFrame, position: str, params: PropParams) -> Optional[PropDist]:
    opp, _, kind, positions, shift, _ = SPEC[market]
    if position not in positions or len(h) == 0:
        return None
    mu = opportunity_mean(h, opp, params.pos_opp.get((position, opp), MIN_OPP[opp]))
    eff = efficiency(h, market, params.pos_eff.get((position, market), 0.0))
    pn = _nb_pmf(mu, params.nb_k.get(opp, 5.0), NMAX[opp])
    return PropDist(market, mu, eff, len(h), pn, kind, shift, params.unit_var.get(market, 50.0),
                    (params.game_var or {}).get(market, 0.0))


def role_check(h: pd.DataFrame, opp: str) -> Optional[str]:
    """Flag sharp role changes: last 2 games vs the 4 before them."""
    if len(h) < 6:
        return None
    recent, before = h[opp].tail(2).mean(), h[opp].iloc[-6:-2].mean()
    if before > 0 and (recent / before < 0.5 or recent / before > 1.8):
        return f"role change: {opp} {before:.1f} -> {recent:.1f} per game"
    return None


# ------------------------------------------------------------ fitting (training only) --

def fit_params(stats: pd.DataFrame, train_seasons) -> PropParams:
    t = stats[stats["season"].isin(train_seasons)]
    pos_opp, pos_eff = {}, {}
    for (pos, opp) in {(p, SPEC[m][0]) for m in SPEC for p in SPEC[m][3]}:
        x = t[(t["position"] == pos) & (t[opp] >= MIN_OPP[opp])][opp]
        pos_opp[(pos, opp)] = float(x.mean()) if len(x) else MIN_OPP[opp]
    for m, (opp, stat, kind, positions, shift, K) in SPEC.items():
        for pos in positions:
            x = t[(t["position"] == pos) & (t[opp] > 0)]
            pos_eff[(pos, m)] = float(x[stat].sum() / max(x[opp].sum(), 1)) if len(x) else 0.0
    # Dispersion: compare each game with the player's own trailing mean (previous games only).
    nb_k, unit_var, game_var = {}, {}, {}
    t = t.sort_values(["player_id", "kickoff"])
    for opp in ("targets", "carries", "attempts"):
        g = t.groupby("player_id")[opp]
        prev = g.transform(lambda s: s.shift(1).rolling(6, min_periods=3).mean())
        ok = prev >= MIN_OPP[opp]
        y, mu = t.loc[ok, opp].to_numpy(float), prev[ok].to_numpy(float)
        excess = ((y - mu) ** 2 - mu).sum()
        nb_k[opp] = float(np.clip((mu ** 2).sum() / excess, 1.0, 200.0)) if excess > 0 else 200.0
    for m, (opp, stat, kind, positions, shift, K) in SPEC.items():
        if kind != "gamma":
            continue
        x = t[t["position"].isin(positions) & (t[opp] >= 1)]
        rate = x.groupby("player_id")[stat].transform("sum") / x.groupby("player_id")[opp].transform("sum")
        # E[(y - n r)^2] = n v + n^2 tau^2  -> non-negative least squares on (n, n^2)
        r2 = ((x[stat] - x[opp] * rate) ** 2).to_numpy(float)
        n = x[opp].to_numpy(float)
        A = np.column_stack([n, n ** 2])
        from scipy.optimize import nnls
        (v, tau2), _ = nnls(A, r2)
        unit_var[m], game_var[m] = float(max(v, 1.0)), float(tau2)
    return PropParams(nb_k, unit_var, pos_opp, pos_eff, game_var)


# ----------------------------------------------------------------- pinned (frozen) parameters --

def params_to_json(p: PropParams) -> dict:
    """Reversible form: tuple keys become [position, column] lists; floats keep full repr precision."""
    return {"nb_k": dict(p.nb_k), "unit_var": dict(p.unit_var),
            "pos_opp": [[list(k), v] for k, v in sorted(p.pos_opp.items())],
            "pos_eff": [[list(k), v] for k, v in sorted(p.pos_eff.items())],
            "game_var": None if p.game_var is None else dict(p.game_var)}


def params_from_json(d: dict) -> PropParams:
    return PropParams(nb_k={k: float(v) for k, v in d["nb_k"].items()},
                      unit_var={k: float(v) for k, v in d["unit_var"].items()},
                      pos_opp={tuple(k): float(v) for k, v in d["pos_opp"]},
                      pos_eff={tuple(k): float(v) for k, v in d["pos_eff"]},
                      game_var=None if d.get("game_var") is None else {k: float(v) for k, v in d["game_var"].items()})


def save_params(p: PropParams, path, meta: Optional[dict] = None) -> None:
    Path(path).write_text(json.dumps({"meta": meta or {}, "params": params_to_json(p)}, indent=1, sort_keys=True) + "\n")


def load_params(path) -> PropParams:
    return params_from_json(json.loads(Path(path).read_text())["params"])


UNVALIDATED_LABEL = "UNVALIDATED - raw model, not paper-tracked"


def trust_label(market: str, supported: set, has_market_price: bool) -> str:
    """How much a prop probability can be trusted, printed next to every one-off number.

    supported: prop markets that passed the predictive check (prop_backtest supported_markets).
    """
    if market not in supported:
        return UNVALIDATED_LABEL
    if not has_market_price:
        return "MODEL ONLY - passed predictive check, no market price to blend, no edge evidence yet"
    return "PAPER-ONLY - passed predictive check, edge vs sportsbook not yet proven"
