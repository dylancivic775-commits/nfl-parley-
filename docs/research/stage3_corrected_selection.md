# STAGE3-FIX: corrected Stage 3 selection (research only, exploratory)

Research only. No production file, config, gate, frozen version or existing prediction record changed. Nothing here is a
validated edge, pick, or profit claim (no historical prop prices are owned). Label: "opinion, no proven edge".
Numbers are from `docs/research/stage3_results/corrected_selection.json`, written by `python -m nflbet.research_models.corrected`
(look log `stage3_corrected_look_log.jsonl`). The procedure was pre-registered and committed (`e88f06f`) before this scoring:
`evaluation_protocol.md`, section "Stage 3 correction".

**Original findings are preserved unchanged:** [stage3_statistical_foundations.md](stage3_statistical_foundations.md) and
`stage3_results/{tune,validate,holdout,exposed,power,...}.json`. This document supplements them; it does not replace them.

## 1. The flaw
The stage-3 rule advanced candidates that passed R1-R5 and froze the one with the lowest validation dBrier. Four passed
(a4, b, c, e), but their dBrier values were measured on different row sets: c on its flagged subset (176 player-games, 1,056 lines,
-0.00820), the other three on all lines (a4 -0.00192, b -0.00193, e -0.00179). A small subset where only the method differs, evaluated alone, produces a larger
per-row difference than the same effect averaged over all rows, with a far wider CI and winner's-curse bias (c was the maximum of four on 176 games).
The tie-break therefore compared incompatible metrics and froze c; c then failed 2024 (all lines +0.00005, flagged +0.00066, not demonstrated),
and the three better all-line candidates received no 2024 evaluation. That 2024 look is now spent for this family, so it cannot be a clean holdout for a4, b or e.
Effect on the c result: c on all rows is a small gain (below), not the largest.

## 2. Exposure status (no untouched historical holdout)
2018-2022 development; 2023 validation, **exposed** (the per-candidate 2023 numbers had already been read in stage 3, so this re-scoring is not blind);
2024 exposed (c scored); 2025-26 weeks 1-11 exposed (all nine scored, descriptive). Everything below is **exposed / exploratory**.
Confirmatory evidence can only be prospective (2026 week 12 on).

## 3. Exploratory comparison (identical rows)
Models: the nine frozen stage-3 candidates, not retuned; fit on strictly earlier seasons (2018-2022 for 2023). Row set: 2,860 player-games
(QB 498 / WR-TE / RB), 272 games, 14,300 ladder lines (k = 0.5, 0.8, 1.0, 1.3, 1.6), the same lines for all ten models (checked in code). The near-zero tail event is
excluded from the primary ladder and reported under low-outcome calibration. Development consistency (2020-22 walk-forward): 8,857 player-games, 799 games.
Primary metric: paired mean Brier vs M1 (game-cluster z-test, 95% game-cluster bootstrap CI); Holm across nine candidates. M1 ladder Brier 0.19804, log loss 0.58052, ECE 0.0099.

| Candidate | dBrier 2023 [95% boot CI] | p | Holm p | dLogLoss | dev dBrier 2020-22 | ECE (M1 0.0099) | cov 50/80/90 (M1 .505/.802/.924) | Selected |
|---|---|---|---|---|---|---|---|---|
| a1 EB-MoM market | +0.00056 [-0.00132, +0.00234] | 0.58 | 1.00 | -0.00032 | +0.00065 | 0.0188 | .514/.799/.927 | no (S1,S3) |
| a2 EB-MoM tier | +0.00071 [-0.00205, +0.00318] | 0.62 | 1.00 | +0.00154 | +0.00122 | 0.0202 | .530/.808/.928 | no (S1,S2,S3) |
| a3 EB-MSE market | -0.00059 [-0.00201, +0.00077] | 0.44 | 1.00 | -0.00280 | -0.00078 | 0.0161 | .516/.802/.924 | no (S1) |
| **a4 EB-MSE tier** | **-0.00236 [-0.00398, -0.00091]** | 0.0044 | **0.035** | -0.00648 | -0.00192 | 0.0059 | .513/.809/.925 | **yes** |
| b workload x efficiency | -0.00231 [-0.00448, -0.00024] | 0.035 | 0.21 | -0.00485 | -0.00082 | 0.0085 | .522/.818/.931 | no (S1: Holm) |
| c new-starter pool (all rows) | -0.00062 [-0.00109, -0.00013] | 0.011 | 0.075 | -0.00151 | -0.00025 | 0.0083 | .507/.804/.925 | no (S1: Holm) |
| d1 exit mixture | +0.00003 [-0.00004, +0.00010] | 0.35 | 1.00 | +0.00005 | +0.00001 | 0.0117 | .507/.803/.925 | no |
| d2 exit mixture + injury | +0.00005 [-0.00004, +0.00014] | 0.27 | 1.00 | +0.00009 | +0.00006 | 0.0117 | .507/.805/.925 | no |
| **e quantile regression** | **-0.00197 [-0.00293, -0.00107]** | 0.0001 | **0.0012** | -0.00653 | -0.00190 | 0.0123 | .523/.804/.886 | **yes** |

