"""Pre-registration of model changes, and the holdout guard.

A pre-registration is a JSON file written BEFORE the evaluation data exists or is looked at. ``validate`` checks
that every required field is present and coherent; ``holdout_allowed`` refuses to score a HOLDOUT dataset unless
a valid pre-registration was frozen before the dataset's first game and names the variant being scored.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional

import pandas as pd

PRIMARY_METRICS = {"log_loss", "brier", "clv_pp", "roi"}
BASELINES = {"market", "naive", "champion"}
REQUIRED = ["id", "title", "author", "frozen_at", "hypothesis", "change", "variants", "primary_metric",
            "secondary_metrics", "baseline", "markets", "evaluation_period", "dataset", "success_criteria",
            "failure_criteria", "min_games", "min_lines", "multiple_testing", "leakage_controls",
            "decision_if_inconclusive"]
MIN_GAMES_FLOOR = 50          # the project's evidence rule for any market-level claim
MIN_LINES_FLOOR = 300


def template() -> dict:
    return {
        "id": "PR-YYYY-NNN",
        "title": "short name of the change",
        "author": "who wrote this",
        "frozen_at": "YYYY-MM-DDTHH:MM:SSZ  (UTC; must be before evaluation_period.start)",
        "hypothesis": "one falsifiable sentence: what improves, where, and why",
        "change": "exact code/config change; files and functions; what stays unchanged",
        "variants": [{"name": "the ONE variant to be tested", "spec": {}}],
        "primary_metric": "log_loss",
        "secondary_metrics": ["brier", "ece", "clv_pp"],
        "baseline": "market",
        "markets": ["player_reception_yds"],
        "evaluation_period": {"start": "YYYY-MM-DDTHH:MM:SSZ", "end": "YYYY-MM-DDTHH:MM:SSZ"},
        "dataset": "real lines for games kicking off in evaluation_period (holdout); pseudo-lines may be used "
                   "only as a pre-check, named here",
        "success_criteria": "e.g. log-loss difference vs baseline: game-clustered 95% CI entirely below 0",
        "failure_criteria": "e.g. CI entirely above 0, or point estimate above 0 at the end of the period",
        "min_games": MIN_GAMES_FLOOR,
        "min_lines": MIN_LINES_FLOOR,
        "multiple_testing": "number of variants in this registration, total variants to date (registry), and the "
                            "correction used (e.g. Holm across concurrent challengers)",
        "leakage_controls": "point-in-time inputs only; what is lagged; what is excluded",
        "decision_if_inconclusive": "e.g. keep the champion; extend the period once, pre-declared here",
    }


def validate(p: dict, now: Optional[pd.Timestamp] = None) -> List[str]:
    """Problems with a pre-registration (empty list = valid)."""
    errs = [f"missing field: {k}" for k in REQUIRED if k not in p or p[k] in (None, "", [], {})]
    if errs:
        return errs
    try:
        frozen = pd.Timestamp(p["frozen_at"])
        start, end = pd.Timestamp(p["evaluation_period"]["start"]), pd.Timestamp(p["evaluation_period"]["end"])
    except (ValueError, TypeError, KeyError):
        return ["frozen_at / evaluation_period must be ISO timestamps with start and end"]
    if frozen.tzinfo is None or start.tzinfo is None or end.tzinfo is None:
        errs.append("timestamps must be UTC (end with Z or +00:00)")
        return errs
    if not frozen < start:
        errs.append("frozen_at must be before evaluation_period.start (registration after data = not a test)")
    if not start < end:
        errs.append("evaluation_period.start must be before end")
    if now is not None and frozen > now:
        errs.append("frozen_at is in the future")
    if p["primary_metric"] not in PRIMARY_METRICS:
        errs.append(f"primary_metric must be one of {sorted(PRIMARY_METRICS)}")
    if p["baseline"] not in BASELINES:
        errs.append(f"baseline must be one of {sorted(BASELINES)}")
    if not isinstance(p["min_games"], int) or p["min_games"] < MIN_GAMES_FLOOR:
        errs.append(f"min_games must be an integer >= {MIN_GAMES_FLOOR}")
    if not isinstance(p["min_lines"], int) or p["min_lines"] < MIN_LINES_FLOOR:
        errs.append(f"min_lines must be an integer >= {MIN_LINES_FLOOR}")
    if not isinstance(p["variants"], list) or not all(isinstance(v, dict) and v.get("name") for v in p["variants"]):
        errs.append("variants must be a list of {name, spec}")
    if p["primary_metric"] == "roi":
        errs.append("ROI cannot be the primary metric (too noisy to decide anything at these sample sizes; "
                    "use log_loss or clv_pp, report ROI as secondary)")
    return errs


def load(path) -> dict:
    return json.loads(Path(path).read_text())


def protected_start(folder) -> Optional[pd.Timestamp]:
    """Earliest evaluation-period start among VALID pre-registrations in ``folder``. Games kicking off at or after
    it are reserved as holdout evidence and are removed from every development run."""
    starts = []
    for f in sorted(Path(folder).glob("*.json")):
        try:
            p = load(f)
        except (ValueError, OSError):
            continue
        if not validate(p):
            starts.append(pd.Timestamp(p["evaluation_period"]["start"]))
    return min(starts) if starts else None


REFERENCE_ROLES = ("baseline", "production-model", "production-blend")   # always scored; never need registering


def git_binding(path, repo=None) -> dict:
    """Bind a pre-registration to git: the commit that first ADDED it, that commit's time and blob, and whether the
    file today is byte-identical to that blob. The file's own ``frozen_at`` is self-reported; this is not."""
    import subprocess
    from .data_access import ROOT
    repo = Path(repo or ROOT)
    path = Path(path).resolve()
    out = {"committed_at": None, "commit": None, "blob": None, "unchanged": False}
    def git(*a):
        return subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True, timeout=20)
    try:
        rel = str(path.relative_to(repo.resolve()))
        log = git("log", "--diff-filter=A", "--format=%H %cI", "--", rel).stdout.strip().splitlines()
        if not log:
            return out
        commit, when = log[-1].split()                     # the earliest commit that added the file
        out.update({"commit": commit, "committed_at": pd.Timestamp(when).tz_convert("UTC"),
                    "blob": git("rev-parse", f"{commit}:{rel}").stdout.strip() or None,
                    # working tree vs that commit: catches later commits AND uncommitted edits
                    "unchanged": git("diff", "--quiet", commit, "--", rel).returncode == 0})
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    return out


