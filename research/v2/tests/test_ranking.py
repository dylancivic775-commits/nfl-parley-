import json, os
import numpy as np, pandas as pd
import pytest
from v2 import ranking as R, market as M


def wl():
    cal = {f"{i/10:.2f}-{(i+1)/10:.2f}" if i else "-0.00-0.10": {"n": 500, "pred": i / 10 + 0.05, "obs": i / 10 + 0.04} for i in range(10)}
    pr = {"compound_minus_season_ratio": {"verdict": "better"}, "champion_pinned_minus_season_ratio": {"verdict": "better"}, "compound_minus_champion_pinned": {"verdict": "n.s."}}
    cell = {"methods": {"compound": {"calibration": cal}, "champion_pinned": {"calibration": cal}}, "paired": pr}
    return {"cells": {"receiving_yards|pooled_2025_2026": cell, "receiving_yards|2026": cell, "receiving_yards|2024": cell}}


def row(p=0.6, odds=-113, pc=0.6, **k):
    i = M.implied(odds); fair = M.fair_one_sided(odds)
    d = dict(player="X", market="receiving_yards", selection="O", position="WR", side="over", line=30, odds=odds, p_model=p, p_champion=pc, breakeven=i, fair_lo=fair["lo"], fair_mid=fair["mid"], fair_hi=fair["hi"],
             ev=M.ev(p, odds), n_games=8, contaminated=False, status="", snap_last3=0.8, opp_cv=0.3, matchup_ratio=1.0, matchup_label="neutral", boost_ev=None, boost_applies=False)
    d.update(k); return d


def cls(**k):
    return R.build_table([row(**k)], wl(), promo_available=k.get("promo", False)).iloc[0]


def test_margin_derivation():
    m, info = R.calibration_margin(wl(), "receiving_yards", 0.62)
    assert m == pytest.approx(0.01 + np.sqrt(0.64 * 0.36 / 500)) and "n=500" in info
    assert R.calibration_margin(wl(), "passing_yards", 0.6)[0] is None


def test_research_candidate_and_strong_tier():
    r = cls(p=0.60, pc=0.58)
    assert r.classification == "research candidate" and r.tier.startswith("strongest") and r.production == "not qualified"


def test_single_model_tier_and_disagree():
    r = cls(p=0.60, pc=0.53)            # champion below break-even after margin, diff 0.075 -> single model
    assert r.classification == "research candidate" and r.tier.startswith("single")
    assert cls(p=0.60, pc=0.50).classification == "models disagree"


def test_high_prob_overpriced_promo_avoid_insufficient():
    assert cls(p=0.8, pc=0.8, odds=-1000).classification == "high-probability but overpriced"
    r = cls(p=0.5, pc=0.5, boost_ev=0.1, promo=True); assert r.classification == "promotional value only"
    assert cls(p=0.45, pc=0.45).classification == "avoid"
    assert cls(n_games=3).classification == "insufficient information"
    assert cls(contaminated=True).classification == "insufficient information"
    assert cls(status="Questionable").classification == "insufficient information"
    assert cls(snap_last3=0.2).classification == "insufficient information"
    assert cls(unsupported=True, p_model=None, p_champion=None).classification == "insufficient information"
    assert cls(p_champion=None).classification == "insufficient information"


def test_never_production_qualified_and_large_gap_not_candidate():
    df = R.build_table([row(p=0.9, pc=0.9, odds=300)], wl())
    assert df.classification.iloc[0] != "research candidate" and (df.production == "not qualified").all()


def test_rankings_and_preferences_do_not_change_probabilities():
    rows = [row(p=0.60, pc=0.58, player="A"), row(p=0.5, pc=0.5, player="B"), row(p=0.8, pc=0.8, odds=-1000, player="C", position="RB")]
    df = R.build_table(rows, wl())
    assert R.rank_A(df).iloc[0].player == "C" and list(R.rank_B(df).player) == ["A"]
    best, why = R.rank_F(df); assert best.iloc[0].player == "A"
    sub = R.apply_preferences(df, min_prob=0.7, positions=["RB"])
    assert list(sub.player) == ["C"] and np.allclose(sub.p_model, df[df.player == "C"].p_model)
    none, why = R.rank_F(R.build_table([row(p=0.4, pc=0.4)], wl())); assert len(none) == 0 and "Zero recommendations" in why


def test_evidence_grade_never_a_and_peer_info():
    g, info = R.evidence_grade(wl(), "receiving_yards"); assert g == "B" and "Peer models" in info
    assert R.evidence_grade(wl(), "foo")[0] == "D"
