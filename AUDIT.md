# System audit — 2026-11-16 (report only)

Scope: repo at `main` @ `6cafb1d`, saved paper ledger (`paper-ledger` branch, pulled after the official Week-10
grading at 2026-11-16 16:03 UTC), nflverse files already on disk (schedule + 2026 player stats incl. week 10),
GitHub Actions run history. **No code was changed, no odds were pulled, no workflow was triggered.**
Analysis scripts lived outside the repo (scratch), so nothing here altered the system.

Severity: critical / high / med / low. Effort: S (<1h) / M (half day) / L (multi-day).

---

## Headline

1. **The prop model does not beat the market.** On all 199 prop lines priced before kickoff this weekend and
   graded from nflverse, log loss was model **0.706** vs market no-vig **0.685** (Brier 0.256 vs 0.246). The blend
   used for EV (0.690) is also worse than the market alone. Game-clustered 95% CI for (model − market) log loss:
   [−0.011, +0.051], so "model worse" is likely but one weekend is not conclusive.
2. **The watchlist's EV cluster is an artifact of a cap, not a signal.** Leans are props where the model disagrees
   with the market by about 7–11 points (median 8.4). The data-error gate cuts off anything above 12 points, and
   the 50/50 blend halves the gap, so EV at −113 can't exceed about +5.6%. That's exactly where the EVs piled up
   (+4.7% to +6.0%).
3. **CLV is never recorded:** 0 of 38 settled bets have a closing price, because of a window bug.
4. **The paper-results confidence math is wrong:** it clusters by date, which gives 2 clusters for a whole
   weekend, so it reports "P(losing) 100%, probably no edge" for the overall group. Clustered by game
   (10 games), P(losing) is 0.83, below the 0.90 flag threshold.
5. **GitHub's scheduler fired 3 of about 60 expected paper-tracking check-ins** since Sunday 12:27 ET, one of
   them about 5 hours late. Every useful pull this weekend was started manually.

---

## A. Inventory

**1. Scheduled workflows** (all Discord posts use the single repo secret `DISCORD_WEBHOOK`, so one channel;
*which* channel is unknown from the repo).

