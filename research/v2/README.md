# research/v2 (Stage 1 foundation; research only)

Nothing here touches `nflbet/`, config, gates or `nflbet/frozen_versions.json`. Outputs go to `data/research/v2/` (git-ignored) and the small
files in `research/v2/results/`.

Import note: a top-level `research` package would shadow the legacy `research.py` that production code imports, so there is no
`research/__init__.py`. The package is imported as `v2` with `research/` on `sys.path` (done by `build.py` and `tests/conftest.py`).

## One command

    sh scripts/run_py.sh research/v2/build.py            # dataset + quality checks (exit 1 on failure) + baselines, ~1 min
    sh scripts/run_py.sh research/v2/build.py --skip-baselines
    sh scripts/run_py.sh research/v2/coverage.py         # regenerate docs/v2/DATA_COVERAGE.md
    sh scripts/run_py.sh -m pytest -q -p no:cacheprovider research/v2/tests

Needs the local `data/` (symlink or folder) with `data/raw` and `data/research/raw`; no network, no paid calls.

## Modules
- `dataset.py`: corrected player-game table (season-aware team aliases, status played_with_stats / played_zero_stats / did_not_play / unknown, evidence columns, injury join, team volume, pbp target cross-check columns).
- `quality.py`: checks used by `build.py` and `tests/test_quality.py`.
- `features.py`: prior-only cumulative workload, pregame role rank, baselines (season, rec84, rec70, last3, workload), `build_pool`.
- `baselines.py` + `tam.py`: nested walk-forward comparison (test 2024/2025/2026, pool = earlier seasons), Brier, log loss, calibration, game- and player-clustered 95% CIs. Results in `results/baselines.json` and `results/baselines.md`.
- `coverage.py`: coverage document generator.

Docs: `docs/v2/AUDIT.md`, `docs/v2/DATA_COVERAGE.md`.

## Evaluation caveat (baselines)
Outcomes are conditional on the player having played. That matches FanDuel prop settlement, where props on a player who does not play are void, so it is the correct target for prop pricing. However, role rank is computed among players who played that week (a same-week availability look-ahead in pool construction), so this is not a fully pregame-available evaluation. did_not_play rows are never scored (void). `results/baselines.md` includes a sensitivity with roles assigned from the full team-week roster.
