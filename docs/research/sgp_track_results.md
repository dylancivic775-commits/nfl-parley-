# SGP research track: first results (free local data only)

Paper research. No historical alt-line or same-game-parlay prices exist locally, so **nothing here is an EV,
edge or profitability claim**, and no pick is validated. Observation #1 (2026-11-26 CHI@DET, a win) is one data
point and establishes nothing. Reproduce: `sh scripts/run_py.sh -m nflbet.sgp_track analyze` (about 35 s,
reads `data/raw`, no network). Raw data covers 2018-2026 regular seasons (2026 partial).

Log: `research/sgp_track/sgp_log.csv` (CLI: `python -m nflbet.sgp_track add|settle|seed|list`). Entries are
rejected if built at or after kickoff; missing quoted odds are flagged `NO_QUOTED_ODDS`. Observation #1 is seeded
from the preserved `research/manual_parlays/manual_parlays.csv` (unchanged); its build time was never recorded, so
it carries `built_time_unknown` and cannot be confirmed as prospective.

## (a) Alt-line probability P(stat >= X)
Method: mu = mean of the player's previous up to 6 games (current game excluded). Rows are kept only if the
player's trailing-6 mean volume (attempts >= 15, targets >= 3, carries >= 6) and mu clear fixed floors, so
selection uses pregame information only (same-game volume is never used). Probability = share of historical
ratios y/mu at or above X/mu, where the ratio pool comes only from **earlier seasons** (walk-forward by season,
test seasons 2022-2026). Lines X = floor(k*mu)+0.5 for k in 0.7, 1.0, 1.3, 1.6 (fixed in advance, not tuned).
Baseline: the raw pool of y values for that position, ignoring the player.

Result (n = 2292 QB, 3401 RB, 7660 WR/TE rows per line): calibration is reasonable. Mean predicted probability
is within 1.5 points of the hit rate in every bucket (largest gaps: QB pass yds k=0.7 79.4% vs 78.1%; RB rush yds
k=0.7 58.4% vs 59.3%; k=1.6 16.1% vs 15.3%). Skill over the player-blind baseline is **modest**: Brier skill about
2-6% for QB pass yds at k=0.7-1.3 (11% at k=1.6 on a small ~5% tail rate), 5-9% for RB rush yds and 5-8% for
WR/TE rec yds. It is positive in every bucket, but this is probability estimation only; whether a book prices alt
lines better or worse is unknown.
Caveats: trailing mean ignores opponent, game script and injuries; the 2026 season is partial; rows are
not independent (same players across weeks).

## (b) Workload redistribution when the top holder is Out
Holder = top trailing-4-game target (WR/TE/RB) or carry (RB) holder from the team's previous game, with at least
20% prior share. Event = holder on the injury report as Out and recorded no usage; control = holder played.
Metric = mean change in share (this week vs trailing share) for the other players with prior share >= 8%; the
difference event minus control is bootstrapped (2000 resamples, 95% CI).

- Targets: 91 events, 3648 controls. Others' share change differs by +2.9 pts (CI +2.0 to +3.6); same-position
  others +4.0 pts (CI +2.4 to +5.7). The holder averaged a 27% prior share, so only a modest part of it is absorbed by
  the listed others (rest goes to lower-share players, unlisted players and fewer targets).
- Carries: 90 events, 2248 controls. Others' share change differs by +20.7 pts (CI +16.3 to +24.9), holder prior share about 59%.
  Roughly a third of the vacated carry share lands on the listed RBs.

Level of event/control means is offset (controls are negative) because shares are normalised by the prior
game's roster and the team total includes non-listed players; only the event-minus-control difference is meaningful.
Events are few, concentrated in specific teams/seasons, and 'Out' is known only on the Friday report; the result is a
usage shift, not a yards or probability estimate.

