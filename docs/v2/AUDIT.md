# V2 audit of the existing NFL system (main @ b194496)

Sources: a read-only repository audit (file:line references below) plus the CAR@TB report and its correction research
(`docs/pregame/2026-11-30_CAR-at-TB_*.md` on branches `reports/car-tb-20261130` and `research/car-tb-corrections`).

## 1. Architecture (summary)
- **Production package `nflbet/`:**
  - Daily path: `cli.py:507` (`cmd_rundown`) `rundown` → `rundown.py` → `predlog.py`.
  - Decision code: `decision/engine.py`, `blockers.py`, `lineup_gate.py`, `role_check.py`, `market_gap.py`.
  - Models: `models/props.py` (prop model), `team_strength.py` + `score_dist.py` (game model).
- **Data:** MoneyLine (paid: 1 + 10 credits per game, cap 60, 150-credit reserve); Odds API (paid, unused); nflverse (free).
- **Markets pulled:** only receiving yards, receptions and rushing yards (`config/default.toml:27`, `prop_markets`).
- **Prop model** (`models/props.py`):
  - Opportunity ~ NegBin; production given opportunity ~ Binomial (receptions), shifted Gamma (yards), Poisson (pass TDs).
  - Player history only: 4-game half-life, at most 12 games, shrinkage K0 = 2.
  - No opponent, weather, injury or QB inputs.
  - Probability used for EV: 50/50 model/market blend (`engine.py:400`); conservative = blend − ad-hoc `prob_sd`.
- **Champion:** `props-v1-raw-r7`. **Challenger:** `props-v1-temp-e005v1-r7` (temperature scaling; failed E-005). Both are
  frozen, and the champion is preserved unchanged as the V2 benchmark.

## 2. Why the system rejects so many opportunities
1. **The model is less accurate than the market, and the gates know it.**
   - On real FanDuel/DraftKings lines (week 10, 2,850 lines): model log loss is worse by **+0.0707** [+0.026, +0.136];
     Brier 0.275 vs the market's 0.248.
   - Prediction log r5: +0.037 [+0.011, +0.060] worse than the market.
   - Positive-model-EV lines: ROI −3.6% [−15.7%, +8.9%], while the model expected +19.3%.
   - The largest model/market gaps are mostly model error (rec-yds overs predicted at 70–75% hit 28%). The 12-point gate
     removes exactly those lines.
2. **Stacked hard filters:** STALE (45 min) was 1,040 of 1,714 first-pass reasons. Further cuts: fewer than 4 games, the
   role-ratio blocker, injury status, teammate-out, the no-two-sided-market rule, and the implausible-EV > 12% cap.
3. **Eligibility bar:** eligible needs conservative EV ≥ 2% after an ad-hoc SD, plus the forward gate (≥ 200 bets, ≥ 50
   games, P(ROI ≤ 0) < 0.10). **Nothing has ever reached "eligible."**
4. **Research output is coupled to the value filter:**
   - The card's lean pool requires 0 < model − market ≤ 0.12, so every line where the model is below the market, and every
     high-probability favourite priced fairly, is silently dropped.
   - High-probability outcomes are never ranked as such.
   - Lines without a two-sided market or an FD/DK price vanish entirely.
5. **Narrow market coverage:** only 3 prop markets, main lines only (alternate lines are dropped at ingest,
   `moneyline.py:136` game lines, `moneyline.py:164` props).

**Conclusion:** most rejections are *correct for production betting*, because the model has no demonstrated edge over the
market. The defect is that the **research output** reuses production filters, so a mathematical pricing filter decides
what the user is allowed to see.

## 3. Rule-by-rule disposition
Columns: purpose / empirical support / improves accuracy? / improves profitability? / over-eliminates research
candidates? / V2 decision. "Prod" = production betting eligibility; "Research" = ranked research output.

