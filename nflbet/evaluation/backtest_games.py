"""Walk-forward evaluation of game markets (moneyline, spread, total).

Protocol (all choices are fixed before the test seasons are scored)
--------------------------------------------------------------------
1. Predictions: for every game day, the team model is refit using only results available before the
   first kickoff of that day (``as_of = first kickoff - 1h``). No random splits.
2. Hyperparameters (half-life, ridge lambda): grid-searched on ``tune_seasons`` only, by out-of-sample
   margin+total squared error.
3. For each evaluated season S: the margin/total residual SD comes from out-of-sample residuals of
   seasons S-4..S-1; key-number weights from closing lines of seasons < S; the market+model stack
   (logistic regression on the two logits) is fitted on seasons < S.
4. The no-vig method and the EV threshold are selected on ``validation_seasons`` only and frozen.
5. ``test_seasons`` are scored once with the frozen choices. The in-progress season is reported
   separately as a forward check.

What this is and is not
-----------------------
The only historical prices available are nflverse's closing consensus lines (no timestamps, no book).
Bets are therefore simulated AT THE CLOSE. That is a legitimate price to test against (a bettor can bet
near kickoff) but it is not FanDuel-specific and its executability, limits and exact timing are
unverified. Closing-line value cannot be measured: every simulated bet is at the close by construction.
"""
from __future__ import annotations

import json
import logging
from itertools import product
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

from .. import odds as O
from ..models import score_dist as SD
from ..models import team_strength as TS
from . import metrics as M

log = logging.getLogger(__name__)
NOVIG_METHODS = ["multiplicative", "additive", "power", "shin"]
MARKETS = ["moneyline", "spread", "total"]
REJECTED: List[tuple] = []  # malformed historical price pairs (negative or >15% overround)


# ------------------------------------------------------------------ predictions --

def predict_games(games: pd.DataFrame, seasons: List[int], half_life: float, lam: float,
                  use_rest: bool = True) -> pd.DataFrame:
    target = games[games["season"].isin(seasons)].copy()
    target["gameday_key"] = target["kickoff"].dt.tz_convert("America/New_York").dt.date
    out = []
    for day, grp in target.groupby("gameday_key", sort=True):
        as_of = grp["kickoff"].min() - pd.Timedelta(hours=1)
        try:
            m = TS.fit(games, as_of, half_life, lam, use_rest)
        except ValueError:
            continue
        for g in grp.itertuples():
            p = m.predict(g.home_team, g.away_team, g.neutral, 0.0 if pd.isna(g.rest_diff) else g.rest_diff)
            out.append({"game_id": g.game_id, "as_of": as_of, **{f"pred_{k}": v for k, v in p.items()}})
    pr = pd.DataFrame(out)
    return target.drop(columns=["gameday_key"]).merge(pr, on="game_id", how="inner")


def tune(games: pd.DataFrame, tune_seasons: List[int], grid=None) -> Dict:
    grid = grid or {"half_life": [150, 300, 600], "lam": [2.0, 6.0, 15.0]}
    rows = []
    for hl, lam in product(grid["half_life"], grid["lam"]):
        p = predict_games(games, tune_seasons, hl, lam)
        p = p[p["played"]]
        mse = float(((p["margin"] - p["pred_margin"]) ** 2).mean() + ((p["total_pts"] - p["pred_total"]) ** 2).mean())
        rows.append({"half_life": hl, "lam": lam, "mse_margin_plus_total": mse, "n": len(p)})
        log.info("tune hl=%s lam=%s mse=%.2f", hl, lam, mse)
    t = pd.DataFrame(rows).sort_values("mse_margin_plus_total")
    best = t.iloc[0]
    return {"half_life": float(best["half_life"]), "lam": float(best["lam"]), "grid": t.to_dict("records")}


# ------------------------------------------------------------- candidate table --

