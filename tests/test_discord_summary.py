import pandas as pd

from nflbet.cli import summary_lines
from nflbet.decision.engine import Candidate

NOW = pd.Timestamp("2026-11-15T17:00Z")


def cand(label, status, cev, kick="2026-11-15T21:25:00Z", **kw):
    c = Candidate("g", "e", kick, "SF @ DAL", "player_reception_yds", "under", label, "P", 90.5, "fanduel", -113,
                  None, "t", False)
    c.status, c.conservative_ev, c.ev, c.final_prob, c.market_prob, c.min_american = status, cev, cev + .02, .55, .5, -115
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def test_leans_listed_best_first_with_take_at_price_and_label():
    cs = [cand("A Under 10.5", "watchlist", 0.01), cand("B Under 20.5", "watchlist", 0.03), cand("C", "pass", -0.1)]
    lines, n = summary_lines(cs, {"pass": 1}, NOW)
    text = "\n".join(lines)
    assert n == 2 and text.index("B Under 20.5") < text.index("A Under 10.5")
    assert "take at -115 or better" in text and "NOT proven" in text


def test_started_games_dropped_and_empty_message():
    cs = [cand("Old", "watchlist", 0.05, kick="2026-11-15T16:00:00Z")]
    lines, n = summary_lines(cs, {"pass": 0}, NOW)
    assert n == 0 and "Nothing to take right now." in lines
