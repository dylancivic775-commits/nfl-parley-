# DEN @ PIT pregame report: Fri 2026-11-27, 3:00 PM ET (20:00 UTC)

Written and first pushed 2026-11-27 ~19:07 UTC, before kickoff. Paper analysis only. **Production verdict: NO BET.** Nothing here is validated.
Same-game parlays are disabled. Cost: $0, with no MoneyLine or Odds API credits used.

## 1. Verified information (free sources, as of ~19:10 UTC)
| Item | Status | Source |
|---|---|---|
| PIT QB | **Mason Rudolph starts.** Aaron Rodgers is inactive (performance benching, no injury reported). Some outlets say "released"; NFL.com and ESPN say benched/inactive. | [NFL.com](https://www.nfl.com/news/aaron-rodgers-will-be-inactive-for-steelers-friday-vs-broncos-mason-rudolph-to-start), [ESPN](https://www.espn.com/nfl/story/_/id/50589757/steelers-bench-struggling-qb-aaron-rodgers-start-mason-rudolph), [Yahoo live](https://sports.yahoo.com/nfl/live/steelers-broncos-score-live-updates-highlights-stats-aaron-rodgers-released-mason-rudolph-to-start-week-12-black-friday-174800630.html) |
| PIT inactives | EDGE Alex Highsmith and LB Cole Holcomb are out; Allar is the emergency 3rd QB. Single source. | [Steelernation](https://www.steelernation.com/2026/11/27/steelers-alex-highsmith-inactives-broncos) |
| DEN QB | Bo Nix (no report of change) | previews |
| Market | FanDuel DEN −4.5 (opened −2.5); ML DEN −245 / PIT +200; total 36.5 (DraftKings 37, Kalshi ~37.5) | [Yahoo](https://sports.yahoo.com/betting/articles/broncos-vs-steelers-prediction-pick-120101199.html), [Covers](https://www.covers.com/nfl/broncos-vs-steelers-prediction-picks-nov-27-2026), [CBS](https://www.cbssports.com/betting/news/steelers-vs-broncos-odds-picks-prediction-black-friday-start-time-nfl-week-12-betting-preview-best-bets/), [Kalshi](https://kalshi.com/markets/kxnflgame/nfl-game/kxnflgame-26nov27denpit) |
| Weather | **Unverified.** Previews mention "cold, windy". Open-Meteo returned its daily-limit error and no web forecast for today was found. No numbers are used. | [BetMGM](https://sports.betmgm.com/en/blog/nfl/steelers-vs-broncos-prediction-odds-picks-week-12-2026-bm16/) |
| Offensive line, depth charts, full DEN injury report | **Not verified** in the time available | n/a |

## 2. Production r7 (frozen): not run, so no selections
r7 prices player and game markets only from MoneyLine pulls. A pull for this game costs 1 + 10 = 11 credits and is **not authorized**. No DEN@PIT prices are cached (the last pulls covered the 11/26 games). So there are no champion or challenger predictions, nothing is qualifying, blocked or unqualified, and **the production verdict is NO BET**. No gate was overridden.

## 3. QB change: Mason Rudolph as a starter (free nflverse, games with 15+ attempts, 2019–2025)
- **24 games** (PIT 2019–21, 2023, 2025; TEN 2024): 29.5 att/g, **64.3% completions, 6.76 YPA, 200 pass yds/g**, 1.25 pass TD/g, 0.88 INT/g (21 in 24 games).
- At least 1 passing TD in 21 of 24 games. 175+ yards in 16 of 24, 225+ in 10 of 24.
- Little mobility: rushing is mostly under 20 yards a game.
- **Uncertainty:**
  - small sample, spread over 7 seasons, 2 teams and many coordinators;
  - no 2026 snaps with this receiver group;
  - the market moved DEN from −2.5 to −4.5, which reflects the change.

  No numeric penalty or bonus is applied.
- **Scenarios (research framing, not probabilities):**
  - **Conservative:** short passing plus a run-heavy plan. Rudolph roughly 150–190 yards, with Jaylen Warren and the RBs carrying volume.
  - **Neutral:** about his 200-yard career norm.
  - **Aggressive:** PIT trails, 35+ attempts, 230–270 yards, more interception risk.

## 4. Research-only watchlist (NOT qualifying)
These come from the prospective research log (`research/integration`, created 18:18:58Z, before kickoff). They are research-only, not production, and have no market comparison, because no prop prices are available for free.

| Player | Research output | Why it can't qualify |
|---|---|---|
| Bo Nix pass yds | median 206 (10–90%: 77–305) | research model only; no price; weather unverified |
| Jaylen Warren rush yds | median 59 (21–118); research anytime TD 0.296 | research only; game script with Rudolph is uncertain |
| Courtland Sutton, RJ Harvey anytime TD | 0.246 / 0.251 (research TD model) | the TD model's gain is market information (TD-BASELINES); no price |
| Jonah Coleman rush yds | median 42 | research only |
| **PIT QB / passing-game rows** | **INVALID.** The log predicted Aaron Rodgers (trailing mean 207 yds; pass TD 1+ 0.606). He was benched, not injured, so the injury-report filter did not remove him. | QB-change blind spot (see §6) |

## 5. Markets (free quotes only; break-even from American odds)
| Market | Price | Break-even | Note |
|---|---|---|---|
| DEN ML | −245 (FanDuel) | 71.0% | No-vig pair with PIT +200: DEN 68.1%. No validated model probability, so no EV. |
| PIT ML | +200 | 33.3% | No-vig 31.9% |
| DEN −4.5 / total 36.5 | price not captured | — | no model probability |

Player props (passing, rushing and receiving yards, receptions, TDs) have **no free prices**, so nothing can be computed. Send FanDuel screenshots to price them. Even then they would be research-only unless r7 is run, which needs authorized credits.

## 6. Model versus football analysis, and a known gap
- **Football read (an assumption, not a statistic):** a low total (36.5) and a backup-quality QB favour a field-position game. Denver's defence against Rudolph's career 6.8 YPA, with Highsmith out on PIT's side, fits DEN being favoured. The market already reflects this.
- **Gap found:** the research prospective log keys "starter" on the trailing QB and only removes Out/Doubtful injury-report players. A performance benching is invisible to it. This should become a queue task: detect QB changes from depth charts or announcements before predicting. It is not fixed now.
