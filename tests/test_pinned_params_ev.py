"""R7: pinned prop parameters (stable fingerprint) and the rundown EV breakdown."""
import dataclasses

import numpy as np
import pandas as pd

from nflbet import predlog as PL
from nflbet import rundown as RD
from nflbet.config import load_config
from nflbet.decision.engine import Engine
from nflbet.models import props as P
from tests.test_lineup_gate import CLEAN, EV, GID, KICK, NOW, gate, qb_lines, report
from tests.test_rundown import RD_props_team, cand, offers


def _stats(scale=1.0, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for season in (2023, 2024, 2025):
        for pid in range(12):
            for wk in range(1, 15):
                t = int(rng.poisson(6))
                rows.append({"season": season, "player_id": f"p{pid}", "position": "WR", "targets": t,
                             "carries": 0, "attempts": 0, "receptions": int(t * 0.65),
                             "receiving_yards": float(rng.gamma(2.0, 4.0 * scale) * t / 3),
                             "rushing_yards": 0.0, "passing_yards": 0.0, "passing_tds": 0,
                             "kickoff": pd.Timestamp(f"{season}-09-01", tz="UTC") + pd.Timedelta(days=7 * wk),
                             "player_display_name": f"P{pid}", "team": "LAC"})
    return pd.DataFrame(rows)


def _fit(stats):
    return P.fit_params(stats, sorted(stats["season"].unique())[:-1])


def test_params_json_roundtrip_is_exact(tmp_path):
    pp = _fit(_stats())
    path = tmp_path / "pp.json"
    P.save_params(pp, path, {"source": "test"})
    back = P.load_params(path)
    assert dataclasses.asdict(back) == dataclasses.asdict(pp)           # tuple keys restored, floats exact
    assert all(isinstance(k, tuple) for k in back.pos_opp) and all(isinstance(k, tuple) for k in back.pos_eff)


def test_committed_pin_loads_and_is_the_default():
    cfg = load_config()
    pin = cfg["props"]["pinned_params"]
    assert pin.endswith("prop_params_r6_20261123.json")
    pp = P.load_params(PL.PKG.parent / pin)
    assert pp.unit_var["receiving_yards"] == 89.34754052718293 and pp.game_var is not None
    assert PL._round(dataclasses.asdict(pp))                                  # fingerprint input is well-formed


def test_engine_uses_pin_and_fingerprint_ignores_stats_drift(monkeypatch, tmp_path):
    cfg = load_config()
    s1, s2 = _stats(1.0), _stats(1.3, seed=1)          # "revised" stats: a refit would differ
    assert dataclasses.asdict(_fit(s1)) != dataclasses.asdict(_fit(s2))
    real_fit = P.fit_params
    called = []
    monkeypatch.setattr(P, "fit_params", lambda *a, **k: called.append(1) or real_fit(*a, **k))
    import nflbet.decision.engine as E
    monkeypatch.setattr(E.TS, "fit", lambda *a, **k: None)
    games = pd.DataFrame({"game_id": ["g"], "kickoff": [pd.Timestamp("2025-09-01", tz="UTC")]})
    fps = []
    for stats in (s1, s2):
        eng = E.Engine(cfg, {"games": games, "stats": stats}, {}, pd.Timestamp("2026-11-26", tz="UTC"))
        fps.append(PL.fingerprint(cfg, {}, eng.prop_params, PL.load_versions()[_champion()]))
    assert not called, "pinned config must not refit"
    assert fps[0] == fps[1]
    # without the pin the fingerprint follows the data (this is the drift the pin removes)
    cfg2 = {**cfg, "props": {k: v for k, v in cfg["props"].items() if k != "pinned_params"}}
    fps2 = [PL.fingerprint(cfg2, {}, E.Engine(cfg2, {"games": games, "stats": s}, {}, pd.Timestamp("2026-11-26", tz="UTC")).prop_params,
                           PL.load_versions()[_champion()]) for s in (s1, s2)]
    assert fps2[0] != fps2[1]


def _champion():
    return next(v for v, s in PL.load_versions().items() if s["role"] == "champion" and not s.get("retired"))


def test_frozen_r7_versions_registered_and_r6_retired():
    v = PL.load_versions()
    assert v["champion:props-v1-raw-r7"]["temp_a"] is None and not v["champion:props-v1-raw-r7"].get("retired")
    assert v["challenger:props-v1-temp-e005v1-r7"]["temp_a"] == v["challenger:props-v1-temp-e005v1-r6"]["temp_a"]
    for n in ("champion:props-v1-raw-r6", "challenger:props-v1-temp-e005v1-r6"):
        assert v[n]["retired"] and v[n]["fingerprint"]


# ------------------------------------------------------------------------------------------ EV breakdown --

def test_ev_breakdown_values():
    raw, blend, mkt = RD.ev_breakdown(0.58, 0.47, 101)
    assert abs(raw - (0.58 * 2.01 - 1)) < 1e-12 and abs(mkt - (0.47 * 2.01 - 1)) < 1e-12
    assert abs(blend - (0.525 * 2.01 - 1)) < 1e-12
    assert raw > blend > mkt and mkt < 0 < raw


def _leans_for(model_p, market_p, price):
    off = offers([("draftkings", "player_receptions", "over", "KeAndre Lambert-Smith", 1.5, price)])
    rows = report("LAC") + CLEAN[1:] + qb_lines([("Justin Herbert", "LAC")]) + RD_props_team("KeAndre Lambert-Smith", "LAC")
    leans, _ = RD.build_leans([cand("KeAndre Lambert-Smith", model_p, market_p)], off, gate(rows), None,
                              ["LAC", "BAL"], EV, GID, {})
    return leans, off, rows


def test_lean_ev_card_lines_and_no_blanket_warning():
    leans, off, rows = _leans_for(0.58, 0.47, 101)
    (l,) = leans
    assert abs(l.raw_ev - (0.58 * 2.01 - 1)) < 1e-12 and abs(l.market_ev - (0.47 * 2.01 - 1)) < 1e-12
    assert abs(l.blended_ev - (0.525 * 2.01 - 1)) < 1e-12
    assert l.blended_ev == l.blended_ev and O_ev(l.model_p, l.market_p, l.price) == l.blended_ev
    assert not any("small negative bet" in r for r in l.risks)
    RD.attach_qualification(leans, [], 90)
    g = {"label": "LAC @ BAL", "kickoff": pd.Timestamp(KICK), "eventId": EV, "home": "BAL", "away": "LAC"}
    txt = RD.card(g, gate(rows), off, [], leans, [], None, load_config())
    assert "small negative bet" not in txt
    lines = [x.strip() for x in txt.splitlines()]
    assert "raw-model EV: +16.6% (model 58.0% at +101)" in lines
    assert "blended EV (50/50 model+market): +5.5%" in lines
    assert "market EV (no-vig consensus 47.0%): -5.5%" in lines
    assert any(x.startswith("production qualification: not evaluated") for x in lines)


def O_ev(m, k, price):
    from nflbet import odds as O
    return (0.5 * m + 0.5 * k) * O.american_to_decimal(price) - 1


def _row(champ, **kw):
    r = {"version": champ, "market": "player_receptions", "player": "KeAndre Lambert-Smith", "side": "over",
         "point": 1.5, "best_book": "draftkings", "best_price": 101.0, "qualifies": True, "evidence": "clean",
         "model_ev": 0.166, "gate_ok": True, "blockers": "", "status_ok": True, "status_reason": "",
         "analysts_checked": True, "n_sources": 1, "odds_age_min": 5.0}
    r.update(kw)
    return r


def test_qualification_verdict_and_reasons():
    champ = _champion()
    for row, expect in ((_row(champ), "QUALIFIES under qual-v3"),
                        (_row(champ, qualifies=False, analysts_checked=False), "does NOT qualify under qual-v3: analysts not checked"),
                        (_row(champ, qualifies=False, n_sources=0), "no analyst source names this bet"),
                        (_row(champ, qualifies=False, model_ev=-0.02), "raw-model EV -2.0% is not positive"),
                        (_row(champ, qualifies=False, odds_age_min=500.0), "odds missing or stale"),
                        (_row(champ, qualifies=False, gate_ok=False), "12-pt gate")):
        leans, _, _ = _leans_for(0.58, 0.47, 101)
        RD.attach_qualification(leans, [row], 90)
        assert expect in leans[0].qual, (expect, leans[0].qual)
    leans, _, _ = _leans_for(0.58, 0.47, 101)
    RD.attach_qualification(leans, [_row("challenger:other")], 90)         # only the champion's row counts
    assert leans[0].qual.startswith("not evaluated")
