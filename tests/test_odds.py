import math

import pytest

from nflbet import odds as O


@pytest.mark.parametrize("am,dec", [(100, 2.0), (150, 2.5), (-150, 1 + 100 / 150), (-110, 1 + 100 / 110), (250, 3.5)])
def test_american_decimal_roundtrip(am, dec):
    assert O.american_to_decimal(am) == pytest.approx(dec)
    assert O.decimal_to_american(dec) == pytest.approx(am if am != 100 else 100)


@pytest.mark.parametrize("bad", [0, 50, -99, float("nan")])
def test_invalid_american(bad):
    with pytest.raises(O.OddsError):
        O.american_to_decimal(bad)


def test_invalid_decimal():
    with pytest.raises(O.OddsError):
        O.decimal_to_american(1.0)
    with pytest.raises(O.OddsError):
        O.implied_prob(0.9)


def test_break_even():
    assert O.break_even(O.american_to_decimal(-110)) == pytest.approx(110 / 210)
    # with push probability the required win prob falls
    assert O.break_even(2.0, p_push=0.1) == pytest.approx(0.45)


@pytest.mark.parametrize("method", ["multiplicative", "additive", "power", "shin"])
def test_novig_sums_to_one_and_keeps_order(method):
    decs = [O.american_to_decimal(-200), O.american_to_decimal(170)]
    p = O.novig(decs, method)
    assert sum(p) == pytest.approx(1.0, abs=1e-9)
    assert p[0] > p[1]
    assert all(0 < x < 1 for x in p)
    # removing the vig lowers each implied probability
    assert all(x < 1 / d for x, d in zip(p, decs))


def test_novig_power_shin_take_more_from_longshot():
    decs = [O.american_to_decimal(-400), O.american_to_decimal(300)]
    mult = O.novig(decs, "multiplicative")
    for m in ("power", "shin"):
        p = O.novig(decs, m)
        assert p[1] < mult[1]


def test_novig_needs_two():
    with pytest.raises(O.OddsError):
        O.novig([2.0])


def test_expected_value_known():
    # 55% at +100: EV = 0.55*1 - 0.45 = +0.10
    assert O.expected_value(0.55, 2.0) == pytest.approx(0.10)
    # break-even price -> zero EV
    assert O.expected_value(110 / 210, O.american_to_decimal(-110)) == pytest.approx(0.0, abs=1e-12)
    # pushes: 45% win, 10% push at even money: EV = 0.45 - 0.45 = 0
    assert O.expected_value(0.45, 2.0, 0.10) == pytest.approx(0.0)


def test_fair_and_min_price_consistency():
    p, push = 0.52, 0.05
    fair = O.fair_decimal(p, push)
    assert O.expected_value(p, fair, push) == pytest.approx(0.0, abs=1e-12)
    m = O.min_acceptable_decimal(p, push, 0.03)
    assert O.expected_value(p, m, push) == pytest.approx(0.03, abs=1e-12)
    assert m > fair


def test_probability_bounds_enforced():
    with pytest.raises(O.OddsError):
        O.expected_value(1.1, 2.0)
    with pytest.raises(O.OddsError):
        O.expected_value(0.7, 2.0, 0.4)


def test_settlement_push_void():
    assert O.settle(O.WIN, 10, 2.5) == pytest.approx(15)
    assert O.settle(O.LOSS, 10, 2.5) == -10
    assert O.settle(O.PUSH, 10, 2.5) == 0
    assert O.settle(O.VOID, 10, 2.5) == 0
    with pytest.raises(O.OddsError):
        O.settle("half", 10, 2.0)


def test_grade_line():
    assert O.grade_line(45, 45, "over") == O.PUSH
    assert O.grade_line(46, 45.5, "over") == O.WIN
    assert O.grade_line(45, 45.5, "under") == O.WIN
    # home -3 wins by 3 -> push; wins by 4 -> win; away +3 equivalent handled by caller
    assert O.grade_line(3, -3, "cover") == O.PUSH
    assert O.grade_line(4, -3, "cover") == O.WIN
    assert O.grade_line(2, -3, "cover") == O.LOSS


def test_parlay_settlement_with_push_leg():
    res, profit = O.settle_parlay([O.WIN, O.PUSH], [2.0, 1.91], 10)
    assert res == O.WIN and profit == pytest.approx(10.0)  # pushed leg drops out
    res, profit = O.settle_parlay([O.WIN, O.LOSS], [2.0, 1.91], 10)
    assert res == O.LOSS and profit == -10
    res, profit = O.settle_parlay([O.PUSH, O.VOID], [2.0, 1.91], 10)
    assert res == O.PUSH and profit == 0
