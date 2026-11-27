# Data availability matrix (STAGE2-DATA)

Generated 2026-11-27 18:18 UTC by `python -m nflbet.research_data availability` from the files actually downloaded under `data/research/` (gitignored; not committed). Research only; no production file or gate changed. Numbers below are computed, not assumed. Nothing was purchased and no paid API was called.

## Licences and attribution
- nflverse data: CC-BY 4.0 (credit nflverse). FTN charting (2022+ `ftn_charting`) and FTN-provided participation (2023+) are CC-BY-SA 4.0 (credit FTN Data via nflverse); share-alike applies to derivatives.
- Open-Meteo: CC BY 4.0, free for non-commercial use only; attribution required. No key.
- Source: https://github.com/nflverse/nflverse-data/releases ; dictionaries https://nflreadr.nflverse.com

## Dataset x season matrix
Missingness = share of rows with a null in the key field. `dups` = duplicate natural-key rows found (first kept in analysis; the raw cache is untouched). Status `missing` = HTTP 404 (not published); recorded, not fatal.

### pbp
- URL: `https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_{season}.csv.gz`
- Licence: CC-BY 4.0 (nflverse). Update: in-season nightly. Natural key: `game_id, play_id`.
- Pregame availability: postgame (outcomes of plays); only prior-game aggregates are pregame.

| season | status | rows | dups | schema | null posteam | null yardline_100 | null epa | null play_type |
|---|---|---|---|---|---|---|---|---|
| 2018 | ok | 47,109 | 0 | ok | 5.4% | 7.1% | 1.2% | 3.0% |
| 2019 | ok | 47,260 | 0 | ok | 5.2% | 6.9% | 1.2% | 2.9% |
| 2020 | ok | 47,705 | 0 | ok | 5.3% | 6.9% | 1.1% | 2.8% |
| 2021 | ok | 49,922 | 0 | ok | 5.5% | 7.1% | 1.1% | 2.9% |
| 2022 | ok | 49,434 | 0 | ok | 5.5% | 7.2% | 1.1% | 2.9% |
| 2023 | ok | 49,665 | 0 | ok | 5.3% | 7.0% | 1.1% | 2.9% |
| 2024 | ok | 49,492 | 0 | ok | 5.5% | 7.2% | 1.2% | 2.9% |
| 2025 | ok | 48,771 | 0 | ok | 5.6% | 7.3% | 1.2% | 3.0% |
| 2026 | ok | 29,177 | 0 | ok | 5.4% | 7.1% | 1.1% | 2.9% |

### player_stats
- URL: `https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{season}.csv`
- Licence: CC-BY 4.0 (nflverse). Update: in-season nightly. Natural key: `player_id, season, week`.
- Pregame availability: postgame for that week; prior weeks only.

| season | status | rows | dups | schema | null player_id | null team | null position |
|---|---|---|---|---|---|---|---|
| 2018 | ok | 17,414 | 0 | ok | 0.1% | 0.0% | 0.1% |
| 2019 | ok | 17,362 | 0 | ok | 0.1% | 0.0% | 0.1% |
| 2020 | ok | 17,602 | 0 | ok | 0.1% | 0.0% | 0.1% |
| 2021 | ok | 18,969 | 0 | ok | 0.1% | 0.0% | 0.1% |
| 2022 | ok | 18,831 | 0 | ok | 0.1% | 0.0% | 0.1% |
| 2023 | ok | 18,643 | 0 | ok | 0.1% | 0.0% | 0.1% |
| 2024 | ok | 18,983 | 0 | ok | 0.1% | 0.0% | 0.1% |
| 2025 | ok | 19,422 | 0 | ok | 0.1% | 0.0% | 0.1% |
| 2026 | ok | 11,612 | 0 | ok | 0.1% | 0.0% | 0.1% |

### weekly_rosters
- URL: `https://github.com/nflverse/nflverse-data/releases/download/weekly_rosters/roster_weekly_{season}.csv`
- Licence: CC-BY 4.0 (nflverse). Update: in-season nightly. Natural key: `gsis_id, season, week`.
- Pregame availability: snapshot timestamp not guaranteed; treat as pregame only for prior weeks.

