# Pre-registration template

Every future model change must be pre-registered **before** its evaluation data exists or is looked at.

1. Save the filled-in JSON as `research/preregistrations/<id>.json`.
2. Validate it with `python -m nflbet.research prereg-check <file>`.
3. Commit it, with your approval, before the evaluation period starts. The commit time is the public proof of
   `frozen_at`.

`python -m nflbet.research prereg-template` prints a blank copy.

The holdout guard (`nflbet/research/prereg.py`, `holdout_allowed`; `evaluate.run`) refuses to score holdout data
unless **all** of these hold:
- the registration is valid (`prereg-check`);
- its `frozen_at` **and** the git commit that first added the file are both before the data's first game;
- the file is **unchanged** since that first commit. Any later edit, committed or not, is refused: a changed
  registration is a new registration.
- every registered variant has a predictor implementation (`nflbet/research/predictors.py`). A new model variant
  must be implemented **before** the freeze.
- the production champion's live fingerprint matches its frozen one.

A holdout run scores the reference predictors (naive, market, the production model and the production blend) plus
**exactly** the registered variants. Unregistered challengers are not scored.

## Fields (all required)

| Field | What to write | Rules enforced |
|---|---|---|
| `id` | `PR-YYYY-NNN` | |
| `title` | Short name | |
| `author` | Who | |
| `frozen_at` | UTC timestamp when the registration was fixed | Must be UTC; must be before `evaluation_period.start`; not in the future |
| `hypothesis` | One falsifiable sentence: what improves, where, why | |
| `change` | Exact code/config change (files, functions); what stays unchanged | |
| `variants` | List of `{name, spec}`. Normally **one** | Every scored predictor must be listed |
| `primary_metric` | `log_loss` (accuracy) or `clv_pp` (bet quality); `brier` allowed | **`roi` is refused** as primary |
| `secondary_metrics` | e.g. `brier`, `ece`, calibration slope, `clv_pp`, `roi` | |
| `baseline` | `market`, `naive` or `champion` | |
| `markets` | e.g. `["player_reception_yds"]` | |
| `evaluation_period` | `{start, end}` UTC | start < end |
| `dataset` | Which lines: e.g. "all real priced lines for games kicking off in the period, closes from history pulled after kickoff" | |
| `success_criteria` | e.g. "Δ log loss vs market: game-clustered 95% CI entirely < 0" | |
| `failure_criteria` | e.g. "CI entirely > 0, or point estimate > 0 at period end" | |
| `min_games` | Minimum independent games | Integer ≥ 50 |
| `min_lines` | Minimum lines | Integer ≥ 300 |
| `multiple_testing` | Variants in this registration; total registered to date (`registry-verify`); correction (e.g. Holm across concurrent challengers, or two independent periods) | |
| `leakage_controls` | Point-in-time inputs, lags, exclusions | |
| `decision_if_inconclusive` | e.g. "keep champion; one pre-declared extension of 4 weeks" | |

## Rules that apply to every registration

- **One variant per registration** unless the multiple-testing correction is stated. Every grid point is a variant.
- **No peeking.** Results within the period may be monitored only if the registration pre-declares the interim
  looks and an alpha-spending rule. Otherwise score once, at the end.
- **A failed variant is never re-scored** on the same period after a fix. The fix is a new registration on new data.
- **Accuracy and profit are separate claims.** Better log loss than the market does not prove profitable bets.
  ROI needs its own pre-registered selection rule and is too noisy to be primary at these sample sizes (≈ 4,300
  bets to detect +3%).
- **Development data** (pseudo-lines, week-10 real lines, the viewed prediction log) may motivate a registration.
  It is never the test.

## Example (filled in)

The example registers a variant (`props-v2-posterior`) that does not exist yet. Until its predictor is added to
`predictors.py`, before `frozen_at`, the holdout guard refuses it with "no predictor implementation".

```json
{
  "id": "PR-2026-001",
  "title": "Posterior-predictive uncertainty for receiving yards",
  "author": "...",
  "frozen_at": "2026-11-25T12:00:00Z",
  "hypothesis": "Integrating parameter uncertainty reduces the over-confidence of receiving-yards probabilities, lowering log loss vs the current model.",
  "change": "props.PropDist.sf integrates over Gamma/Beta posteriors of opportunity mean and efficiency (200 draws); nothing else changes.",
  "variants": [{"name": "props-v2-posterior", "spec": {"draws": 200}}],
  "primary_metric": "log_loss",
  "secondary_metrics": ["ece", "calibration_slope", "brier"],
  "baseline": "champion",
  "markets": ["player_reception_yds"],
  "evaluation_period": {"start": "2026-11-26T00:00:00Z", "end": "2027-01-05T00:00:00Z"},
  "dataset": "pseudo-lines for games in the period (pre-check) and all real closing lines for games in the period (test)",
  "success_criteria": "Real lines: Δ log loss vs champion with game-clustered 95% CI entirely < 0; ECE lower",
  "failure_criteria": "CI entirely > 0, or point estimate > 0 at period end",
  "min_games": 50,
  "min_lines": 300,
  "multiple_testing": "1 variant in this registration; 15 registered to date; no concurrent challengers on this market",
  "leakage_controls": "player history before kickoff only; parameters fitted on seasons < 2026; closes from history pulled after kickoff",
  "decision_if_inconclusive": "keep the champion; no extension"
}
```
