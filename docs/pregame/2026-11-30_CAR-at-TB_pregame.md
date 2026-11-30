# Panthers @ Buccaneers, Monday Night Football, 2026-11-30: pregame research report

> **Superseded in part:** see `2026-11-30_CAR-at-TB_corrections.md`. After methodology corrections, Otton Under 24.5 is ~52% (below break-even); recommendation is no bet.

**Status:** research only. Opinion, no proven edge. No wagers placed, no paid data or API credits used, no production model,
config or frozen version changed. Same-game parlays stay disabled. Prices are from FanDuel screenshots supplied by the owner
(12:55 PM ET, 11/29); they will have moved.

## 1. Executive summary
- **Matchup verified:** CAR (5-5) at TB (3-7), Monday 8:15 PM ET, Raymond James Stadium (outdoors, grass). FanDuel: TB −3
  (−120) / CAR +3 (+100); moneyline TB −178 / CAR +150; total 43.5 (Over −115 / Under −105).
- **Game lines: no bet.** The analog game model is within 1.5–4 points of the no-vig market on the side, total and
  moneyline, and it has no record of beating the market on main lines.
- **Player props:** the walk-forward-calibrated prop model disagrees with FanDuel on a handful of receiving lines. The
  strongest price-gap is **Cade Otton Under 24.5 receiving yards (−113)**: model 72.6% (+37% EV), but the bootstrap 90%
  interval is 44–86% (5th-percentile EV −16%) and the raw record is Under in only 3 of 9 games (the 72.6% rests on a
  recency baseline of 17.9 yards against a season mean of 24.3). It passes the scenario and shrinkage tests but fails the
  bootstrap lower bound, so **no selection survives every test**. Label: **price-gap, opinion, no proven edge**; the
  no-bet case is strong even without a boost. The model has been shown to be calibrated, but it has never been tested against
  historical prop prices (none are available for free), so no edge over the market is demonstrated.
- **Promotional value:** if the owner's 25% any-bet profit boost is still unused, applying it to Otton Under 24.5 makes the
  bet positive EV even if the market is exactly right (break-even 47.5% vs 50% market fair). That is promotional value,
  not a predictive edge, and it does not remove the 3/9 record or the failed lower bound.
- **Same-game parlays: not approved.** A 2025 walk-forward test found the joint (correlation) model no better than treating
  legs as independent.

## 2. Expected score and range (analog model: kernel-weighted past games matched on spread 3 / total 43.5, tilted to market)
| Quantity | Model | Market no-vig |
|---|---|---|
| Score | TB 23.3 – CAR 20.3 | (implied TB 23.25 – CAR 20.25) |
| TB win | 60.1% | 61.5% |
| TB −3 cover (pushes excluded) | 50.6% (push 8.6%) | 52.2% |
| Over 43.5 | 47.4% | 51.1% |
| TB margin, 10/25/50/75/90th pct | −14 / −5 / +3 / +10 / +21 | |
| Total points, 10/25/50/75/90th pct | 27 / 34 / 43 / 51 / 61 | |

Effective sample 2,727 weighted past games. The gaps (−1.4, −1.6, −3.7 points) are smaller than the model's historical
error against the market; the model leaning Under is a known tendency, not an edge.

## 3. Team matchup (2026 play-by-play through week 10; week 11 not yet in the play-by-play file)
| Metric (rank of 32, 1 = best) | CAR offence | TB defence | TB offence | CAR defence |
|---|---|---|---|---|
| EPA/play | +0.026 (11) | −0.164 (**1**) | −0.107 (28) | −0.008 (15) |
| Success rate | 41.6% (20) | 39.8% (5) | 40.8% (26) | 43.4% (14) |
| Pass EPA | +0.057 (16) | −0.168 (2) | −0.196 (30) | +0.050 (17) |
| Rush EPA | −0.031 (12) | −0.158 (3) | −0.008 (9) | −0.097 (11) |
| Explosive-play rate | 9.3% (11) | 6.8% (4) | 9.0% (15) | 6.6% (3) |
| Red-zone TD rate | 65.6% (8) | 47.8% (5) | 50.0% (26) | 76.9% (31) |
| 3rd-down rate | 36.7% (20) | 34.8% (8) | 36.3% (24) | 46.7% (28) |
| Sack rate | 7.6% allowed (23) | 5.1% (26) | 9.2% allowed (30) | 4.3% (32) |

