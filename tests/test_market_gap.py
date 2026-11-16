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
    lines = MG.alert_lines(fl, NOW, 0.02, cfg["market_gap"]["fees"])
    assert len(lines) == 1                                         # one line per bet, nothing else
    line = lines[0]
    assert line.startswith("BET DraftKings: Tony Pollard, receptions, Over, 1.5 @ +115 | take it at ")
    assert " or better | fair " in line and "edge +3." in line and line.endswith("KC @ ATL Sun 1:00 PM ET")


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


def test_min_price_is_where_edge_hits_threshold(cfg):
    fees = cfg["market_gap"]["fees"]
    fair = 0.52
    mp = MG.min_price("draftkings", fair, 0.02, fees)
    assert fair - MG.effective_implied("draftkings", mp, fees) == pytest.approx(0.02, abs=1e-9)
    mpp = MG.min_price("polymarket", fair, 0.02, fees)
    assert fair - MG.effective_implied("polymarket", mpp, fees) == pytest.approx(0.02, abs=1e-9)
    assert O.american_to_decimal(mpp) > O.american_to_decimal(mp)   # the fee demands a better quoted price


def test_game_line_alert_format(cfg):
    f = MG.GapFlag("e", "g", KICK, "KC @ ATL", "spread", "away", "", -3.5, "fanduel", "FanDuel", 110.0,
                   1 / 2.1, 0.52, 5, 0.044, KICK)
    assert MG.alert_line(f, 0.02, {}).startswith("BET FanDuel: KC, spread, cover, -3.5 @ +110 | take it at ")


def _with_size(df, book, size):
    df = df.copy()
    df["size_available"] = None
    df.loc[df["book"] == book, "size_available"] = size
    return df


def test_exchange_size_rule_and_display(cfg):
    rows = base([("novig", "over", 130)])
    fl = MG.find(offers(rows), cfg, NOW)                                  # no size reported (today's reality)
    assert fl and fl[0].app == "novig"
    assert MG.alert_line(fl[0], 0.02, {}).endswith(" | size unknown")
    assert MG.find(_with_size(offers(rows), "novig", 10.0), cfg, NOW) == []          # under $20: skipped
    fl = MG.find(_with_size(offers(rows), "novig", 55.0), cfg, NOW)
    assert MG.alert_line(fl[0], 0.02, {}).endswith(" | size $55")
    fl = MG.find(offers(base([("fanduel", "over", 130)])), cfg, NOW)
    assert "size" not in MG.alert_line(fl[0], 0.02, {})                   # sportsbooks: no size segment
