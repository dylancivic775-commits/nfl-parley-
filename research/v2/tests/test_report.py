import pandas as pd
from v2 import ranking as R, report as REP
from test_ranking import wl, row


def meta():
    return dict(game_id="G", away="AAA", home="BBB", kickoff_utc="2026-12-01T01:15:00Z", data_cutoff="wk<=11", model_version="v", lines_file="x.csv", weather="unverified", injuries={},
                facts={"AAA": dict(games=3, att=30., car=25., tgts=28.), "BBB": dict(games=3, att=31., car=24., tgts=29.)}, contam={"AAA": (0, 3, 0.), "BBB": (1, 3, .33)},
                allowed={"AAA_def_receiving_yards": 1.0}, promo=None, promo_available=False)


def test_report_sections_and_zero_candidates_explained():
    df = R.build_table([row(p=0.4, pc=0.4)], wl())
    md = REP.render(df, pd.DataFrame(), meta(), wl())
    for s in "ABCDEFGH": assert f"## {s}. " in md
    assert "No research candidate qualifies" in md and "NOT QUALIFIED" in md and "valid result" in md


def test_report_names_candidate_with_tier():
    df = R.build_table([row(p=0.60, pc=0.58)], wl())
    md = REP.render(df, pd.DataFrame(), meta(), wl())
    assert "Best research candidate" in md and "strongest" in md and "no bet is recommended" in md