| season | status | rows | dups | schema | null gsis_id | null position | null status |
|---|---|---|---|---|---|---|---|
| 2018 | ok | 52,238 | 0 | ok | 0.1% | 0.0% | 0.0% |
| 2019 | ok | 51,632 | 13 | ok | 0.0% | 0.0% | 0.0% |
| 2020 | ok | 44,130 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2021 | ok | 46,696 | 0 | ok | 0.1% | 0.0% | 0.0% |
| 2022 | ok | 46,163 | 0 | ok | 0.1% | 0.0% | 0.0% |
| 2023 | ok | 45,655 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2024 | ok | 46,579 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2025 | ok | 46,849 | 0 | ok | 0.1% | 0.0% | 0.0% |
| 2026 | ok | 29,272 | 0 | ok | 0.0% | 0.0% | 0.0% |

### depth_charts
- URL: `https://github.com/nflverse/nflverse-data/releases/download/depth_charts/depth_charts_{season}.csv`
- Licence: CC-BY 4.0 (nflverse). Update: in-season nightly. Natural key: `season, week, club_code, gsis_id, depth_position, formation`.
- Pregame availability: 2018-2024: weekly chart, no timestamp (pregame status unverifiable). 2025+: timestamped snapshots (dt), pregame only if dt < kickoff.

- Format change: from 2025 the file layout differs (natural key `dt, team, pos_abb, pos_slot, pos_rank, gsis_id`; required `dt, team, player_name, gsis_id, pos_abb, pos_slot, pos_rank`). Validated per season against the matching schema; `-` in a null column means the field does not exist in that season's layout.

| season | status | rows | dups | schema | null gsis_id | null depth_team | null depth_position | null dt | null pos_abb |
|---|---|---|---|---|---|---|---|---|---|
| 2018 | ok | 36,560 | 670 | ok | 0.0% | 0.0% | 0.0% | - | - |
| 2019 | ok | 36,308 | 697 | ok | 0.0% | 0.0% | 0.0% | - | - |
| 2020 | ok | 36,168 | 819 | ok | 0.0% | 0.0% | 0.0% | - | - |
| 2021 | ok | 37,487 | 834 | ok | 0.0% | 0.0% | 0.0% | - | - |
| 2022 | ok | 37,780 | 946 | ok | 0.0% | 0.0% | 0.0% | - | - |
| 2023 | ok | 37,327 | 899 | ok | 0.0% | 0.0% | 0.0% | - | - |
| 2024 | ok | 37,312 | 927 | ok | 0.0% | 0.0% | 0.0% | - | - |
| 2025 | ok | 554,215 | 0 | ok | 1.0% | - | - | 0.0% | 0.0% |
| 2026 | ok | 848,315 | 0 | ok | 2.8% | - | - | 0.0% | 0.0% |

### snap_counts
- URL: `https://github.com/nflverse/nflverse-data/releases/download/snap_counts/snap_counts_{season}.csv`
- Licence: CC-BY 4.0 (nflverse). Update: in-season nightly. Natural key: `game_id, pfr_player_id`.
- Pregame availability: postgame.

| season | status | rows | dups | schema | null pfr_player_id | null offense_snaps | null offense_pct |
|---|---|---|---|---|---|---|---|
| 2018 | ok | 23,877 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2019 | ok | 23,862 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2020 | ok | 24,999 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2021 | ok | 26,468 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2022 | ok | 26,381 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2023 | ok | 26,540 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2024 | ok | 26,615 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2025 | ok | 26,613 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2026 | ok | 15,589 | 0 | ok | 0.0% | 0.0% | 0.0% |

### injuries
- URL: `https://github.com/nflverse/nflverse-data/releases/download/injuries/injuries_{season}.csv`
- Licence: CC-BY 4.0 (nflverse). Update: in-season nightly. Natural key: `season, week, team, gsis_id`.
- Pregame availability: final report before kickoff is pregame; no publication timestamp in file.

