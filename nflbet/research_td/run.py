"""Stage runner: python -m nflbet.research_td.run {counts|dev|validate|holdout|exposed|market}.

Partitions in docs/research/evaluation_protocol.md (stage-4 entry): dev 2018-2022 (walk-forward test 2021, 2022),
validate 2023, holdout 2024 (one shot), exposed 2025 + 2026 weeks 1-11. Later seasons are never loaded by earlier stages.
Every look is appended to docs/research/stage4_look_log.jsonl; ``holdout`` refuses to run twice.
"""
from __future__ import annotations

import itertools
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from nflbet.research_models import metrics as X

from . import data as D
from . import models as M

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "research" / "stage4_results"
LOG = ROOT / "docs" / "research" / "stage4_look_log.jsonl"
FROZEN = OUT / "frozen_candidate.json"
N_BOOT = 2000
STAGES = {"dev": ([2021, 2022], 2022, None), "validate": ([2023], 2023, None), "holdout": ([2024], 2024, None),
          "exposed": ([2025, 2026], 2026, 12)}
BASES = ["B1_trailing_rate", "B2_pos_role_rate", "B3_share_only"]
GRID = dict(W=[8, 16], c=[1.0, 3.0], team=["trail", "mkt", "both"], redist=[0, 1],
            rr=[(M.INF, M.INF), (8.0, 8.0), (8.0, 4.0), (4.0, 2.0)])


def _log(stage, **kw):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    try:
        head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except Exception:
        head = ""
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"stage": stage, "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "git_head": head, **kw}, default=float) + "\n")


def _looks(stage):
    if not LOG.exists():
        return []
    return [r for r in (json.loads(l) for l in LOG.read_text(encoding="utf-8").splitlines() if l.strip())
            if r["stage"] == stage]


def _cut(df, cut):
    return df if cut is None else df[~((df.season == 2026) & (df.week >= cut))]


