"""Offline research evaluation framework (Phase 2.0).

Research only: nothing in production imports this package. It never changes a model, a weight or a threshold;
it never writes to the prediction log, the picks files or the production databases (SQLite is opened read-only);
and it makes no network or API calls (nflverse is read from the local cache with ``offline=True``).

Modules
-------
data_access   read-only SQLite access and content hashes for provenance
registry      append-only, hash-chained registry of every evaluated variant
prereg        pre-registration schema, validation and the holdout guard
datasets      evaluation datasets with provenance: pseudo-lines, real closing lines, prospective log
predictors    naive, production model, market, production blend, research blend challengers
metrics       log loss, Brier, ECE/reliability, calibration fit, EV / returns / CLV, game-clustered CIs
evaluate      runs predictors over datasets, writes results, manifest and a markdown report
clv_audit     independent reconstruction of the week-10 price-gap CLV from raw odds history
"""
