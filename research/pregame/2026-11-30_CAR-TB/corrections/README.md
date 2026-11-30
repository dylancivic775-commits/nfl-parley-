# CAR@TB corrections (research only)

Scripts behind `docs/pregame/2026-11-30_CAR-at-TB_corrections.md`. Paper research, no bets, no network, no API credits.
They import `tam.py` and `nfl_val.py` from the parent folder (`research/pregame/2026-11-30_CAR-TB/`) and read data via the
repo-root `data` symlink (`data/raw/`, `data/research/raw/pbp/`). Each script chdirs to this folder; generated
`pool2.parquet` and `nested.parquet` are written here and are git-ignored (not committed).

## Run order
1. `python build.py` -> `pool2.parquet` (prior-only roles and baselines)
2. `python nested.py` -> `nested.parquet` (nested walk-forward; ~5-8 min)
3. `python nested_report.py` (Brier tables, permutation test)
4. `python joint2.py` (joint validation; needs `pool2.parquet`)
5. `python otton_role.py`
6. `python persist.py`
7. `python otton_price.py` (needs `pool2.parquet` and `nested.parquet`)

Run with the repo venv, e.g. `sh scripts/run_py.sh research/pregame/2026-11-30_CAR-TB/corrections/build.py`.
