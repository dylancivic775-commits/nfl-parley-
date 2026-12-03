# Handoff: tonight's prediction, KC @ LA (TNF, 2026-12-03, 8:15 PM ET), plus open work

Written 2026-12-03 ~19:00Z by Claude, because the session usage limit is close. Research only: opinion, no proven edge.
**Paid credits consumed so far: 0. No paid request is running. Do not start paid pulls** unless the gateway has been activated
and verified (see section 4).

## 1. Completed research (do not repeat it)
- **Matchup:** `2026_13_KC_LA`, Thursday 20:15 ET, SoFi Stadium (dome; weather not a factor).
- **Market:** consensus KC −1.5 (FanDuel reported at −2.5 by CLEATZ), total 42.5–44.5 depending on source. nflverse
  `games.csv` (fetched ~17:00Z): ML KC −116 / LA −102, spread −1.5, total 43.5. KC opened as an underdog around +3.5;
  money moved to KC.
- **Injuries** (web, ~17:00–18:30Z; re-check at ~22:45Z when inactives post):
  - LA: Davante Adams OUT (hamstring), Puka Nacua on IR (knee), C Coleman Shelton OUT. Kyren Williams turf toe, limited,
    expected to play. Stafford and Higbee have no designation.
  - KC: RT Jaylon Moore OUT, RG Trey Smith OUT, G Ezeudu Q, WR Jalen Royals OUT, DT Norman-Lott OUT. Kenneth Walker III
    returns (groin, off the report). Kelce has a back injury from Thanksgiving but practised fully. Mahomes has knee and
    elbow listings but practised fully.
- **Team efficiency** (pbp through week 12; `team_kcla.py`):
  - KC offence EPA/play +0.127 (#5); last 5 games +0.156. KC defence −0.085 (#3).
  - LA offence +0.075 (#8). LA defence −0.101 (#1); last 5 games −0.228.
  - Sack rate allowed: KC 3.5% (#1), LA 3.8% (#3).
  - Neutral-situation pass rate over expected: KC +5.2%, LA +4.6%. LA plays/game 67.0 (#2).
- **Game model** (analog model, KC fav 1.5, total 43.5): KC 22.5 – LA 21.0, KC win 55.5%, KC −1.5 covers 53.2%,
  Over 43.5 47.3%. That's within model error of the market, so no game-line edge.
- **Player projections** (V2 compound workload engine, 100,000 simulations each; `projections.csv`, `curves.csv`):
  - Mahomes median 244 passing yards (10–90%: 137–385); Stafford median 236 (133–368).
  - Walker median 87 rushing yards, but ⚠ his workload split with Emmett Johnson is uncertain (Johnson ran for 101, 105
    and 72 while Walker was out).
  - Kelce median 46 receiving yards, 4 catches.
  - The model only partly reflects Nacua and Adams being out, so LA receivers (Mumpfield, Higbee) may be undervalued.
- **Published prop prices found** (`lines_media.csv`; NOT FanDuel): Stafford 210+ passing at −124 (Athlon); Stafford
  Under 215.5 at −112 (TheLines); Josh Downs Under 3.5 catches at −116 (ProphetX via BettingPros). The model rates
  Stafford 210+ at about 61% vs 55% implied: a research lean, opinion only.
- **Sources:** Yahoo, Heavy, SI, CBS Sports, Covers, CLEATZ, Action Network, Athlon, TheLines, BettingPros and
  Yardbarker. The links are in the session transcript.

## 2. Outstanding analytical tasks (in order)
1. Re-check inactives (~6:45 PM ET) and Walker vs E. Johnson usage news.
2. Run the `/predict` orchestrator (section 3) to produce the formal 7-section report and record the pregame ledger
   entries **before 01:15Z**. The ledger refuses entries after kickoff.
3. Run four independent reviews (quantitative; football matchup and personnel; sportsbook market; risk and model
   validation), each given only the report, then a synthesis.
4. If the owner supplies FanDuel prices, pass them as `--lines` (CSV format in `research/v2/README.md`).
5. After the game: `predict.py review --game 2026_13_KC_LA` to settle the ledger.

## 3. Commands (no paid credits)
```
git fetch origin handoff/tonight-prediction skills/predict
git checkout handoff/tonight-prediction          # V2 platform + these artifacts
python -m nflbet.cli fetch-data                  # free nflverse refresh
python -m nflbet.research_data fetch --first 2026 --last 2026   # free pbp/snaps/depth charts
sh scripts/run_py.sh research/v2/build.py        # rebuild data/research/v2/player_games.parquet (not committed)
# Recreate projections (paths inside core.py/run.py point at /home/user/...; edit D= and sys.path to your checkout):
python research/handoff_kcla_20261203/run.py
python research/handoff_kcla_20261203/team_kcla.py   # edit its pbp path to data/research/raw/pbp/pbp_2026.csv.gz
# Orchestrator (UNREVIEWED, on skills/predict commit dd279be):
git checkout skills/predict
python research/v2/predict.py resolve tonight
python research/v2/predict.py run --game 2026_13_KC_LA --lines research/handoff_kcla_20261203/lines_media.csv --sims 100000
```
Never run `python -m nflbet.cli rundown` without `--no-pull` (paid).

## 4. Work-in-progress and status
| Item | Branch | Status |
|---|---|---|
| V2 platform (Stages 1, 2, 5, 7, docs) | `research/v2-foundation`, `-workload`, `-market` | Reviewed; pushed; not merged |
| MoneyLine gateway (separate private repo design) | `infra/moneyline-gateway` | **Reviewed PASS; FROZEN; pushed; NOT activated.** The owner activation guide is `docs/MONEYLINE_GATEWAY_OWNER_CHANGES.md` (steps 0–7). Until step 7 passes, use free data only. |
| `/predict` skill + orchestrator | `skills/predict` | **Committed and pushed, awaiting independent review** (task `SKILL-PREDICT`). Includes `.claude/skills/predict/SKILL.md`, `research/v2/predict.py` (resolve/run/review/refresh; `--gateway` off by default), 8 tests; 494 suite tests passed. Unverified: live `refresh`, `--lines` ranking path, and the gateway CLI output parsing (check against `scripts/moneyline_gateway.py` once that branch is merged). |
| Tonight's formal report, ledger entries, independent reviews | — | **Not done** (see section 2) |

## 5. Rules to keep
No real bets; label everything "opinion, no proven edge"; same-game parlays disabled; no merging to main without the
owner; no paid credits outside the activated gateway; spending policy 15/30/100/150; never commit keys or large data.
