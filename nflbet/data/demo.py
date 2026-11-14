"""DEMO odds fixtures. Synthetic prices for real scheduled games so the pipeline can be exercised without
an API key. Every row is flagged is_demo=1 and source='demo-fixture'; the dashboard and CLI show a DEMO
banner. These prices are NOT a market and any "edge" against them is meaningless.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .. import odds as O
from ..models import score_dist as SD
from ..models import team_strength as TS
from ..timeutil import iso

BOOKS = ["fanduel", "draftkings", "betmgm", "williamhill_us", "pinnacle"]


def _price(p: float, vig: float, rng) -> float:
    q = min(max(p * (1 + vig) + rng.normal(0, 0.012), 0.02), 0.97)
    dec = 1 / q
    a = O.decimal_to_american(dec)
    return float(round(a / 5) * 5) if abs(a) >= 100 else (100.0 if a > 0 else -105.0)


def generate(games: pd.DataFrame, stats: pd.DataFrame | None, now: pd.Timestamp, days: float = 7,
             seed: int = 7) -> list:
    rng = np.random.default_rng(seed)
    up = games[(games["kickoff"] > now) & (games["kickoff"] <= now + pd.Timedelta(days=days))]
    if up.empty:
        up = games[games["kickoff"] > now].head(16)
    m = TS.fit(games, now)
    kw = SD.default_weights()
    rows = []
    ing = iso(now)
    for g in up.itertuples():
        pred = m.predict(g.home_team, g.away_team, g.neutral, 0.0 if pd.isna(g.rest_diff) else g.rest_diff)
        spread = round(pred["margin"] * 2) / 2
        total = round(pred["total"] * 2) / 2
        mp, tp = SD.margin_pmf(pred["margin"], 13.5, kw), SD.total_pmf(pred["total"], 13.5, kw)
        ev = f"DEMO-{g.game_id}"
        base = {"event_id": ev, "commence_time": iso(g.kickoff), "home_team": g.home_team,
                "away_team": g.away_team, "published_at": ing, "ingested_at": ing}
        for book in BOOKS:
            vig = 0.025 if book == "pinnacle" else 0.045
            shift = rng.normal(0, 0.5)
            ph, pa, _ = SD.moneyline_probs(mp)
            rows += [{**base, "book": book, "market": "moneyline", "outcome": "home", "point": None,
                      "price_american": _price(ph / (ph + pa) + rng.normal(0, .015), vig, rng)},
                     {**base, "book": book, "market": "moneyline", "outcome": "away", "point": None,
                      "price_american": _price(pa / (ph + pa) + rng.normal(0, .015), vig, rng)}]
            hp = -spread
            hc, ac, _ = SD.spread_probs(SD.margin_pmf(pred["margin"] + shift, 13.5, kw), hp)
            rows += [{**base, "book": book, "market": "spread", "outcome": "home", "point": hp,
                      "price_american": _price(hc / (hc + ac), vig, rng)},
                     {**base, "book": book, "market": "spread", "outcome": "away", "point": -hp,
                      "price_american": _price(ac / (hc + ac), vig, rng)}]
            o, u, _ = SD.total_probs(SD.total_pmf(pred["total"] + shift, 13.5, kw), total)
            rows += [{**base, "book": book, "market": "total", "outcome": "over", "point": total,
                      "price_american": _price(o / (o + u), vig, rng)},
                     {**base, "book": book, "market": "total", "outcome": "under", "point": total,
                      "price_american": _price(u / (o + u), vig, rng)}]
        if stats is None:
            continue
        recent = stats[(stats["kickoff"] >= now - pd.Timedelta(days=50)) & (stats["kickoff"] < now)
                       & stats["team"].isin([g.home_team, g.away_team])]
        agg = recent.groupby(["player_display_name", "team", "position"]).agg(
            targets=("targets", "mean"), carries=("carries", "mean"), attempts=("attempts", "mean"),
            receptions=("receptions", "mean"), receiving_yards=("receiving_yards", "mean"),
            rushing_yards=("rushing_yards", "mean"), passing_yards=("passing_yards", "mean"),
            passing_tds=("passing_tds", "mean"), n=("week", "count")).reset_index()
        agg = agg[agg["n"] >= 3]
        picks = []
        for team in (g.home_team, g.away_team):
            t = agg[agg["team"] == team]
            picks += [(r, "player_receptions", "receptions") for r in t.nlargest(2, "targets").itertuples()]
            picks += [(r, "player_reception_yds", "receiving_yards") for r in t.nlargest(2, "targets").itertuples()]
            picks += [(r, "player_rush_yds", "rushing_yards") for r in t[t["position"] == "RB"].nlargest(1, "carries").itertuples()]
            q = t[t["position"] == "QB"].nlargest(1, "attempts")
            picks += [(r, "player_pass_yds", "passing_yards") for r in q.itertuples()]
            picks += [(r, "player_pass_tds", "passing_tds") for r in q.itertuples()]
        for r, mk, col in picks:
            line = np.floor(getattr(r, col) * rng.uniform(0.9, 1.05)) + 0.5
            for book in BOOKS[:4]:
                po = 0.5 + rng.normal(0, 0.03)
                rows += [{**base, "book": book, "market": mk, "outcome": "over", "player": r.player_display_name,
                          "point": line, "price_american": _price(po, 0.045, rng)},
                         {**base, "book": book, "market": mk, "outcome": "under", "player": r.player_display_name,
                          "point": line, "price_american": _price(1 - po, 0.045, rng)}]
    return rows
