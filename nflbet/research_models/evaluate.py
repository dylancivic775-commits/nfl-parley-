"""Walk-forward evaluation driver: fits every model on strictly earlier seasons, predicts the test seasons and
returns line-level probabilities plus interval coverage. Lines are fixed from the trailing-six mean."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import data as D
from . import models as M

LEVELS = {50: (0.25, 0.75), 80: (0.10, 0.90), 90: (0.05, 0.95)}


class Eval:
    def __init__(self):
        self.meta = []; self.P = {}; self.imeta = []; self.cover = {}; self.width = {}; self.info = []

    def finish(self):
        self.meta = pd.concat(self.meta, ignore_index=True)
        self.P = {m: np.concatenate(v) for m, v in self.P.items()}
        self.imeta = pd.concat(self.imeta, ignore_index=True)
        self.cover = {m: {l: np.concatenate(v) for l, v in d.items()} for m, d in self.cover.items()}
        self.width = {m: {l: np.concatenate(v) for l, v in d.items()} for m, d in self.width.items()}
        return self


def _test_rows(rows, season, week_cut):
    te = rows[rows.season == season]
    if week_cut is not None and season == 2026:
        te = te[te.week < week_cut]
    return te


def run(rows_by_market: dict, test_seasons, model_names=None, week_cut=None, min_train=400, verbose=False):
    """Pools/priors for each test season use only rows with season < test season."""
    ev = Eval()
    for market, rows in rows_by_market.items():
        for ts in test_seasons:
            tr = rows[rows.season < ts]; te = _test_rows(rows, ts, week_cut).reset_index(drop=True)
            if len(tr) < min_train or te.empty:
                continue
            fitted = []
            for mdl in M.baselines() + M.candidates():
                if model_names is not None and mdl.name not in model_names:
                    continue
                fitted.append(mdl.fit(tr))
            lines = M.tag_lines(te, D.KS, D.TAIL)
            tags = list(D.KS) + ["tail"]
            y = te.y.to_numpy()
            imeta = te[["game_id", "player_id", "season", "week", "new_starter", "inj"]].assign(market=market)
            ev.imeta.append(imeta)
            for tag in tags:
                X = lines[tag]
                hit = (y <= X) if tag == "tail" else (y >= X)
                ev.meta.append(te[["game_id", "player_id", "season", "week", "new_starter", "inj"]].assign(
                    market=market, k=tag, group=D.K_GROUP[tag], hit=hit.astype(float)))
            for mdl in fitted:
                pred = mdl.predict(te)
                for tag in tags:
                    X = lines[tag]
                    p = pred.cdf(X, tag) if tag == "tail" else pred.sf(X, tag)
                    ev.P.setdefault(mdl.name, []).append(np.clip(p, 0, 1))
                for lev, (ql, qh) in LEVELS.items():
                    lo, hi = pred.quant(ql), pred.quant(qh)
                    if lo is None:
                        continue
                    ev.cover.setdefault(mdl.name, {}).setdefault(lev, []).append(((y >= lo) & (y <= hi)).astype(float))
                    ev.width.setdefault(mdl.name, {}).setdefault(lev, []).append(hi - lo)
                info = {"market": market, "season": ts, "model": mdl.name, "n_train": len(tr), "n_test": len(te)}
                for a in ("k", "sigma2", "tau2", "n_comp", "n_exit", "pi", "pos"):
                    if hasattr(mdl, a):
                        info[a] = float(getattr(mdl, a)) if getattr(mdl, a) is not None else None
                ev.info.append(info)
    return ev.finish()