**Selection (exploratory):** a4 and e pass S1-S3; ranked by identical-row dBrier a4 (-0.00236) then e (-0.00197); both carried forward (limit 2). The two are not distinguishable from each other here (their CIs overlap almost entirely);
the order is not evidence that a4 is better than e. b and c are directionally negative but do not survive Holm over nine. By market (dBrier): a4 QB -0.00293, WR/TE -0.00232, RB -0.00207;
e QB -0.00445, WR/TE -0.00133, RB -0.00172; b QB -0.00131, WR/TE -0.00326, RB -0.00090.
Caveats: a4's ECE is better than M1's but e's (0.0123) is worse and e's 90% interval under-covers (0.886); a4 was designed after development exposure (grid on training squared error), the 2023 data were read before (so this is not blind), and the p-values are cluster-robust normal approximations.
With these data a gain of about 0.002-0.003 is the smallest that could be resolved; the point estimates for a4 and e sit around that size.

## 4. Predictive distributions and low-outcome calibration (secondary, reported, not ranked)
Coverage is in the table above (all markets). Low-outcome calibration, 2023, M1 predicted/observed: low-k lines 0.6405 / 0.6481; near-zero tail event (y <= 0.2 mu, all markets) 0.1058 / 0.1000.

| Candidate | low-k lines dBrier (se) | near-zero tail dBrier (se) | tail mean p (obs 0.1000) |
|---|---|---|---|
| a1 | +0.00312 (0.00094) | +0.00139 (0.00017) | 0.1098 |
| a3 | +0.00176 (0.00072) | +0.00098 (0.00013) | 0.1083 |
| a4 | -0.00095 (0.00083) | +0.00028 (0.00015) | 0.1058 |
| b | -0.00183 (0.00116) | -0.00001 (0.00026) | 0.1094 |
| c | -0.00040 (0.00017) | +0.00006 (0.00003) | 0.1061 |
| d1 | +0.00008 (0.00006) | +0.00003 (0.00003) | 0.1076 |
| e | -0.00068 (0.00017) | -0.00088 (0.00038) | 0.1005 |

The MoM shrinkage (a1/a2) and a3 worsen the low lines and the tail (the stage-3 finding reproduces on the identical rows). a4 is not clearly worse on low lines and slightly worse on the tail event; e improves both. The QB-specific
underestimation of near-zero games (stage 3, section 2.4) is not re-tested here; the all-market tail rate is nearly calibrated for M1 in this window.

## 5. Subgroups (separate; not used in selection)
New-starter flagged rows (123 games, 880 ladder lines in 2023; stage-3's 176 player-games): dBrier vs M1 c -0.01004 (se 0.00388), e -0.00441 (0.00260), a4 -0.00416 (0.00378), a3 -0.00435 (0.00421), b +0.00135 (0.00476), d1 +0.00057 (0.00013).
c's gain is concentrated in this subset (by construction) and is small on all rows (-0.00062); after the 2024 failure of this subset effect (stage 3) it stays not demonstrated.
Low-outcome games (167 games, 1,430 ladder lines of player-games with y <= 0.2 mu; defined by the outcome, so descriptive only and biased against every model that predicts the mean well): d1 -0.00152 (0.00011), d2 -0.00165 (0.00017) are better,
e +0.00989 (0.00098), a4 +0.01545 (0.00277), b +0.00745 (0.00360), a1 +0.03693 (0.00323) are worse. Early-exit mixtures help exactly where outcomes collapse and cost almost nothing elsewhere (all-rows dBrier +0.00003), so they remain a plausible
risk-calibration tool; they were not selected because the pre-registered primary metric shows no overall benefit.
These subgroup numbers must not be read as a selection result.

## 6. Exposed numbers (descriptive, existing, no new look)
Copied from `stage3_results/exposed.json` / the stage-3 doc (all lines incl. the tail event, 435 games, 2025-26 weeks 1-11, previously scored): a4 -0.00089 [-0.00181, +0.00001], e -0.00170 [-0.00235, -0.00104], b -0.00030 [-0.00160, +0.00092], c -0.00018.
2024 (existing, c only): c +0.00005 all lines. a4, b, e were never scored on 2024 and no 2024 or 2025-26 evaluation was run for this document (guard in `corrected.py`; tested).
The exposed figures are consistent in sign with 2023 for a4 and e but are not part of selection; a4's exposed CI touches 0.

## 7. Confirmatory work (prospective only)
`prospective_plan.md` Addendum A adds **C3 = a4 minus M1** (same rows, ladders and look rules as C1; e is C1). a4 is logged going forward as research-only records with a new fingerprint (`nflbet/research_prospective/a4_addendum.py`,
called from the `predict` command); existing records and the M1/e fingerprints are unchanged. Required sample for C3: 827 games (single look) / 1,174 games (final look, alpha 0.0125), roughly 84 weeks, so C3 will be underpowered for several seasons.
Week 12 (2026) records already logged contain no a4 record. Verdict now: **a4 and e are selected hypotheses, exploratory only; no model improvement is demonstrated; nothing is promoted.**

## 8. Limitations
- Accuracy against lines built from each player's own trailing mean, not market lines; no profit claim. Gains over a league-rate constant (M0b equals M1 to 5 decimals).
- 2023 was already read: selection here is not blind and its tie-break order between a4 and e carries no evidence. Nine candidates; Holm controls the family-wise rate only for those nine on this one window.
- Cluster p-values are normal approximations on 272 games; the bootstrap CIs and p-values broadly agree but were not reconciled further.
- Tail / low-outcome subgroup tables are outcome-defined and descriptive. Weather and QB-specific exit prediction remain untested (stage 3).
- Primary ladder excludes the near-zero tail event (pre-registered), so these primary figures differ slightly from stage 3's all-lines numbers (a4 -0.00236 here vs -0.00192; e -0.00197 vs -0.00179) because they use a different line set; the comparison among candidates is on the shared set here.
- a4_addendum was exercised against real local data in a temporary store (test); the live predictions file was not appended to in this task, so no a4 prospective record exists yet.
