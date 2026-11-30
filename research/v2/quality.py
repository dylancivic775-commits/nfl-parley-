"""Automated data-quality checks for the corrected player-game table.  Each check returns a dict
{name, passed, detail}; `run_all` returns the list.  Thresholds are stated constants (set from the observed ~2% systematic
pbp-vs-stats target difference: pbp counts one extra target in ~2% of receiver-games, never fewer)."""
import os
import numpy as np
import pandas as pd

try:
    from . import paths as P
    from .dataset import STATC
except ImportError:
    import paths as P
    from dataset import STATC

TARGET_MISMATCH_MAX = 0.05      # share of receiver-games (targets>0 in stats or pbp) where stats targets != pbp targets
TARGET_MISMATCH_GT1_MAX = 0.01  # share where the absolute difference exceeds 1
STATUSES = ["played_with_stats", "played_zero_stats", "did_not_play", "unknown"]


def _r(name, passed, detail=""):
    return {"name": name, "passed": bool(passed), "detail": detail}


def load_games_reg():
    g = pd.read_csv(os.path.join(P.RAW, "games.csv"), low_memory=False, usecols=["game_id", "season", "week", "game_type", "home_team", "away_team"])
    return g[(g.game_type == "REG") & g.season.between(2018, 2026)]


def check_unique(A):
    d = int(A.duplicated(["gsis_id", "game_id"]).sum())
    return _r("unique (gsis_id, game_id)", d == 0, f"{d} duplicates")


def check_zero_fill_has_evidence(A):
    z = A[A.status == "played_zero_stats"]
    ev = (z.onfield_plays.fillna(0) > 0) | (z.offense_snaps.fillna(0) > 0)
    bad = int((~ev).sum())
    allzero = int((z[STATC].fillna(-1) != 0).any(axis=1).sum())
    return _r("zero-filled rows have on-field/snap evidence", bad == 0 and allzero == 0, f"{bad} zero-filled rows without evidence; {allzero} not all-zero")


def check_no_fabricated_stats(A):
    n = A[A.status.isin(["did_not_play", "unknown"])]
    bad = int(n[STATC].notna().any(axis=1).sum())
    return _r("did_not_play/unknown rows keep NaN stats", bad == 0, f"{bad} rows with stats")


def check_no_zero_with_pbp_targets(A):
    bad = int(((A.status == "played_zero_stats") & (A.pbp_targets > 0)).sum())
    return _r("no played_zero_stats row contradicted by pbp targets", bad == 0, f"{bad} contradictions")


def check_internal_consistency(A):
    p = A[A.status.isin(["played_with_stats", "played_zero_stats"])]
    a = int((p.receptions > p.targets).sum()); b = int((p.completions > p.attempts).sum())
    return _r("receptions<=targets and completions<=attempts", a == 0 and b == 0, f"receptions>targets {a}; completions>attempts {b}")


def check_games_membership(A, games):
    gi = games.set_index("game_id")
    m = A.join(gi[["home_team", "away_team", "season", "week"]], on="game_id", rsuffix="_g")
    missing = int(m.home_team.isna().sum())
    wrong_team = int(((m.team != m.home_team) & (m.team != m.away_team) & m.home_team.notna()).sum())
    wrong_week = int(((m.week != m.week_g) | (m.season != m.season_g)).sum())
    return _r("game_id in games.csv, team in {home,away}, week/season agree", missing == 0 and wrong_team == 0 and wrong_week == 0,
              f"missing game {missing}; team not in game {wrong_team}; week/season mismatch {wrong_week}")


def check_team_week_unique(games):
    long = pd.concat([games[["season", "week", "home_team"]].rename(columns={"home_team": "team"}), games[["season", "week", "away_team"]].rename(columns={"away_team": "team"})])
    d = int(long.duplicated(["season", "week", "team"]).sum())
    return _r("no team plays two games in a week (games.csv)", d == 0, f"{d} duplicates")


def check_opponent(A):
    bad = int((A.team == A.opp).sum() + A.opp.isna().sum())
    return _r("opponent present and differs from team", bad == 0, f"{bad} bad rows")


def target_mismatch(A):
    x = A[A.status == "played_with_stats"]
    r = x[(x.targets > 0) | (x.pbp_targets > 0)]
    d = (r.targets - r.pbp_targets)
    out = {"n": int(len(r)), "mismatch_rate": float((d != 0).mean()), "gt1_rate": float((d.abs() > 1).mean()),
           "pbp_minus_stats_total": float((-d).sum()), "stats_gt_pbp_rows": int((d > 0).sum()),
           "reception_mismatch_rate": float((r.receptions != r.pbp_receptions).mean())}
    by = {}
    for y, g in r.groupby("season"):
        dd = g.targets - g.pbp_targets
        by[int(y)] = {"n": int(len(g)), "mismatch_rate": round(float((dd != 0).mean()), 4), "gt1_rate": round(float((dd.abs() > 1).mean()), 4),
                      "reception_mismatch_rate": round(float((g.receptions != g.pbp_receptions).mean()), 4)}
    out["by_season"] = by
    return out


def check_target_mismatch(A):
    t = target_mismatch(A)
    ok = t["mismatch_rate"] < TARGET_MISMATCH_MAX and t["gt1_rate"] < TARGET_MISMATCH_GT1_MAX
    return _r(f"stats vs pbp targets mismatch < {TARGET_MISMATCH_MAX:.0%} (and |diff|>1 < {TARGET_MISMATCH_GT1_MAX:.0%})", ok,
              f"mismatch {t['mismatch_rate']:.4f}, |diff|>1 {t['gt1_rate']:.4f}, n={t['n']}")


def status_counts(A):
    c = A.groupby(["season", "status"]).size().unstack(fill_value=0)
    for s in STATUSES:
        if s not in c: c[s] = 0
    return c[STATUSES]


def check_status_counts(A):
    c = status_counts(A)
    ok = bool((c.played_with_stats > 0).all()) and set(A.status.unique()) <= set(STATUSES)
    return _r("status counts per season (all seasons have played rows; statuses valid)", ok, c.to_dict("index").__repr__())


def run_all(A, games=None):
    games = load_games_reg() if games is None else games
    return [check_unique(A), check_zero_fill_has_evidence(A), check_no_fabricated_stats(A), check_no_zero_with_pbp_targets(A),
            check_internal_consistency(A), check_games_membership(A, games), check_team_week_unique(games), check_opponent(A),
            check_target_mismatch(A), check_status_counts(A)]


def contradiction_diagnostics(A):
    """Informational (not gates): stats rows with no on-field/snap record, and zero-fill recovery per season."""
    x = A[A.status == "played_with_stats"]
    return {"stats_rows_zero_snaps_with_snap_coverage": x[(x.snap_cov) & (x.offense_snaps == 0)].groupby("season").size().to_dict(),
            "stats_rows_zero_onfield_with_participation_coverage": x[(x.part_cov) & (x.onfield_plays == 0)].groupby("season").size().to_dict(),
            "zero_stat_rows_recovered": A[A.status == "played_zero_stats"].groupby("season").size().to_dict()}