def _side_rows(g) -> List[dict]:
    """Closing prices for each side of each market. Side A = home/over, side B = away/under."""
    rows = []
    if not (pd.isna(g.home_moneyline) or pd.isna(g.away_moneyline)):
        rows.append(("moneyline", 0.0, g.home_moneyline, g.away_moneyline))
    if not (pd.isna(g.spread_line) or pd.isna(g.home_spread_odds) or pd.isna(g.away_spread_odds)):
        rows.append(("spread", -float(g.spread_line), g.home_spread_odds, g.away_spread_odds))
    if not (pd.isna(g.total_line) or pd.isna(g.over_odds) or pd.isna(g.under_odds)):
        rows.append(("total", float(g.total_line), g.over_odds, g.under_odds))
    out = []
    for market, point, pa, pb in rows:
        try:
            da, db = O.american_to_decimal(pa), O.american_to_decimal(pb)
        except O.OddsError:
            continue
        ovr = 1 / da + 1 / db - 1
        if not 0.0 < ovr < 0.15:  # arbitrage-free, sane margin; otherwise a data error
            REJECTED.append((g.game_id, market, round(ovr, 4)))
            continue
        out.append({"market": market, "point_a": point, "dec_a": da, "dec_b": db})
    return out


def _result_a(market: str, g, point_a: float) -> str:
    if market == "moneyline":
        return "push" if g.margin == 0 else ("win" if g.margin > 0 else "loss")
    if market == "spread":
        return O.grade_line(g.margin, point_a, "cover")
    return O.grade_line(g.total_pts, point_a, "over")


def build_candidates(pred: pd.DataFrame, kw_by_season: Dict[int, SD.KeyWeights],
                     sd_by_season: Dict[int, tuple]) -> pd.DataFrame:
    rows = []
    for g in pred[pred["played"]].itertuples():
        kw = kw_by_season.get(g.season)
        if kw is None:
            continue
        msd, tsd = sd_by_season[g.season]
        mp = SD.margin_pmf(g.pred_margin, msd, kw)
        tp = SD.total_pmf(g.pred_total, tsd, kw)
        # parameter uncertainty: shift means by +/- 1 posterior sd
        mp_hi = SD.margin_pmf(g.pred_margin + g.pred_margin_sd_param, msd, kw)
        mp_lo = SD.margin_pmf(g.pred_margin - g.pred_margin_sd_param, msd, kw)
        tp_hi = SD.total_pmf(g.pred_total + g.pred_total_sd_param, tsd, kw)
        tp_lo = SD.total_pmf(g.pred_total - g.pred_total_sd_param, tsd, kw)
        for c in _side_rows(g):
            mk, pt = c["market"], c["point_a"]
            out_a = "home" if mk != "total" else "over"
            pw, pp = SD.outcome_probs(mk, out_a, pt, mp, tp)
            pw_hi, pp_hi = SD.outcome_probs(mk, out_a, pt, mp_hi, tp_hi)
            pw_lo, pp_lo = SD.outcome_probs(mk, out_a, pt, mp_lo, tp_lo)
            cond = pw / (1 - pp)
            sd_cond = abs(pw_hi / (1 - pp_hi) - pw_lo / (1 - pp_lo)) / 2
            res = _result_a(mk, g, pt)
            row = {"game_id": g.game_id, "season": g.season, "week": g.week, "kickoff": g.kickoff,
                   "cluster": f"{g.season}-{g.week}", "market": mk, "point_a": pt,
                   "dec_a": c["dec_a"], "dec_b": c["dec_b"], "result_a": res,
                   "y": np.nan if res == "push" else float(res == "win"),
                   "model_cond": cond, "model_push": pp, "model_sd": sd_cond}
            for meth in NOVIG_METHODS:
                row[f"mkt_{meth}"] = O.novig([c["dec_a"], c["dec_b"]], meth)[0]
            rows.append(row)
    return pd.DataFrame(rows)


# ------------------------------------------------------------------- stacking --

def stack_features(df: pd.DataFrame, mkt_col: str) -> np.ndarray:
    return np.column_stack([np.ones(len(df)), M.logit(df[mkt_col]), M.logit(df["model_cond"])])


def fit_stack(train: pd.DataFrame, mkt_col: str) -> np.ndarray:
    t = train.dropna(subset=["y"])
    return M.fit_logistic(stack_features(t, mkt_col), t["y"].to_numpy(), l2=1.0)