- Simple opponent adjustment: CAR offence +0.035, TB defence −0.171 EPA/play.
- **What matters most:** TB's defence is elite on a per-play basis, while TB's offence is poor even with Baker Mayfield
  (−0.126 EPA/play in his games vs −0.073 with Jalon Daniels). CAR's defence has the league's lowest sack rate and
  struggles in the red zone, which helps TB's weak offence.
- **Possibly misleading:** TB's 3-7 record (four losses by ≤7); CAR's +0.026 offensive EPA includes a 37-point week 1
  shootout; the week 7 meeting (TB 43–13 at CAR) came with Mayfield leaving after 11 attempts.
- Pace: CAR 65.4 plays/game (5th), passes +2.6% over expectation in neutral situations; TB 61.8 (11th), runs heavily
  (−9.1% pass rate over expectation).

## 4. Player projections (recency-weighted baselines; half-strength opponent adjustment where validated)
| Player | Season logs (yards unless noted) | Model mean | Notes |
|---|---|---|---|
| Bryce Young (pass) | 361, 287, 291, 329, 281, 163, 209, 276, 200, 254 | 249 | Practised fully (foot) |
| Baker Mayfield (pass) | 216, 182, 217, 243, 187 in full games | 205 | FanDuel's "last 5 avg 142" includes two partial games (11 and 3 attempts) |
| Chuba Hubbard (rush) | 49, 53, 82, 122, 120, 33, 81, 79, 92, 120 | 89 | 84–94% snaps |
| Bucky Irving (rush) | 45, 89, 46, 61, 165, 46, 106, 170, 97, 68 | 95 | Gainwell takes 30–50% of snaps |
| Tetairoa McMillan (rec) | 75, 101, 17, 192, 86, 40, 58, 56, 35, 71; catches 5,5,2,14,6,4,6,4,3,6 | 64 yds / 5.3 rec | Cleared Saturday |
| Jalen Coker (rec) | 138, 66, 18, 97, 9, 36, 29, 0, 47 | 38 | Targets fell from 9 to 4–7 |
| Darren Waller (rec) | 28, 33, 51, 36, 0, 50, 11, 90, 24, 42 | 43 | ~55% snaps; TB allows 22% more TE yards than average |
| Emeka Egbuka (rec) | 63, 16, 62, 13, 38, 48, 38, 18 | 35 | |
| Chris Godwin Jr. (rec) | 40, 46, 25, 31, 37, 37, 27, 0, 16, 13 | 22 | |
| Cade Otton (rec) | 26, 38, 56, 37, 25, 4, 0, 25, 8 | 18 | 89–100% snaps but 1–3 targets in 3 of last 4; CAR allows 17% fewer TE yards |

Ranges: each prop's 90% bootstrap interval (resampling the player's own games and the historical pool) is listed in the
full table (`props_priced_oppadj.csv`). They are wide, typically ±15–25 points on main lines, because each player has only
8–10 games.

## 5. Injuries and weather
- **CAR (official Saturday report):** OUT LB Bobby Okereke (foot), OLB Patrick Jones II (ankle). Questionable TE Feleipe
  Franks, RB Jonathon Brooks, LB Thomas Incoom. Tetairoa McMillan cleared; Bryce Young full practice (foot).
- **TB:** OUT S Antoine Winfield Jr., CB Benjamin Morrison, CB Josh Hayes. Questionable WR Jalen McMillan (downgraded to
  limited), LB SirVocea Dennis (DNP), LB Christian Rozeboom, DT Elijah Simmons. Mayfield full practice.
- **Weather: not verified.** The free forecast API was blocked by this environment's network policy, and no dated forecast
  for Monday night was found. One undated local report mentions spotty showers Monday night. Re-check before kickoff.