def holdout_allowed(prereg: Optional[dict], dataset_start, implemented: List[str],
                    binding: Optional[dict] = None) -> List[str]:
    """Reasons a holdout evaluation must be refused (empty list = allowed).

    Requires a valid registration whose ``frozen_at`` AND first git commit precede the data, a file unchanged since
    that commit, and an implementation for every registered variant (``implemented``: predictor names available)."""
    if prereg is None:
        return ["holdout data can only be scored under a pre-registration"]
    errs = validate(prereg)
    if errs:
        return ["invalid pre-registration: " + "; ".join(errs)]
    if dataset_start is None or pd.isna(dataset_start):
        return ["holdout dataset is empty"]
    if pd.Timestamp(prereg["frozen_at"]) >= pd.Timestamp(dataset_start):
        return ["pre-registration was frozen after the holdout data began"]
    if not binding or binding.get("committed_at") is None:
        return ["pre-registration file is not committed to git (commit it before the evaluation period)"]
    if pd.Timestamp(binding["committed_at"]) >= pd.Timestamp(dataset_start):
        return ["pre-registration was committed after the holdout data began"]
    if not binding.get("unchanged"):
        return ["pre-registration file was edited after its first commit (a changed registration is a new one)"]
    missing = [v["name"] for v in prereg["variants"] if v["name"] not in implemented]
    if missing:
        return [f"no predictor implementation for registered variant(s): {', '.join(missing)} "
                "(add the predictor before the freeze)"]
    return []
