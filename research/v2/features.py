"""Prior-only feature helpers.  Everything here is computed from rows strictly BEFORE the target week within the same
team-season (shift/cumsum), never from the current or future weeks, and never from full-season totals.

Eligible history = played rows (played_with_stats and played_zero_stats).  did_not_play / unknown rows have NaN stats and
are excluded from baselines (no information), but players are ranked only among rows that are in the pool."""
import numpy as np
import pandas as pd

PLAYED = ("played_with_stats", "played_zero_stats")
ROLES = {"QB": ("QB", "attempts", 1, ["passing_yards"]),
         "RB1": ("RB", "carries", 1, ["rushing_yards", "receptions", "receiving_yards"]),
         "WR1": ("WR", "targets", 1, ["receiving_yards", "receptions"]),
         "WR2": ("WR", "targets", 2, ["receiving_yards", "receptions"]),
         "TE1": ("TE", "targets", 1, ["receiving_yards", "receptions"])}
FLOOR = {"passing_yards": 120, "rushing_yards": 20, "receiving_yards": 15, "receptions": 1.5}
METHODS = ["rec84", "rec70", "season", "last3"]
MIN_PRIOR = 4
YPT_PRIOR_TARGETS, YPT_PRIOR_YPT = 30, 7.5


def _w(n, hl):
    return hl ** np.arange(n)[::-1]


def baselines(v):
    """v: chronologically ordered PRIOR values -> baselines (needs >=4 prior games)."""
    v = np.asarray(v, float)
    if len(v) < MIN_PRIOR:
        return {m: np.nan for m in METHODS}
    return {"rec84": np.dot(v, _w(len(v), .84)) / _w(len(v), .84).sum(),
            "rec70": np.dot(v, _w(len(v), .70)) / _w(len(v), .70).sum(),
            "season": v.mean(), "last3": v[-3:].mean()}


def workload_baseline(targets, yards):
    """recency(0.84) prior targets x shrunk prior yards/target (prior 30 targets at 7.5 y/t). Prior games only."""
    t = np.asarray(targets, float); yd = np.asarray(yards, float)
    if len(t) < MIN_PRIOR:
        return np.nan
    tb = np.dot(t, _w(len(t), .84)) / _w(len(t), .84).sum()
    ypt = (yd.sum() + YPT_PRIOR_TARGETS * YPT_PRIOR_YPT) / (t.sum() + YPT_PRIOR_TARGETS)
    return tb * ypt


def add_prior_workload(df, key, group=("season", "team", "gsis_id")):
    """Cumulative prior `key` (sum of strictly earlier weeks) per player within team-season. Row order independent."""
    df = df.sort_values(["season", "week"]).copy()
    df["cum_prior"] = df.groupby(list(group))[key].transform(lambda s: s.cumsum().shift(fill_value=0))
    return df


def role_rank(df, pos, key, ties="first"):
    """Pregame role rank within team-week among rows of position `pos`, by cumulative prior workload only.
    Rows with unknown/DNP status must already be excluded by the caller if they should not be ranked."""
    x = df[df.position == pos]
    x = add_prior_workload(x, key)
    x["rk"] = x.groupby(["season", "week", "team"]).cum_prior.rank(ascending=False, method=ties)
    return x


def role_slots(A, roster_rank=False):
    """(season, week, team, role) -> gsis_id of the role holder.  Default: rank among players who PLAYED that week (prototype
    behaviour; same-week availability look-ahead).  roster_rank=True: rank by prior cumulative workload among ALL rows for the
    team-week (played, did_not_play and unknown; unknown/DNP contribute 0 workload), so the holder may turn out not to play."""
    out = []
    for role, (pos, key, rank, stats) in ROLES.items():
        x = A if roster_rank else A[A.status.isin(PLAYED)]
        x = x[x.position == pos].copy()
        x[key] = x[key].fillna(0)
        x = role_rank(x, pos, key)
        y = x[x.rk == rank][["season", "week", "team", "gsis_id", "status"]].assign(role=role)
        out.append(y)
    return pd.concat(out, ignore_index=True)


def role_slot_changes(A):
    """Sensitivity: how many role slots change when roles are assigned from the full team-week roster instead of players who played."""
    a = role_slots(A, False); b = role_slots(A, True)
    m = a.merge(b, on=["season", "week", "team", "role"], how="outer", suffixes=("_played", "_roster"))
    m["same"] = m.gsis_id_played == m.gsis_id_roster
    res = {}
    for role, g in m.groupby("role"):
        res[role] = {"slots": int(len(g)), "changed": int((~g.same).sum()), "roster_holder_did_not_play": int((~g.status_roster.isin(PLAYED) & g.status_roster.notna()).sum())}
    res["all"] = {k: int(sum(v[k] for v in res.values())) for k in ("slots", "changed", "roster_holder_did_not_play")}
    return res


def build_pool(A, include_statuses=PLAYED, roster_rank=False):
    """Role rows with prior-only baselines (rec84/rec70/season/last3 per stat, workload for receiving_yards) and
    outcome ratios r_<m>_<stat> = actual / baseline (baseline above FLOOR).  A = corrected player-game table.
    Zero-stat games are included both in the baselines and as outcomes."""
    st = A[A.status.isin(include_statuses)].copy()
    out = []
    for role, (pos, key, rank, stats) in ROLES.items():
        if roster_rank:
            # rank among every listed row (DNP/unknown contribute 0 workload); only holders who PLAYED become outcomes (DNP props are void)
            xa = A[A.position == pos].copy(); xa[key] = xa[key].fillna(0)
            xa = role_rank(xa, pos, key)
            x = xa[xa.status.isin(include_statuses)]
        else:
            x = role_rank(st, pos, key)
        y = x[x.rk == rank].copy()
        if y.empty:
            continue
        recs = []
        for (pid, season), g in x.groupby(["gsis_id", "season"], sort=False):
            g = g.sort_values("week")
            idx = g.index.values
            sel = set(y.index)
            for c in stats:
                vals = g[c].values
                for j, ix in enumerate(idx):
                    if ix in sel:
                        b = baselines(vals[:j])
                        for m in METHODS:
                            recs.append((ix, c, m, b[m]))
            if "receiving_yards" in stats:
                t = g.targets.values; yd = g.receiving_yards.values
                for j, ix in enumerate(idx):
                    if ix in sel and j >= MIN_PRIOR:
                        recs.append((ix, "receiving_yards", "workload", workload_baseline(t[:j], yd[:j])))
        B = pd.DataFrame(recs, columns=["ix", "stat", "m", "b"]).pivot_table(index="ix", columns=["stat", "m"], values="b")
        B.columns = [f"b_{m}_{s}" for s, m in B.columns]
        y = y.join(B)
        for c in stats:
            for m in METHODS + (["workload"] if c == "receiving_yards" else []):
                col = f"b_{m}_{c}"
                if col in y:
                    y[f"r_{m}_{c}"] = y[c] / y[col].where(y[col] > FLOOR[c])
        y["role"] = role
        out.append(y)
    return pd.concat(out, ignore_index=True)
