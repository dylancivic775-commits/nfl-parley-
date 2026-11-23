"""Predictors scored by the framework. Each maps a dataset's rows to P(over) (NaN where not defined).

Roles
-----
baseline              naive hit rate; market no-vig consensus
production-model      the production prop model's raw probability
production-blend      (1 - w) * market + w * model with w = config decision.prop_model_weight (production)
research-challenger   the same blend at other weights. RESEARCH ONLY: never wired into production, and a good
                      score here on development data is a reason to pre-register a test, not a result.
"""
from __future__ import annotations

from typing import List

import numpy as np
import pandas as pd

CHALLENGER_WEIGHTS = (0.10, 0.25, 0.75)
MODEL_ID = "props-v1 raw (nflbet/models/props.py, production)"


def specs(cfg: dict, model_fingerprint: str = "unverified") -> List[dict]:
    """Predictor specs. Model-based specs carry the production champion's live fingerprint, so a change to the
    model, its code, config or fitted parameters makes them NEW variants in the registry."""
    w_prod = float(cfg["decision"]["prop_model_weight"])
    mid = {"model": MODEL_ID, "model_fingerprint": model_fingerprint}
    out = [{"name": "naive", "kind": "naive", "role": "baseline"},
           {"name": "market", "kind": "blend", "w": 0.0, "role": "baseline"},
           {"name": "model", "kind": "blend", "w": 1.0, "role": "production-model", **mid},
           {"name": f"blend_w{w_prod:.2f}", "kind": "blend", "w": w_prod, "role": "production-blend", **mid}]
    for w in CHALLENGER_WEIGHTS:
        if abs(w - w_prod) > 1e-9:
            out.append({"name": f"blend_w{w:.2f}", "kind": "blend", "w": w, "role": "research-challenger", **mid})
    return out


def predict(spec: dict, rows: pd.DataFrame) -> np.ndarray:
    if spec["kind"] == "column":
        return rows[spec["column"]].to_numpy(float)
    if spec["kind"] == "naive":
        return rows["p_naive"].to_numpy(float)
    if spec["kind"] == "blend":
        w = float(spec["w"])
        if w == 1.0:
            return rows["p_model"].to_numpy(float)
        return ((1 - w) * rows["p_market"] + w * rows["p_model"]).to_numpy(float)
    raise ValueError(f"unknown predictor kind {spec['kind']}")


def production_name(cfg: dict) -> str:
    return f"blend_w{float(cfg['decision']['prop_model_weight']):.2f}"
