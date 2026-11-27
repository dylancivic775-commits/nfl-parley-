# Prospective evaluation plan (PROSPECTIVE-1) - pre-registered

Status: written and committed BEFORE any outcome record exists (`research/prospective/outcomes.jsonl` does not exist at
the time of this commit; the commit hash of this file is the registration). Research only. Paper analysis only. Nothing
here validates a model, a pick or a wager. Production r7 is untouched and frozen.

## 1. What is recorded
`python -m nflbet.research_prospective predict --season S --week W` writes, for games whose kickoff is strictly after the
run time, hash-chained records to `research/prospective/predictions.jsonl` (append-only, one record per prediction;
each has `created_at` UTC, model id and version (sha256 of the source files plus parameters), config, inputs summary,
outputs, `prev_hash`, `hash`) and a per-run manifest in `research/prospective/manifests/` (git commit, first/last
hash and index, data-freshness snapshot with file mtimes and sha256, latest completed week, injury-report timestamp
availability, free-download results). `verify` recomputes the chain and checks every manifest; editing, deleting,
inserting or reordering any earlier line fails it. `settle` appends separate `outcomes.jsonl` records that cite
prediction hashes and never touches predictions. Writes refuse any game with kickoff <= `created_at`.

Records: `stat_dist` (QB pass yds, WR/TE rec yds, RB rush yds; quantiles 5/10/25/50/75/90/95 and P(y >= t) on the fixed
ladders below, from M1 and stage-3 "e" side by side), `td_anytime` (rush+rec anytime TD, research_td with its baselines B1,
B2, B3), `qb_pass_td` (1+ and 2+ pass TDs, research_td and its baselines). Status on every record: "research-only, not a
production selection"; label "opinion, no proven edge". Players Out or Doubtful on the latest report are `blocked`
(outputs null) and are excluded from every evaluation below.

Pre-declared ladders (absolute yards, fixed, never tuned): QB pass 150/175/200/225/250/275/300; WR/TE rec
20/30/40/50/60/70/80/100; RB rush 20/30/40/50/60/80/100. Player eligibility is the stage-3 floors (trailing-six mean
yards and volume), so the rows are the same population stage 3 scored.

Market snapshot: only the free pregame `spread_line` / `total_line` from the nflverse schedules file, with source and
retrieval time. No odds API, no MoneyLine, no player-prop prices (none are free), so no price/edge comparison exists
and none is claimed. r7's own prospective rows in `picks/predictions.csv` accrue only when the owner authorises a
rundown (MoneyLine credits); this package never triggers one.

## 2. Unit of analysis and row rules
* Primary record per key (kind, market, player, game, model) is the LATEST pre-kickoff record; the earliest record is a
  pre-declared sensitivity. Records created at/after kickoff cannot exist (refused).
* Both models in a comparison must be scored on the identical rows and lines (the corrected comparable metric: same
  lines, same rows). A row with a null output or a blocked player is dropped from both.
* A player with no stat row in a completed game (DNP) counts as y = 0 for stat markets only if the team-week is published
  in the stats file; the DNP count is reported separately and the analysis is repeated without DNP rows.
* Settlement only when the game is complete in the free data; unsettled rows are reported as missing, never imputed.
* Clusters = games (all lines of a game are one cluster).

## 3. Metrics (all computed by an evaluation script that must be committed before the first look)
1. Brier score and log loss (probabilities clipped to [1e-6, 1-1e-6]) of the threshold events {y >= t}.
2. Calibration: ten-bin reliability table, ECE, and calibration intercept/slope (logistic recalibration) per model.
3. Quantile coverage: empirical coverage of the central 50% (q25-q75), 80% (q10-q90) and 90% (q05-q95) intervals against
   nominal, with exact binomial intervals (cluster-adjusted by game bootstrap) and mean interval width.
4. TD: Brier, log loss and calibration of anytime-TD and QB pass-TD 1+/2+ probabilities.

## 4. Comparisons (pre-registered; no others are confirmatory)
* C1 (primary, stats): stage-3 "e" minus M1, paired per-line Brier difference, all ladder lines, all three markets, same
  rows. Secondary: log loss, per-market, per-ladder-group, coverage. Prior (historical, not prospective) estimate was
  about -0.0017 Brier; this is a hypothesis to test, not a result.
* C2 (primary, TD): research_td minus B3_share_only (the pre-registered best dev baseline), anytime TD, Brier. B2, B1 and
  the QB-pass-TD baselines are secondary. The TD model uses the schedule spread/total (team implied points) as a market
  input; no player-level market-aware price baseline is available for free, so none is compared.
Multiplicity: C1 and C2 are the only confirmatory tests; each is tested at the per-look alpha below. Everything else is
descriptive and labelled exploratory.

