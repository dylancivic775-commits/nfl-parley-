# SIM-FIX: correcting the Stage 5 drive-level simulator (research only)

**Status: research-only. The corrected simulator (SIM-V2-exit-latent-ot) still FAILS the pre-registered realism gates on the
2023 dev check (11 gates), and on the exposed 2024 and 2025-26 sets. It stays unusable for probabilities and parlay pricing.**
No model improvement is claimed (not demonstrated). Production code, config, frozen versions and gates were not touched.
Versions: SIM-V1 (`engine.py`, `run.py`, `stage5_results/`, failed baseline, unchanged) and SIM-V2 (`engine_v2.py`, `exits.py`,
`run_v2.py`, `rootcause.py`; results in `sim_correction_results/`; look log `sim_correction_look_log.jsonl`).
Exposure: 2023/2024 had already been scored by SIM-V1 and 2025-26 is exposed. Development data = 2018-2022 only (root cause,
exit estimation, ablations on 2022 with fit 2018-21). 2023 = one-shot dev check with frozen parameters. 2024 and 2025-26 wk1-11
are exposed and descriptive. Confirmation is prospective only (`prospective_plan.md` addendum, games from 2026-11-27).

## 1. Root-cause analysis (done before any change; dev data 2018-2022; `sim_correction_results/rootcause_pbp.json`, `dev.json`)
| candidate cause | evidence | verdict |
|---|---|---|
| Starters play every snap, no exit/backup | Pregame-identified QB1 (earlier 8 games, announced Out/Doubtful removed) produced only 80.8% of his team's passing yards (1295 games, 2590 team-games); 17.6% did not play at all, 18.6% had <=20% of team yards; implied overprediction if QB1 plays all snaps +23.7% (observed 15-20%). RB1/WR1: involvement 45.9%/21.6% of team vs trailing share 51.1%/24.6%; zero-involvement 15.0%/7.5%. Rates of detectable exits: QB 23.5%, RB1 27.3%, WR1 12.5%. | MAIN CAUSE of QB and RB overprediction |
| Pass-yard pools exclude sacks / double count | pbp: pass yards with receiver id = with passer id = total (644,721 yds, sacks carry 0 passing yards); sack rate 6.5% of pass plays. On 2022 (v1 mechanics, no OT) team pass yards actual/sim = 1.013, rush 0.943, plays 0.991. | NOT a cause: team yards are consistent; QB = sum of receivers is exact. Rush yards ~6% over (minor, left) |
| Efficiency normalisation | share-weighted mean forced to 1, so QB sum equals team yards (team-level check above). | NOT a cause |
| Market-implied points deterministic, no game-level variance | Residual variance of team points vs sim mean 77.3 < within-game sim variance 84.5 (2022, 271 games); the sim already over-disperses. Corr(simulated single-draw margin, spread) = 0.40 vs actual 0.385; the Stage-5 "0.97" correlates the per-game simulated MEAN margin with the spread, which is not comparable to a realised margin. SD(margin - spread) sim 13.1 vs 11.4 (2022). | NOT supported as a variance gap. The 0.97 vs 0.5 contrast was a metric artefact. Shared (total) shocks are positive (resid cov 12.1 vs sim -1.1) but the net variance is already too high |
| No overtime | 5.6% of 2018-22 games go to OT, 0.5% tie. v1 excluded them. | Real gap, now simulated (undershoots: sim OT rate 3.4-3.9% vs 4.8-7.4% actual) |
| No down and distance | Not quantified and not implemented (out of the 40-turn budget). | NOT DONE, documented limitation. Likely contributes to the PUNT/FG drive-rate misfit |
| Safeties scored 0 | safety = 0.25% of drives, mapped to class TO with no points. | small accounting gap, not fixed (documented) |

## 2. Mechanisms added (all estimated from historical pbp; no free multipliers)
1. **Early exit / backup substitution** (`exits.py`). Slots QB1, RB1, WR1 (pregame starters as the input builder defines them).
   An exit is detected when the starter has no involvement for the rest of the game although the team had at least M relevant
   plays left, M from (1-s)^M <= 0.02 (rotation alone cannot plausibly explain the gap); DNP = exit at time 0. Rate and the
   empirical exit-time distribution come from the fit seasons only. After an exit the starter's weight is removed and the
   remaining weights renormalise (backup/other share); QB yards are credited to the backup. The rule is conservative for
   low-share starters, so rates are lower bounds. Announced Out/Doubtful players are removed first (no double count).
2. **Exposure adjustment** (amendment): top receiver/rusher volume rescaled to the per-active-game trailing rate, because
   trailing shares otherwise embed the same missed games (double count).
3. **Latent team-strength noise** (implemented, tested, estimated 0): method of moments on dev residuals; extra variance is
   negative on 2022, so the SD is 0 and the simulator runs without it.
4. **Overtime**: modified sudden death, 10 minutes, same drive sampler, ties possible.
5. **Accounting**: team pass yards = QB1 + backup = sum of receivers (asserted in tests).
6. **Down and distance: NOT done.**