| Rule (location) | Purpose | Empirical support | Accuracy | Profit | Over-eliminates research | V2 decision |
|---|---|---|---|---|---|---|
| Row validation (`data/validate.py:20-80`) | Data integrity | Sound engineering | n/a | n/a | No | **Retain** both |
| Alt lines dropped at ingest (`moneyline.py:136`, `:164`) | Main lines only | None | n/a | n/a | **Yes** | **Modify:** keep alt ladders for research curves; prod unchanged |
| Book coverage FD/DK/Novig/Poly (`importers.py`) | Actionable prices | Reasonable | n/a | n/a | Minor | Retain |
| Credit cap / reserve | Spending rule | Owner policy | n/a | n/a | — | **Retain** (owner rule) |
| STALE 45 min (`engine.py:245`) | Don't price stale lines | Many stale rows observed | Indirect | Prevents phantom EV | Yes (majority of drops) | Prod: **retain**. Research: show with a "stale price" flag |
| STARTED | No live betting | Policy | — | — | No | Retain |
| < 4 prior games (`config/default.toml:140`) | Data sufficiency | None (AUDIT notes survivorship bias) | Unknown | Unknown | Yes | Research: show as **insufficient information**; prod retain until tested |
| Role-ratio blocker: last 2 games vs prior 4 outside 0.5-1.8 (`models/props.py:154` `role_check`, applied at `engine.py:370` as an INJURY/ROLE reason) | Role changes | **None** (hand-picked, AUDIT §7) | Untested | Untested | Yes | **Replace** with the V2 workload engine's role-change evidence (Stage 2); prod retain until V2 validated |
| Injury Out/Doubtful; Q under 60% scenario | Availability | None documented | Plausible | Plausible | Partly | Retain; V2 adds active/limited/inactive scenarios |
| Teammate Out ≥ 4 opp/game | Role disruption | Hand-picked | Untested | Untested | Yes | **Replace** with teammate-absence redistribution (Stage 2/3) |
| No two-sided market | Need a benchmark | Reasonable | n/a | Needed for EV | Yes | Research: show with probability only, EV "n/a"; prod retain |
| **12-pt gap gate** (`engine.py:403`: 1.5 x `max_model_market_gap` 0.08 = 12 pts, `config/default.toml:94`; the 8-pt flag is at `engine.py:315`) | Big gaps = missing info | Strong: extremes miscalibrated; gated tail is model error | Yes (protects) | Yes (protects) | Yes | Prod: **retain**. Research: show as "model–market disagreement: likely model error". **The 0.12 value itself was never tested:** test in Stage 6 |
| Implausible EV > 12% | Stale/mismatch | Reasonable | — | Protects | Minor | Retain |
| Game-line QB Q/D/Out | Team model can't price QB change | Reasonable | — | — | Yes | Retain prod; V2 QB engine (Stage 3) |
| Conservative EV ≥ 2% + ad-hoc SD (`config/default.toml:92-95`) | Margin of safety | Game threshold failed validation; SD ad hoc | — | No threshold validated | Yes | Prod: retain pending Stage 6 policy test; **replace ad-hoc SD** with validated uncertainty |
| Forward gate (≥ 200 bets, ≥ 50 games, P(ROI ≤ 0) < 0.10) | Prove before money | Sound statistical policy | — | Protects | n/a (prod only) | **Retain** (owner-approved) |
| Supported markets {pass TDs, rec yds} | Calibration bar | dev log-loss CI, ECE ≤ 0.04 | Yes | — | Yes | Retain prod; research shows all markets with calibration labels |
| Card lean pool 0 < gap ≤ 0.12 (`rundown.py:348`) | Value leans only | None | — | — | **Yes (root cause)** | **Remove from research output**; V2 separate rankings A–F |
| Lineup gate / status_drop (`lineup_gate.py`, `rundown.py:280`) | Availability | Stale Q observed; no validation | Plausible | — | Partly | Retain prod; research: show with scenario labels. **Inconsistency** between slate and rundown documented |
| Slate role_check (`nflbet/decision/role_check.py`, applied at `cli.py:144-146`; labels model picks with injury/teammate/QB status, never changes numbers; a different module from the role-ratio blocker above) | Availability | Mixed anecdotes | — | — | Minor | Retain |
| MAX_LEANS = 5 (`rundown.py:41`) | Card length | None | — | — | Yes | Research: full ranked shortlist per game |
| Market-gap alerts (≥ 2 pp vs consensus) | Price shopping | CLV +2.27 pts but ROI −17.4% [−49%, +17%] on 59 bets | — | Unproven | n/a | **Retain unchanged** (owner rule) |
| Same-game parlays disabled | Correlation unmodelled | Joint models ≈ independence; windy pairs fail; V2 corrections re-confirmed | Yes | Protects | n/a | **Retain** (owner rule) |
| Bankroll caps | Exposure | Policy | — | Risk only | n/a | Retain |
| 50/50 model–market blend | Shrink to market | E-004: optimal w = 0; 50/50 costs +0.022 log loss | Mixed | — | — | Modify in V2: market-anchored with validated weights |