## (c) Same-game correlations (Pearson, n games, Fisher 95% CI)
Receivers and RB are chosen by trailing usage before the game (no selection on the outcome).
| Pair | n | r | 95% CI |
|---|---|---|---|
| QB pass yds vs WR1 rec yds | 3886 | 0.47 | 0.44 to 0.49 |
| QB pass yds vs TE1 rec yds | 3733 | 0.33 | 0.31 to 0.36 |
| RB1 rush yds vs own QB pass yds | 3827 | -0.10 | -0.13 to -0.07 |
| Opposing QBs pass yds | 2238 | 0.15 | 0.11 to 0.19 |

Positive QB-receiver and opposing-QB correlations are clear and not small; RB rushing vs own passing is weakly negative. Correlation is
linear on yardage and says nothing about threshold events at alt lines, tails or how a book prices a combined leg.
Pass-yards pairs are mechanically linked (the receiver's yards are part of the QB's total), so r overstates
independent information. Fisher CIs assume independent games.

## Not done / not established
No price data, so no EV, break-even or edge comparison. No game-script (spread, total, weather) conditioning. No injury
status other than 'Out'. No claim that any approach beats the market.

## Wager categories and reconciliation (STAGE1-LOG)
Every wager has one category (`nflbet/sgp_track/summary.py`; `python -m nflbet.sgp_track summary`):
`verified_pregame` (built time known, before kickoff), `unverified_time` (`built_time_unknown`), `live` (excluded file).
Pregame performance uses `verified_pregame` only; the others are reported separately and never combined.
This resolves reviewer finding F1 (POSTGAME-1126). Nothing here shows any edge; n is tiny.

Reconciliation against `review_requests/POSTGAME-1126.wagers.md` (screenshots):
| # | Wager | Legs (screenshot / log) | Stake | Return (screenshot / log) | Result | Category |
|---|---|---|---|---|---|---|
| 1 | PHI@DAL +248 | 5 / 5 | 5 / 5 | 0 / 0 | loss | live |
| 2 | CHI@DET +612 (obs. #1) | 7 / 7 | 5 / 5 | 35.61 / 35.61 | win | unverified_time |
| 3 | KC@BUF EJ anytime TD -160 | 1 / 1 | 5 / 5 | 8.13 / 8.12 | win | verified_pregame |
| 4 | PHI@DAL +288 | 3 / 3 | 5 / 5 | 0 / 0 | loss | unverified_time |
| 5 | KC@BUF +274 | 8 / 8 | 5 / 5 | 0 / 0 | loss | unverified_time |
| 6 | KC@BUF +248 | 2 / 2 | 5 / 5 | 0 / 0 | loss | verified_pregame |
| 7 | SGP+ +421 | 3 / 3 (2 + 1) | 5 / 5 | 0 / 0 | loss | verified_pregame |
| Total | 7 wagers | 29 / 29 | 35 / 35 | 43.74 / 43.73 | 2 W, 5 L | 3 / 3 / 1 |

Per category (stake / return / net): verified_pregame 15.00 / 8.12 / -6.88 (3 wagers, 6 legs, 1 W 2 L);
unverified_time 15.00 / 35.61 / +20.61 (3 wagers, 18 legs, 1 W 2 L); live 5.00 / 0.00 / -5.00 (1 wager, 5 legs).

Discrepancies (flagged, not fixed):
1. Wager 3 return: screenshot $8.13, log-derived $8.12. The log stores decimal odds 1.625 (stake x odds = 8.125); the
   screenshot payout is rounded up by the book. Total 43.74 vs 43.73 follows. Cosmetic; the log has no payout column.
2. The live row has an empty `settled_at` although its result (loss) is recorded.
3. Wager 7 is a cross-game ticket (KC@BUF + PHI@DAL); the log uses the earlier kickoff (16:30), so its "before kickoff"
   test is against that game only.
4. Wager 6's category rests on the screenshot-read 7:53 PM ET time; wagers 2, 4, 5 have no readable time at all.
