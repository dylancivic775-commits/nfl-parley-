"""STAGE1-LOG: wager categories, verified-only aggregates, reconciliation against the 11/26 screenshots."""
import json

import pytest

from nflbet.sgp_track import log as L
from nflbet.sgp_track import summary as S

LEGS = [{"player": "A", "market": "m", "line": 1, "price": "+100"}]


def _row(p, pid, built_at, result="win", odds=2.0, legacy=False, add=L.add):
    kw = dict(parlay_id=pid, game="X@Y", kickoff="2026-12-06T13:00", built_at=built_at, legs=LEGS,
              quoted_decimal_odds=odds, stake=5)
    if add is L.add:
        kw["legacy"] = legacy
    else:
        kw["reason"] = "after kickoff"
    r = add(p, **kw)
    if result != "pending":
        L.settle(p, pid, {1: result})
    return r


@pytest.fixture
def logs(tmp_path):
    m, x = tmp_path / "m.csv", tmp_path / "x.csv"
    _row(m, "V", "2026-12-06T10:00", "win")
    _row(m, "U", None, "win", odds=10.0, legacy=True)
    _row(x, "L", "2026-12-06T13:30", "win", odds=50.0, add=L.add_excluded)
    return m, x


def test_flagged_rows_excluded_from_verified(logs):
    rows = S.load_all(*logs)
    cats = {r["parlay_id"]: r["category"] for r in rows}
    assert cats == {"V": S.VERIFIED, "U": S.UNVERIFIED, "L": S.LIVE}
    v = S.verified_pregame_summary(rows)
    assert (v["wagers"], v["stake"], v["returned"]) == (1, 5.0, 10.0)  # U's 50.0 return not mixed in


def test_live_rows_never_in_verified_or_unverified(logs):
    s = S.summarize(S.load_all(*logs))
    assert s[S.LIVE]["wagers"] == 1 and s[S.VERIFIED]["wagers"] == 1 and s[S.UNVERIFIED]["wagers"] == 1
    assert s[S.VERIFIED]["returned"] == 10.0 and s[S.UNVERIFIED]["returned"] == 50.0 and s[S.LIVE]["returned"] == 250.0


def test_built_not_before_kickoff_in_main_log_is_not_verified():
    row = {"flags": "", "built_at": "2026-12-06T13:00", "kickoff": "2026-12-06T13:00"}
    assert S.categorize(row) == S.UNVERIFIED
    assert S.categorize(dict(row, built_at="2026-12-06T12:59")) == S.VERIFIED
    assert S.categorize(dict(row, flags="built_time_unknown", built_at="2026-12-06T12:59")) == S.UNVERIFIED


def test_duplicate_id_across_files_rejected(tmp_path):
    m, x = tmp_path / "m.csv", tmp_path / "x.csv"
    _row(m, "D", "2026-12-06T10:00")
    _row(x, "D", "2026-12-06T13:30", add=L.add_excluded)
    with pytest.raises(L.LogError):
        S.load_all(m, x)


def test_reconciliation_with_screenshots():
    """Real committed logs vs review_requests/POSTGAME-1126.wagers.md (7 wagers, 29 legs, $35 staked)."""
    rows = S.load_all()
    legs = {r["parlay_id"]: len(json.loads(r["legs_json"])) for r in rows}
    assert legs == {"MP-2026-11-26-CHIDET-01": 7,          # wager 2 / observation #1
                    "PD-2026-11-26-KCBUF-EJ-ATD": 1,       # wager 3
                    "PD-2026-11-26-PHIDAL-RES3": 3,        # wager 4
                    "PD-2026-11-26-KCBUF-SGP-A": 8,        # wager 5
                    "PD-2026-11-26-KCBUF-SGP-B": 2,        # wager 6
                    "PD-2026-11-26-SGPPLUS-KCBUF-PHIDAL": 3,  # wager 7 (2 + 1)
                    "PD-2026-11-26-PHIDAL-LIVE-01": 5}     # wager 1 (live)
    s = S.summarize(rows)
    assert sum(v["wagers"] for v in s.values()) == 7 and sum(v["legs"] for v in s.values()) == 29
    assert sum(v["stake"] for v in s.values()) == 35.0
    assert (s[S.VERIFIED]["wagers"], s[S.UNVERIFIED]["wagers"], s[S.LIVE]["wagers"]) == (3, 3, 1)
    assert sum(v["won"] for v in s.values()) == 2 and sum(v["lost"] for v in s.values()) == 5
    # screenshot returns: CHI@DET $35.61 and KC@BUF TD $8.13; log gives 5 x 1.625 = 8.125 -> 8.12 (known rounding diff)
    assert s[S.UNVERIFIED]["returned"] == 35.61 and s[S.VERIFIED]["returned"] == 8.12 and s[S.LIVE]["returned"] == 0.0


def test_summary_cli(capsys):
    from nflbet.sgp_track.__main__ import main
    assert main(["summary"]) == 0
    out = capsys.readouterr().out
    assert "verified_pregame" in out and "unverified_time" in out and "live" in out
