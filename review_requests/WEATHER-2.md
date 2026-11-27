MASTER AUTHORIZATION (user request, verbatim excerpt; this task = section 6, under sections 1, 11)

## 6. Complete free data infrastructure
Continue the existing resumable weather backfill.
The previous report indicated that 226 of 892 outdoor games had weather data.
Implement or improve:
- Rate-limit-aware requests.
- Persistent caching.
- Retry backoff.
- Resumable downloads.
- Coverage monitoring.
- Missing-data reporting.
- Data provenance.
- Timestamp validation.
- Schema validation.
- Leakage prevention.
Use only legally accessible free sources.
Audit the ten existing nflverse datasets and verify their historical coverage, completeness and availability before kickoff.
Do not substitute postgame observations for pregame forecasts in predictive evaluations.
If a dataset cannot be obtained for free, document the limitation rather than purchasing it.

## 1 (excerpt). Additional spending authorization is $0.00. Use free historical data and free computing resources. If a usage limit is reached, pause rather than incur additional charges.
## 11 (excerpt). Add tests: regression, data integrity, leakage prevention, failure recovery. Never fabricate results.