## 5. Sample size (power calculation)
Method: normal approximation, game-clustered paired Brier difference, two-sided, 80% power, minimum detectable
difference delta = 0.002 Brier. Variance from the historical results JSON: per-game SD = SE x sqrt(clusters):
e vs M1 from `docs/research/stage3_results/{validate,exposed,tune}.json` (`diffs.e_quantile_reg.all.dBrier_se`, games
272/435/799) -> max per-game SD 0.006909; TD vs B3 from `docs/research/stage4_results/validate_result.json`
(`cand_minus_B3_share_only_brier` se 0.000775, 272 clusters) -> 0.012787. A pre-declared inflation factor 1.5 covers
the different ladder/line structure. Code: `nflbet/research_prospective/power.py` (re-run to reproduce).

| Comparison | games, single look, alpha 0.05 | games at final look, alpha 0.0125 (4 looks) |
|---|---|---|
| C1 e vs M1, delta 0.002 | 211 | 300 |
| C2 TD vs B3, delta 0.002 | 722 | 1026 |
| (reference) C1 at delta 0.0025 | 135 | 192 |
| (reference) C2 at delta 0.0025 | 462 | 657 |

"Games" = settled games that contribute at least one eligible row to the comparison. A 2026 week has at most ~16
games and weeks 12-18 hold roughly 100 games, so C1 reaches its final look only in the 2027 season and C2 needs about
four seasons at this delta; C2 is expected to stay descriptive (underpowered) for a long time. That is stated now, not
discovered later. Weeks needed at ~14 eligible games/week: C1 ~22 weeks, C2 ~73 weeks.

## 6. Evaluation schedule and error control
* No look at any outcome before the first scheduled look. Nothing is peeked at (including via `settle` output counts of
  hits) beyond the settled-game count.
* C1: four looks at cumulative eligible settled games 75, 150, 225, 300. C2: four looks at 250, 500, 750, 1026.
* Fixed-look Bonferroni correction: alpha = 0.05 / 4 = 0.0125 two-sided per look (conservative; total type-I <= 0.05).
  Confidence intervals are the matching 98.75% game-cluster bootstrap intervals (2000 resamples, fixed seed).
* A difference is reported as "supported" only if the interval excludes 0 in the predicted direction at a scheduled
  look AND the look is at or after the first look. A not-supported result at the final look is reported as "not
  demonstrated". An interim "supported" result is still labelled interim; no claim of a model improvement before the
  final look, and never a claim of a betting edge (no market prices are involved).
* Every look is appended to `docs/research/prospective_look_log.jsonl` (date, rows, games, result) before being
  discussed. Unscheduled looks are forbidden; any made is logged and the comparison is flagged as exposed.
* Models, ladders, floors, configs are frozen by the `model_version` fingerprints in the records. A code or parameter
  change creates a new version; versions are analysed separately and never pooled, and a new version restarts the look
  schedule for its own comparison. Nothing is tuned on outcomes in this dataset.

## 7. Data-quality rules
Missing injury report for the target week, stale player-stats (latest completed week behind the schedule) or failed
refresh are recorded in the manifest freshness snapshot. Predictions are still made with whatever is available only if the
snapshot says so; analyses are repeated excluding runs whose snapshot shows stale data.

## 8. Individual wagers are not evidence
Individual winning or losing wagers, hits or misses, short streaks and single-week results are not evidence of model
superiority or inferiority. Only the pre-registered paired comparisons above, at their scheduled looks, count, and even then
they bear on probability accuracy, not on profitability.

## Addendum A (STAGE3-FIX): corrected-procedure selection becomes confirmatory comparison C3
Appended without editing any text above. Registered by the commit of this addendum, before any outcome exists for the added model.
The corrected exploratory selection (`evaluation_protocol.md`, "Stage 3 correction"; numbers in
`stage3_corrected_selection.md`, `stage3_results/corrected_selection.json`) selected two candidates on the identical-row,
Holm-corrected, 2023 (exposed / exploratory) comparison: **e_quantile_reg** (already C1) and **a4_eb_mse_tier** (EB-MSE tier shrinkage).
* C1 is unchanged (e minus M1). The corrected selection supplies no new confirmatory claim for e; it is re-labelled "selected, exploratory", still to be confirmed prospectively.
* **C3 (new, primary, stats): a4 minus M1**, paired per-line Brier difference, same rows, same ladders, same metrics, clusters, bootstrap and
  look rules as C1 (sections 2, 3, 6). a4 is logged by `python -m nflbet.research_prospective predict` as separate hash-chained `stat_dist` records
  (`model_id` a4_eb_mse_tier, module `a4_addendum.py`) with its own fingerprint; `core.py` is untouched so the M1 / e fingerprints and every existing
  prediction record are unchanged (tested). Pairing with M1 uses the latest pre-kickoff record per key (section 2). Week-12 2026 predictions made before this addendum
  contain no a4 record, so a4 is evaluated from the first week it is logged; weeks without a4 are dropped from C3 (a4 and M1 must be on identical rows).
