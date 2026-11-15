import json

import numpy as np

from nflbet import paper
from nflbet.storage import Store


def _bet(store, market, side, point, result, day, demo=0):
    leg = {"game_id": f"g{day}", "market": market, "selection": side, "point": point, "player": "P"}
    profit = {"win": 1 / 1.13, "loss": -1.0, "push": 0.0}[result]
    store.insert("paper_bets", {"created_at": "2026-11-15T12:00:00Z", "kind": "single", "is_demo": demo,
                                "commence_time": f"2026-11-{day:02d}T18:00:00Z", "description": "x",
                                "legs": json.dumps([leg]), "price_american": -113, "stake": 1.0,
                                "status": "settled", "result": result, "profit": profit, "notes": "shadow-watchlist"})


def test_line_buckets():
    assert paper.line_bucket("player_reception_yds", 6.5) == "low (<15)"
    assert paper.line_bucket("player_reception_yds", 23.5) == "mid (15-40)"
    assert paper.line_bucket("player_reception_yds", 89.5) == "high (40+)"
    assert paper.line_bucket("player_pass_tds", 1.5) == "1.5"
    assert paper.line_bucket("spread", -3.5) == "main line"


def test_breakdown_flags_a_losing_group_only(tmp_path):
    s = Store(str(tmp_path / "b.sqlite"))
    rng = np.random.default_rng(0)
    for i in range(60):   # receiving unders, mid lines: lose ~70%
        _bet(s, "player_reception_yds", "under", 30.5, "loss" if rng.random() < 0.7 else "win", 1 + i % 28)
    for i in range(10):   # low-line overs: too few to judge
        _bet(s, "player_reception_yds", "over", 6.5, "win", 1 + i)
    _bet(s, "player_reception_yds", "under", 30.5, "win", 2, demo=1)   # demo never counted
    df = paper.paper_breakdown(s, bootstrap_reps=500)
    allrow = df[df.market == "ALL"].iloc[0]
    assert allrow.bets == 70
    under = df[(df.side == "under") & (df.line == "mid (15-40)")].iloc[0]
    assert under.bets == 60 and under.roi < 0 and under.flag.startswith("WARNING")
    low = df[(df.side == "over") & (df.line == "low (<15)")].iloc[0]
    assert low.flag.startswith("too few")
    text = paper.breakdown_text(df)
    assert "early warning only" in text and "WARNING" in text


def test_empty_ledger(tmp_path):
    assert paper.breakdown_text(paper.paper_breakdown(Store(str(tmp_path / "e.sqlite")))) == "No settled paper bets yet."
