# CAR @ TB (MNF 2026-11-30) pregame research scripts

Research only. Paper analysis; no bets placed, nothing validated as an edge, no production code, config, gates or
frozen versions touched. Report: `docs/pregame/2026-11-30_CAR-at-TB_pregame.md`. Progress log: `LOG.md`.

Inputs: local `data/raw/` (games.csv, stats_player_week_*.csv, pbp_2026.csv.gz). No network or odds calls.
Scripts chdir to this folder; data paths are computed from `__file__` relative to the repo root.
Run from the repo root, e.g. `sh scripts/run_py.sh research/pregame/2026-11-30_CAR-TB/price2.py`.

Dependencies (copied from an earlier TAM experiment): `tam.py`, `nfl_val.py`, `nfl_tam.py`. `propmodel.py` is the shared prop model.

Run order:
1. `team.py` team-level play-by-play context.
2. `validate_props.py` walk-forward prop validation (writes `prop_validation.parquet`, ~5-10 min, not committed).
3. `oppadj.py` opponent-adjusted variant (writes `opp_ratios.parquet`, not committed).
4. `jointval.py` joint/correlation validation (supports keeping same-game parlays off).
5. `price.py` prices game and props -> `props_priced.csv`, `game.json`.
6. `price2.py` opponent-adjusted pricing + bootstrap -> `props_priced_oppadj.csv`.
7. `stress.py` scenario stress -> `stress.csv`.
8. `implied.py` implied-probability helper.

Committed CSV/JSON are the outputs behind the report; bootstrap columns can differ slightly on re-run.
