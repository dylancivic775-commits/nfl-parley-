NEXT DEVELOPMENT PHASE (user request, verbatim excerpt; this task = items 2 and 6, plus 7/8 constraints)

2. Build comprehensive historical data infrastructure
Research, acquire and validate legally accessible free datasets, prioritizing nflverse.
Target historical coverage from 2018 through the latest available 2026 games.
Investigate availability of: Play-by-play data. Weekly player statistics. Rosters and depth charts. Snap counts. Injury reports. Participation data. Player identifiers. Passing, rushing and receiving opportunities. Red-zone and goal-line opportunities. Stadium characteristics. Historical weather observations and forecasts. Historical betting lines and prop prices.
Do not assume every dataset is available for every season.
Create a data availability matrix showing coverage, missingness, source, update frequency, licensing restrictions and whether each field was available before kickoff.
Implement reproducible ingestion, caching, schema validation, deduplication, freshness checks and leakage prevention.
Do not spend paid API credits without authorization.

6. Investigate historical market data
Identify legitimate free and paid sources of timestamped historical NFL player prop prices.
Report: Historical coverage. Available sportsbooks. Market types. Opening and closing prices. Alternate-line availability. Pricing and access limitations. Whether the data supports leakage-free historical evaluation.
Do not purchase anything.
Without historical market prices, distinguish predictive accuracy from betting profitability. Do not claim validated positive EV or profitability without supporting evidence.

7. Validation requirements: chronological walk-forward, baselines, uncertainty intervals, untouched holdouts; report sample sizes and power; avoid repeatedly tuning against the previously evaluated 2025–26 holdout; document prior exposure and establish new evaluation procedures; report negative findings carefully.
8. Development workflow: separate research branches; independently reviewable stages; preserve frozen production versions; maintain all production gates; preserve Streamlit compatibility; keep paper trading enabled; keep production SGPs disabled; no subjective analyst overrides; no merge without explicit authorization; no paid API credits; do not fabricate results.
