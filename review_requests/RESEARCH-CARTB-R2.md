# RESEARCH-CARTB-R2 — user request (verbatim, 2026-11-30)

ChatGPT independently accessed the GitHub report and inspected the underlying research scripts. It identified additional methodological issues that need to be investigated:

1. propmodel.py assigns historical player roles using full-season workload totals. This introduces look-ahead bias. Replace this with strictly pregame, prior-only role classification and rerun marginal calibration, opponent adjustment validation, and joint probability validation.
2. price2.py randomly resamples player game logs before applying recency weights, destroying their chronological ordering. Investigate uncertainty estimation methods that preserve or explicitly model temporal workload changes. Compare the resulting Otton probability and uncertainty interval against the original.
3. stress.py labels a final winning margin of seven or more as TB_lead7. This is not an actual early-game lead. Use play-by-play data to model genuine in-game score states where available.
4. Opponent adjustment parameters were selected and evaluated on the same 2025 dataset. Implement nested walk-forward validation or another genuinely untouched holdout.
5. Compare the corrected model against simple baselines, including season averages, recency averages, market probabilities where available, and workload-based projections.
6. Investigate Cade Otton's recent decline in targets. Determine whether it reflects a sustainable role change, quarterback changes, teammate availability, game script, or random variation.

Treat this as a research correction, not an attempt to justify betting on Otton. Report whether each correction materially changes his estimated probability.

Require independent review of the corrected methodology and results. Keep everything on a research branch. Do not merge to main, spend API credits, change production parameters, or enable same-game parlays without authorization.

Document all remaining limitations and explicitly recommend no bet if the evidence remains insufficient.