| Workflow | Trigger | Posts | Status |
|---|---|---|---|
| `paper-tracking.yml` | cron every 15 min in game windows (`:07/:22/:37/:52`, Thu/Sat/Sun/Mon UTC windows) + Tue 12:17 UTC settle + manual | Slate (leans/bets) on every pull with picks; paper-results table on settle runs | Active; scheduler unreliable (see 26) |
| `tests.yml` | push / PR | nothing | Active |
| `fair-prices.yml` | **schedule removed** (PR #6); manual dispatch; push to `fair-prices` branch | Manual run **still posts** the no-odds sheet to Discord; branch push prints only | Schedule disabled; not fully disabled |
| `nfl-bot.yml` (legacy parlay bot) | manual only (schedule commented out) | Parlays to Discord | Manual only |
| `first-td.yml` | manual only | First-TD picks | Manual only |
| `live-tracker.yml` | manual only | Bet tracker | Manual only |
| `sportradar-check.yml` | push to `sportradar-integration` + manual | nothing | — |

**The old fair-price bot is not fully disabled.** Its schedule is off, but a manual "Run workflow" still posts
picks to the same channel. Fix: delete or archive the legacy posting paths, or remove `--webhook` from their
workflows.

**2. Every path that outputs a probability, and which gates it applies**

| Path | Validation gate | Injury | Role / teammate | Kickoff | Staleness | Uses market |
|---|---|---|---|---|---|---|
| `nflbet slate` → `Engine` (`nflbet/decision/engine.py`) | yes (`_finish`, :187–205) | yes (player status, QB for game lines) | yes (`role_check`, `_teammates_out` :411) | yes (:224) | yes (:216–222) | yes |
| Discord summary (`cli.summary_lines`, `nflbet/cli.py:135`) | inherits Engine | inherits | inherits | yes (:138) | inherits | yes |
| `nflbet price-prop` (`cli.cmd_price_prop`) | label only (`props.trust_label`) | **latest report regardless of week** (`cli.py:299`) | role_check + sample size only; **no teammate check** | **no** | **no** (no price at all) | **no** |
| `nflbet parlay` | reads stored recommendations | stored | stored | **no re-check at parlay time** | **no re-check** | yes |
| Dashboard | reads DB | — | — | shows all runs | shows | — |
| Backtests (`evaluation/*`) | historical only | n/a | n/a | n/a | n/a | games yes / props no |
| Legacy `nfl_parlay_bot.py` + `research.py` | **none** | Out/Doubtful drop, Questionable ×0.85 (unvalidated) | snap-trend rule | yes (`find_legs`) | odds cache by day | yes |
| Legacy `fair_prices.py` | **none** | partial | teammate-out rule | **no: includes games that kicked off up to 4h ago** (`fair_prices.py:233`) | n/a (no odds) | **no** |
| Legacy `first_td.py` | none | Out/Doubtful | — | yes | cache | yes |
| Ad-hoc scripts I ran in chat (Sat/Sun "look" runs, model-only checks) | **bypassed everything** | partly | **skipped (Lock)** | partly | **relaxed to 24h** | partly |

**There is no single shared gate function.** The gates live inside `Engine._base` / `_finish` /
`prop_candidates`. `price-prop` and the legacy scripts re-implement or skip them. **Severity: high.**

**3. Discord message contents.** `summary_lines` (`cli.py:135`) prints counts, a "LEANS … NOT proven" label and
per-pick price / take-at / EV. It does **not** show the model version, data timestamp, odds timestamp, or an
explicit VALIDATED/UNVALIDATED token per pick. `report-paper` shows none of these. **No.**

## B. Data

**4. Odds.** The source is MoneyLine (`mlapi.bet/v1`): bulk game lines (6 credits) and per-market props
(8 credits each).

- **Freshness gate:** the older of `provider_fetched_at` and `ingested_at` must be ≤ 45 min (`engine.py:216–222`).
- **Actual freshness this weekend:** the rule removed most of the slate:

  | Run | Stale |
  |---|---|
  | Sat 15:04 ET | 402 / 402 |
  | Sun 15:21 ET | 248 / 426 |
  | Sun 19:36 ET | 172 / 178 |

  MoneyLine re-polls far-off and prime-time games only every 1–4 h.
- **When the feed fails:** `ingest-odds` exits non-zero, `bash -e` stops the job, the slate and Discord steps
  never run, and the ledger is still saved (`if: always()`). **There's no alert.**
- **Can a no-odds run look bettable?** `nflbet slate` can't (it needs snapshots, and old ones are marked STALE).
  `price-prop` prints a bare probability but labels it. **Legacy `fair_prices.py` can:** it prints "min" prices
  with no odds feed, including for games already in progress.

**5. Injuries.** The only source is nflverse `injuries_YYYY.csv`, which has **no publication timestamp**.
**Official inactives are not used.**

- **Fetch times:** the Saturday runs used a file fetched Sat 14:59 ET; the Sunday runs used one fetched
  Sun 12:28 ET.
- **Content age:** both files carried the week's final (Friday) report.
- **Actual age per run:** **unknown**. The file can't tell us when each row was published.

**6. Kickoff filter.**

- `Engine._base` marks any offer with `commence_time <= now` as `STARTED` → pass (`engine.py:224`).
- Only eligible / watchlist candidates get paper bets, and `STARTED` blocks watchlist (`_finish`).
- Discord drops started games (`cli.py:138`).
- **Exceptions:**
  - `price-prop` has no filter.
  - Legacy `fair_prices.py:233` *intentionally* includes games up to 4 h after kickoff. This is confirmed by
    Sunday's late sheet, which listed in-progress 1 PM games.

**7. Role changes.**

| Situation | Logic | Effect |
|---|---|---|
| Player's own role | `props.role_check` (`models/props.py:152`): last 2 games vs prior 4; ratio < 0.5 or > 1.8 | Pass |
| QB change, e.g. Darnold Out → Lock | **Game lines:** any QB on the report as Out/Doubtful/Questionable → pass (`engine.py:230–240`). **Receivers:** `_teammates_out` (`engine.py:411–428`) → pass for WR/TE/RB on that team. **Lock's own props:** role_check flag | Pass |
| Teammate absence, e.g. Branch out | `_teammates_out` → pass if that teammate averaged ≥ 4 opportunities in the last 60 days (`engine.py:426`) | Pass |

None of these *adjust* a projection; they only pass. **Validation: none.** No backtest of the rules and no unit
tests for `role_check` or `_teammates_out`. The thresholds (0.5 / 1.8 / 4 opportunities / 60 days) are
hand-picked. **Severity: med.**

**8. Grading.**

- **Source:** official grading uses nflverse stats (`paper.grade_leg`, `paper.py:~120`). Disagreements with
  other sources are **not** logged.
- **Known disagreement:** Khalil Herbert O2.5. nflverse has 3 yards (win); MoneyLine had 2 (loss); the
  sportsbook's own figure is unknown.
- **Voids:** a missing stat line returns `"review"` (`paper.py:138`) and appends a note on every run
  (`paper.py:154`). It never auto-voids.
- **Bug:** stats that simply aren't published yet are *also* marked `"review"`. Sunday night showed 22 false
  reviews.
- **Juszczyk:** correctly left for review. Snap counts could tell a DNP (void) from 0 yards played, but aren't
  used.
- **Pushes:** `odds.grade_line` returns push, and settlement gives 0 profit. Parlays with a push go to manual
  review.

## C. Model

**9. Distributions** (`nflbet/models/props.py`, `SPEC`).

| Market | Volume | Production |
|---|---|---|
| Receptions | NegBin targets | Binomial (catch rate) |
| Receiving yards | NegBin targets | Shifted gamma (c = 1) with game-level variance |
| Rushing yards | NegBin carries | Shifted gamma (c = 3) |
| Passing yards | NegBin attempts | Shifted gamma (c = 1) |
| Passing TDs | NegBin attempts | Poisson (attempts × TD rate) |

**Zero-inflation is only partly modelled.** Zero yards arise only from P(0 targets). With 1+ targets, the
continuous gamma puts almost no mass at 0, so games where a player is targeted but catches nothing are
**under-modelled**. That matters for low lines.

- **Evidence:** 4 of 29 graded receiving-yards bets finished at 0 (Worthy, Braelon Allen, Fant, Coker).
  Low-line unders (< 15) went 0–2.
- **Fix:** a hurdle model using the receptions model: P(0 catches) from Binomial-NegBin, then yards given
  1+ catches.
- **Severity:** med.

**10. Clips / caps.**

- **nflbet:** no clip on final probabilities. Catch rate is clipped to [0.05, 0.98]. The model–market gap is
  capped by the DATA gate at 0.12 (`engine.py:381`), and EV > 12% is treated as a data error
  (`engine.py:193`).
- **Legacy `fair_prices.py`:** `--max-prob 0.80` (`fair_prices.py:203`) and `american()` clips to
  [0.02, 0.98] (`:46`). That explains the 79–80% pile-up in Sunday's sheet.
- **Monotonicity on saved outputs:**
  - **nflbet:** the bot stores **one line per player/market/side per run** (FanDuel's main line), so there
    were **0 ladders** to test. No violations, but untestable as stored.
  - **Legacy sheet (as posted):** flat ladders.

    | Player | Line | Probability | Line | Probability |
    |---|---|---|---|---|
    | Jefferson | Over 35.5 | 64% | Over 40.5 | 64% |
    | Tuten | Over 15.5 | 73% | Over 16.5 | 73% |
    | Judkins | Under 50.5 | 79% | Under 55.5 | 79% |
    | Dulcich | Under 45.5 | 79% | Under 50.5 | 79% |

    These are non-strict violations caused by the hit-rate method plus the cap.
- **Proposed test** (not added):

```python
# tests/test_monotonic_outputs.py (proposed)
def test_saved_ladders_monotonic(store):
    rec = store.df("SELECT run_id, player, market, selection, point, model_prob, final_prob FROM recommendations "
                   "WHERE market LIKE 'player_%' AND model_prob IS NOT NULL")
    for (_, _, _, side), q in rec.groupby(["run_id", "player", "market", "selection"]):
        q = q.sort_values("point")
        for col in ("model_prob", "final_prob"):
            d = q[col].diff().dropna()
            assert ((d < 0) if side == "over" else (d > 0)).all() or q.point.nunique() < 2
```

It needs alternate lines stored, or a re-pricing of 3 lines per player per run, to be useful.
**Severity: low** (nflbet) / **high** (legacy, if it's ever run again).

**11. Small samples.**

- **Volume:** pooled toward the position average with K0 = 2 games (`props.py:44`).
- **Efficiency:** pooled with K pseudo-opportunities: 40 targets, 60 carries, 150 attempts, 300 for TDs.
- **Minimum history:** fewer than 4 games → pass (`config props.min_prior_games`).
- **Shrinkage toward the market:** a **fixed** `prop_model_weight = 0.5` (`engine.py:373`). It's not
  sample-size dependent and not validated. A backup QB's 3-game sample gets the same 50% model weight as a
  12-game starter.
- **Severity: high.**

**12. Calibration on graded history** (this weekend; the latest pre-kickoff price per line; pushes and DNPs
excluded).

| Market | n | Market LL | Model LL | Final (blend) LL | Market Brier | Model Brier |
|---|---|---|---|---|---|---|
| Receiving yards | 179 | **0.693** | 0.713 | 0.697 | **0.250** | 0.260 |
| Passing TDs | 20 | **0.608** | 0.651 | 0.626 | **0.209** | 0.229 |
| All props | 199 | **0.685** | 0.706 | 0.690 | **0.246** | 0.256 |
| Spread | 14 | 0.686 | 0.832 | 0.685 | 0.247 | 0.313 |
| Moneyline | 12 | 0.481 | 0.622 | 0.474 | 0.153 | 0.216 |
| Total | 15 | 0.704 | 0.644 | 0.698 | 0.256 | 0.228 |

**Does the model beat the market? No.** It loses on props: Δ log loss +0.022, game-clustered CI
[−0.011, +0.051]. Game-line samples (12–15) are too small to read.

**Calibration buckets (receiving yards) show overconfidence at the extremes:**

| Side | Model says | n | Actually hit |
|---|---|---|---|
| Over | 30–40% | 32 | 62.5% |
| Over | 55–60% | 15 | 27% |
| Under | 65–70% | 12 | 25% |
| Under | 40–45% | 15 | 73% |

The market sits near 50% in every bucket. Full tables were produced by the scratch script and need to be
regenerated weekly.

**13. Over/under bias.**

- **This weekend** (mean model P(over) − actual over rate):
  - Receiving yards: **−0.4 pt** (no bias; n = 179)
  - Passing TDs: **−8.6 pt** (model *under*-rates overs; n = 20)
- **Historical predictive evaluation** (`docs/results/prop_backtest.md`, development seasons, pseudo-lines):

  | Market | Mean P(over) | Actual over rate | Bias |
  |---|---|---|---|
  | Receptions | 0.463 | 0.411 | **+5.2 pt** |
  | Rushing yards | 0.519 | 0.456 | **+6.3 pt** |
  | Receiving yards | 0.503 | 0.465 | +3.8 pt |
  | Passing yards | 0.485 | 0.480 | +0.5 pt |
  | Passing TDs | 0.389 | 0.373 | +1.6 pt |

  The evaluation only scores player-games that have a stat row (see 19), which inflates the over rate, so the
  true historical over-bias is probably **larger**.
- **Paper overs 4–7:** consistent with over-bias, but n = 11.

**14. Opponent tags and weather.** Not in nflbet at all: no opponent or weather term, and nothing printed. The
"vs GB soft" tags and wind notes come from the **legacy** `research.py` and `fair_prices.py`, where they are
*applied*:

- `defense_factor` clipped to 0.8–1.2
- wind/rain multipliers of 0.88–1.03
- a game-script multiplier

**None of these were ever validated.**

## D. EV & bet selection

**15. Vig removal and EV.**

- `odds.novig`, using the `additive` method (chosen on validation; identical to Shin for two-way markets).
- `EV = p_win·(d−1) − (1 − p_win − p_push)` (`odds.expected_value`).
- `final = (1−w)·market + w·model`, with w = 0.5.

**Hand checks (d = 1 + 100/113 = 1.88496 at −113):**

| Bet | Inputs | Final | EV | Cautious |
|---|---|---|---|---|
| McBride U59.5 −113 | market 0.500, model 0.6158 | 0.5×0.5 + 0.5×0.6158 = 0.5579 | 0.5579×0.88496 − 0.4421 = **+5.16%** ✓ (stored 0.0516) | p 0.5416 → **+2.09%** ✓ |
| Mason Taylor O15.5 −113 | market 0.5045, model 0.6106 | 0.5575 | 0.5575×0.88496 − 0.4425 = **+5.09%** ✓ | |
| Shough U1.5 +100 | market 0.4467, model 0.5593 | 0.5030 | 0.5030×1 − 0.4970 = **+0.60%** ✓ | |

**No-vig check:** −113 / −113 → q = 0.5305 each; additive gives 0.5305 − 0.0610/2 = **0.500** ✓.

**16. Why EVs cluster at +4.7% to +6.0%.**

- **The cap:** props with |model − market| > 0.12 are passed as DATA (`engine.py:381`), and the blend halves
  the remaining gap (`engine.py:373`). So final − market ≤ 0.06, and at −113 with market about 0.50,
  **EV ≤ about +5.6%**.
- **Who the leans are:** the leans' |model − market| has median 0.084 (IQR 0.071–0.107), so they are the props
  sitting just under the cutoff.
- **The model disagrees heavily almost everywhere:** 47% of all priced props had a gap ≥ 8 points, and 94 of
  426 candidates in the Sunday 12:28 run were cut as "model and market disagree".
- **EV histogram** (Sunday 12:28 run, props with EV):

  | EV | < −20% | −20 to −10 | −10 to −5 | −5 to 0 | 0–2 | 2–4 | 4–5 | 5–6 | 6–7 | 7–10 | > 10% |
  |---|---|---|---|---|---|---|---|---|---|---|---|
  | Props | 32 | 85 | 65 | 57 | 22 | 13 | 9 | 8 | 5 | 15 | 25 |

  The > +6% tail is all DATA- or implausibility-gated.
- **Conclusion:** there is a ceiling, and the watchlist is the model's most extreme disagreements. Given 12,
  that is noise, not edge. **Severity: critical.**

**17. Cautious EV.**

- **Definition:** `conservative_prob = final − z·prob_sd` with z = 1 (`engine.py:185`). For props,
  `prob_sd = w·0.5·|P_full_role − P_60%_role| / sqrt(n_games)` (`engine.py:385`). That's an **ad-hoc
  role-sensitivity number, not a standard error**. For game lines it comes from the team model's posterior SD.
  `conservative_ev` is the EV at `conservative_prob`.
- **Ranking:** yes, it's what everything ranks by: `Engine.run` sort, the Discord `summary_lines` sort, and the
  eligibility threshold.
- **Severity:** med (ranking depends on an unvalidated SD).

**18. Correlation.**

- **Exposure caps:** per-game exposure caps apply **only to eligible (staked) paper bets**
  (`decision/bankroll.py`, `max_game_fraction = 3%`). Shadow bets have no cap; 9 of this weekend's 38 were in
  PIT @ CIN.
- **Flagging:** same-game pairs are **not flagged** in Discord. Same-game parlays are refused in
  `decision/parlays.py`.
- **Fix:** tag picks sharing a game in Discord, and cluster all statistics by game. **Severity: med.**

## E. Validation

**19. Backtest pricing and leakage.**

- **Game backtest:** priced against **real closing consensus odds** (nflverse, no timestamp, no book). Bets
  are simulated at the close, and the close is also the market benchmark, which is consistent.
- **Point-in-time by construction:**
  - results usable from kickoff + 4 h (`team_strength.fit`)
  - per-game-day refits
  - key-number weights and residual SD from prior seasons
  - stack fitted on prior seasons
  - injuries and weather **not** used
- **Props:** **model-only.** There are no historical prop odds, and pseudo-lines are the trailing 8-game
  median. History before kickoff and parameters fitted on prior seasons are point-in-time.
- **Leaks and biases:**
  1. **Selection on the outcome:** only player-games with a stat row are scored, which conditions on the player
     appearing. That biases toward overs. **Severity: med.**
  2. **Test-season peeking:** I looked at **2024 (a test season)** before adding the game-level variance term
     and before setting the "supported market" rule (ECE ≤ 0.04, CI below 0). **Severity: med.**
  3. nflverse stats get revised; history is reloaded each run, so there are no frozen snapshots.
     **Severity: low.**

**20. Out-of-sample and multiple testing.**

- **Games:** walk-forward by game day. Tune 2010–15, validation 2016–21, test 2022–25 scored once (plus a 2026
  forward check). Settings tried:
  - 9 hyperparameter combos (tune seasons)
  - 4 no-vig methods (validation)
  - 6 EV thresholds (validation)
  - 1 post-hoc stricter gate (`max_validation_p_loss`), added after seeing validation. It only *reduces*
    false positives, and no threshold passed anyway.
- **Props:** per-season parameters with walk-forward; about 3 design iterations, the game-variance term and
  the support rule, influenced by 2024 results (see 19). The props test seasons should be considered
  **partially contaminated**.

**21. Eligibility after 200 paper bets.**

- **Current rule** (`engine.py`, `prop_candidates`): market in `supported_markets` AND ≥ 200 settled forward
  bets AND bootstrap P(ROI ≤ 0) < 0.10.
- **Bootstrap problem:** it's clustered by **date** (`paper.py:200`). That's broken (see 23): with few dates,
  it reports P = 0 or 1.
- **Missing:** no minimum games, no minimum weeks, no CLV requirement, no model-version restriction.
- **Proposed rule** (all must hold, same model version only):

| Requirement | Threshold |
|---|---|
| Settled bets | ≥ 200 |
| Distinct games | ≥ 40 |
| Distinct weeks | ≥ 5 |
| ROI | Game-clustered bootstrap (10k): lower bound of 90% CI > 0 |
| CLV | Mean CLV vs closing no-vig > 0, with game-clustered 90% CI lower bound > 0 |
| Market comparison | Weekly scorecard: model+market blend log loss ≤ market log loss over the same period |

**22. CLV.**

- **What's stored:** the price at bet time (`paper_bets.price_american`). The `closing_price_american` column
  exists.
- **The bug:** **0 of 38** settled bets have a close. `closing_price()` defaults to `window_min = 30`
  (`paper.py:174`), and `settle()` never passes the configured `close_window_minutes = 45`
  (`config/default.toml:62`, `paper.py:167`). The Sunday 1 PM pull was 31.4 min before kickoff and the
  4:05 PM pull 43.5 min before, so both were outside 30.
- **Deeper problem:** pulls 30–80 min before kickoff aren't really closing prices.
- **Fix:**
  1. Pass the config window.
  2. Add a cheap T−10 min "close" pull per kickoff window.
  3. Store the closing **no-vig consensus** probability, not just FanDuel's price.
  4. Report CLV in probability points for every shadow bet **and every priced line**.
- **Severity: critical.**

## F. Paper reporting

**23. Bootstrap fix: not done.**

- **Current code:** clusters by `commence_time[:10]` (`paper.py:200`, `paper.py:246`), uses 1,000 resamples,
  and has a minimum of 20 bets but no minimum games.
- **Corrected numbers for this weekend** (cluster = game, 10,000 resamples):

| Group | Bets | Games | ROI | 95% CI | P(ROI ≤ 0) | Flag with a ≥ 8-game minimum |
|---|---|---|---|---|---|---|
| ALL | 38 | 10 | −14.8% | [−42.6%, +17.4%] | 0.83 | none (current code wrongly says "probably no edge", P = 1.00, 2 clusters) |
| Rec yds overs | 11 | 5 | −31.5% | [−52.9%, −14.3%] | 1.00 | too few (< 8 games) |
| Rec yds unders | 18 | 8 | +4.7% | [−29.3%, +45.0%] | 0.39 | none |
| Pass-TD unders | 3 | 3 | −33.3% | [−100%, +100%] | 0.75 | too few |
| Spreads | 5 | 5 | −20.0% | [−100%, +60%] | 0.68 | too few |

**24. Multiple lines per player.**

- **Current dedupe key:** (game, market, side, player, **point**), so different lines on the same player would
  count separately. This weekend had **0 duplicates**, because only FanDuel's main line is stored.
- **What's still correlated:** different players in the same game. PIT @ CIN contributed 9 of 38 bets.
- **Fix:** dedupe per player-market per game, and cluster by game. **Severity: med.**

**25. Model version.** `paper_bets.model_version` is stamped, but only with the **game-model** artifact string
(`team-ridge-v1|hl=150|lam=6|novig=additive`). The prop model, its parameters, the blend weight and the gates
are **unversioned**, so results can't be split after prop changes. **Severity: high.**

## G. Operations

**26. Late runs and failures** (last 2 weeks).

- **NFL parlay bot:** cron 15:37 UTC on Nov 8 ran at 19:54 UTC, **4 h 17 m late**.
- **Fair-price sheet:** cron 12:30 UTC on Nov 15 ran at 19:00 UTC, **6 h 30 m late**.
- **Paper tracking:** since Sun 17:27 UTC, about 60+ check-ins were due, and **3 fired**:
  - 22:01 UTC
  - 01:50 UTC
  - 06:16 UTC, which matches **no cron window**, so it's a run from a 00:xx or 01:xx slot about 5 h late
- **Failures:**
  - `Tests` run #1 failed (the `nflbet/data` package was ignored by git; fixed in the next push)
  - no paper-tracking failures
- **Cause:** **unknown** for certain. GitHub documents that scheduled events can be delayed or dropped under
  load. It's consistent across all three workflows.
- **Alerting:** **none.** Failed or missing runs are silent. **Severity: high.**

**27. Test coverage** (97 tests).

| Area | Status | Where |
|---|---|---|
| EV math, no-vig, settlement, pushes | ✅ | `test_odds.py` |
| Monotonicity | ✅ on model distributions (synthetic); ❌ on saved outputs | `test_distributions.py` |
| Kickoff filter | ✅ | engine STARTED test, Discord summary test |
| Stale / unvalidated / implausible gates | ✅ | `test_engine_paper.py`, `test_moneyline.py` |
| Leakage / cutoffs | ✅ | `test_leakage.py` |
| Grading | ✅ partial | `grade_leg` pushes/review; settle happy path |
| Paper breakdown | ✅ | |
| Autopilot, MoneyLine normaliser, trust labels | ✅ | |

**Missing tests:**

- Injury gates: player Out/Doubtful/Questionable scenarios; QB-out pass for game lines
- `role_check`, `_teammates_out`
- `price-prop` path: gates, labels, kickoff
- Settle: "stats not yet published → pending, not review"
- `closing_price` window, which would have caught the CLV bug
- Bootstrap clustering by game, which would have caught the date-cluster bug
- Monotonicity on stored recommendations
- Discord message must contain model version and timestamps
- Workflow mode routing (skip / lines / full / settle)
- Healthcheck (below)
- **Legacy scripts: no tests at all**

**28. Cost.**

- **MoneyLine credits:** full pull 22, lines-only 6, settle 0, check-ins that skip 0, per-player stats 1. This
  weekend: 1,000 → 820, including about 60 credits of manual probes and checks.
- **GitHub minutes:** about 1 min per pulling run, about 0.3 min per skip.
- **Claude tokens per run:** **unknown.** Scheduled runs use no Claude; only chat-initiated triggers do.
- **Cheapest "show tonight's props":** read the latest run's `recommendations` from the `paper-ledger` SQLite.
  That's 0 credits, and the output must show the price timestamp and flag anything older than 45 min. Proposed
  `nflbet show --from-ledger --hours 6`.

**29. Proposed `healthcheck` command** (run first in every scheduled job; non-zero exit blocks posting and
pings Discord with the reason):

| Check | Pass condition |
|---|---|
| Odds feed | MoneyLine `/health` OK; last ingest < 45 min old for any game in the next 3 h; credits remaining > reserve |
| Odds freshness | ≥ 50% of FanDuel offers for games in the next 3 h have `provider_fetched_at` < 45 min |
| Schedule data | nflverse `games.csv` age < 24 h; kickoffs match MoneyLine `startTime` within 15 min |
| Injury data | file age < 24 h; current week present; warn if no inactives source within 90 min of kickoff |
| Stats / settle | previous week's stats present by Tue 12:00 UTC |
| Artifacts | `model_artifact.json` and `prop_backtest.json` load; model version string present |
| Monotonicity | re-price 3 lines per sampled player and assert monotone |
| Gates | synthetic started / stale / Out offers must all come back `pass` through the shared gate |
| Ledger | DB opens; schema migration OK; ledger file < 50 MB |

---

## Top 10 fixes, ranked by impact

| # | Fix | Severity | Evidence | Effort |
|---|---|---|---|---|
| 1 | Stop treating the prop model as signal: learn the model weight from the weekly scorecard (currently it would be about 0), so EV reflects market vs FanDuel price differences, not model disagreement. Keep posting leans only if the blend beats the market | critical | §12: model LL 0.706 vs market 0.685 (n = 199); §16 cap artifact | M |
| 2 | Fix CLV capture: pass the 45-min window, add a T−10 min close pull, store the closing no-vig probability, report CLV per bet and per line | critical | `paper.py:167/174`; 0/38 closes | S (bug) + M (pull) |
| 3 | Bootstrap: cluster by game, 10k resamples, ≥ 8-game minimum before any flag; same in `forward_evidence` | high | `paper.py:200,246`; false "P(losing) 100%" | S |
| 4 | Replace the GitHub scheduler with an external trigger (cron-job.org → `workflow_dispatch`) plus a missed-run alert | high | §26: 3 of ~60 runs fired; 4–6.5 h delays | S |
| 5 | One shared gate function used by slate, `price-prop`, parlay and the dashboard; delete or archive legacy Discord posting | high | §2 table; `fair_prices.py:233` | M |
| 6 | Versioning: stamp prop model, parameters, blend weight and gates on every recommendation and paper bet; print version + data/odds timestamps + VALIDATED/UNVALIDATED in Discord | high | §3, §25 | S |
| 7 | Fix grading: pending (not review) until the week's stats exist; auto-void using snap counts; log nflverse vs book disagreements | high | `paper.py:138,154`; 22 false reviews; Herbert 3 vs 2 | S |
| 8 | Staleness: measure MoneyLine's re-poll cadence near kickoff; if most lines stay stale, pull per-event odds in the last hour or switch/augment the source | high | §4: 248–402 stale per run | M |
| 9 | Recalibrate the prop distributions: hurdle/zero model for receiving yards, widen game variance, fix the over-bias; re-run the backtest with test seasons truly held out | med | §9, §12 buckets, §13 | M–L |
| 10 | Inactives and role logic: add an official-inactives source at T−75 min; unit-test `role_check` / `_teammates_out` and backtest their thresholds | med | §5, §7 | M |

## The 3 changes most likely to show whether there's a real edge, fastest

1. **A weekly full-slate scorecard (model vs market on every priced line).** About 200–400 lines a week instead
   of about 35 bets. It already shows the model behind the market after one weekend. Two or three more weeks
   give a CI that excludes 0, or doesn't.
2. **Working CLV on every shadow bet and every priced line**, against the closing no-vig consensus. CLV
   separates skill from noise in weeks; win-loss takes months.
3. **Correct game-clustered statistics with model versioning**, so the paper verdict for each version is
   trustworthy and changes are judged on their own data.