# ------------------------------------------------------------------ prediction for one test season
def predict_season(dd: dict, test_season: int, cfg: M.Cfg, cut=None, team_cache=None):
    """Fit on seasons < test_season (strictly earlier) and predict test_season. Returns dict of frames/arrays."""
    train_seasons = sorted(s for s in dd["any"].season.unique() if s < test_season)
    key = (cfg.team, test_season)
    if team_cache is not None and key in team_cache:
        tg, info = team_cache[key]
    else:
        tg, info = M.fit_team(dd["tg"], train_seasons, cfg.team)
        if team_cache is not None:
            team_cache[key] = (tg, info)
    L = info["L"]
    lamt = tg[["game_id", "team", "lam"]]
    res = {"team_info": info}
    # ---------------- anytime TD (rush + receiving)
    df = dd["any"].merge(lamt, on=["game_id", "team"], how="left")
    tr = df[df.season.isin(train_seasons)].reset_index(drop=True)
    te = _cut(df[df.season == test_season], cut).reset_index(drop=True)
    pD = M.doubtful_play_rate(tr)
    a_tr, a_te = M.avail_weight(tr.inj, pD), M.avail_weight(te.inj, pD)
    F_tr = M.redistributed_features(tr, a_tr, bool(cfg.redist)); F_te = M.redistributed_features(te, a_te, bool(cfg.redist))
    Wt = M.fit_weights(tr, F_tr, tr.lam.to_numpy(), tr.y_td.to_numpy(), a_tr)
    mu = M.mu_from_weights(te, F_te, te.lam.to_numpy(), a_te, Wt)
    P = {"cand": M.p_any(mu, M.r_vector(te, cfg))}
    # B3 share-only: same share family, constant league team rate, no team distribution, no widening
    W3 = M.fit_weights(tr, F_tr, np.full(len(tr), L), tr.y_td.to_numpy(), a_tr)
    P["B3_share_only"] = M.p_any(M.mu_from_weights(te, F_te, np.full(len(te), L), a_te, W3))
    ok_tr = a_tr >= 1.0
    hit_tr = (tr.y_td.to_numpy() > 0).astype(float)
    pr = M.pos_rate(tr[ok_tr], hit_tr[ok_tr])
    P["B1_trailing_rate"] = M.baseline_b1(te, pr)
    P["B2_pos_role_rate"] = M.baseline_b2(te, M.role_rates(tr[ok_tr], hit_tr[ok_tr]), pr)
    meta = te[["game_id", "season", "week", "team", "player_id", "position", "inj", "role", "opp_share_out", "n_present",
               "played"]].copy()
    meta["hit"] = (te.y_td.to_numpy() > 0).astype(float)
    meta["mu"] = mu
    meta["avail"] = (~te.inj.isin(["Out", "Doubtful"])).to_numpy()
    res["any"] = (meta.reset_index(drop=True), P)
    # team-level deviance for the four team models is computed by the caller (variant comparison)
    # ---------------- QB passing TD
    q = dd["qb"].merge(lamt, on=["game_id", "team"], how="left")
    qtr = q[q.season.isin(train_seasons)].reset_index(drop=True)
    qte = _cut(q[q.season == test_season], cut).reset_index(drop=True)
    Lp = float(tg.loc[tg.season.isin(train_seasons), "pass_td"].sum() / tg.loc[tg.season.isin(train_seasons), "off_td"].sum())
    qa_te = M.avail_weight(qte.inj, 0.1)
    ppass = (qte.T_pass_td + M.K_PASS * Lp) / (qte.T_off_td + M.K_PASS)
    muq = qa_te * qte.lam.to_numpy() * ppass.to_numpy() * qte.qb_share.to_numpy()
    rt = info["r_team"]
    qm = qte[["game_id", "season", "week", "team", "player_id", "inj"]].copy()
    qm["avail"] = (~qte.inj.isin(["Out", "Doubtful"])).to_numpy()
    out = {}
    for k, thr in ((1, 1), (2, 2)):
        h = (qte.y_ptd.to_numpy() >= thr).astype(float)
        base_tr = (qtr.y_ptd.to_numpy() >= thr).astype(float)
        lg = float(base_tr.mean())
        qpt = (qte.y_ptd.to_numpy() >= 0)  # placeholder to keep shapes
        # trailing rate: share of the QB's window games with k+ passing TDs is not stored; use the window mean TD/game
        rate = (qte.w_pass_td.to_numpy() + M.M_BASE * Lp * L) / (qte.n_present.to_numpy() + M.M_BASE)
        pm = M.p_any(muq, rt) if k == 1 else M.p_two_plus(muq, rt)
        pb1 = M.p_any(rate, rt) if k == 1 else M.p_two_plus(rate, rt)
        mq = qm.copy(); mq["hit"] = h
        out[f"pass{k}"] = (mq, {"cand": pm, "Q_trailing_rate": pb1, "Q_league_rate": np.full(len(qte), lg),
                                "Q_share_only": (M.p_any(qa_te * (L * Lp) * qte.qb_share.to_numpy(), rt) if k == 1 else
                                                 M.p_two_plus(qa_te * (L * Lp) * qte.qb_share.to_numpy(), rt))})
    res.update(out)
    return res


# ------------------------------------------------------------------ summaries
def _cat(parts):
    metas = [p[0] for p in parts]; models = parts[0][1].keys()
    meta = pd.concat(metas, ignore_index=True)
    P = {m: np.concatenate([p[1][m] for p in parts]) for m in models}
    return meta, P


def summarize(meta, P, models, best_base, mask=None, label=""):
    m = np.ones(len(meta), bool) if mask is None else np.asarray(mask)
    rows = []
    for k in models:
        rows.append({"model": k, "n": int(m.sum()), "games": int(meta.game_id[m].nunique()),
                     "mean_p": float(P[k][m].mean()), "hit": float(meta.hit.to_numpy()[m].mean()),
                     "brier": X.brier(P[k][m], meta.hit.to_numpy()[m]), "logloss": X.logloss(P[k][m], meta.hit.to_numpy()[m])})
    diffs = {}
    for b in ([best_base] if isinstance(best_base, str) else best_base):
        for met in ("brier", "logloss"):
            diffs[f"cand_minus_{b}_{met}"] = X.paired_diff(meta, P, "cand", b, mask=m, metric=met, n_boot=N_BOOT)
    return pd.DataFrame(rows), diffs


