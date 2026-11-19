"""Prospective prediction log: fingerprinted versions, idempotent re-renders, clean-evidence window, blockers,
same-line analyst matching, and accuracy vs returns kept separate."""
import json
from dataclasses import dataclass

import pandas as pd
import pytest

from nflbet import predlog as PL
from nflbet import rundown as RD
from nflbet.config import load_config
from nflbet.decision.engine import Candidate
from tests.test_lineup_gate import EV, GID, gate, qb_lines, report
from tests.test_rundown import RD_props_team, offers

FREEZE = "2026-11-19T19:30:00Z"
NOW = pd.Timestamp("2026-11-19T20:00:00Z")
KICK = "2026-11-20T01:15:00Z"


@dataclass
class Params:
    nb_k: dict


SPECS = {"champ": {"role": "champion", "temp_a": None},
         "chall": {"role": "challenger", "temp_a": {"player_receptions": 0.5}}}


@pytest.fixture
def frozen(tmp_path, monkeypatch):
    """A versions file frozen against the current code/config and these fitted params."""
    cfg, arts, params = load_config(), {"props": {"x": 1}}, Params({"targets": 3.0})
    vf = tmp_path / "frozen.json"
    monkeypatch.setattr(PL, "VERSIONS_FILE", vf)
    specs = {v: {**s, "freeze": FREEZE, "fingerprint": PL.fingerprint(cfg, arts, params, s)} for v, s in SPECS.items()}
    vf.write_text(json.dumps(specs))
    monkeypatch.setattr(PL, "PRED_FILE", tmp_path / "pred.csv")
    return cfg, arts, params


def cand(player="KeAndre Lambert-Smith", model_p=0.58, market_p=0.47, reasons=()):
    return Candidate(game_id=GID, event_id=EV, commence_time=KICK, matchup="LAC @ BAL", market="player_receptions",
                     selection="over", label=f"{player} over 1.5", player=player, point=1.5, book="fanduel",
                     price_american=-110, price_published_at=None, price_ingested_at="2026-11-19T19:55:00Z",
                     is_demo=False, model_prob=model_p, market_prob=market_p, market_books=5, status="watchlist",
                     reasons=list(reasons))


def setting(seen="2026-11-19T19:50:00Z"):
    rows_ = report("LAC", at="2026-11-19T19:50:00Z") + report("BAL", at="2026-11-19T19:50:00Z") + \
        qb_lines([("Justin Herbert", "LAC"), ("Jacoby Brissett", "BAL")], at="2026-11-19T19:50:00Z") + \
        RD_props_team("KeAndre Lambert-Smith", "LAC")
    off = offers([("draftkings", "player_receptions", "over", "KeAndre Lambert-Smith", 1.5, 101)])
    off["provider_fetched_at"], off["ingested_at"] = seen, seen
    av = pd.DataFrame([{"market": "player_receptions", "nm": "keandre lambert smith", "player": "x", "side": "over",
                        "point": 1.5, "n": 1, "sources": ["ESPN (Nov 19)"]}])
    return off, gate(rows_, now=NOW), av


def rows(frozen, c=None, seen="2026-11-19T19:50:00Z", now=NOW, av=True):
    cfg, arts, params = frozen
    versions, bad = PL.live_versions(cfg, arts, params)
    off, g, a = setting(seen)
    return PL.rows_for_game([c or cand()], off, g, a if av else None, ["LAC", "BAL"], EV, GID, now, "additive",
                            versions, 45)


# ----------------------------------------------------------------------------------------- 1. version binding --

def test_versions_bound_to_code_config_artifacts_and_fitted_params(frozen):
    cfg, arts, params = frozen
    ok, bad = PL.live_versions(cfg, arts, params)
    assert set(ok) == {"champ", "chall"} and bad == []
    for changed in ({**cfg, "decision": {**cfg["decision"], "prop_model_weight": 0.6}},):   # config change
        ok, bad = PL.live_versions(changed, arts, params)
        assert ok == {} and len(bad) == 2 and "freeze a NEW version" in bad[0]
    assert PL.live_versions(cfg, {"props": {"x": 2}}, params)[0] == {}                    # artifact change
    assert PL.live_versions(cfg, arts, Params({"targets": 3.1}))[0] == {}                 # fitted params change


def test_code_change_breaks_the_fingerprint(frozen, monkeypatch, tmp_path):
    cfg, arts, params = frozen
    fake = tmp_path / "pkg"
    (fake / "models").mkdir(parents=True)
    for f in PL.FINGERPRINT_FILES:
        (fake / f).parent.mkdir(parents=True, exist_ok=True)
        (fake / f).write_bytes((PL.PKG / f).read_bytes())
    monkeypatch.setattr(PL, "PKG", fake)
    assert set(PL.live_versions(cfg, arts, params)[0]) == {"champ", "chall"}
    (fake / "models/props.py").write_text((fake / "models/props.py").read_text() + "\n# edit\n")
    assert PL.live_versions(cfg, arts, params)[0] == {}


def test_nothing_logged_under_a_mismatched_version(frozen):
    cfg, arts, params = frozen
    versions, _ = PL.live_versions(cfg, arts, Params({"targets": 9.9}))
    off, g, av = setting()
    assert PL.rows_for_game([cand()], off, g, av, ["LAC", "BAL"], EV, GID, NOW, "additive", versions, 45) == []


# ---------------------------------------------------------------------- 2. idempotent re-renders, first decision --

