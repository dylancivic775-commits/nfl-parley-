"""Decide whether a scheduled run should spend credits, from real kickoff times.

GitHub's scheduler can start runs late or skip them, so the workflow wakes up often and this decides:

  pre-kickoff pull  a kickoff is 5-80 min away and no MoneyLine pull happened since 80 min before it.
                    "full" (lines + props, ~22 credits) when 2+ games share that kickoff, else "lines" (6).
  Sunday morning    Sunday 9:30 AM-12:00 PM ET with games today and no pull since 9:00 AM -> "full".
  otherwise         "skip" (no credits).

A pull that already happened inside the window covers later kickoffs it overlaps (e.g. 4:05 and 4:25 PM).
"""
from __future__ import annotations

from typing import Iterable, List, Tuple

import pandas as pd

ET = "America/New_York"
LEAD_MIN, LEAD_MAX = 5, 80


def plan(kickoffs: Iterable[pd.Timestamp], pulls: Iterable[pd.Timestamp], now: pd.Timestamp,
         sunday_morning: bool = True, single_max: int = 0) -> Tuple[str, str]:
    """single_max > 0: windows with at most that many games (kicking off within the pull lookahead) use the
    single-game endpoints with props ("single", ~7 credits a game) instead of the bulk pulls."""
    now = pd.Timestamp(now)
    ks = sorted(pd.Timestamp(k) for k in kickoffs)
    ps = [pd.Timestamp(p) for p in pulls]
    upcoming = [k for k in ks if k > now]
    for k in sorted(set(upcoming)):
        lead = (k - now).total_seconds() / 60
        if LEAD_MIN <= lead <= LEAD_MAX:
            if any(k - pd.Timedelta(minutes=LEAD_MAX) < p <= now for p in ps):
                continue
            n = sum(1 for x in ks if x == k)
            local = k.tz_convert(ET).strftime("%a %I:%M %p ET")
            if single_max:
                n_window = sum(1 for x in upcoming if x <= now + pd.Timedelta(minutes=LEAD_MAX + 20))
                mode = "single" if n_window <= single_max else "full"
                return mode, f"{n_window} game(s) in the window (first kicks off {local}, {lead:.0f} min away)"
            return ("full" if n >= 2 else "lines"), f"{n} game(s) kick off {local}, {lead:.0f} min away"
    loc = now.tz_convert(ET)
    if sunday_morning and loc.weekday() == 6 and (9, 30) <= (loc.hour, loc.minute) <= (12, 0):
        today = [k for k in upcoming if k.tz_convert(ET).date() == loc.date()]
        since = loc.normalize().replace(hour=9).tz_convert("UTC")
        if today and not any(p >= since for p in ps):
            return "full", f"Sunday morning pull ({len(today)} games today)"
    return "skip", "no kickoff 5-80 min away needing prices"


def decide(games: pd.DataFrame, store, now: pd.Timestamp, sunday_morning: bool = True,
           single_max: int = 0) -> Tuple[str, str]:
    pulls = store.df("SELECT ingested_at FROM ingestion_log WHERE source = 'moneyline' AND rows > 0")
    kick = games.loc[(games["kickoff"] > now - pd.Timedelta(hours=1))
                     & (games["kickoff"] < now + pd.Timedelta(days=1)), "kickoff"].tolist()
    return plan(kick, pd.to_datetime(pulls["ingested_at"], utc=True).tolist(), now, sunday_morning, single_max)