def calibration_by(meta, P, model, mask, nbins=10):
    t, ece = X.calibration_table(meta, P, model, nbins=nbins, mask=mask)
    return t, ece


def by_position(meta, P, mask, models):
    rows = []
    for pos in M.POS:
        m = mask & (meta.position.to_numpy() == pos)
        if m.sum() == 0:
            continue
        for k in models:
            rows.append({"position": pos, "model": k, "n": int(m.sum()), "mean_p": float(P[k][m].mean()),
                         "hit": float(meta.hit.to_numpy()[m].mean()),
                         "brier": X.brier(P[k][m], meta.hit.to_numpy()[m]),
                         "logloss": X.logloss(P[k][m], meta.hit.to_numpy()[m])})
    return pd.DataFrame(rows)


def cal_by_position(meta, P, mask, model="cand", edges=(0, 0.1, 0.2, 0.35, 0.5, 1.0001)):
    rows = []
    for pos in M.POS:
        for lo, hi in zip(edges[:-1], edges[1:]):
            m = mask & (meta.position.to_numpy() == pos) & (P[model] >= lo) & (P[model] < hi)
            if m.sum():
                rows.append({"position": pos, "bin": f"[{lo},{min(hi, 1):g})", "n": int(m.sum()),
                             "mean_p": float(P[model][m].mean()), "hit": float(meta.hit.to_numpy()[m].mean())})
    return pd.DataFrame(rows)


def team_variant_table(base, seasons, max_season):
    """Poisson deviance of the four team-TD models on the test seasons (walk-forward)."""
    rows = []
    for v in ("const", "trail", "mkt", "both"):
        dev = []; n = 0
        for s in seasons:
            tr = sorted(x for x in base[1].season.unique() if x < s)
            t, info = M.fit_team(base[1], tr, v)
            te = t[t.season == s]
            dev.append(M.poisson_deviance(te.off_td, te.lam) * len(te)); n += len(te)
        rows.append({"team_model": v, "team_games": n, "poisson_deviance": sum(dev) / n})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ stages
def _prepare(max_season):
    base = D.load_base(max_season=max_season)
    panel = D.MD.load_panel(D.RAW, max_season)
    inj = D.MD.load_injuries(D.RAW, max_season)
    return base, panel, inj


def _build(cache, W, c):
    base, panel, inj = cache
    return D.assemble(base[0], base[1], W, c, base[2], panel=panel, inj=inj)


def _run_cfg(dd, seasons, cfg, cut=None, tcache=None):
    parts = {"any": [], "pass1": [], "pass2": []}
    infos = []
    for s in seasons:
        r = predict_season(dd, s, cfg, cut=cut, team_cache=tcache)
        for k in parts:
            parts[k].append(r[k]); 
        infos.append(r["team_info"])
    return {k: _cat(v) for k, v in parts.items()}, infos


