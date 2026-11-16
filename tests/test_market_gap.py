import pandas as pd
import pytest

from nflbet import odds as O
from nflbet.decision import market_gap as MG
from nflbet.storage import Store

NOW = pd.Timestamp("2026-11-15T17:00Z")
KICK = "2026-11-15T18:00:00Z"


def offers(rows, minutes_old=5, kick=KICK):
    ing = (NOW - pd.Timedelta(minutes=minutes_old)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    for book, outcome, price in rows:
        out.append({"event_id": "e1", "game_id": "g1", "commence_time": kick, "home_team": "ATL", "away_team": "KC",
                    "book": book, "market": "player_receptions", "outcome": outcome, "player": "Tony Pollard",
                    "point": 1.5, "price_american": price, "ingested_at": ing, "provider_fetched_at": ing, "is_demo": 0})
    return pd.DataFrame(out)


BOOKS = [("betmgm", -110, -110), ("bovada", -112, -108), ("williamhill_us", -110, -110)]


def base(extra):
    rows = []
    for b, o, u in BOOKS:
        rows += [(b, "over", o), (b, "under", u)]
    return rows + extra


def test_odds_ratio_sums_to_one():
    p = O.novig([1.5, 2.6], "odds_ratio")
    assert sum(p) == pytest.approx(1.0) and p[0] > p[1]


def test_flags_app_price_above_fair_and_names_app(cfg):
    # DraftKings quotes only the over at +115 (implied 46.5%) vs fair ~50.2%: 3.7 pts
    fl = MG.find(offers(base([("draftkings", "over", 115), ("fanduel", "over", -105)])), cfg, NOW)
    assert len(fl) == 1 and fl[0].app == "draftkings" and fl[0].selection == "over"
    assert fl[0].fair_books == 3 and fl[0].edge_pp >= 0.02
    assert "FanDuel -105" in fl[0].others
    line = MG.alert_lines(fl, NOW, 0.02)[1]
    assert line.startswith("- BET ON DRAFTKINGS: Tony Pollard Over 1.5 receptions") and "vs fair" in line


def test_two_sided_app_counts_toward_fair(cfg):
    # a sportsbook app quoting both sides is part of the consensus, like MoneyLine's fair
    fl = MG.find(offers(base([("draftkings", "over", 107), ("draftkings", "under", -135)])), cfg, NOW)
    assert fl == []


def test_no_flag_below_threshold_or_too_few_books(cfg):
    assert MG.find(offers(base([("fanduel", "over", -102)])), cfg, NOW) == []          # ~1.5 pts only
    thin = [("betmgm", "over", -110), ("betmgm", "under", -110), ("draftkings", "over", 120)]
    assert MG.find(offers(thin), cfg, NOW) == []                                        # 1 fair book < 3


def test_polymarket_fee_applied(cfg):
    p = 1 / O.american_to_decimal(105)
    assert MG.effective_implied("polymarket", 105, cfg["market_gap"]["fees"]) == pytest.approx(p + 0.0695 * p * (1 - p))
    # +110 (47.6%) clears 2 pts at a sportsbook (2.6) but not after Polymarket's fee (49.4%: 0.9)
    assert MG.find(offers(base([("fanduel", "over", 110)])), cfg, NOW)
    assert MG.find(offers(base([("polymarket", "over", 110)])), cfg, NOW) == []


def test_exchanges_never_set_fair_and_placeholders_ignored(cfg):
    rows = base([("novig", "over", 300), ("novig", "under", -400), ("polymarket", "over", 9900)])
    fl = MG.find(offers(rows), cfg, NOW)
    assert all(f.fair_books == 3 for f in fl)
    assert not any(f.app == "polymarket" for f in fl)


def test_stale_and_started_never_flag(cfg):
    rows = base([("draftkings", "over", 130)])
    assert MG.find(offers(rows, minutes_old=120), cfg, NOW) == []
    assert MG.find(offers(rows, kick="2026-11-15T16:00:00Z"), cfg, NOW) == []


def test_record_once_per_line_side(cfg, tmp_path):
    s = Store(str(tmp_path / "x.sqlite"))
    fl = MG.find(offers(base([("draftkings", "over", 120)])), cfg, NOW)
    assert MG.record(s, fl, NOW) == 1 and MG.record(s, fl, NOW) == 0
    b = s.df("SELECT * FROM paper_bets").iloc[0]
    assert b["book"] == "draftkings" and b["notes"].startswith("strategy:market-gap") and b["model_version"] == "market-gap-v1"