def apply_stack(df: pd.DataFrame, coefs: Dict[str, np.ndarray], mkt_col: str) -> pd.DataFrame:
    df = df.copy()
    df["final_cond"] = np.nan
    df["final_sd"] = np.nan
    for mk, b in coefs.items():
        m = df["market"] == mk
        X = stack_features(df[m], mkt_col)
        pf = M.sigmoid(X @ b)
        pm = df.loc[m, "model_cond"].clip(1e-4, 1 - 1e-4)
        sd_logit = df.loc[m, "model_sd"] / (pm * (1 - pm))
        df.loc[m, "final_cond"] = pf
        df.loc[m, "final_sd"] = abs(b[2]) * sd_logit * pf * (1 - pf)
    return df


# ---------------------------------------------------------------------- bets --

def select_bets(df: pd.DataFrame, prob_col: str, sd_col: str, threshold: float, z: float,
                max_gap: float, mkt_col: str) -> pd.DataFrame:
    """At most one side per game-market: the side with the higher conservative EV, if it clears the
    threshold. Probability of push comes from the model pmf. Flat 1-unit stakes."""
    out = []
    for r in df.itertuples():
        pc = getattr(r, prob_col)
        sd = getattr(r, sd_col) if sd_col else 0.0
        pm = getattr(r, mkt_col)
        best = None
        for side, p_cond, dec, mkt in (("a", pc, r.dec_a, pm), ("b", 1 - pc, r.dec_b, 1 - pm)):
            if abs(p_cond - mkt) > max_gap:
                continue
            pp = r.model_push
            ev = O.expected_value(p_cond * (1 - pp), dec, pp)
            cons = max(p_cond - z * sd, 0.0)
            cev = O.expected_value(cons * (1 - pp), dec, pp)
            if cev >= threshold and (best is None or cev > best[2]):
                best = (side, ev, cev, dec, p_cond, mkt)
        if best is None:
            continue
        side, ev, cev, dec, p_cond, mkt = best
        res = r.result_a
        if side == "b" and res in ("win", "loss"):
            res = "loss" if res == "win" else "win"
        out.append({"game_id": r.game_id, "season": r.season, "week": r.week, "cluster": r.cluster,
                    "market": r.market, "side": side, "point_a": r.point_a, "dec": dec, "p": p_cond,
                    "p_mkt": mkt, "ev": ev, "cons_ev": cev, "result": res, "stake": 1.0,
                    "profit": O.settle(res, 1.0, dec)})
    return pd.DataFrame(out)


def odds_bucket(dec: float) -> str:
    a = O.decimal_to_american(dec)
    if a <= -200: return "<= -200"
    if a < -120: return "-200..-121"
    if a <= 120: return "-120..+120"
    if a <= 200: return "+121..+200"
    return "> +200"


def edge_bucket(ev: float) -> str:
    for lo, hi in ((0, .02), (.02, .04), (.04, .07), (.07, 1)):
        if lo <= ev < hi:
            return f"{lo:.0%}-{hi:.0%}"
    return "<0%"


def breakdown(bets: pd.DataFrame) -> Dict[str, list]:
    if bets.empty:
        return {}
    b = bets.copy()
    b["odds_bucket"] = b["dec"].map(odds_bucket)
    b["edge_bucket"] = b["ev"].map(edge_bucket)
    out = {}
    for col in ("season", "market", "odds_bucket", "edge_bucket"):
        rows = []
        for k, grp in b.groupby(col):
            rows.append({col: str(k), **M.bet_summary(grp)})
        out[col] = rows
    return out


def prob_scores(df: pd.DataFrame, cols: Dict[str, str]) -> Dict[str, dict]:
    d = df.dropna(subset=["y"])
    res = {}
    for mk in MARKETS:
        x = d[d["market"] == mk]
        if x.empty:
            continue
        r = {"n": int(len(x))}
        for name, c in cols.items():
            r[name] = {"brier": M.brier(x[c], x["y"]), "log_loss": M.log_loss(x[c], x["y"]),
                       "ece": M.ece(x[c], x["y"])}
        if "market" in cols and "stack" in cols:
            ll_s = -(x["y"] * np.log(x[cols["stack"]].clip(1e-6)) + (1 - x["y"]) * np.log((1 - x[cols["stack"]]).clip(1e-6)))
            ll_m = -(x["y"] * np.log(x[cols["market"]].clip(1e-6)) + (1 - x["y"]) * np.log((1 - x[cols["market"]]).clip(1e-6)))
            r["stack_minus_market_logloss"] = M.cluster_bootstrap_diff(ll_s, ll_m, x["cluster"], reps=1000)
        res[mk] = r
    return res


