"""Closing-line value for every priced line (recommendations) and every paper bet.

close_fair_prob   consensus no-vig probability of the same line and side at the last pre-kickoff snapshot
clv_price_pp      close_fair_prob - implied probability of the price we saw/took (percentage points).
                  > 0 means the price beat the closing fair price (the bet had positive EV at the close).
clv_move_pp       close_fair_prob - market no-vig probability at evaluation time: did the market move
                  toward our side after we priced it?

Main lines are preferred; an alternate line at the same point is used only if no main line matches.
"""
from __future__ import annotations

import json
from typing import Optional

import pandas as pd

from .. import odds as O
from ..decision.engine import norm_name
from ..teams import ABBR_TO_FULL


def _outcome_name(market: str, selection: str, matchup: str) -> Optional[str]:
    if market.startswith("player_") or market == "total":
        return selection.title()
    try:
        away, home = [t.strip() for t in matchup.split("@")]
    except ValueError:
        return None
    team = home if selection == "home" else away
    return ABBR_TO_FULL.get(team)


def match_close(closes: pd.DataFrame, market: str, selection: str, player: str, point, matchup: str) -> Optional[float]:
    name = _outcome_name(market, selection, matchup)
    if name is None:
        return None
    x = closes[(closes["market"] == market) & (closes["outcome"] == name)]
    if market.startswith("player_"):
        x = x[x["player"].map(norm_name) == norm_name(player)]
    if market != "moneyline":
        if point is None or pd.isna(point):
            return None
        x = x[(x["point"] - float(point)).abs() < 1e-9]
    x = x.dropna(subset=["fair_prob"])
    if x.empty:
        return None
    x = x.sort_values("alternate")          # main line first
    return float(x.iloc[0]["fair_prob"])


def apply(store, event_ids=None) -> dict:
    """Fill CLV columns for recommendations and paper bets whose events have closing lines."""
    closes = store.df("SELECT * FROM closing_lines")
    if closes.empty:
        return {"recommendations": 0, "paper_bets": 0}
    if event_ids is not None:
        closes = closes[closes["event_id"].isin(list(event_ids))]
    by_event = {e: g for e, g in closes.groupby("event_id")}
    out = {"recommendations": 0, "paper_bets": 0}
    recs = store.df("SELECT id, event_id, market, selection, player, point, matchup, price_american, market_prob "
                    "FROM recommendations")
    with store.tx() as c:
        for r in recs.itertuples():
            g = by_event.get(r.event_id)
            if g is None:
                continue
            cf = match_close(g, r.market, r.selection, r.player, r.point, r.matchup or "")
            if cf is None:
                continue
            implied = 1 / O.american_to_decimal(r.price_american)
            move = None if r.market_prob is None or pd.isna(r.market_prob) else cf - float(r.market_prob)
            c.execute("UPDATE recommendations SET close_fair_prob = ?, clv_price_pp = ?, clv_move_pp = ? WHERE id = ?",
                      (cf, cf - implied, move, int(r.id)))
            out["recommendations"] += 1
        bets = store.df("SELECT id, legs, price_american, kind FROM paper_bets WHERE kind = 'single'")
        rec_mkt = store.df("SELECT id, matchup, market_prob FROM recommendations")
        for b in bets.itertuples():
            leg = json.loads(b.legs)[0]
            g = by_event.get(leg.get("event_id"))
            if g is None:
                continue
            matchup = ""
            m = store.df("SELECT matchup, market_prob FROM recommendations WHERE event_id = ? AND market = ? AND "
                         "selection = ? AND player = ? LIMIT 1",
                         (leg["event_id"], leg["market"], leg["selection"], leg.get("player") or ""))
            if len(m):
                matchup = m.iloc[0]["matchup"]
            else:
                desc = store.df("SELECT description FROM paper_bets WHERE id = ?", (int(b.id),)).iloc[0]["description"]
                if "(" in desc and "@" in desc:
                    matchup = desc[desc.rfind("(") + 1: desc.find(")", desc.rfind("("))]
            cf = match_close(g, leg["market"], leg["selection"], leg.get("player") or "", leg.get("point"), matchup)
            if cf is None:
                continue
            implied = 1 / O.american_to_decimal(b.price_american)
            mp = m.iloc[0]["market_prob"] if len(m) else None
            move = None if mp is None or pd.isna(mp) else cf - float(mp)
            c.execute("UPDATE paper_bets SET close_fair_prob = ?, clv_price_pp = ?, clv_move_pp = ? WHERE id = ?",
                      (cf, cf - implied, move, int(b.id)))
            out["paper_bets"] += 1
    return out