## 6. Market comparison
Only FanDuel prices were available (screenshots). No second sportsbook was checked, because that would need paid odds data.
Main-line props are all −113/−113 (about 4.4% margin); one-sided alternate ladders carry more.

## 7–8. Candidates (ranked by stability across tests, then EV)
Break-even at −113 is 53.1%. "Shrunk" = 50/50 blend of model and market (50%), a conservative heuristic because the model's
edge over the market is unproven.

| Selection | FD | Model (bootstrap 90% interval) | Worst of 9 scenarios / sensitivities | Shrunk | EV at −113: model / shrunk / shrunk −5 pts | 5th-pct EV (bootstrap) | Under/over hit record | Verdict |
|---|---|---|---|---|---|---|---|---|
| **Otton Under 24.5 rec yds** | −113 | 72.6% (44–86%) | **61.9%** (season-average baseline) | 61.3% | +37% (interval-dependent) / +15% / +6% | **−16%** | 3/9 | **Passes the scenario and shrinkage tests but fails the bootstrap lower bound.** Strongest price-gap only; price-gap, opinion |
| Waller Over 28.5 rec yds | −113 | 61.8% (38–71%) | 56.8% | 55.9% | +16% / +5% / −4% | −28% | 6/10 | Fails −5 and the lower bound at cash |
| Coker Under 44.5 rec yds | −113 | 65.9% (36–87%) | 52.7% (high-scoring game) | 58.0% | +24% / +9% / 0% | −33% | 5/9 | Fails worst case and lower bound |
| Egbuka Under 38.5 rec yds | −113 | 61.0% (39–79%) | 51.4% (high-scoring game) | 55.5% | +15% / +5% / −5% | −26% | 5/8 | Fails |
| McMillan 5+ receptions | −114 | 58.5% (38–79%) | 50.3% | 54.2% | +10% / +2% / −7% | −29% | 6/10 | Fails |

Interval and 5th-percentile EV columns are from `props_priced_oppadj.csv` (`p90`, `ev_p90lo`); the record column is its `hits` field (games where the listed side hit, over the games sampled). None of the five has a positive 5th-percentile EV.

Scenarios tested: TB leads by 7+, CAR wins, low total (≤37), high total (≥51), baseline ±10%, season-average instead of
recency baseline, no opponent adjustment.

**Why the market differs (market-implied player means):** Otton 27.9 yards (his season average is 24.3, last four games
4/0/25/8), Coker 51.4 (season 48.9, last five 24), Egbuka 42.1 (season 37.0), Waller 32.2 (season 36.5), McMillan 4.8
catches (season 5.5). The market appears to weight season-long or early-season roles more than recent usage. It may also
know something the model doesn't (for example, a planned role change), which is the main risk.

**Promotional EV (separate from any predictive edge):** with a 25% profit boost, −113 becomes about +111 (break-even
47.5%). Otton Under 24.5 is then +5% EV at the market's own 50%, +29% at the shrunk 61%.

## 9. Avoid
- Game lines: side, total and moneyline (no gap beyond model error).
- QB passing lines (Young Over 235.5, Mayfield Under 203.5): the sign flips across scenarios (36–72%).
- Overs the model rates well below FanDuel: Otton every rung (−10% to −48%), Coker Over 44.5, Egbuka Over 38.5 and 20+,
  Godwin 15+, Irving rushing ladder (−6% to −9%), Mayfield 175+/200+.
- Any same-game parlay, including the 25% SGP boost on this game.