# ---------------------------------------------------------------------- driver --

def run(games: pd.DataFrame, cfg: dict, out_dir: str, quick: bool = False) -> dict:
    bt, dc = cfg["backtest"], cfg["decision"]
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    tune_s, val_s, test_s = bt["tune_seasons"], bt["validation_seasons"], bt["test_seasons"]
    fwd = bt.get("forward_season")

    log.info("tuning on %s", tune_s)
    if quick:
        hp = {"half_life": cfg["model"]["half_life_days"], "lam": cfg["model"]["ridge_lambda"], "grid": []}
    else:
        hp = tune(games, tune_s)
    first_pred = min(tune_s) - 4
    seasons = list(range(first_pred, (fwd or max(test_s)) + 1))
    pred = predict_games(games, seasons, hp["half_life"], hp["lam"])
    played = pred[pred["played"]]

    # per-season residual SD (OOS, previous 4 seasons) and key weights (closing lines, seasons < S)
    kw_by, sd_by = {}, {}
    hist = games[games["played"] & games["spread_line"].notna() & games["total_line"].notna()]
    for s in seasons:
        prev = played[(played["season"] < s) & (played["season"] >= s - 4)]
        if len(prev) < 200:
            continue
        msd = float(np.sqrt(((prev["margin"] - prev["pred_margin"]) ** 2).mean()))
        tsd = float(np.sqrt(((prev["total_pts"] - prev["pred_total"]) ** 2).mean()))
        h = hist[(hist["season"] < s) & (hist["season"] >= 2006)]
        kw = SD.fit_key_weights(h["margin"], h["spread_line"], h["total_pts"], h["total_line"])
        kw_by[s], sd_by[s] = kw, (msd, tsd)
    REJECTED.clear()
    cand = build_candidates(pred, kw_by, sd_by)

    eval_seasons = val_s + test_s + ([fwd] if fwd else [])
    # 1) choose no-vig method on validation (moneyline log loss, where methods differ most)
    vd = cand[cand["season"].isin(val_s) & (cand["market"] == "moneyline")].dropna(subset=["y"])
    novig_scores = {m: M.log_loss(vd[f"mkt_{m}"], vd["y"]) for m in NOVIG_METHODS}
    novig = min(novig_scores, key=novig_scores.get)
    mkt_col = f"mkt_{novig}"

    # 2) walk-forward stack per season (fit on all seasons < S that have candidates)
    stacked, coefs_by = [], {}
    for s in eval_seasons:
        train = cand[cand["season"] < s]
        coefs = {mk: fit_stack(train[train["market"] == mk], mkt_col) for mk in MARKETS}
        coefs_by[s] = {k: v.tolist() for k, v in coefs.items()}
        stacked.append(apply_stack(cand[cand["season"] == s], coefs, mkt_col))
    st = pd.concat(stacked, ignore_index=True)

    # 3) threshold on validation only
    z, gap = dc["z_conservative"], dc["max_model_market_gap"]
    val = st[st["season"].isin(val_s)]
    thr_rows = []
    for t in bt["ev_thresholds"]:
        b = select_bets(val, "final_cond", "final_sd", t, z, gap, mkt_col)
        thr_rows.append({"threshold": t, **M.bet_summary(b),
                         **M.cluster_bootstrap_roi(b, bt["bootstrap_reps"])})
    eligible = [r for r in thr_rows if r["bets"] >= bt["min_validation_bets"]]
    # Picking the best of several thresholds overstates its ROI (multiple testing). A threshold is only
    # "selected" (i.e. enables live recommendations) if, on validation, it is profitable AND the clustered
    # bootstrap puts P(ROI <= 0) below max_p_loss. Otherwise the verdict is "no bet".
    max_p = bt.get("max_validation_p_loss", 0.10)
    best = max(eligible, key=lambda r: r["roi"]) if eligible else None
    chosen = best["threshold"] if best and best["roi"] > 0 and best["p_roi_le_0"] < max_p else None
    # Test is still scored at the best validation threshold, labelled as such, so the evidence is visible.
    test_thr = chosen if chosen is not None else (best["threshold"] if best else max(bt["ev_thresholds"]))

    report = {"hyperparameters": hp, "novig_method": novig, "novig_validation_logloss": novig_scores,
              "threshold_selection_validation": thr_rows, "selected_threshold": chosen,
              "threshold_used_for_test": test_thr, "z_conservative": z, "max_model_market_gap": gap,
              "residual_sd_by_season": {str(k): v for k, v in sd_by.items()},
              "stack_coefs_by_season": {str(k): v for k, v in coefs_by.items()},
              "price_basis": "nflverse closing consensus lines (no timestamps, no book): bets simulated at the close",
              "rejected_price_pairs": list(REJECTED),
              "clv": "not measurable: all simulated bets are at the closing price"}

    cols = {"market": mkt_col, "model": "model_cond", "stack": "final_cond"}
    all_bets = []
    for label, seas in (("validation", val_s), ("test", test_s), ("forward", [fwd] if fwd else [])):
        d = st[st["season"].isin(seas)]
        if d.empty:
            continue
        stack_b = select_bets(d, "final_cond", "final_sd", test_thr, z, gap, mkt_col)
        raw_b = select_bets(d, "model_cond", "", test_thr, 0.0, 1.0, mkt_col)  # naive: raw model, no guards
        mkt_b = select_bets(d, mkt_col, "", 0.0, 0.0, 1.0, mkt_col)            # market baseline
        sec = {"seasons": seas, "games": int(d["game_id"].nunique()),
               "probability_scores": prob_scores(d, cols),
               "bets_stack": {**M.bet_summary(stack_b), **M.cluster_bootstrap_roi(stack_b, bt["bootstrap_reps"])},
               "bets_raw_model": {**M.bet_summary(raw_b), **M.cluster_bootstrap_roi(raw_b, bt["bootstrap_reps"])},
               "bets_market_baseline": M.bet_summary(mkt_b),
               "breakdown_stack": breakdown(stack_b),
               "all_thresholds_stack": [{"threshold": t, **M.bet_summary(
                   select_bets(d, "final_cond", "final_sd", t, z, gap, mkt_col))} for t in bt["ev_thresholds"]]}
        calib = {}
        dd = d.dropna(subset=["y"])
        for name, c in cols.items():
            calib[name] = M.calibration_table(dd[c], dd["y"]).to_dict("records")
        sec["calibration"] = calib
        report[label] = sec
        if not stack_b.empty:
            stack_b["period"] = label
            all_bets.append(stack_b)

    # live artifact: stack fitted on every completed season (for the in-progress season)
    last = max(s for s in cand["season"].unique() if s < (fwd or 9999))
    train = cand[cand["season"] <= last]
    live_coefs = {mk: fit_stack(train[train["market"] == mk], mkt_col).tolist() for mk in MARKETS}
    kw_live = kw_by.get(fwd) or kw_by[max(kw_by)]
    sd_live = sd_by.get(fwd) or sd_by[max(sd_by)]
    artifact = {"model_version": f"team-ridge-v1|hl={hp['half_life']:g}|lam={hp['lam']:g}|novig={novig}",
                "trained_through_season": int(last), "half_life": hp["half_life"], "lam": hp["lam"],
                "novig_method": novig, "stack_coefs": live_coefs, "margin_sd": sd_live[0],
                "total_sd": sd_live[1], "margin_w": kw_live.margin_w.tolist(),
                "total_w": kw_live.total_w.tolist(), "selected_threshold": chosen,
                "validated_edge": bool(chosen is not None and report.get("test", {}).get("bets_stack", {}).get("roi", -1) > 0
                                       and report["test"]["bets_stack"].get("roi_lo", -1) > 0)}
    with open(out / "game_backtest.json", "w") as f:
        json.dump(report, f, indent=2, default=float)
    with open(out / "model_artifact.json", "w") as f:
        json.dump(artifact, f, indent=2)
    if all_bets:
        pd.concat(all_bets).to_csv(out / "game_backtest_bets.csv", index=False)
    st.to_csv(out / "game_predictions.csv", index=False)
    return report