| season | status | rows | dups | schema | null gsis_id | null report_status | null practice_status |
|---|---|---|---|---|---|---|---|
| 2018 | ok | 5,133 | 0 | ok | 0.0% | 52.7% | 0.0% |
| 2019 | ok | 5,392 | 0 | ok | 0.0% | 53.0% | 0.0% |
| 2020 | ok | 5,661 | 0 | ok | 0.0% | 55.2% | 0.0% |
| 2021 | ok | 5,587 | 0 | ok | 0.0% | 54.1% | 0.0% |
| 2022 | ok | 5,682 | 0 | ok | 0.0% | 51.7% | 0.0% |
| 2023 | ok | 5,599 | 0 | ok | 0.0% | 51.4% | 0.0% |
| 2024 | ok | 6,215 | 2 | ok | 0.0% | 54.5% | 0.0% |
| 2025 | ok | 6,068 | 0 | ok | 0.0% | 54.1% | 0.7% |
| 2026 | ok | 3,824 | 0 | ok | 0.0% | 58.7% | 0.1% |

### pbp_participation
- URL: `https://github.com/nflverse/nflverse-data/releases/download/pbp_participation/pbp_participation_{season}.csv`
- Licence: CC-BY-SA 4.0 (FTN Data via nflverse) for 2023+. Update: after season end (2023+, FTN). Natural key: `nflverse_game_id, play_id`.
- Pregame availability: postgame (who was on field on each play).

| season | status | rows | dups | schema | null offense_players | null defense_players | null offense_formation |
|---|---|---|---|---|---|---|---|
| 2018 | ok | 47,875 | 0 | ok | 8.7% | 8.7% | 27.9% |
| 2019 | ok | 48,034 | 0 | ok | 8.4% | 8.4% | 26.9% |
| 2020 | ok | 48,513 | 0 | ok | 8.6% | 8.6% | 26.9% |
| 2021 | ok | 50,714 | 0 | ok | 8.7% | 8.6% | 27.0% |
| 2022 | ok | 50,150 | 0 | ok | 8.6% | 8.6% | 26.6% |
| 2023 | ok | 46,168 | 0 | ok | 0.0% | 0.0% | 19.9% |
| 2024 | ok | 45,919 | 0 | ok | 0.0% | 0.0% | 20.1% |
| 2025 | ok | 45,184 | 0 | ok | 0.0% | 0.0% | 20.2% |
| 2026 | missing | - | - | - | - | - | - |

### players
- URL: `https://github.com/nflverse/nflverse-data/releases/download/players/players.csv`
- Licence: CC-BY 4.0 (nflverse). Update: daily. Natural key: `gsis_id`.
- Pregame availability: pregame (identity table).

| season | status | rows | dups | schema | null gsis_id | null pfr_id | null position |
|---|---|---|---|---|---|---|---|
| all | ok | 24,872 | 0 | ok | 0.0% | 8.7% | 0.0% |

### schedules
- URL: `https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv`
- Licence: CC-BY 4.0 (nflverse). Update: in-season nightly. Natural key: `game_id`.
- Pregame availability: schedule fields pregame; scores/temp/wind are postgame observations.

| season | status | rows | dups | schema | null stadium_id | null roof | null gametime | null temp | null wind | null home_score |
|---|---|---|---|---|---|---|---|---|---|---|
| all | ok | 2,499 | 0 | ok | 0.0% | 0.6% | 0.0% | 42.3% | 42.3% | 4.2% |

### ftn_charting
- URL: `https://github.com/nflverse/nflverse-data/releases/download/ftn_charting/ftn_charting_{season}.csv`
- Licence: CC-BY-SA 4.0 (FTN Data via nflverse). Update: within ~48h after each game. Natural key: `nflverse_game_id, nflverse_play_id`.
- Pregame availability: postgame (charted after the game).

| season | status | rows | dups | schema | null is_play_action | null is_screen_pass | null n_blitzers |
|---|---|---|---|---|---|---|---|
| 2022 | ok | 41,643 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2023 | ok | 48,225 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2024 | ok | 48,031 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2025 | ok | 47,316 | 0 | ok | 0.0% | 0.0% | 0.0% |
| 2026 | ok | 27,636 | 0 | ok | 0.0% | 0.0% | 0.0% |