def stage_dev():
    seasons, max_s, _ = STAGES["dev"]
    cache = _prepare(max_s)
    builds = {(W, c): _build(cache, W, c) for W in GRID["W"] for c in GRID["c"]}
    rows = []
    tcaches = {k: {} for k in builds}
    for (W, c), team, rd, (rb, rr) in itertools.product(GRID["W"] if False else builds.keys(), GRID["team"], GRID["redist"], GRID["rr"]):
        cfg = M.Cfg(W, c, team, rd, rb, rr)
        res, _ = _run_cfg(builds[(W, c)], seasons, cfg, tcache=tcaches[(W, c)])
        meta, P = res["any"]
        m = meta.avail.to_numpy()
        row = {"cfg": cfg.key(), "W": W, "c": c, "team": team, "redist": rd, "r_base": rb, "r_role": rr, "n": int(m.sum())}
        for k in ["cand"] + BASES:
            row["brier_" + k] = X.brier(P[k][m], meta.hit.to_numpy()[m])
        rows.append(row)
    g = pd.DataFrame(rows).sort_values("brier_cand").reset_index(drop=True)
    OUT.mkdir(parents=True, exist_ok=True)
    g.to_csv(OUT / "dev_grid.csv", index=False)
    best = g.iloc[0]
    cfg = M.Cfg(int(best.W), float(best.c), best.team, int(best.redist), float(best.r_base), float(best.r_role))
    # best baseline from dev (fixed before validation): baselines do not depend on cfg except B3 (via W, c): use the
    # frozen candidate's own build
    res, infos = _run_cfg(builds[(cfg.W, cfg.c)], seasons, cfg, tcache={})
    meta, P = res["any"]; m = meta.avail.to_numpy()
    bb = min(BASES, key=lambda k: X.brier(P[k][m], meta.hit.to_numpy()[m]))
    tbl, diffs = summarize(meta, P, ["cand"] + BASES, bb, mask=m)
    # power: SE of paired Brier difference on dev scaled to target cluster counts
    se = diffs[f"cand_minus_{bb}_brier"]["se"]; G = diffs[f"cand_minus_{bb}_brier"]["clusters"]
    cnt = {s: _counts(cache, s) for s in (2023, 2024)}
    power = {"dev_se_brier_diff": se, "dev_clusters": G,
             **{f"games_{s}": cnt[s]["games"] for s in cnt},
             **{f"mdd_brier_{s}": float(X.mdd(X.power_from_pilot(se, G, max(cnt[s]["games"], 1)))) for s in cnt}}
    frozen = {"cfg": cfg.__dict__ | {"r_base": str(cfg.r_base), "r_role": str(cfg.r_role)}, "best_baseline": bb,
              "power": power, "n_configs_dev": len(g), "dev_best_brier": float(best.brier_cand)}
    (OUT / "frozen_candidate.json").write_text(json.dumps(frozen, indent=2))
    tbl.to_csv(OUT / "dev_summary.csv", index=False)
    team_variant_table(_pbase(cache), seasons, max_s).to_csv(OUT / "dev_team_models.csv", index=False)
    pt = {}
    for k in ("pass1", "pass2"):
        pm, PP = res[k]; mm = pm.avail.to_numpy()
        pt[k] = summarize(pm, PP, ["cand", "Q_trailing_rate", "Q_league_rate", "Q_share_only"], "Q_league_rate", mask=mm)[0]
        pt[k].to_csv(OUT / f"dev_{k}.csv", index=False)
    _log("dev", configs_scored=len(g), frozen=cfg.key(), best_baseline=bb, power=power)
    print(g.head(8).to_string()); print(tbl.to_string()); print(json.dumps(diffs, indent=1)); print(json.dumps(power, indent=1))


def _pbase(cache):
    return cache[0]


def _counts(cache, season):
    # label-free game count for a future season: games in its pbp-free schedule are not loaded in dev; use known
    # regular-season schedule size via the schedule file (pregame fields only)
    s = pd.read_csv(D.RAW / "schedules" / "schedules.csv", usecols=["season", "game_type"])
    return {"games": int(((s.season == season) & (s.game_type == "REG")).sum())}


def _cfg_from_frozen():
    fz = json.loads(FROZEN.read_text())
    c = fz["cfg"]
    return M.Cfg(int(c["W"]), float(c["c"]), c["team"], int(c["redist"]), float(c["r_base"]), float(c["r_role"])), fz


