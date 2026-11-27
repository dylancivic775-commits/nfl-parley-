"""Research-only data infrastructure (STAGE2-DATA).

Isolated from production: nothing under ``nflbet`` (other than this package) imports it, and it never imports
``nflbet.data.nflverse``. Raw data lives under ``data/research`` (gitignored).
"""
