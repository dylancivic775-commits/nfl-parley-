# Improvement log

> **PAUSED 2026-11-17.** The user ended the autonomous improvement loop and switched the project to an on-demand
> betting rundown for fun (see `RUNDOWN.md`). Every scheduled task is cancelled and every workflow is manual-only.
> Nothing below runs. The log and past results stay here for reference. The code for the research
> (`scripts/prop_research.py`, `scripts/cycles/`, zero-fill history, per-pick model versions) is NOT on main;
> it stays on branch `claude/nfl-betting-research-8irjtn` (draft PR #15, not merged).

Every improvement cycle starts by reading this file, not from memory. Experiments cost 0 MoneyLine credits.

## Evaluation rules added 2026-11-19 (after review)
- **Holdout discipline.** A model or calibration may only be judged on data created after it was frozen and
  versioned. If anything is changed after looking at those results, the changed version needs new, untouched data.
- **"3 weekends" is not automatically enough.** Lines from the same game or player are dependent, so evidence is
  judged on game-clustered intervals and the number of games, not the number of lines.
- **Accuracy and profit are separate claims.** Better log loss than the market does not prove profitable bets;
  returns of the actual selection rule at the posted prices need their own prospective evidence.
- **Taylor O51.5 (2026-11-19):** raw model EV +3.48% at −113; after the experimental E-005 rescale, −1.49%. The
  rescale is unvalidated, so the conclusion is **no verified edge**, not a proven negative EV.
- Prospective tracking now runs through `picks/predictions.csv` and `nflbet evaluate` (see `RUNDOWN.md`). After a
  second review (PR #19):
  - versions are fingerprint-bound to the model and decision code, config, artifacts and fitted parameters
    (`nflbet/frozen_versions.json`, frozen 2026-11-19 19:37 UTC);
  - re-renders are idempotent, and the first clean decision is kept;
  - only odds polled after the freeze and no more than 45 minutes old count as evidence;
  - the engine's stale/data/injury/role blockers block qualification;
  - analyst agreement needs the same numerical line.
  The earlier seed rows are kept separately and are not evidence.

## Rules
- **Metric:** log loss against the market's no-vig consensus price, with a 95% game-clustered bootstrap CI.
  The minimum sample is 300 lines and 8 games per held-out set.
- **Data splits.** Never use the final holdout for fitting or selection.
  - **FIT:** pseudo-lines from 2025 plus 2026 weeks 1–6.
  - **DEV-TEST:** pseudo-lines from 2026 weeks 7–10, and real week-10 lines.
    - Real week 10 (2,285 rec yds, receptions and rush yds lines; 12 games) is *contaminated*. Earlier variants were all scored on it, so it is a dev set, not a holdout.
  - **FINAL HOLDOUT:** every real priced line for games kicking off after **2026-11-17T00:00Z** (MNF week 10 onward). Untouched until a candidate is finished.
- **Pass to challenger** needs both:
  1. On DEV-TEST pseudo, beat the champion with the CI upper bound below 0.
  2. On DEV-TEST real, a point estimate better than the champion.
- **A passing challenger** gets its own version and is shadow-tracked: scored on every new priced line against the champion and the market. Shadow runs never post or change alerts.
- **Promotion** happens only on FINAL HOLDOUT real lines. The challenger must beat the market with a game-clustered CI entirely below 0 (i.e. a positive edge) over at least 3 weekends. Alerts only change after your one-tap approval in the digest.
- **Count every variant tried,** including each grid, so a lucky result is judged against the number of tries.
- **Guardrails:**
  - Never auto-merge changes to alerts, the 12-point gate or the lineup gate.
  - Auto-merge only logging, grading and data-collection code, and only with all tests passing.
  - Role check and lineup gate stay on for alerts.
  - Pulls stay inside the weekly plan: stop at 150 credits, warn at 250.
  - A cycle that errors is retried once; on a second failure, report the error and pause the loop.

## Schedule (CANCELLED 2026-11-17; kept for the record)
| Task | When (ET) | ID |
|---|---|---|
| Improvement cycle | every 2 h (switch to daily 1:37 PM when the backlog has no runnable 0-credit items) | trig_01T1VxLwnMGQVcYHyDQXmiPX |
| Game-window backup timer: dispatches `paper-tracking.yml` mode=auto (skips at 0 credits if already pulled) | Thu/Sun/Mon 7:22 PM; Sun 12:12 PM; Sun 3:17 PM | trig_01YKgHmgjkJshp8zp3tYjzGF, trig_01DsESRjUuq4AGUi29Lpmxc7, trig_01G7uavvWFT2S9mC9KoJ9SLS |
| Weekly Tuesday: grade, history, CLV, scorecard, challenger re-test, 3-week CLV pause check | Tue 10:13 AM | trig_013bF7BRmzAYTP43BLcrBULv |
| Weekly Wednesday digest | Wed 10:47 AM | trig_01W4eBxv6yDdy9jgMq5TnJfm |
| One-offs | Tue Nov 17 8:30 AM (MNF history), 9:00 AM (audit fixes); Thu Nov 19 7:00 PM (TNF backup) | trig_01B74rJztAiJwLKDekiazurh, trig_01F3YanQ8DCJXf53jczQL9zx, trig_01LSzsHMsYbePkcQ4pBHkarr |

External timer (cron-job.org → `workflow_dispatch`): **not in place.** It needs a fine-grained GitHub token that only the user can create. Until then the backup timers above cover the game windows. Saturday games (late season) are not covered yet; this is in the backlog.

## Current champion
| Role | Version | Notes |
|---|---|---|
| Champion (drives what you see) | `props-v1\|w=0.5\|zero_fill=0` | Prop distributions from `nflbet/models/props.py`, blended 50/50 with the market. Model picks are paper-only. Discord alerts come from the market-gap rule (`market-gap-v1`, no model). |
| Real-line record | Week 10: model LL 0.766 vs market 0.685 (+0.081 [+0.031, +0.159], 2,285 lines, 12 games) | Worse than the market |

## Challengers (shadow only)
| Version | Since | Holdout weekends | Holdout LL vs market (CI) | Status |
|---|---|---|---|---|
| (none yet) | | | | |

Last cycle: **cycle 1 (E-005), 2026-11-17 ~00:55Z.** Next: backlog rank 1.

## Ranked backlog (expected impact per credit; all experiments are 0 credits)
| Rank | Item | Why / evidence | Credits | Needs approval |
|---|---|---|---|---|
| 1 | Auto-pause market-gap alerts after 3 straight weeks of negative CLV, and say why | Your guardrail; alert change | 0 | **Yes** (alerts) |
| 2 | Discord note poster (workflow `discord-note.yml`) for the Wednesday digest and loop errors | The webhook secret only exists in GitHub Actions | 0 | **Yes** (posts to Discord) |
| 3 | (f) Blend weight toward the market | Wk 10: fitted w = 0.00 in every split; 50/50 costs +0.022 LL | 0 | Yes (blend weight) |
| 4 | (d) Zero-catch / zero-yard modelling | Real zero rate 12–14% vs model 6–9%. Zero-fill passes pseudo (−0.009 [−0.013, −0.005]) but not real (−0.001 [−0.007, +0.004]) | 0 | No (shadow) |
| 5 | (b) Usage features: snap share, target share, carry share, red-zone touches (pbp), routes (no free route data; FTN has none) | Model uses only its own opportunity history; no team context | 0 | No (shadow) |
| 6 | (a) Role / QB-change adjustment instead of PASS | Brissett and McConkey case; role_check only blocks today | 0 | No (shadow) |
| 7 | Record challenger picks at decision time (shadow table in the slate run) | Weekly re-tests run on closing lines; decision-time shadow needs a merged run path | 0 | Yes (runs in workflow) |
| 8 | (g) Store alternate lines in live snapshots | Closing history already includes alternates (wk 10: 479 of 2,285 lines); live pulls drop `isAlternate` | 0 | No (data collection) |
| 9 | (e) Over-bias by market, and calibration | Tested and failed (E-003, E-005). Re-test only with new inputs (usage features) | 0 | No |
| 10 | (c) Lineup / inactives data with timestamps | Built: lineup gate in PR #15 (awaiting your approval); MoneyLine report, not official inactives | +2/game (in plan) | **Yes** |
| 11 | (h) Historical prop prices for weeks 1–9 | MoneyLine: none (history starts 2026-10-21 and is deleted after 48–72 h). Cost estimate in E-000 | Quote only | Yes (spend) |
| — | Tuesday fixes in progress | AUDIT #2 CLV window, #3 game-clustered bootstrap, #4 scheduler + missed-run alert, #6 versioning (props done in PR #15), #7 grading | 0 | Per item |
| — | AUDIT #5 shared gate / remove legacy Discord posting | Legacy fair-price script still posts on manual runs | 0 | Yes |
| — | Saturday-game backup timer (late-season Saturday slates, from Dec 2026) | Not covered by the backup timers | 0 | No |
| — | AUDIT #8 staleness: measure MoneyLine's re-poll cadence near kickoff | 248–402 stale prices per run (AUDIT §4) | 0 (logs) | No |

## Experiment log (newest first; failed ideas stay)
| ID | Date | Hypothesis | Variants tried | Result | Verdict |
|---|---|---|---|---|---|
| E-005 | 2026-11-17 | **Temperature scaling.** The model is overconfident, so shrinking its probabilities in logit space improves log loss: p' = sigmoid(a·logit(p)) with a < 1 per market. Success test: DEV pseudo vs champion with the CI below 0 (n ≥ 300, ≥ 8 games), AND DEV real wk 10 point estimate below champion; vs-market reported. Variants planned: V1 = a per market fit on FIT pseudo; V2 = Platt (a, b) per market fit on FIT pseudo; V3 = a per market fit on real wk 10 by leave-one-game-out (real dev only). Grid a ∈ [0.20, 1.20] step 0.02 (51 points), b ∈ [−0.5, 0.5] step 0.05 | 3 (V1: 51-point grid; V2: 51×21 grid; V3: 51-point grid × 12 folds) | **V1** (a = 0.78 / 0.54 / 0.46 for receptions / rec yds / rush yds): pseudo −0.0044 [−0.0101, +0.0014]; real −0.047 [−0.091, −0.019]; vs market +0.035 [+0.010, +0.069]. **V2** (Platt): pseudo −0.0092 [−0.0226, +0.0041]; real −0.043 [−0.075, −0.014]; vs market +0.038 [−0.003, +0.095]. **V3** (fit on real, leave-one-game-out): a hits the grid floor 0.20 in every fold (shrinks almost to 50%); real −0.067 [−0.135, −0.024]; vs market +0.014 [+0.003, +0.027] | **Fail** under the pre-declared test: the pseudo CI is not below 0. Real dev improves a lot, but no variant beats the market, and fitting on real lines shrinks the model to near-zero signal. Relaxing the test would count as a new variant. Lesson: the model's information beyond the market is about zero, so calibration only limits the damage. Script `scripts/cycles/e005_temperature.py`; output `docs/results/e005_temperature.json` |
| E-004 | 2026-11-16 | Blend weight: a fitted w beats 50/50 on real wk 10 | 1 (21-point grid × 2 models × 2 splits) | Fitted w = 0.00 in every split. Late-Sunday test: market 0.680, 50/50 0.696. Leave-one-game-out: market 0.685, 50/50 0.708 | Market-only wins; the model adds nothing. Not changed (needs approval) |
| E-003 | 2026-11-16 | A per-market logit shift fixes over-bias | 2 (shift; zero-fill + shift), 101-point grid | Pseudo test −0.006 [−0.017, +0.005]; real wk 10 +0.004 [−0.022, +0.032]; rush yds worse | **Fail** |
| E-002 | 2026-11-16 | Zero inflation (extra mass at 0) fixes zero under-weighting | 1 (31-point grid) | Pseudo −0.009 [−0.021, +0.003]; real −0.011 [−0.032, +0.009]; receptions on real −0.051 [−0.088, −0.014] | **Fail** overall (receptions-only result noted; a market-specific re-test would be a new variant) |
| E-001 | 2026-11-16 | Zero-fill history (played-but-no-stat games as 0) | 1 | Pseudo −0.0089 [−0.0130, −0.0052]; real −0.0012 [−0.0066, +0.0041]; vs market +0.080 | **Pseudo pass, real neutral.** Built behind `zero_fill_history` (off) |
| E-000 | 2026-11-16 | Historical prop prices for weeks 1–9 exist somewhere affordable | 0 | MoneyLine: none. The Odds API historical event odds: about 10 credits per market per region per event snapshot (from memory, unverified), so 3 markets × ~140 games ≈ 4,200 credits for one closing snapshot. That needs a paid plan of roughly $30/month or more. Not bought | Quote only |

Variants tried to date: **8** (E-001 to E-005, counting E-003 as 2 and E-005 as 3), plus the blend grid.