## 4. Validation already on record
- **Game stack vs market:** about equal (Brier 0.2100 vs 0.2098). Raw-model test ROI −7.2% [−11.5%, −2.7%].
- **Props vs naive on pseudo-lines:** model better except rush yds. ECE 0.049 receptions, 0.067 rush yds.
- **Rejected experiments:**
  - E-001 to E-005: zero-fill, zero inflation, logit shift, blend weight, temperature scaling.
  - POSTGAME M2 (weather), M3 (role), M4 (opponent).
  - Stage 3 a1–a3, b, c, d1/d2.
  - TD model ≈ market baseline.
  - SIM-V2 failed realism gates.
- **Contamination:** week 10 and 2025–26 weeks 1–11 have already been used (`docs/research/evaluation_protocol.md`).

## 5. Lessons from the CAR@TB research
- **Full-season role assignment:** look-ahead in role selection; now fixed with prior-only roles.
- **Missing zero-stat games:** nflverse weekly stats omit them. V2 Stage 1 reconstructs 705-945 per season for 2018-2025
  (and 442 for the partial 2026 season) from participation and snap counts. A team-alias defect (OAK/LV in 2018–19) created duplicates and contradictions.
- **Recency weighting (rec84):** on the corrected dataset (`research/v2/results/baselines.md`), pooled 2024-26 across all
  role-stats, rec84 has a tiny gain over the season average (Brier diff -0.0014, game CI [-0.0025, -0.0003]). It is
  significant in only one single season (2025: -0.0026, CI [-0.0044, -0.0006]); 2024: -0.0013, CI [-0.0032, 0.0006];
  2026: +0.0007, CI spans 0 and not for receiving yards alone (pooled -0.0003, CI spans 0). rec70 and last3 are worse.
- **Workload** (targets x yards/target): for receiving yards, pooled 2024-26, it beats the season average
  (-0.0030, game CI [-0.0050, -0.0011], player CI [-0.0054, -0.0008]; both exclude 0), but not in 2026 alone (-0.0004, CI spans 0).
  2024: -0.0016, CI [-0.0044, 0.0014] (not significant). Small effects; no betting value implied.
  Caveats: outcomes are conditional on the player having played (matches void-if-DNP prop settlement), and role rank uses
  players who played that week (same-week availability look-ahead), so this is not a fully pregame evaluation. A sensitivity
  with roles ranked among all listed team-week rows changes 2,363 of 22,970 role slots (the roster holder did not play in
  2,095 of them) but leaves the conclusions unchanged (pooled rec84 -0.0012, workload receiving yards -0.0036).
- **Opponent adjustment:** must be selected by nested walk-forward. For receiving yards it selects 0.
- **Joint (SGP) modelling:** never better than independence in any test so far.

## 6. Known limitations carried into V2
- No historical prop, alternate-line or SGP prices (no EV backtests without labelling them hypothetical).
- No official inactives feed; injury data untimestamped.
- No 2026 participation data.
- Weather API blocked in this environment.
- MoneyLine history deleted after 48–72 h.
- Paid pulls are needed for live prices, so the V2 market scanner uses owner-supplied screenshots or zero-credit cached
  data unless the owner authorizes credits.
