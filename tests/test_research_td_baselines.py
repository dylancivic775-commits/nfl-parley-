"""TD-BASELINES: identical rows, ablation wiring, leakage, statistical helpers and isolation (synthetic, no files)."""
import ast
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nflbet.research_td import baselines as B
from nflbet.research_td import models as M

ROOT = Path(__file__).resolve().parents[1]


def synth(seasons=(2020, 2021, 2022), weeks=6, per_pos=3):
    RNG = np.random.default_rng(0)
    teams = ["A", "B", "C", "D"]
    tg, rows, tidx = [], [], {t: 0 for t in teams}
    for s in seasons:
        for w in range(1, weeks + 1):
            for gi, (h, a) in enumerate([("A", "B"), ("C", "D")] if w % 2 else [("A", "C"), ("B", "D")]):
                gid = f"{s}_{w:02d}_{a}_{h}"
                tot = 44 + RNG.normal(0, 3)
                for t, o, home in ((h, a, 1), (a, h, 0)):
                    imp = tot / 2 + (1.5 if home else -1.5)
                    off = RNG.poisson(imp / 8)
                    tg.append(dict(game_id=gid, team=t, opp=o, season=s, week=w, tidx=tidx[t], off_td=float(off), imp=imp,
                                   home=home, allowed=0.0, pass_td=1.0))
                    tidx[t] += 1
                    for p in range(per_pos * 4):
                        pos = M.POS[p % 4]
                        f = RNG.uniform(0, 0.4, 6)
                        rows.append(dict(game_id=gid, team=t, season=s, week=w, player_id=f"{t}{p}", position=pos,
                                         inj=RNG.choice(["none", "Questionable", "Out", "Doubtful"], p=[.8, .1, .07, .03]),
                                         **{c: f[i] for i, c in enumerate(M.FCOLS)}, y_td=float(RNG.random() < 0.25),
                                         w_td=float(RNG.integers(0, 4)), T_off_td=float(RNG.integers(8, 30)),
                                         opp_share_out=float(RNG.choice([0.0, 0.2])), role=float(1 + p // 4),
                                         n_present=8.0, played=1))
    tg = pd.DataFrame(tg)
    allowed = tg[["game_id", "team", "off_td"]].rename(columns={"team": "opp", "off_td": "al"})
    tg = tg.merge(allowed, on=["game_id", "opp"]).drop(columns="allowed").rename(columns={"al": "allowed"})
    return {"any": pd.DataFrame(rows), "tg": tg}


@pytest.fixture(scope="module")
def run():
    dd = synth()
    return dd, B.predict_all(dd, 2022)


def test_identical_rows_and_valid_probabilities(run):
    dd, (meta, P, info) = run
    assert set(P) == set(B.MODELS)
    assert len(meta) == int((dd["any"].season == 2022).sum())
    for k, v in P.items():
        assert len(v) == len(meta) and np.all((v >= 0) & (v <= 1)) and np.all(np.isfinite(v)), k
    with pytest.raises(AssertionError):
        B.check_identical_rows(meta, {**P, "bad": P["FULL"][:-1]})
    with pytest.raises(AssertionError):
        B.check_identical_rows(meta, {**P, "bad": P["FULL"] + 2})


def test_ablation_wiring(run):
    dd, (meta, P, info) = run
    out = (meta.inj == "Out").to_numpy()
    assert out.any() and np.allclose(P["FULL"][out], 0) and np.allclose(P["MB1"][out], 0) and np.allclose(P["MB3"][out], 0)
    assert P["A2_no_availability"][out].min() > 0                       # no availability => Out players keep probability
    rc = (meta.opp_share_out >= M.ROLE_OUT_MIN).to_numpy()
    assert rc.any() and not np.allclose(P["A3_no_widening"][rc], P["FULL"][rc])
    assert np.allclose(P["A3_no_widening"][~rc], P["FULL"][~rc])        # widening acts only on role-change rows
    q = (meta.position == "QB").to_numpy() & ~out
    nq = (meta.position != "QB").to_numpy()
    assert np.allclose(P["A5_no_qb_rush"][nq], P["FULL"][nq])           # only QB rows change
    d5 = pd.DataFrame({"g": meta.game_id, "t": meta.team, "p": P["A5_no_qb_rush"]})[q & ~rc & (meta.inj != "Doubtful").to_numpy()]
    assert (d5.groupby(["g", "t"]).p.nunique() == 1).all()           # QBs get one market-only rate per team-game
    assert not np.allclose(P["A5_no_qb_rush"][q], P["FULL"][q])
    assert not np.allclose(P["A4plus_redistribution"], P["FULL"])
    for k in ("MB1", "MB2", "MB3"):
        assert not np.allclose(P[k], P["FULL"]), k
    # MB1 carries no player-specific information: identical for same position, same team-game, same role flag
    d = pd.DataFrame({"g": meta.game_id, "t": meta.team, "pos": meta.position, "rc": rc, "p": P["MB1"], "out": out | (meta.inj == "Doubtful").to_numpy()})
    d = d[~d.out]
    assert (d.groupby(["g", "t", "pos", "rc"]).p.nunique() == 1).all()


def test_mb3_equals_ablation_without_goal_line_features(run):
    """A1 == MB3 by construction: the model is the full recipe with only all-field carry/target shares."""
    dd, (meta, P, info) = run
    df = dd["any"]
    assert "f_rz_car" in M.FCOLS and "f_gl_tgt" in M.FCOLS
    tg, _ = M.fit_team(dd["tg"], [2020, 2021], "mkt")
    d = df.merge(tg[["game_id", "team", "lam"]], on=["game_id", "team"])
    tr, te = d[d.season < 2022].reset_index(drop=True), d[d.season == 2022].reset_index(drop=True)
    a_tr = M.avail_weight(tr.inj, M.doubtful_play_rate(tr)); a_te = M.avail_weight(te.inj, M.doubtful_play_rate(tr))
    cc = ["f_car", "f_tgt"]
    W = M.fit_weights(tr, tr[cc].to_numpy(float), tr.lam.to_numpy(), tr.y_td.to_numpy(float), a_tr)
    mu = M.mu_from_weights(te, te[cc].to_numpy(float), te.lam.to_numpy(), a_te, W)
    r = np.where(te.opp_share_out >= M.ROLE_OUT_MIN, 2.0, 4.0)
    assert np.allclose(M.p_any(mu, r), P["MB3"])


def test_leakage_future_seasons_and_outcomes_do_not_change_predictions():
    dd = synth(seasons=(2021, 2022, 2023, 2024))
    meta, P, _ = B.predict_all(dd, 2023)
    later = {"any": dd["any"].copy(), "tg": dd["tg"].copy()}
    later["any"].loc[later["any"].season == 2024, "y_td"] = 1.0 - later["any"].loc[later["any"].season == 2024, "y_td"]
    later["tg"].loc[later["tg"].season == 2024, "off_td"] += 5
    meta2, P2, _ = B.predict_all(later, 2023)
    for k in P:
        assert np.array_equal(P[k], P2[k]), k
    # and the test-season outcomes themselves never enter the prediction
    flip = {"any": dd["any"].copy(), "tg": dd["tg"].copy()}
    m = flip["any"].season == 2023
    flip["any"].loc[m, "y_td"] = 1.0 - flip["any"].loc[m, "y_td"]
    _, P3, _ = B.predict_all(flip, 2023)
    for k in P:
        assert np.array_equal(P[k], P3[k]), k


def test_training_seasons_strictly_earlier():
    with pytest.raises(AssertionError):
        B.predict_all(synth(seasons=(2022,)), 2022)      # no earlier season => nothing to fit on


def test_subgroups_and_contrasts(run):
    _, (meta, P, _) = run
    sg = B.subgroup_masks(meta)
    av = meta.avail.to_numpy()
    assert sg["overall_available"][0].sum() == av.sum() and sg["overall_all_rows"][0].all()
    assert np.array_equal(sg["role_change"][0] | sg["no_role_change"][0], av)
    assert not (sg["role_change"][0] & sg["no_role_change"][0]).any()
    assert sum(sg["pos_" + p][0].sum() for p in M.POS) == av.sum()
    assert np.array_equal(sg["injury_affected"][0] | sg["not_injury_affected"][0], np.ones(len(meta), bool))
    sc, co, ca = B.evaluate(meta, P, "t", n_boot=50)
    full = sc[(sc.subgroup == "overall_available") & (sc.model == "FULL")].iloc[0]
    h = meta.hit.to_numpy()[av]
    assert full.brier == pytest.approx(np.mean((P["FULL"][av] - h) ** 2))
    d = co[(co.subgroup == "overall_available") & (co.a == "FULL") & (co.b == "MB1") & (co.metric == "brier")].iloc[0]
    assert d["diff"] == pytest.approx(np.mean((P["FULL"][av] - h) ** 2) - np.mean((P["MB1"][av] - h) ** 2))
    assert d.lo <= d["diff"] <= d.hi
    assert ca.groupby(["population", "model"]).n.sum().min() > 0


def test_pos_share_uses_available_training_rows_only():
    df = pd.DataFrame({"position": ["RB"] * 80 + ["WR"] * 40, "inj": "none"})
    lam = np.full(120, 2.0); y = np.r_[np.ones(80), np.zeros(40)]
    a = np.ones(120)
    s = B.position_share(df, lam, y, a)
    assert s["RB"] == pytest.approx(0.5) and s["WR"] == 0.0 and s["QB"] == 0.0
    a2 = a.copy(); a2[:20] = 0.0
    assert B.position_share(df, lam, y, a2)["RB"] == pytest.approx(0.5)


# ------------------------------------------------------------ isolation
def test_isolation_no_production_import_or_stage4_edit():
    for f in list((ROOT / "nflbet").rglob("*.py")) + list((ROOT / "dashboard").rglob("*.py")) + list((ROOT / "scripts").glob("*.py")):
        if "research_td" in f.parts or "research_prospective" in f.parts:
            continue
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
            assert not any("research_td" in m for m in mods), f
    text = (ROOT / "nflbet" / "research_td" / "baselines.py").read_text(encoding="utf-8")
    assert not any(w in text for w in ("requests", "urllib", "socket", "THE_ODDS_API_KEY", "frozen_versions", "DISCORD"))
    assert B.OUT.name == "td_baselines_results" and "stage4_results" not in str(B.OUT) and "stage4_results" not in str(B.LOG)
