# Coordinator source research (2026-11-27). Verified reachability from this environment unless marked.
## nflverse (free, GitHub releases, reachable: HTTP 200)
- pbp: releases/download/pbp/play_by_play_{season}.csv.gz (1999+; verified 2018 reachable)
- participation: releases/download/pbp_participation/pbp_participation_{season}.csv (verified 2023 reachable). Docs: 2016-2022 NGS-based participation; 2023+ provided by FTN after season end -> 2025/2026 may be missing. CC-BY-SA 4.0, credit FTN Data via nflverse for 2023+.
- depth_charts: releases/download/depth_charts/depth_charts_{season}.csv (verified 2024). Docs: by date incl. preseason; 2025+ format may differ.
- ftn_charting: 2022+, charted within 48h after each game (POSTGAME data -> never a pregame feature).
- rosters/weekly rosters, snap_counts (2012+), injuries (2009+), player ids (players.csv / ff_playerids), schedules (roof, surface, temp, wind; temp/wind often missing for recent games).
- Update cadence: in-season nightly; pbp within ~a day.
Sources: https://github.com/nflverse/nflverse-data/releases ; https://nflreadr.nflverse.com (dictionaries, data schedule)
## Weather
- Open-Meteo historical-forecast API (historical-forecast-api.open-meteo.com): WORKS. Archived model forecasts (~2022+ for most models) -> pregame-available forecast features (leakage-safe). Hourly wind_speed_10m, wind_gusts_10m, precipitation, temperature_2m. Free, no key, non-commercial, CC BY 4.0 attribution.
- Open-Meteo archive (archive-api.open-meteo.com, ERA5 reanalysis 1940+): reachable but returned "Daily API request limit exceeded" (shared IP limit). Observations = postgame truth only (not pregame features). Cache aggressively, rate-limit, resume next day.
- NOAA GHCNh station hourly (free, bulk download; host not yet allowed) - alternative.
- Need stadium lat/lon + roof table (build from schedules stadium_id; document source).
## Historical prop prices (NOT purchased; vendor claims unverified)
- No free multi-season public NFL prop closing-line archive found (https://github.com/isaacrome21-sys/SportsEdge/issues/2606).
- EndzoneAPI: claims 7 books, NFL 2023-2025, open+close per prop; close = last snapshot 1-5h pre-kickoff (75 min from Oct 2026). Paid. https://endzoneapi.com/data/player-props
- PropLine: $99 one-time backfill, 2-yr lookback, open/close on graded props; NFL graded props may start 2026 only. https://prop-line.com/historical-backfill
- TheOddsGap: per-prop open/close exports; prop archive reportedly from Aug 2026. https://theoddsgap.com/data
- OddsPapi: /historical-odds timestamped snapshots; free tier claims props, 3 books/call. https://oddspapi.io/blog/player-props-api-nfl-nba-mlb-odds-python/
- The Rundown: timestamped open/close, Pro plan. https://therundown.io/
- The Odds API (already integrated): historical snapshots incl. player props from ~mid-2023 on paid plans (costly credits; out of credits).
- Own data: MoneyLine pulls + picks/predictions.csv from 2026-11 only (prospective, tiny).
Implication: profitability/EV cannot be validated historically without purchase; accuracy (Brier/log loss/calibration) can.
