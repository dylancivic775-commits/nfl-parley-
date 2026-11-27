"""TD-BASELINES (exploratory, exposed): market-aware baselines and ablations of the frozen stage-4 TD model.

Pre-registration: docs/research/evaluation_protocol.md (TD-BASELINES entry), committed before scoring. Stage-4 code
(run.py, models.py, data.py), its frozen candidate and results are imported/read only, never modified. Every model is
scored on one shared row frame (same ``meta``). Walk-forward: each test season is fit on strictly earlier seasons.
Run: ``sh scripts/run_py.sh -m nflbet.research_td.baselines {dev|eval}``.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from nflbet.research_models import metrics as X

from . import models as M
from . import run as R

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "research" / "td_baselines_results"
LOG = ROOT / "docs" / "research" / "td_baselines_look_log.jsonl"
MARKET_BASES = ["MB1", "MB2", "MB3"]
ABLATIONS = ["A2_no_availability", "A3_no_widening", "A4plus_redistribution", "A5_no_qb_rush"]
MODELS = ["FULL"] + MARKET_BASES + ABLATIONS
R_BASE, R_ROLE = 4.0, 2.0                     # frozen stage-4 values
INJ_AFFECTED = ("Out", "Doubtful", "Questionable")
GL_QUANTILE = 0.75
SCALE_MAX_SEASON = 2022


def _log(stage, **kw):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except Exception:
        head = ""
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"stage": stage, "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "git_head": head, **kw}, default=float) + "\n")


def _looked(stage):
    return LOG.exists() and any(json.loads(l)["stage"] == stage for l in LOG.read_text(encoding="utf-8").splitlines() if l.strip())


# ------------------------------------------------------------------ feature builders
def td_share(df: pd.DataFrame, scale_td: float, c: float = 1.0) -> np.ndarray:
    """Player trailing raw rush+receiving TD count over team trailing offensive TDs (shrunk by c league-mean team games)."""
    return (df.w_td / (df.T_off_td + c * scale_td)).to_numpy(float)


def qb_override(df: pd.DataFrame, F: np.ndarray) -> np.ndarray:
    """A5: QB rows lose all carry/target features; column 0 becomes the constant 1 (QB league share per team TD)."""
    F = F.copy()
    q = (df.position == "QB").to_numpy()
    F[q] = 0.0
    F[q, 0] = 1.0
    return F


def position_share(df, lam, y, a) -> dict:
    """MB1 position league share = sum(TDs) / sum(lambda_team) over available training rows of that position."""
    s = {}
    for p in M.POS:
        m = ((df.position == p) & (a >= 1.0)).to_numpy()
        s[p] = float(y[m].sum() / lam[m].sum()) if m.sum() >= 30 and lam[m].sum() > 0 else 0.0
    return s


# ------------------------------------------------------------------ one test season
def predict_all(dd: dict, test_season: int, team_cache=None) -> tuple[pd.DataFrame, dict, dict]:
    """(meta, P, info): all models on the identical rows of ``test_season``, fit on strictly earlier seasons."""
    train_seasons = sorted(s for s in dd["any"].season.unique() if s < test_season)
    assert train_seasons and max(train_seasons) < test_season
    tg, info = M.fit_team(dd["tg"], train_seasons, "mkt")
    df = dd["any"].merge(tg[["game_id", "team", "lam"]], on=["game_id", "team"], how="left")
    tr = df[df.season.isin(train_seasons)].reset_index(drop=True)
    te = df[df.season == test_season].reset_index(drop=True)
    scale_td = float(dd["tg"].loc[dd["tg"].season <= SCALE_MAX_SEASON, "off_td"].mean())
    pD = M.doubtful_play_rate(tr)
    a_tr, a_te = M.avail_weight(tr.inj, pD), M.avail_weight(te.inj, pD)
    one_tr, one_te = np.ones(len(tr)), np.ones(len(te))
    y_tr = tr.y_td.to_numpy(float)
    lam_tr, lam_te = tr.lam.to_numpy(), te.lam.to_numpy()
    r_te = np.where((te.opp_share_out >= M.ROLE_OUT_MIN).to_numpy(), R_ROLE, R_BASE)
    r_flat = np.full(len(te), R_BASE)

    def mu_w(F_tr, F_te, a_t, a_e):
        W = M.fit_weights(tr, F_tr, lam_tr, y_tr, a_t)
        return M.mu_from_weights(te, F_te, lam_te, a_e, W)

    F_tr, F_te = tr[M.FCOLS].to_numpy(float), te[M.FCOLS].to_numpy(float)
    P = {}
    P["FULL"] = M.p_any(mu_w(F_tr, F_te, a_tr, a_te), r_te)
    s = position_share(tr, lam_tr, y_tr, a_tr)
    P["MB1"] = M.p_any(a_te * lam_te * te.position.map(s).to_numpy(float), r_te)
    P["MB2"] = M.p_any(mu_w(td_share(tr, scale_td)[:, None], td_share(te, scale_td)[:, None], a_tr, a_te), r_te)
    cc = ["f_car", "f_tgt"]                                        # = ablation A1 (no red-zone / goal-line)
    P["MB3"] = M.p_any(mu_w(tr[cc].to_numpy(float), te[cc].to_numpy(float), a_tr, a_te), r_te)
    P["A2_no_availability"] = M.p_any(mu_w(F_tr, F_te, one_tr, one_te), r_te)
    P["A3_no_widening"] = M.p_any(mu_w(F_tr, F_te, a_tr, a_te), r_flat)
    P["A4plus_redistribution"] = M.p_any(mu_w(M.redistributed_features(tr, a_tr, True),
                                              M.redistributed_features(te, a_te, True), a_tr, a_te), r_te)
    P["A5_no_qb_rush"] = M.p_any(mu_w(qb_override(tr, F_tr), qb_override(te, F_te), a_tr, a_te), r_te)
    meta = te[["game_id", "season", "week", "team", "player_id", "position", "inj", "role", "opp_share_out",
               "n_present", "played"]].copy()
    meta["hit"] = (te.y_td.to_numpy() > 0).astype(float)
    meta["avail"] = (~te.inj.isin(["Out", "Doubtful"])).to_numpy()
    meta["glsum"] = (te.f_gl_car + te.f_gl_tgt).to_numpy()
    ok = a_tr >= 1.0
    meta["gl_thr"] = float(np.quantile((tr.f_gl_car + tr.f_gl_tgt).to_numpy()[ok], GL_QUANTILE))
    meta = meta.reset_index(drop=True)
    check_identical_rows(meta, P)
    return meta, P, {"team": info, "p_doubtful": pD, "pos_share": s, "scale_td": scale_td, "n_train": int(len(tr))}


def check_identical_rows(meta: pd.DataFrame, P: dict):
    for k, v in P.items():
        assert len(v) == len(meta), (k, len(v), len(meta))
        assert np.all(np.isfinite(v)) and v.min() >= 0 and v.max() <= 1, k


def cat(parts):
    meta = pd.concat([p[0] for p in parts], ignore_index=True)
    return meta, {k: np.concatenate([p[1][k] for p in parts]) for k in parts[0][1]}


# ------------------------------------------------------------------ evaluation tables
def subgroup_masks(meta: pd.DataFrame) -> dict:
    """name -> (mask, population). Primary population = available rows; injury subgroup uses all rows."""
    av = meta.avail.to_numpy()
    allr = np.ones(len(meta), bool)
    role = (meta.opp_share_out >= M.ROLE_OUT_MIN).to_numpy()
    inj = meta.inj.isin(INJ_AFFECTED).to_numpy()
    gl = (meta.glsum >= meta.gl_thr).to_numpy()
    d = {"overall_available": (av, "available"), "overall_all_rows": (allr, "all"),
         "role_change": (av & role, "available"), "no_role_change": (av & ~role, "available"),
         "injury_affected": (inj, "all"), "not_injury_affected": (~inj, "all"),
         "goal_line_top_quartile": (av & gl, "available"), "goal_line_rest": (av & ~gl, "available")}
    for p in M.POS:
        d["pos_" + p] = (av & (meta.position.to_numpy() == p), "available")
    return d


def contrasts(best_mb: str) -> list:
    c = [("FULL", best_mb), ("FULL", "MB1"), ("FULL", "MB2"), ("FULL", "MB3")]
    c += [(a, "FULL") for a in ABLATIONS]
    return list(dict.fromkeys(c))


def evaluate(meta, P, label, n_boot=R.N_BOOT, best_mb="MB3"):
    scores, cons, cal = [], [], []
    h = meta.hit.to_numpy()
    for name, (m, pop) in subgroup_masks(meta).items():
        if m.sum() == 0:
            continue
        for k in MODELS:
            scores.append({"period": label, "subgroup": name, "population": pop, "model": k, "n": int(m.sum()),
                           "games": int(meta.game_id[m].nunique()), "mean_p": float(P[k][m].mean()), "hit": float(h[m].mean()),
                           "brier": X.brier(P[k][m], h[m]), "logloss": X.logloss(P[k][m], h[m]),
                           "ece": X.calibration_table(meta, P, k, mask=m)[1], "small_cell_lt100": bool(m.sum() < 100)})
        for a, b in contrasts(best_mb):
            for met in ("brier", "logloss"):
                d = X.paired_diff(meta, P, a, b, mask=m, metric=met, n_boot=n_boot)
                cons.append({"period": label, "subgroup": name, "population": pop, "a": a, "b": b, "metric": met,
                             "diff": d["mean"], "lo": d["lo"], "hi": d["hi"], "n": int(m.sum()),
                             "clusters": d.get("clusters")})
    for pop, m in (("available", meta.avail.to_numpy()), ("all", np.ones(len(meta), bool))):
        for k in MODELS:
            t, _ = X.calibration_table(meta, P, k, mask=m)
            t.insert(0, "model", k); t.insert(0, "population", pop); t.insert(0, "period", label)
            cal.append(t)
    return pd.DataFrame(scores), pd.DataFrame(cons), pd.concat(cal, ignore_index=True)


# ------------------------------------------------------------------ stages
def _stage_data(max_season):
    cache = R._prepare(max_season)
    return R._build(cache, 16, 1.0), cache


def stage_dev():
    dd, _ = _stage_data(2022)
    parts = [predict_all(dd, s)[:2] for s in (2021, 2022)]
    meta, P = cat(parts)
    m = meta.avail.to_numpy(); h = meta.hit.to_numpy()
    br = {k: X.brier(P[k][m], h[m]) for k in MARKET_BASES}
    best = min(br, key=br.get)
    OUT.mkdir(parents=True, exist_ok=True)
    out = {"dev_seasons": [2021, 2022], "n_available": int(m.sum()), "dev_brier": br, "best_market_baseline": best,
           "dev_brier_full": X.brier(P["FULL"][m], h[m])}
    (OUT / "dev_choice.json").write_text(json.dumps(out, indent=2))
    _log("dev", **out)
    print(json.dumps(out, indent=2))


def stage_eval():
    if _looked("eval"):
        sys.exit("TD-BASELINES eval was already scored once (see look log); no re-runs after seeing results")
    best = json.loads((OUT / "dev_choice.json").read_text())["best_market_baseline"]
    dd, _ = _stage_data(2024)
    # regression guard: FULL must equal stage-4 predict_season 'cand'
    seasons = {}
    for s in (2023, 2024):
        meta, P, info = predict_all(dd, s)
        ref = R.predict_season(dd, s, M.Cfg(16, 1.0, "mkt", 0, R_BASE, R_ROLE))["any"]
        assert len(ref[0]) == len(meta) and np.allclose(ref[1]["cand"], P["FULL"]), "FULL != stage-4 candidate"
        seasons[s] = (meta, P, info)
    OUT.mkdir(parents=True, exist_ok=True)
    sc, co, ca = [], [], []
    for label, parts in (("2023", [seasons[2023]]), ("2024", [seasons[2024]]), ("pooled_2023_24", list(seasons.values()))):
        meta, P = cat([p[:2] for p in parts])
        a, b, c = evaluate(meta, P, label, best_mb=best)
        sc.append(a); co.append(b); ca.append(c)
    pd.concat(sc).to_csv(OUT / "eval_scores.csv", index=False)
    pd.concat(co).to_csv(OUT / "eval_contrasts.csv", index=False)
    pd.concat(ca).to_csv(OUT / "eval_calibration_bins.csv", index=False)
    info = {str(s): {k: v for k, v in seasons[s][2].items() if k != "team"} for s in seasons}
    (OUT / "eval_info.json").write_text(json.dumps({"best_market_baseline": best, "info": info}, indent=2, default=float))
    _log("eval", best_market_baseline=best, status="exploratory_exposed", rows={str(s): len(seasons[s][0]) for s in seasons})
    print("done", best)


def main(argv=None):
    a = (argv or sys.argv[1:]) or ["dev"]
    {"dev": stage_dev, "eval": stage_eval}[a[0]]()


if __name__ == "__main__":
    main()
