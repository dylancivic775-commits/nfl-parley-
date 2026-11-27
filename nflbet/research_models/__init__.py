"""Research-only statistical-foundations package (STAGE3-STATS).

Isolated from production: nothing outside this package imports it, it never imports ``nflbet.sgp_track`` (the prior
POSTGAME-1126 research; the M1 estimator is re-implemented here and checked against it in tests), has no network access
and changes no gate, config or frozen version. Nothing here is a validated edge; outputs are labelled
"opinion, no proven edge". See ``docs/research/stage3_statistical_foundations.md``.
"""
