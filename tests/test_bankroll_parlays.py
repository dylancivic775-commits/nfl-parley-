import pytest

from nflbet.decision import bankroll as BR
from nflbet.decision import parlays


def test_kelly_zero_without_edge():
    assert BR.kelly_fraction(0.50, 0.0, 1.9) == 0.0
    assert BR.kelly_fraction(0.55, 0.0, 2.0) == pytest.approx(0.10)


def test_fractional_kelly_stake(cfg):
    cfg["bankroll"].update(mode="kelly", bankroll=1000, kelly_fraction=0.1)
    assert BR.base_stake(cfg, 0.55, 0.0, 2.0) == pytest.approx(1000 * 0.1 * 0.10)


def test_caps(cfg):
    cfg["bankroll"].update(bankroll=1000, max_bet_fraction=0.02, max_game_fraction=0.03,
                           max_daily_fraction=0.05, max_open_fraction=0.06)
    exp = BR.Exposure()
    s, why = BR.apply_caps(cfg, 100, ["g1"], "d", exp)
    assert s == 20 and why == "per-bet cap"
    BR.commit(exp, s, ["g1"], "d")
    s, why = BR.apply_caps(cfg, 20, ["g1"], "d", exp)          # same game: only 10 left of 30
    assert s == 10 and "per-game" in why
    BR.commit(exp, s, ["g1"], "d")
    s, _ = BR.apply_caps(cfg, 20, ["g2"], "d", exp)            # daily: 50 - 30 = 20
    assert s == 20
    BR.commit(exp, s, ["g2"], "d")
    s, why = BR.apply_caps(cfg, 20, ["g3"], "d2", exp)         # open exposure: 60 - 50 = 10
    assert s == 10 and why == "open-exposure cap"
    BR.commit(exp, s, ["g3"], "d2")
    s, _ = BR.apply_caps(cfg, 20, ["g4"], "d2", exp)
    assert s == 0


def test_parlay_legs_count_against_each_game(cfg):
    cfg["bankroll"].update(bankroll=1000, max_bet_fraction=0.05, max_game_fraction=0.03)
    exp = BR.Exposure()
    BR.commit(exp, 25, ["g1"], "d")
    s, why = BR.apply_caps(cfg, 20, ["g1", "g2"], "d", exp)
    assert s == 5 and "g1" in why


LEG = {"final_prob": 0.55, "model_push": 0.0, "status": "watchlist", "label": "x", "market": "spread"}


def test_same_game_parlay_refused(cfg):
    r = parlays.evaluate([dict(LEG, game_id="g1"), dict(LEG, game_id="g1")], cfg, 260)
    assert r.status == "unsupported" and "same-game" in r.reasons[0]
    assert r.joint_prob is None  # never multiplies correlated marginals


def test_parlay_requires_quote(cfg):
    r = parlays.evaluate([dict(LEG, game_id="g1"), dict(LEG, game_id="g2")], cfg, None)
    assert r.status == "unsupported" and r.ev is None
    assert r.joint_prob == pytest.approx(0.3025) and r.fair_american is not None


def test_parlay_ev_from_actual_quote(cfg):
    r = parlays.evaluate([dict(LEG, game_id="g1"), dict(LEG, game_id="g2")], cfg, 264, open_games={"g2"})
    assert r.status == "supported"
    assert r.ev == pytest.approx(0.3025 * 3.64 - 1)
    assert r.overlapping_games == ["g2"]


def test_parlay_leg_limits_and_failed_legs(cfg):
    legs = [dict(LEG, game_id=f"g{i}") for i in range(4)]
    assert parlays.evaluate(legs, cfg, 1000).status == "unsupported"
    bad = [dict(LEG, game_id="g1"), dict(LEG, game_id="g2", status="pass", reasons="STALE")]
    r = parlays.evaluate(bad, cfg, 264)
    assert r.status == "unsupported" and "failed checks" in r.reasons[0]
    nop = [dict(LEG, game_id="g1"), dict(LEG, game_id="g2", final_prob=None)]
    assert parlays.evaluate(nop, cfg, 264).status == "unsupported"