def test_identical_rerender_is_not_logged_again(frozen):
    r1 = rows(frozen)
    assert PL.append(r1) == (2, 0)
    r2 = rows(frozen, now=NOW + pd.Timedelta(minutes=5))          # same odds snapshot, later re-render
    assert PL.append(r2) == (0, 2)
    assert len(pd.read_csv(PL.PRED_FILE)) == 2


def test_first_clean_decision_is_kept(frozen):
    PL.append(rows(frozen))                                                       # qualifies (has a source)
    later = rows(frozen, c=cand(model_p=0.40), seen="2026-11-19T20:10:00Z", now=NOW + pd.Timedelta(minutes=15))
    PL.append(later)                                                              # new odds, would not qualify
    d = PL.prospective(pd.read_csv(PL.PRED_FILE))
    champ = d[d["version"] == "champ"]
    assert len(champ) == 1 and bool(champ["qualifies"].iloc[0]) and champ["model_p"].iloc[0] == pytest.approx(0.58)


def test_seed_rows_with_pre_freeze_odds_are_not_evidence(frozen):
    r = rows(frozen, seen="2026-11-19T18:56:00Z", now=pd.Timestamp("2026-11-19T19:31:00Z"))   # odds before freeze
    assert {x["evidence"] for x in r} == {"excluded: odds polled before the freeze"}
    PL.append(r)
    assert PL.prospective(pd.read_csv(PL.PRED_FILE)).empty


def test_stale_odds_are_not_evidence_and_never_qualify(frozen):
    r = rows(frozen, seen="2026-11-19T19:31:00Z", now=pd.Timestamp("2026-11-19T20:30:00Z"))    # 59 min old
    champ = [x for x in r if x["version"] == "champ"][0]
    assert champ["evidence"] == "excluded: odds older than 45 min when logged" and not champ["qualifies"]
    assert champ["odds_age_min"] == pytest.approx(59.0)


def test_unknown_version_rows_excluded(frozen):
    df = pd.DataFrame([{**rows(frozen)[0], "version": "props-v1|w=0.5|raw"}])     # the old unbound seed name
    assert PL.prospective(df).empty


# --------------------------------------------------------------------------- 3. engine blockers are respected --

@pytest.mark.parametrize("reason", ["STALE: price is 60 min old (max 45)", "INJURY/ROLE: role change: targets 6 -> 2",
                                    "DATA: model and market disagree by 15%", "INJURY: listed Out"])
def test_engine_blockers_prevent_qualification(frozen, reason):
    r = rows(frozen, c=cand(reasons=[reason]))
    champ = [x for x in r if x["version"] == "champ"][0]
    assert not champ["qualifies"] and champ["blockers"] == reason


def test_validation_notes_are_not_blockers(frozen):
    r = rows(frozen, c=cand(reasons=["PAPER-ONLY: no forward evidence", "conservative EV +0.2% below threshold 2.0%"]))
    champ = [x for x in r if x["version"] == "champ"][0]
    assert champ["qualifies"] and champ["blockers"] == "" and champ["validated"] is False


# -------------------------------------------------------------------------- 4. same-line analyst agreement only --

def test_analyst_pick_without_a_line_is_not_agreement():
    av = pd.DataFrame([{"market": "player_receptions", "nm": "x player", "player": "X Player", "side": "over",
                        "point": None, "n": 2, "sources": ["A (Nov 19)", "B (Nov 19)"]},
                       {"market": "player_receptions", "nm": "x player", "player": "X Player", "side": "over",
                        "point": 2.5, "n": 1, "sources": ["C (Nov 19)"]}])
    assert RD.analysts_matching(av, "player_receptions", "X Player", "over", 1.5) == []
    assert RD.analysts_matching(av, "player_receptions", "X Player", "over", 2.5) == ["C (Nov 19)"]
    ml = pd.DataFrame([{"market": "moneyline", "nm": "", "player": "", "side": "home", "point": None, "n": 1,
                        "sources": ["D (Nov 19)"]}])
    assert RD.analysts_matching(ml, "moneyline", "", "home", None) == ["D (Nov 19)"]   # no-line market: no line needed


def test_no_source_means_no_qualification(frozen):
    champ = [x for x in rows(frozen, av=False) if x["version"] == "champ"][0]
    assert champ["n_sources"] == 0 and not champ["qualifies"]


# ------------------------------------------------------------------------------------ evaluation (unchanged) --

def test_accuracy_and_returns_reported_separately_with_game_clusters():
    rows_ = []
    for gi in range(10):
        for j in range(40):
            win = (gi + j) % 2 == 0
            rows_.append({"version": "champ", "game_id": f"g{gi}", "market": "player_receptions", "player": f"p{j}",
                          "side": "over", "model_p": 0.6 if win else 0.4, "market_p": 0.5, "best_price": 100,
                          "qualifies": "True" if j < 2 else "False", "model_ev": 0.2 if win else -0.2,
                          "market_ev": 0.0, "result": "win" if win else "loss"})
    ev = PL.evaluate(pd.DataFrame(rows_))
    acc = [r for r in ev["accuracy"] if r["market"] == "all"][0]
    assert acc["lines"] == 400 and acc["games"] == 10 and acc["enough"] and acc["hi"] < 0
    ret = {r["set"]: r for r in ev["returns"]}
    assert ret[f"qualifying picks ({PL.QUAL_RULE})"]["bets"] == 20
    txt = PL.report(ev, 0, 0, {"excluded: odds polled before the freeze": 120})
    assert "not evidence: 120 row(s) odds polled before the freeze" in txt and "No version is validated" in txt


def test_same_game_parlays_stay_disabled():
    assert load_config()["parlay"]["allow_same_game"] is False
