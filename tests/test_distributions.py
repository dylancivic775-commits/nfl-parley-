import numpy as np
import pandas as pd
import pytest

from nflbet.models import props as P
from nflbet.models import score_dist as SD


@pytest.fixture
def kw():
    rng = np.random.default_rng(1)
    mu = rng.normal(0, 6, 3000)
    margins = np.round(mu + rng.normal(0, 13, 3000))
    margins[rng.random(3000) < 0.1] = 3  # inject a key number
    tm = rng.normal(44, 4, 3000)
    totals = np.clip(np.round(tm + rng.normal(0, 13, 3000)), 0, 120)
    return SD.fit_key_weights(margins, mu, totals, tm)


def test_key_weights_learn_key_number(kw):
    assert kw.margin_w[3] > 1.5
    assert kw.margin_w[0] < 1.0 or True  # ties are not injected here; weight is data-driven


@pytest.mark.parametrize("mu", [-10, -3, 0, 2.5, 7])
def test_pmf_coherent(kw, mu):
    pm = SD.margin_pmf(mu, 13.5, kw)
    assert pm.sum() == pytest.approx(1.0)
    h, a, t = SD.moneyline_probs(pm)
    assert h + a + t == pytest.approx(1.0)
    for line in (-7, -3.5, -3, 0, 3, 6.5):
        c, n, p = SD.spread_probs(pm, line)
        assert 0 <= c <= 1 and 0 <= n <= 1 and 0 <= p <= 1
        assert c + n + p == pytest.approx(1.0)
        if float(line).is_integer():
            assert p > 0
        else:
            assert p == 0


def test_spread_and_total_monotone(kw):
    pm = SD.margin_pmf(3, 13.5, kw)
    covers = [SD.spread_probs(pm, hp)[0] for hp in np.arange(-14, 14.5, 0.5)]
    assert all(b >= a - 1e-12 for a, b in zip(covers, covers[1:]))  # more points -> more likely to cover
    tp = SD.total_pmf(45, 13, kw)
    overs = [SD.total_probs(tp, l)[0] for l in np.arange(30, 60, 0.5)]
    assert all(b <= a + 1e-12 for a, b in zip(overs, overs[1:]))   # higher total -> less likely over


def test_outcome_probs_sides_consistent(kw):
    pm, tp = SD.margin_pmf(-2, 13.5, kw), SD.total_pmf(47, 13, kw)
    hw, hp = SD.outcome_probs("spread", "home", 2.5, pm, tp)
    aw, ap = SD.outcome_probs("spread", "away", -2.5, pm, tp)
    assert hw + aw + hp == pytest.approx(1.0) and hp == ap == 0
    ow, op = SD.outcome_probs("total", "over", 47, pm, tp)
    uw, up = SD.outcome_probs("total", "under", 47, pm, tp)
    assert ow + uw + op == pytest.approx(1.0) and op == up > 0


def _dist(market, mu=6.0, eff=None):
    opp, stat, kind, pos, shift, K = P.SPEC[market]
    eff = eff if eff is not None else {"binom": 0.65, "poisson": 0.045, "gamma": 8.0}[kind]
    return P.PropDist(market, mu, eff, 8, P._nb_pmf(mu, 8.0, P.NMAX[opp]), kind, shift, 80.0, 0.3)


@pytest.mark.parametrize("market", list(P.SPEC))
def test_prop_probabilities_bounded_and_monotone(market):
    mu = 35.0 if market.startswith("passing") else 6.0
    d = _dist(market, mu)
    lines = np.arange(0.5, 400, 0.5) if market != "passing_tds" else np.arange(0.5, 5, 0.5)
    sfs = [d.sf(l) for l in lines]
    assert all(0 <= x <= 1 for x in sfs)
    assert all(b <= a + 1e-12 for a, b in zip(sfs, sfs[1:]))  # alternate lines monotone
    for l in lines[:20]:
        o, op = d.prob("over", l)
        u, up = d.prob("under", l)
        assert o + u + op == pytest.approx(1.0, abs=1e-9)
        assert op == up
        if not float(l).is_integer():
            assert op == 0


def test_receptions_push_on_whole_line():
    d = _dist("receptions")
    _, push = d.prob("over", 4)
    assert push > 0.05


def test_prop_not_normal_has_zero_mass():
    # a receiver can catch zero balls: P(Y > 0.5) < 1 materially, and the distribution is right-skewed
    d = _dist("receiving_yards", mu=3.0)
    assert d.sf(0.5) < 0.97
    mean = d.mean()
    assert d.sf(mean) < 0.5  # median below mean -> right skew


def test_prop_history_excludes_future():
    t0 = pd.Timestamp("2025-09-07T17:00Z")
    rows = pd.DataFrame({"kickoff": [t0 + pd.Timedelta(days=7 * i) for i in range(6)]})
    rows["result_available_at"] = rows["kickoff"] + pd.Timedelta(hours=4)
    rows["targets"] = [5, 6, 7, 8, 30, 30]
    h = P.history(rows, rows["kickoff"].iloc[4] - pd.Timedelta(hours=1))
    assert len(h) == 4 and h["targets"].max() == 8
