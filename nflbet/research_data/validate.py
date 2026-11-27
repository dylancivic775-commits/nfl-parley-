"""Schema validation and natural-key deduplication."""
from __future__ import annotations

from typing import Dict, Tuple

import pandas as pd
from pandas.api import types as pt

from .manifest import Dataset


def validate_schema(df: pd.DataFrame, ds: Dataset, season=None) -> Dict:
    """Return {missing_columns, bad_dtypes, ok}. kind: str|num|any. 'num' accepts numeric dtype or strings that
    fully parse as numbers (csv gz readers sometimes yield object)."""
    required = ds.required_for(season)
    missing = [c for c in required if c not in df.columns]
    bad = {}
    for c, kind in required.items():
        if c in missing or kind == "any":
            continue
        s = df[c]
        if kind == "num":
            if not pt.is_numeric_dtype(s):
                conv = pd.to_numeric(s.dropna(), errors="coerce")
                if conv.isna().any():
                    bad[c] = f"expected numeric, got {s.dtype}"
        elif kind == "str":
            if pt.is_numeric_dtype(s) and not s.isna().all():
                bad[c] = f"expected string, got {s.dtype}"
    return {"missing_columns": missing, "bad_dtypes": bad, "ok": not missing and not bad}


def dedup(df: pd.DataFrame, key: Tuple[str, ...]) -> Tuple[pd.DataFrame, Dict]:
    """Drop duplicate natural keys (keep first). Rows with a null key part are kept and counted, never merged.
    Report: {key, rows_in, rows_out, duplicate_rows, null_key_rows, key_available}."""
    key = tuple(key)
    rep = {"key": list(key), "rows_in": int(len(df)), "key_available": all(k in df.columns for k in key)}
    if not key or not rep["key_available"]:
        rep.update(rows_out=rep["rows_in"], duplicate_rows=0, null_key_rows=0)
        return df, rep
    nullmask = df[list(key)].isna().any(axis=1)
    keyed, nulls = df[~nullmask], df[nullmask]
    dupmask = keyed.duplicated(subset=list(key), keep="first")
    out = pd.concat([keyed[~dupmask], nulls]).sort_index()
    rep.update(rows_out=int(len(out)), duplicate_rows=int(dupmask.sum()), null_key_rows=int(nullmask.sum()))
    return out, rep


def missingness(df: pd.DataFrame, fields) -> Dict[str, float]:
    return {f: (float(df[f].isna().mean()) if f in df.columns else None) for f in fields}