## 10. Backtesting and validation
| Test (walk-forward: pool 2018–2024 → predict 2025; prior-only baselines) | Result |
|---|---|
| Prop marginal calibration | 15,123 line-events, 1,781 player-games. Pred 44.6% vs obs 45.2%, Brier 0.186. In the 60–90% band: obs − pred = 0.0 pts (95% CI −2.4 to +2.5). Bins 0.6–0.7: 64.9 vs 64.2; 0.7–0.8: 75.0 vs 75.2; 0.8–0.9: 84.8 vs 85.3 |
| Game-script weighting | Adds almost nothing (Brier 0.1860 vs 0.1865 without it) |
| Opponent adjustment strength | Best at 50% for passing and receiving yards, 25% for receptions, 0% for rushing. Full-strength adjustment worse everywhere (overall Brier 0.2024 vs 0.1988 none). K=0.5 vs none: −0.00044 (95% −0.0023 to +0.0016), not significant |
| Joint (same-game) probabilities, 3 prop pair types, ~420 games | Joint Brier equal to independence; pair-level bias ±5 pts. **Not validated** |
| Game analog model (earlier holdout, 2021–25) | Beat a normal-distribution baseline on spread events; did **not** beat the market on main lines |
| Profitability after vig | **Not testable:** no historical prop prices are available without paid data |

Caveats: the opponent-adjustment strengths K were chosen on 2025, so the 2025 results are not an independent holdout for K. `validate_props.py` caps each role-stat at 260 random player-games (`.head(260)`) and drops events whose predicted p is outside 0.03–0.97, so the calibration figures cover that subset, not every player-game. 2025 had been used in earlier research (exposed); results describe calibration, not an edge. The production
champion `props-v1-raw-r7` was **not run**: it needs a paid MoneyLine pull, which is not authorized.

## 11. Important uncertainties
- Small samples (8–10 games per player); 90% intervals on the main-line props are ±15–25 points.
- No test of model-vs-market accuracy for props.
- Weather unverified; inactives not final.
- Otton Under 24.5 has gone Under in only 3 of 9 games, and its bootstrap 5th-percentile EV is −16%.
- Recency weighting drives part of the Otton/Coker gaps (the season-average baseline still leaves Otton at 61.9%).
- Week 11 play-by-play missing from the team metrics.

## 12. What would invalidate the Otton Under
- Standing risk: the Under hit in only 3 of 9 games; the model's 72.6% depends on the recent low-usage baseline (17.9 yards)
  persisting, and the bootstrap 5th-percentile EV is −16%.
- Jalen McMillan (TB WR) ruled out **and** news of a bigger TE role; Otton's line moving below 23.5 or the price worse than
  −125; a TB game plan that leans on the pass (for example, Irving out).
- A blowout either way changes little (scenario range 62–77%).

## 13. Re-check before kickoff
1. Inactives (~6:45 PM ET): Jalen McMillan, Franks, Irving, Gainwell, Waller.
2. Weather at Raymond James Stadium (wind ≥15 mph or heavy rain lowers passing volume, which helps the Under).
3. Otton's line and price; re-run if it has moved.
4. Whether the 25% any-bet boost is still available (it may have been used on the soccer parlay).

## 14. Sources and method
- Data: nflverse player stats, snap counts, injuries, schedules/lines and play-by-play (repository `data/raw`), 2011–2026.
- News: [Panthers Saturday injury report](https://www.panthers.com/news/week-12-saturday-injury-report-two-ruled-out-for-bucs-game-tetairoa-mcmillan-cleared);
  [Yahoo: Buccaneers injury report](https://sports.yahoo.com/nfl/articles/buccaneers-week-12-injury-report-011520119.html);
  [Yahoo: Panthers injury report](https://sports.yahoo.com/nfl/articles/panthers-week-12-injury-report-235435106.html);
  [Yardbarker](https://www.yardbarker.com/nfl/articles/bucs_rule_out_2_players_for_monday_night_football/s1_17102_44632759).
  Accessed 2026-11-29/30; the Yardbarker item mixes up team names, so the official reports take precedence.
- Weather: [FOX 13 (undated)](https://www.fox13news.com/news/tampa-bay-weather-warmer-temperatures-breezy-winds-return-monday-ahead-rain), unreliable.
- Method: tilted analog model for the game; empirical player model = player baseline × historical game-to-baseline ratios
  from same-role players in similar games (spread/total kernel), half-strength opponent adjustment; bootstrap and scenario
  stress tests. Not attempted (no free data): DVOA, man/zone rates, route participation, air yards by player for 2026,
  other sportsbooks, line-movement history.
