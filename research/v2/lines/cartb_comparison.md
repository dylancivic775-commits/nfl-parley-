
## Acceptance addendum: top-5 lists, comparison with earlier reports, status

**Nature of this test.** Section 32 acceptance on one game, pregame information only (2026 weeks <= 11). It is not an independent holdout: the owner prices were visible to the author, the Stage 2 constants were set on 2020-2025 data, and the engine's own validation found no improvement over the production champion. It demonstrates the pipeline, not an edge.

**Top-5 high-probability.** Ranking A (section D) lists five lines at 80-89% model probability. All five are classified high-probability but overpriced: the FanDuel break-even (85-94%) is above the model's conservative probability, so none has value. Probability is not a recommendation.

**Top-5 matchup-based.** Ranking D has only 2 rows: only two non-insufficient lines have a favorable prior-only opponent-allowed ratio (CAR's defence concedes 1.10x the league-average rushing yards, so TB rushers Gainwell and Irving are labelled favorable; TB's defence concedes 0.81x, so CAR's Hubbard is unfavorable). Neither is a research candidate (Gainwell 20+: the two models disagree by more than 0.08; Irving 40+: overpriced). Stage 3 found opponent-allowed gains only in 2025, so this is context. Fewer than five is reported rather than padded.

**Top-5 price-based research candidates.** Only 1 line qualifies: Tetairoa McMillan 5+ receptions (-114). It is tier "single-model": the compound engine says 56.1% (54.2% after the calibration margin) but the production champion says 48.6%, below the 53.3% break-even. A single-model, 1.7% conservative-EV line is weak evidence; the sensible reading is no bet. No line reaches the "strongest" tier (both models clear break-even after margins).

**Baker Mayfield (known issue).** All Mayfield lines (and all TB lines that depend on team pass volume: passing yards, receptions, receiving yards) are **insufficient information**. TB's team attempts, targets and the Mayfield projection include three games with backup Jalon Daniels as the main passer (weeks 4-6) (Mayfield also left early in weeks 7-8); 3 of 10 prior games had the announced starter under 60% of attempts. The Under 203.5 line looks like +22.7% EV in the raw columns; that number is an artefact of contaminated volume and must not be read as a finding. QB-conditioned team volume was not implemented or validated in this stage. TB rushing lines (Irving, Gainwell) do not use pass volume and are not flagged.

**Game markets.** Spread/ML/total are shown with the earlier analog model's probabilities (not re-run) and are insufficient information by rule; the model is 1.5-4 points from the market and has not beaten the market on main lines. Weather is unverified.

**Comparison with the earlier reports.**

| Item | Pregame report (REPORT-CARTB) | Corrections (research/car-tb-corrections) | V2 (this report) |
|---|---|---|---|
| Cade Otton Under 24.5 | 72.6% "price-gap" | 52.2% (below 53.1% break-even): no bet | compound 55.2% / champion 54.5%; conservative EV -0.7%; insufficient information (TB volume contaminated). Consistent with the corrections, not with the original 72.6% |
| Tetairoa McMillan 5+ rec | 58.5% (fails lower bound) | not re-estimated | compound 56.1% / champion 48.6%: single-model research candidate, weak |
| Waller Over 28.5 | 61.8% | not re-estimated | compound 49.1% / champion 48.7%: promotional value only |
| Coker Under 44.5 | 65.9% | not re-estimated | compound 53.7% / champion 56.4%: avoid (conservative EV negative) |
| Egbuka Under 38.5 | 61.0% | not re-estimated | 57.3% / 52.8%: insufficient information (contaminated TB volume) |
| Game lines | no bet (analog within 1.5-4 pts of market) | unchanged | same analog numbers reused; insufficient information |
| Same-game parlays | not approved | joint model not validated | remain disabled; no joint model here |
| Promotion | 25% boost = promotional value only | same | same: promo EV is shown separately in the boost-EV column; terms (max stake, min odds) unknown |

The V2 numbers are generally lower than the original report's price-gap numbers, which is what the corrections report also found once roles were assigned prior-only and a workload baseline was used. That agreement between two internally developed methods is not evidence of an edge versus the market.

**Final production eligibility.** NOT QUALIFIED. No line is production-qualified and none can be: no market-validated edge, no frozen V2 version, forward gate not met, production gates not run (section H). The best research candidate is weak (single-model) and no bet is recommended.

**Ledger.** All priced lines (including insufficient-information and avoid rows) were appended to the paper ledger before kickoff with a SHA-256 chain; snapshot `research/v2/ledger/2026-11-30_CAR-at-TB.jsonl` (verify: `sh scripts/run_py.sh research/v2/ledger.py verify research/v2/ledger/2026-11-30_CAR-at-TB.jsonl`). Settlement after the game is appended as new entries only.
