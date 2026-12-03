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

## Stage 5/7: market intelligence, ranking, report, paper ledger (research only)
Single daily command (no network, no paid pulls; prices come only from your CSV):

    sh scripts/run_py.sh research/v2/daily.py --game 2026_12_CAR_TB --lines research/v2/lines/2026-11-30_CAR-at-TB_fanduel.csv \
        --out docs/v2/acceptance/2026-11-30_CAR-at-TB_v2.md --promo boost=25,max_stake=,min_odds= --promo-available \
        [--injuries inj.csv] [--weather "text"] [--prefs '{"min_prob":0.7,"positions":["WR"]}'] \
        [--ledger data/research/v2/ledger.jsonl --snapshot research/v2/ledger/<name>.jsonl]
    sh scripts/run_py.sh research/v2/ledger.py verify <ledger.jsonl>

`--game` is the games.csv id; only rows before that game's week are used (pregame). The ledger refuses new predictions at/after kickoff.

Lines CSV columns (`#` comment lines allowed): `kind` (prop|game), `player`, `team`, `market` (receiving_yards|receptions|rushing_yards|passing_yards; game: moneyline|spread|total),
`side` (over|under; game: team or over/under), `line`, `line_type` (`alt` = ladder rung "X or more", side over, one-sided; `main` = O/U half-point line, give both sides to get a two-sided no-vig range),
`odds` (American), `timestamp` (UTC ISO), `sportsbook`, optional `status` (e.g. questionable), and for `kind=game` rows `p_model`,`p_source` (external model probability; V2 has no game-line model).
Presentation preferences (`--prefs`) filter the rankings only; probabilities and classifications never change.

Modules: `market.py` (odds math, no-vig, boost calculator, monotone alt curves), `ranking.py` (separate metrics, classification rules, rankings A-F), `report.py` (sections A-H), `ledger.py` (hash-chained append-only JSONL, kickoff lock, verify), `daily.py` (driver), `stage3/` (Stage 3 feature scripts, not re-run; see `docs/v2/FEATURES.md`).
The compound engine and the production champion are treated as peer models: no improvement over the champion is demonstrated (see `docs/v2/WORKLOAD.md`).

## /predict orchestrator (`predict.py`; research only)
`sh scripts/run_py.sh research/v2/predict.py resolve|run|review|refresh` resolves a game, refreshes FREE data, computes team metrics, an analog game model (N sampled scores), compound-engine and champion player projections with alt-line curves, optional ranking from a lines CSV, writes `docs/predictions/<date>_<AWAY>-at-<HOME>/` and records pregame predictions to the ledger; `review` settles them append-only. Skill: `.claude/skills/predict/SKILL.md`. Details and limits: `docs/predictions/README.md`. Tests: `research/v2/tests/test_predict.py`. No demonstrated improvement over the production champion; no market validation.
