import math
import numpy as np
import pytest
from v2 import market as M


def test_implied_and_ev():
    assert M.implied(-110) == pytest.approx(110 / 210)
    assert M.implied(150) == pytest.approx(0.4)
    assert M.ev(M.implied(-113), -113) == pytest.approx(0.0)
    assert M.ev(0.6, 100) == pytest.approx(0.2)


def test_novig_two_sided_sums_to_one_and_symmetric():
    a = M.novig_two_sided(-113, -113)
    assert a["proportional"] == pytest.approx(0.5) and a["power"] == pytest.approx(0.5)
    f1 = M.novig_two_sided(-178, 150); f2 = M.novig_two_sided(150, -178)
    assert f1["proportional"] + f2["proportional"] == pytest.approx(1) and f1["power"] + f2["power"] == pytest.approx(1, abs=1e-6)
    assert f1["lo"] <= f1["mid"] <= f1["hi"] and f1["overround"] > 0
    with pytest.raises(ValueError): M.novig_two_sided(120, 120)      # no overround -> reject


def test_one_sided_is_a_range_not_a_point():
    r = M.fair_one_sided(-300)
    assert r["lo"] < r["mid"] < r["hi"] < M.implied(-300) and r["assumed_overround"] == [0.045, 0.08]


def test_boost_uses_terms():
    p = 0.5
    b = M.boost_ev(p, -113, 25, max_stake=50)
    assert b["applies"] and b["ev_per_unit"] == pytest.approx(0.5 * (1 + (100 / 113) * 1.25) - 1) and b["dollar_ev"] == pytest.approx(b["ev_per_unit"] * 50)
    assert b["ev_per_unit"] > M.ev(p, -113)
    assert not M.boost_ev(p, -300, 25, min_odds=-200)["applies"]           # worse than the promo minimum
    assert M.boost_ev(p, -150, 25, min_odds=-200)["applies"]
    n = M.boost_ev(p, -113, 25, eligible=False); assert not n["applies"] and n["ev_per_unit"] == pytest.approx(M.ev(p, -113))
    assert M.boost_ev(p, -113, 25, max_stake=50, stake=200)["usable_stake"] == 50


def test_alt_curve_monotone_and_assertion():
    rng = np.random.default_rng(0); s = rng.poisson(40, 5000).astype(float)
    c = M.alt_curve(s, [10, 40, 20, 80]); v = [c[k] for k in sorted(c)]
    assert all(a >= b for a, b in zip(v, v[1:])) and v[0] > 0.99 and v[-1] < 0.01
    assert M.p_over(s, 39.5) + M.p_under(s, 39.5) == pytest.approx(1)