def stage_eval(stage):
    seasons, max_s, cut = STAGES[stage]
    if stage == "holdout" and _looks("holdout"):
        sys.exit("holdout was already scored once; the protocol allows one shot (see the look log)")
    cfg, fz = _cfg_from_frozen()
    cache = _prepare(max_s)
    dd = _build(cache, cfg.W, cfg.c)
    res, infos = _run_cfg(dd, seasons, cfg, cut=cut, tcache={})
    bb = fz["best_baseline"]
    OUT.mkdir(parents=True, exist_ok=True)
    meta, P = res["any"]; m = meta.avail.to_numpy()
    tbl, diffs = summarize(meta, P, ["cand"] + BASES, BASES, mask=m)
    allr, diffs_all = summarize(meta, P, ["cand"] + BASES, bb, mask=np.ones(len(meta), bool))
    cal, ece = calibration_by(meta, P, "cand", m)
    out = {"stage": stage, "cfg": cfg.key(), "best_baseline_dev": bb, "n_player_games_available": int(m.sum()),
           "n_player_games_all": int(len(meta)), "games": int(meta.game_id.nunique()), "diffs_available": diffs,
           "diffs_all_rows_vs_best_baseline": diffs_all, "ece_cand": ece,
           "ece_baselines": {k: calibration_by(meta, P, k, m)[1] for k in BASES}, "team_info": infos}
    tbl.to_csv(OUT / f"{stage}_summary.csv", index=False); allr.to_csv(OUT / f"{stage}_summary_all_rows.csv", index=False)
    cal.to_csv(OUT / f"{stage}_calibration.csv", index=False)
    by_position(meta, P, m, ["cand"] + BASES).to_csv(OUT / f"{stage}_by_position.csv", index=False)
    cal_by_position(meta, P, m).to_csv(OUT / f"{stage}_calibration_by_position.csv", index=False)
    if stage != "exposed":
        pass
    tm = team_variant_table(cache[0], seasons, max_s)
    tm.to_csv(OUT / f"{stage}_team_models.csv", index=False)
    for k in ("pass1", "pass2"):
        pm, PP = res[k]; mm = pm.avail.to_numpy()
        names = ["cand", "Q_trailing_rate", "Q_league_rate", "Q_share_only"]
        t, d = summarize(pm, PP, names, ["Q_trailing_rate", "Q_league_rate", "Q_share_only"], mask=mm)
        t.to_csv(OUT / f"{stage}_{k}.csv", index=False)
        cc, e = calibration_by(pm, PP, "cand", mm); cc.to_csv(OUT / f"{stage}_{k}_calibration.csv", index=False)
        out[k] = {"n": int(mm.sum()), "diffs": d, "ece_cand": e}
    (OUT / f"{stage}_result.json").write_text(json.dumps(out, indent=2, default=float))
    _log(stage, candidates_scored=1, baselines=len(BASES), cfg=cfg.key(), n=int(m.sum()))
    print(tbl.to_string()); print(allr.to_string()); print(cal.to_string()); print(tm.to_string())
    print(json.dumps({k: v for k, v in out.items() if k.startswith("diffs") or k in ("pass1", "pass2", "ece_cand")}, indent=1, default=float))
    for k in ("pass1", "pass2"):
        print(k, pd.read_csv(OUT / f"{stage}_{k}.csv").to_string())


def stage_counts():
    base, _, _ = (D.load_base(max_season=2022),) * 3
    pl, tg, _ = base
    print(tg.groupby("season").size().to_dict())


MARKET_FILES = sorted(ROOT.glob("review_re*/POSTGAME-1126.wagers.md"))  # recorded 11/26 screenshots


def stage_market():
    """Tiny illustration: anytime-TD prices recorded in the repo for 11/26 (no model probability is attached; the
    2026 week-12 pbp is not in the stage data, so no model number can be produced pregame-honestly here)."""
    txt = MARKET_FILES[0].read_text(encoding="utf-8") if MARKET_FILES else ""
    hits = [l.strip() for l in txt.splitlines() if "anytime TD" in l]
    print(json.dumps(hits, indent=1))


def main(argv=None):
    a = (argv or sys.argv[1:]) or ["dev"]
    {"dev": stage_dev, "validate": lambda: stage_eval("validate"), "holdout": lambda: stage_eval("holdout"),
     "exposed": lambda: stage_eval("exposed"), "market": stage_market, "counts": stage_counts}[a[0]]()


if __name__ == "__main__":
    main()