### Notable issues found (computed)
- pbp_participation 2026: missing
- weekly_rosters 2019: 13 duplicate natural-key rows
- depth_charts 2018: 670 duplicate natural-key rows
- depth_charts 2019: 697 duplicate natural-key rows
- depth_charts 2020: 819 duplicate natural-key rows
- depth_charts 2021: 834 duplicate natural-key rows
- depth_charts 2022: 946 duplicate natural-key rows
- depth_charts 2023: 899 duplicate natural-key rows
- depth_charts 2024: 927 duplicate natural-key rows
- injuries 2024: 2 duplicate natural-key rows


### Audit summary (computed, WEATHER-2)
Season coverage 2018-2026 (or the dataset's first season), key-field completeness, duplicate counts and the leakage registry's default verdict. `pregame (registry default)` is for fields not individually registered; individually registered fields (e.g. `injuries.report_status`) can differ.

| dataset | seasons ok / expected | not ok | rows | dup rows | schema issues | worst null rate (field, season) | pregame (registry default) |
|---|---|---|---|---|---|---|---|
| pbp | 9/9 | - | 418,535 | 0 | - | posteam 5.6% (2025); yardline_100 7.3% (2025); epa 1.2% (2025); play_type 3.0% (2025) | no |
| player_stats | 9/9 | - | 158,838 | 0 | - | player_id 0.1% (2019); position 0.1% (2019) | no |
| weekly_rosters | 9/9 | - | 409,214 | 13 | - | gsis_id 0.1% (2018) | no |
| depth_charts | 9/9 | - | 1,661,472 | 5,792 | - | gsis_id 2.8% (2026) | no |
| snap_counts | 9/9 | - | 220,944 | 0 | - | none | no |
| injuries | 9/9 | - | 49,161 | 2 | - | report_status 58.7% (2026); practice_status 0.7% (2025) | no |
| pbp_participation | 8/9 | 2026:missing | 382,557 | 0 | - | offense_players 8.7% (2018); defense_players 8.7% (2018); offense_formation 27.9% (2018) | no |
| players | 1/1 | - | 24,872 | 0 | - | pfr_id 8.7% (all) | yes |
| schedules | 1/1 | - | 2,499 | 0 | - | roof 0.6% (all); temp 42.3% (all); wind 42.3% (all); home_score 4.2% (all) | yes |
| ftn_charting | 5/5 | - | 212,851 | 0 | - | none | no |

Depth charts: 2018-2024 use the weekly layout (season, week, club_code, formation, depth_position, no timestamp). 2025-2026 are a different product, timestamped snapshots (`dt`, `team`, `pos_abb`, `pos_slot`, `pos_rank`) with no season/week/club_code/formation columns. They are validated against their own schema (not coerced into the old one); the per-season matrix states which key applies. Only the 2025+ layout can be made pregame (`dt` < kickoff via `depth_chart_pregame_ok(date_col='dt')`).

Audit vs the earlier (STAGE2-DATA) matrix: statuses, row counts and duplicate counts are unchanged (all 10 datasets present for every published season; only `pbp_participation` 2026 is unpublished/404). One correction: the stage-2 `depth_charts` 2025-2026 'schema issue' was a validator limitation, not bad data, and is resolved by the per-season schema above (0 duplicates, `gsis_id` null 1.0% / 2.8%). Caveat for modelling: `injuries.report_status` is null for 58.7% of 2026 rows (practice-only entries), so completeness there reflects the report format, not a download defect.

Provenance (url, sha256, fetch time) for every file is in `data/research/provenance.jsonl`.

## Passing, rushing, receiving, red-zone and goal-line opportunities (derived from pbp)
Red zone = `yardline_100 <= 20`, goal line = `yardline_100 <= 5`, over pass-attempt and rush-attempt plays (REG+POST). Player attribution uses `rusher_player_id` / `receiver_player_id`. Derived opportunity counts are postgame facts; only trailing aggregates of earlier games are pregame features.

| season | games | pass+rush plays | RZ plays (<=20) | RZ rush | RZ pass | GL plays (<=5) | GL rush | GL pass | RZ rush w/ rusher id | RZ pass w/ target id |
|---|---|---|---|---|---|---|---|---|---|---|
| 2018 | 267 | 33,787 | 4,938 | 2,257 | 2,681 | 1,353 | 710 | 643 | 2,257 | 2,410 |
| 2019 | 267 | 34,015 | 4,992 | 2,292 | 2,700 | 1,382 | 735 | 647 | 2,292 | 2,366 |
| 2020 | 269 | 34,775 | 5,523 | 2,666 | 2,857 | 1,622 | 888 | 734 | 2,666 | 2,549 |
| 2021 | 285 | 36,250 | 5,730 | 2,671 | 3,059 | 1,571 | 819 | 752 | 2,671 | 2,742 |
| 2022 | 284 | 35,937 | 5,382 | 2,605 | 2,777 | 1,457 | 793 | 664 | 2,605 | 2,467 |
| 2023 | 285 | 36,129 | 5,404 | 2,719 | 2,685 | 1,430 | 802 | 628 | 2,719 | 2,351 |
| 2024 | 285 | 35,563 | 5,613 | 2,777 | 2,836 | 1,551 | 857 | 694 | 2,777 | 2,460 |
| 2025 | 285 | 35,166 | 5,584 | 2,745 | 2,839 | 1,499 | 830 | 669 | 2,745 | 2,492 |
| 2026 | 167 | 20,849 | 3,275 | 1,620 | 1,655 | 895 | 535 | 360 | 1,620 | 1,462 |

## Stadium characteristics and weather
Stadium table is built from schedules (`stadium_id`, `roof`, `location`) joined with the checked-in `nflbet/research_data/stadium_coords.csv`. Coordinates are author-compiled from public venue locations (about 100 m), NOT machine-verified in this run; each row has a confidence flag and `low`/`medium` rows (mostly neutral-site international venues) are uncertain. Roof is per game (retractable venues vary).

| stadium_id | latest name | games 2018+ | roof values | lat | lon | confidence |
|---|---|---|---|---|---|---|
| ATL97 | Mercedes-Benz Stadium | 74 | closed:52|open:19 | 33.7554 | -84.401 | high |
| BAL00 | M&T Bank Stadium | 80 | outdoors:80 | 39.278 | -76.6227 | high |
| BOS00 | Gillette Stadium | 78 | outdoors:78 | 42.0909 | -71.2643 | high |
| BUF00 | Highmark Stadium | 82 | outdoors:82 | 42.7738 | -78.787 | high |
| CAR00 | Bank of America Stadium | 75 | outdoors:75 | 35.2258 | -80.8528 | high |
| CHI98 | Soldier Field | 77 | outdoors:77 | 41.8623 | -87.6167 | high |
| CIN00 | Paycor Stadium | 76 | outdoors:76 | 39.0955 | -84.5161 | high |
| CLE00 | Huntington Bank Field | 75 | outdoors:75 | 41.5061 | -81.6995 | high |
| DAL00 | AT&T Stadium | 77 | closed:72|open:3 | 32.7473 | -97.0945 | high |
| DEN00 | Empower Field at Mile High | 77 | outdoors:77 | 39.7439 | -105.0201 | high |
| DET00 | Ford Field | 78 | dome:78 | 42.34 | -83.0456 | high |
| FRA00 | Deutsche Bank Park | 2 | outdoors:2 | 50.0686 | 8.6455 | medium |
| GER00 | Allianz Arena | 2 | outdoors:2 | 48.2188 | 11.6247 | medium |
| GNB00 | Lambeau Field | 78 | outdoors:78 | 44.5013 | -88.0622 | high |
| HOU00 | Reliant Stadium | 79 | closed:72|open:4 | 29.6847 | -95.4107 | high |
| IND00 | Lucas Oil Stadium | 75 | closed:59|open:13 | 39.7601 | -86.1639 | high |
| JAX00 | EverBank Stadium | 71 | outdoors:71 | 30.3239 | -81.6373 | high |
| KAN00 | GEHA Field at Arrowhead Stadium | 88 | outdoors:88 | 39.0489 | -94.4839 | high |
| LAX01 | SoFi Stadium | 120 | dome:120 | 33.9535 | -118.3392 | high |
| LAX97 | StubHub Center | 14 | outdoors:14 | 33.8644 | -118.2611 | medium |
| LAX99 | Los Angeles Memorial Coliseum | 16 | outdoors:16 | 34.0141 | -118.2879 | high |
| LON00 | Wembley Stadium | 9 | outdoors:9 | 51.556 | -0.2796 | medium |
| LON02 | Tottenham Hotspur Stadium | 11 | outdoors:11 | 51.6043 | -0.0662 | medium |
| MAD01 | Bernabeu | 1 | closed:1 | 40.4531 | -3.6883 | medium |
| MEL00 | Melbourne Cricket Ground | 1 | dome:1 | -37.82 | 144.9834 | low |
| MEX00 | Estadio Banorte | 3 | outdoors:3 | 19.3029 | -99.1505 | medium |
| MIA00 | Hard Rock Stadium | 76 | outdoors:76 | 25.958 | -80.2389 | high |
| MIN01 | U.S. Bank Stadium | 75 | dome:75 | 44.9737 | -93.2575 | high |
| MUN01 | FC Bayern Munich Stadium | 1 | dome:1 | 48.2188 | 11.6247 | medium |
| NAS00 | Nissan Stadium | 76 | outdoors:76 | 36.1665 | -86.7713 | high |
| NOR00 | Caesars Superdome | 78 | dome:78 | 29.9511 | -90.0812 | high |
| NYC01 | MetLife Stadium | 150 | outdoors:150 | 40.8135 | -74.0745 | high |
| OAK00 | Ring Central Coliseum | 14 | outdoors:14 | 37.7516 | -122.2005 | high |
| PAR00 | Stade de France | 1 | dome:1 | 48.9245 | 2.3601 | medium |
| PHI00 | Lincoln Financial Field | 81 | outdoors:81 | 39.9008 | -75.1675 | high |
| PHO00 | State Farm Stadium | 79 | closed:65|open:9 | 33.5276 | -112.2626 | high |
| PIT00 | Acrisure Stadium | 77 | outdoors:77 | 40.4468 | -80.0158 | high |
| RIO00 | Maracana Stadium | 1 | open:1 | -22.9121 | -43.2302 | medium |
| SAO00 | Arena Corinthians | 1 | outdoors:1 | -23.5454 | -46.4742 | medium |
| SEA00 | Lumen Field | 78 | outdoors:78 | 47.5952 | -122.3316 | high |
| SFO01 | Levi's Stadium | 78 | outdoors:78 | 37.403 | -121.97 | high |
| TAM00 | Raymond James Stadium | 79 | outdoors:79 | 27.9759 | -82.5033 | high |
| VEG00 | Allegiant Stadium | 60 | dome:60 | 36.0909 | -115.1833 | high |
| WAS00 | Northwest Stadium | 75 | outdoors:75 | 38.9076 | -76.8645 | high |

### Weather sources and leakage status
| source | fields | availability | status |
|---|---|---|---|
| Open-Meteo historical-forecast API (archived model forecasts) | wind_speed_10m, wind_gusts_10m, precipitation, temperature_2m (hourly, kickoff hour, GMT) | 2022+ | **pregame-available** (registered `weather.forecast_*`). Caveat: this API stitches the early hours of successive model runs, so lead time is short and values are close to analysis; treat as a short-lead forecast, not a day-ahead one. |
| Open-Meteo archive (ERA5 reanalysis) | same | 1940+ | **postgame**; not ingested here (daily rate limit was exceeded in this environment); any use must go to `actual_*` columns, which the guard rejects |
| schedules `temp`, `wind` | observed | partial | **postgame** |

### Forecast backfill coverage (as of the last `weather` run)
- Outdoor/open-roof games from 2022 with a known kickoff and already played: **892**
- Games with a stored forecast row: **226** (25.3%)
- Network requests in the last run: 1, cached reused: 32, failed: 1; stopped early: True
- Last stop reason: daily_limit: HTTPError: HTTP Error 429: Too Many Requests {"error":true,"reason":"Daily API request limit exceeded. Please try again tomorrow."}
- Missing games by reason: {'not_attempted_run_stopped': 657, 'request_failed': 9}
- Fetching: one request per (stadium, season), at most one per 2 s, exponential backoff with jitter honouring Retry-After, circuit breaker after 3 consecutive failed requests or any daily-limit message, resumable from the on-disk cache. Run `python -m nflbet.research_data weather-status` for the per-season/per-stadium view.
- Timestamp rule: the value used is the hour containing kickoff (`kickoff_utc` floored to the hour, GMT); validated per row; out-of-range values (wind 0-150 mph, gust 0-200, precip 0-10 in/h, temp -60..130 F) are rejected, never clipped. Lead time is short (see caveat above).
- Missing games have empty forecast columns; nothing was imputed. Rerun `weather` to resume from cache.

| season | games with forecast | null wind_speed | null wind_gusts | null precipitation | null temperature |
|---|---|---|---|---|---|
| 2022 | 54 | 0.0% | 0.0% | 0.0% | 0.0% |
| 2023 | 49 | 0.0% | 0.0% | 0.0% | 0.0% |
| 2024 | 43 | 0.0% | 0.0% | 0.0% | 0.0% |
| 2025 | 48 | 0.0% | 0.0% | 0.0% | 0.0% |
| 2026 | 32 | 0.0% | 0.0% | 0.0% | 0.0% |

## Historical betting lines and prop prices (survey; NOTHING WAS PURCHASED)

Source notes are vendor claims gathered 2026-11-27 and are **unverified** (no account, key or paid call was used).
Free multi-season public NFL player-prop closing-line archives were not found.

| Source | Coverage (claimed) | Books | Markets | Open/close | Alt lines | Access / price | Leakage-free eval? |
|---|---|---|---|---|---|---|---|
| nflverse `schedules` (free, already local) | 2018+ | none (unattributed consensus) | game spread/total/moneyline only | close only, no timestamp | no | free | game-level closing only, no player props |
| The Odds API (already integrated) | player-prop snapshots from ~mid-2023 on paid plans | many | many incl. alternates | timestamped snapshots | yes | paid credits (cost heavy; account out of credits) | yes in principle (timestamped) but not affordable now |
| EndzoneAPI | NFL 2023-2025 | 7 | props | open + close per prop; close = last snapshot 1-5h pre-kickoff (75 min from Oct 2026) | not stated | paid | plausible, close timing is coarse |
| PropLine | 2-yr lookback, $99 one-time backfill | not stated | graded props | open/close on graded props | not stated | paid; NFL graded props may start 2026 only | too short for multi-season |
| TheOddsGap | prop archive reportedly from Aug 2026 | not stated | props | per-prop open/close exports | not stated | paid | too short |
| OddsPapi | `/historical-odds` timestamped snapshots; free tier claims props, 3 books/call | limited on free tier | props | snapshots | not stated | free tier limited, paid above | unverified; free tier likely too limited |
| The Rundown | timestamped open/close | several | props | open/close | not stated | Pro plan | unverified |
| Own data (MoneyLine pulls, `picks/predictions.csv`) | 2026-11 onward only | MoneyLine | props | prospective | partial | already collected | yes, but tiny and prospective |

Implication: **predictive accuracy can be validated** (Brier, log loss, calibration against realised outcomes, which
need no prices), but **profitability and EV cannot be validated** without purchased, timestamped historical prop
prices (opening and closing, ideally with alternates), and no claim of positive EV or edge may be made from
free data. Closing-price benchmarks (the strongest baseline) are unavailable for props until such data is bought
or accumulated prospectively. Any purchase needs the user's explicit approval.