## 3. Dev ablation on 2022 (fit 2018-21, 271 games, 100 sims; ratio = actual mean / sim mean)
| config | QB ratio | RB ratio | WR ratio | QB near-zero tail act/sim | RB tail | WR tail | sim OT rate |
|---|---|---|---|---|---|---|---|
| v1-equivalent | 0.835 | 0.863 | 1.000 | 0.197 / 0.000 | 0.178 / 0.094 | 0.178 / 0.245 | 0 |
| + exits | 1.029 | 1.087 | 1.092 | 0.197 / 0.171 | 0.178 / 0.257 | 0.178 / 0.299 | 0 |
| + exits + exposure | 1.030 | 1.026 | 1.046 | 0.197 / 0.173 | 0.178 / 0.241 | 0.178 / 0.287 | 0 |
| OT only | 0.832 | 0.859 | 0.999 | | | | 0.036 (actual 0.074) |
| all (V2) | 1.025 | 1.021 | 1.040 | 0.197 / 0.171 | 0.178 / 0.238 | 0.178 / 0.282 | 0.034 |
Exits explain the QB and RB mean bias and the missing QB near-zero tail. The tails for RB and WR are now OVER-simulated: the
Dirichlet share concentration (5, chosen in Stage 5 while the QB bias was uncorrected) is too noisy; it was not re-tuned.

## 4. Scoring against the pre-registered criteria (`evaluation_protocol.md`, Stage 5b)
Summary (100 sims/game): bias (actual minus sim), PIT 80% coverage, KS D.
| | 2023 dev check (271) | 2024 exposed (270) | 2025-26 exposed (435) |
|---|---|---|---|
| realism_pass | **False** | **False** | **False** |
| team points bias / cov80 / PIT-D | -0.36 / 0.780 / 0.040 | 0.07 / 0.796 / 0.026 | -0.11 / 0.794 / 0.025 |
| margin bias / cov80 / PIT-D | 1.10 / 0.760 / 0.068 | 0.34 / 0.800 / 0.054 | 0.02 / 0.814 / 0.027 |
| plays bias / cov80 / PIT-D | 0.14 / 0.849 / 0.065 | -1.66 / 0.863 / 0.119 | -3.05 / 0.789 / 0.174 |
| SD(margin-spread) sim vs actual | 12.7 vs 13.1 | 12.8 vs 12.6 | 12.8 vs 12.1 |
| single-draw corr(margin, spread) sim vs actual | 0.393 vs 0.426 | 0.392 vs 0.499 (fail) | 0.422 vs 0.501 |
| OT rate sim vs actual | 0.038 vs 0.048 | 0.039 vs 0.059 | 0.036 vs 0.060 (fail) |
| QB1 yds ratio / cov80 / tail sim vs act | 1.051 / 0.736 / 0.181 vs 0.184 | 0.980 / 0.739 / 0.184 vs 0.231 | 1.016 / 0.765 / 0.183 vs 0.186 |
| RB1 ratio / cov80 / tail sim vs act | 0.974 / 0.865 / 0.228 vs 0.158 | 0.994 / 0.839 / 0.226 vs 0.196 | 1.000 / 0.859 / 0.227 vs 0.154 |
| WR1 ratio / cov80 / tail sim vs act | 1.119 / 0.874 / 0.288 vs 0.146 | 1.043 / 0.882 / 0.283 vs 0.159 | 1.026 / 0.889 / 0.284 vs 0.164 |
Stage-5 SIM-V1 on 2023 for comparison: QB ratio 0.85, tail 0.000 vs 0.181; RB ratio 0.82; margin corr stat 0.97 (metric artefact).
Failed gates 2023: drive_PUNT, QB pit80, RB pit80, RB tail0.2, RB low0.5, WR mean, WR pit80, WR PIT-KS D, WR tail0.2, WR
low0.5, WR pooled KS D. 2024: plays pit80/KS, margin-spread corr, drive FG/PUNT, QB pit80/tail/low, WR pit80/KS/tail/low/ksD.
2025-26: plays bias/KS, overtime, drive FG/PUNT, RB pit80/tail/low/ksD, WR pit80/KS/tail/low/ksD. Full lists in the JSON.

**Reading.** Corrected: QB and RB mean bias (0.85 -> 1.05 and 0.82 -> 0.97 on 2023) and the missing QB near-zero tail; team
points, total and margin distributions were already acceptable and remain so. Still failing: WR1/RB1 low-output tails and PIT
coverage (share allocation too noisy), QB1 PIT 80% coverage 0.74-0.77 (under-dispersed: no within-game form/injury variation),
PUNT/FG drive rates (no down and distance, not fixed), plays-per-game drift in 2024-26 (pace trend), overtime frequency
under-simulated, WR mean +12% in 2023 (WR1 hit by exits plus share dilution). Pass rate by score-difference gates were not
re-scored (unchanged v1 component). The simulator remains **not fit for probability estimation**.

## 5. Limitations, unverified claims and what is left
* Down and distance, safeties and penalties are not modelled. Share concentration not re-tuned. Exit detection is
  conservative and applied to three slots only (no TE/WR2/RB2 exits; no effect of a QB change on team performance).
* The latent mechanism is estimated at 0 on dev data; its non-zero path is tested synthetically only.
* 2023 was scored once with frozen parameters, but 2023/2024 outcomes were seen by SIM-V1 in Stage 5 and the exposure note
  applies; no claim is made from these years beyond description.
* Tests: `tests/test_research_sim_v2.py` (exit mechanics, clock, OT rules, accounting, no constant yard multipliers via AST scan,
  leakage, isolation, seeds, latent widening).