* Power and sample size, by the section 5 method (normal approximation, game-clustered paired Brier difference, delta 0.002, 80% power, inflation 1.5, alpha 0.0125 at the
  final look of 4): per-game SD = max(0.006909 (e vs M1, section 5), a4's own corrected 2023 SD 0.013680 = SE 0.000829 x sqrt(272)) = 0.013680 -> **827 games at a single look (alpha 0.05), 1,174 games at the final look (alpha 0.0125)**;
  looks at cumulative eligible settled games 295, 590, 880, 1174 (about a quarter of the final each). At ~14 eligible games per week that is roughly 84 weeks, i.e. several seasons: C3 is expected to be
  underpowered for years; it stays descriptive until a scheduled look supports it. With delta 0.0025: 529 / 752 games. Alpha per look stays 0.0125 (one added confirmatory comparison; C1 and C2 are tested separately as before, so the confirmatory family is now C1, C2, C3).
* Disclosure: on the corrected ladder-only 2023 basis e's per-game SD is 0.008526, above the 0.006909 bound used for C1 in section 5; C1's required games would be about 1.5 times larger (about 455 at the final look) on that basis.
  C1's pre-registered schedule is left unchanged; the discrepancy is noted, not retrofitted.
* Nothing selected is promoted; no betting edge or profit is implied (no prices involved). "not demonstrated" is the default until a scheduled look supports a candidate.
## Addendum (TD-BASELINES): prospective comparison of the TD model against market-aware baselines
Added after the sections above, which are unchanged. Historical 2023/2024/2025-26 TD comparisons are exploratory and
exposed (`docs/research/evaluation_protocol.md`, TD-BASELINES). The confirmatory test is prospective: for `td_anytime`
records the same pregame inputs also define the baselines MB1, MB2, MB3 (market-implied team TD expectation x position
league share, x trailing raw TD share, x trailing all-field carry/target share) as defined in the protocol entry.
They would be logged as additional model entries next to the stage-4 model under their own frozen version fingerprint
(a code change creates a new version; no existing version is altered by this addendum, which only registers intent). At
the scheduled looks the paired Brier and log-loss differences (game-cluster CI) of the stage-4 model minus the
best market-aware baseline are the pre-registered question, with the same decision language as the protocol entry. No
price-based claim is possible until anytime-TD prices are recorded alongside predictions.
## Addendum (SIM-FIX): prospective realism check of the corrected simulator SIM-V2-exit-latent-ot
Status: research-only. The simulator is NOT used for probabilities or parlay pricing; this check measures realism, never
edge. 2023 (dev check) and 2024 and 2025-26 wk 1-11 (exposed) results are descriptive only (`sim_correction.md`).
* **Window.** Regular-season games from 2026-11-27 onward (week 13 of 2026 forward), settled games only, scored once per
  look. Parameters are frozen at the version fingerprint of SIM-V2 as committed with this addendum (fit 2018-2022); any
  change is a new version analysed separately and never pooled.
* **Procedure.** Pregame inputs only (earlier games, last pregame injury report, schedule spread/total as published before
  kickoff); 100 simulated games per real game; actuals taken only after settlement. Overtime games are included.
* **Criteria.** Exactly the Stage 5b criteria in `evaluation_protocol.md` (team/total/margin/plays PIT coverage and KS,
  margin-vs-spread SD and single-draw correlation, overtime rate, extremes, drive outcomes, QB1/RB1/WR1 marginals including
  the near-zero and early-exit shares). Gate rule unchanged (CI excludes reference AND effect exceeds tolerance).
* **Looks.** Cumulative settled games 100 and 200 (about weeks 13-18 of 2026 give ~90; the second look therefore falls in the
  2027 season); alpha 0.05/2 per look (Bonferroni); each look appended to `sim_correction_look_log.jsonl` before it is
  discussed; no unscheduled looks. Player marginals need far more games (about 430-500 player-games per marginal for +-4 pp
  coverage precision), so they stay descriptive until roughly one full season (~270 games) has accrued.
* **Interpretation.** "Realism gates passed" requires every gate to pass at the final look AND the 2023 dev check; one failure
  means "not fit for probability estimation". Passing realism would still not show a predictive edge: part (b)
  (calibration / joint probabilities vs the stage-3/4 baselines) would be a separate pre-registered step.
