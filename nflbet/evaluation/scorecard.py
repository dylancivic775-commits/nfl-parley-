"""Weekly scorecard: model vs market on EVERY priced prop line (main and alternate), not just the bot's picks.

For each closing consensus line (last pre-kickoff MoneyLine snapshot, two-sided no-vig fair price):
  * market probability   = consensus no-vig P(over)
  * model probability    = the unchanged prop model, using only games completed before kickoff
  * outcome              = nflverse stat; a player with no stat row but offensive snaps counts as 0;
                           a player who did not play is excluded (books void those props); pushes excluded
Scores: log loss and Brier for both, the difference (model - market) with a GAME-clustered bootstrap CI
(10k resamples), split by market, main/alternate, line size and the side the model leans.
Lower log loss is better; a model with real edge must beat the market here before its picks mean anything.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

from ..decision.engine import norm_name
from ..models import props as P
from ..paper import line_bucket
from . import metrics as M

PROP_MARKETS = {"player_reception_yds", "player_receptions", "player_rush_yds", "player_pass_yds", "player_pass_tds"}


def _ll(p, y):
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def build_lines(closes: pd.DataFrame, games: pd.DataFrame, stats: pd.DataFrame, snaps: pd.DataFrame | None) -> pd.DataFrame:
    over = closes[closes["market"].isin(PROP_MARKETS) & (closes["outcome"] == "Over") & closes["fair_prob"].notna()]
    if over.empty:
        return pd.DataFrame()
    seasons = sorted(stats["season"].unique())
    params = P.fit_params(stats, [s for s in seasons if s < max(seasons)] or seasons)
    st = stats.copy()
    st["nm"] = st["player_display_name"].map(norm_name)
    by_name = {k: g.sort_values("kickoff") for k, g in st.groupby("nm")}
    snap_idx = set()
    if snaps is not None and len(snaps):
        sn = snaps[snaps["offense_snaps"].fillna(0) > 0]
        snap_idx = set(zip(sn["player"].map(norm_name), sn["team"], sn["season"], sn["week"]))
    gidx = games.set_index("game_id")
    cache: Dict[tuple, object] = {}
    rows = []
    for r in over.itertuples():
        if r.game_id not in gidx.index:
            continue
        g = gidx.loc[r.game_id]
        hist = by_name.get(norm_name(r.player))
        if hist is None:
            continue
        hist = hist[hist["team"].isin([g.home_team, g.away_team])]
        if hist.empty:
            continue
        as_of = g.kickoff - pd.Timedelta(minutes=1)
        mk = P.ODDS_MARKET[r.market]
        key = (norm_name(r.player), mk, r.game_id)
        if key not in cache:
            h = P.history(hist, as_of)
            pos = hist.iloc[-1]["position"]
            dist = P.build(mk, h, pos, params) if len(h) >= 4 else None
            cache[key] = (dist, len(h), P.role_check(h, P.SPEC[mk][0]) if len(h) else None)
        dist, n_games, role = cache[key]
        if dist is None:
            continue
        pw, pp = dist.prob("over", float(r.point))
        p_model = pw / max(1 - pp, 1e-9)
        # outcome
        stat_col = P.SPEC[mk][1]
        y_row = hist[hist["game_id"] == r.game_id]
        team = hist.iloc[-1]["team"]
        if len(y_row):
            val = float(y_row.iloc[0][stat_col])
        elif (norm_name(r.player), team, g.season, g.week) in snap_idx:
            val = 0.0
        else:
            continue                               # did not play: void at the book
        if abs(val - float(r.point)) < 1e-9:
            continue                               # push
        rows.append({"game_id": r.game_id, "kickoff": g.kickoff, "market": r.market, "alternate": int(r.alternate),
                     "player": r.player, "point": float(r.point), "line": line_bucket(r.market, r.point),
                     "p_market": float(r.fair_prob), "p_model": float(p_model), "y": float(val > float(r.point)),
                     "actual": val, "books": r.book_count, "minutes_before_kickoff": r.minutes_before_kickoff,
                     "history_games": n_games, "role_flag": bool(role)})
    df = pd.DataFrame(rows)
    if len(df):
        df["lean"] = np.where(df["p_model"] > df["p_market"], "model leans over", "model leans under")
    return df


def _score(x: pd.DataFrame, reps: int) -> dict:
    llm, llk = _ll(x["p_model"], x["y"]), _ll(x["p_market"], x["y"])
    ci = M.cluster_bootstrap_diff(llm, llk, x["game_id"], reps=reps) if x["game_id"].nunique() > 1 else \
        {"mean": float((llm - llk).mean()), "lo": float("nan"), "hi": float("nan")}
    return {"lines": int(len(x)), "games": int(x["game_id"].nunique()), "players": int(x["player"].nunique()),
            "over_rate": float(x["y"].mean()), "mean_p_model": float(x["p_model"].mean()),
            "mean_p_market": float(x["p_market"].mean()),
            "ll_model": float(llm.mean()), "ll_market": float(llk.mean()),
            "brier_model": M.brier(x["p_model"], x["y"]), "brier_market": M.brier(x["p_market"], x["y"]),
            "diff": ci["mean"], "diff_lo": ci["lo"], "diff_hi": ci["hi"]}


def summarise(df: pd.DataFrame, reps: int = 10000) -> Dict[str, list]:
    out: Dict[str, list] = {}
    if df.empty:
        return out
    out["overall"] = [{"group": "all lines", **_score(df, reps)},
                      {"group": "main lines only", **_score(df[df.alternate == 0], reps)}]
    for name, cols in (("by_market", ["market"]), ("by_market_main_alt", ["market", "alternate"]),
                       ("by_market_line", ["market", "line"]), ("by_market_lean", ["market", "lean"])):
        rows = []
        for k, x in df.groupby(cols):
            k = k if isinstance(k, tuple) else (k,)
            if len(x) < 10:
                continue
            rows.append({"group": " / ".join(str(v) for v in k), **_score(x, reps)})
        out[name] = rows
    cal = []
    d = df.copy()
    d["bucket"] = pd.cut(d["p_model"], [0, .2, .3, .4, .45, .5, .55, .6, .7, .8, 1])
    for (mk, b), x in d.groupby(["market", "bucket"], observed=True):
        cal.append({"market": mk, "model_p": str(b), "lines": int(len(x)), "mean_model": float(x.p_model.mean()),
                    "mean_market": float(x.p_market.mean()), "hit_rate": float(x.y.mean())})
    out["calibration"] = cal
    return out


def to_markdown(summary: Dict[str, list], title: str) -> str:
    L = [f"# {title}", "",
         "Model vs market (consensus no-vig close) log loss on every priced prop line. Lower is better. "
         "`diff` = model - market; CI is a 95% game-clustered bootstrap. **A negative diff with the CI below 0 "
         "would mean the model beats the market.**", ""]
    def table(rows):
        L.append("| group | lines | games | over rate | mean P model / market | LL model | LL market | diff [95% CI] | Brier model / market |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for r in rows:
            L.append(f"| {r['group']} | {r['lines']} | {r['games']} | {r['over_rate']:.3f} | {r['mean_p_model']:.3f} / "
                     f"{r['mean_p_market']:.3f} | {r['ll_model']:.4f} | {r['ll_market']:.4f} | {r['diff']:+.4f} "
                     f"[{r['diff_lo']:+.4f}, {r['diff_hi']:+.4f}] | {r['brier_model']:.4f} / {r['brier_market']:.4f} |")
        L.append("")
    for key, name in (("overall", "Overall"), ("by_market", "By market"), ("by_market_main_alt", "Main (0) vs alternate (1) lines"),
                      ("by_market_line", "By line size"), ("by_market_lean", "By the side the model leans")):
        if summary.get(key):
            L.append(f"## {name}")
            table(summary[key])
    if summary.get("calibration"):
        L += ["## Calibration (model P(over) bucket vs actual over rate)", "",
              "| market | model P bucket | lines | mean model | mean market | actual |", "|---|---|---|---|---|---|"]
        for c in summary["calibration"]:
            L.append(f"| {c['market']} | {c['model_p']} | {c['lines']} | {c['mean_model']:.3f} | {c['mean_market']:.3f} | {c['hit_rate']:.3f} |")
    return "\n".join(L) + "\n"


def run(store, games: pd.DataFrame, stats: pd.DataFrame, snaps, out_dir: str, label: str, reps: int = 10000) -> dict:
    closes = store.df("SELECT * FROM closing_lines")
    df = build_lines(closes, games, stats, snaps)
    summary = summarise(df, reps)
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / f"scorecard_lines_{label}.csv", index=False)
    (out / f"scorecard_{label}.json").write_text(json.dumps(summary, indent=2, default=float))
    md = to_markdown(summary, f"Prop scorecard - {label}")
    (out / f"scorecard_{label}.md").write_text(md)
    return {"lines": len(df), "summary": summary, "markdown": md}
