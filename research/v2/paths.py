"""Repo-relative paths and import bootstrap for the v2 research package.

The package is imported as ``v2`` (``research/`` is put on sys.path) because a top-level ``research`` package would
shadow the legacy ``research.py`` module that production code imports."""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
RESEARCH_DIR = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
RAW = os.path.join(DATA, "raw")
RRAW = os.path.join(DATA, "research", "raw")
OUT = os.path.join(DATA, "research", "v2")
PLAYER_GAMES = os.path.join(OUT, "player_games.parquet")
RESULTS = os.path.join(HERE, "results")
SEASONS = list(range(2018, 2027))


def bootstrap():
    if RESEARCH_DIR not in sys.path:
        sys.path.insert(0, RESEARCH_DIR)


def data_present():
    return os.path.exists(os.path.join(RAW, "games.csv")) and os.path.isdir(RRAW)
