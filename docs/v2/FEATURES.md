# Stage 3 feature tests (scratchpad, coordinator) — research only
## Situational factors vs closing lines (games.csv 2011-2025 REG, n=3,919) — situational.py
No factor beyond the market among: bye/rest edges, divisional, primetime, Thursday, international, home dog, cold.
Signs flip between 2011-19 and 2020-25 -> REJECT as model adjustments; keep as report context only.
Candidates (12 tests, uncorrected; Holm would reject): home fav 7+ ATS +1.00 [+0.11,+1.94] (2011-19 +0.64, 2020-25 +1.60);
wind>=15 total -1.53 [-2.94,-0.14] (-1.50 / -1.59). Wind uses OBSERVED game wind (not pregame forecast) -> prospective test only.
## Player features on top of Stage 2 compound (beta fit on 2024, tested 2025/2026; game-clustered CIs) — playerfeat.py
Opponent defence (prior-only allowed vs position, log ratio, logit shift):
 passing 2025 -0.00096 [-0.00145,-0.00044]; 2026 -0.00004 n.s. | rec yds 2025 -0.00026 [-0.00043,-0.00006]; 2026 n.s.
 receptions 2025 -0.00050 [-0.00095,-0.00007]; 2026 n.s. | rushing 2025 n.s.; 2026 -0.00359 [-0.00721,+0.00032] n.s.
 -> small gains in 2025 only; adopt as OPTIONAL candidate (passing strongest), not demonstrated on 2026.
Wind>=15 (observed): passing 2025 -0.00112 sig; rec yds -0.00037 sig; rushing +0.00064 (worse); 2026 has no wind data.
 -> candidate for passing/receiving pending pregame forecast data (Open-Meteo blocked in this environment).
Not testable with available free data: CB/WR individual assignments (2026 participation missing), film, scheme labels.


## Provenance (V2-S5)
Scripts copied to `research/v2/stage3/` (`situational.py`, `playerfeat.py`) with repo-relative paths. They were NOT re-run in V2-S5 (the numbers above come from the Stage 3 scratch run). `playerfeat.py` reads a scratch Stage 2 event frame (`data/research/v2/s2_all.parquet`) that is not committed and is not produced by `validate_workload.py` under that name; reproducing it needs that frame rebuilt. Treat these figures as reported by the coordinator's scratch run, unverified by the independent reviewer.
