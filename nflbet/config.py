"""Configuration loading: config/default.toml, overridden by config/local.toml or $NFLBET_CONFIG."""
from __future__ import annotations

import copy
import logging
import os
import tomllib
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = ROOT / "config" / "default.toml"
LOCAL = ROOT / "config" / "local.toml"


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Minimal .env reader (KEY=VALUE lines). Never overrides variables already set."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def load_config(path: Optional[str] = None) -> Dict[str, Any]:
    load_dotenv()
    with open(DEFAULT, "rb") as f:
        cfg = tomllib.load(f)
    extra = path or os.environ.get("NFLBET_CONFIG") or (str(LOCAL) if LOCAL.exists() else None)
    if extra:
        with open(extra, "rb") as f:
            cfg = _merge(cfg, tomllib.load(f))
    for key in ("db_path", "raw_dir", "reports_dir"):
        p = Path(cfg["general"][key])
        cfg["general"][key] = str(p if p.is_absolute() else ROOT / p)
    return cfg


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
