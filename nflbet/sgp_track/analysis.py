"""Free-local-data analyses for the SGP research track. Reads data/raw only; no network.

(a) alt-line P(stat >= X), walk-forward calibration; (b) workload redistribution when a top target/carry holder
is Out; (c) same-game correlations. Descriptive research only: no prices exist, so no EV/profit claims.
"""
from __future__ import annotations

import glob
import math
from pathlib import Path

import numpy as np
import pandas as pd

RAW = Path(__file__).resolve().parents[2] / "data" / "raw"
STAT_COLS = ["player_id", "player_display_name", "position", "season", "week", "season_type", "team", "opponent_team",
             "attempts", "passing_yards", "carries", "rushing_yards", "targets", "receiving_yards"]


def load_stats(raw: Path = RAW) -> pd.DataFrame:
    fs = sorted(glob.glob(str(raw / "stats_player_week_*.csv")))
    df = pd.concat([pd.read_csv(f, usecols=lambda c: c in STAT_COLS) for f in fs], ignore_index=True)
    df = df[df.season_type == "REG"].copy()
    for c in ["attempts", "passing_yards", "carries", "rushing_yards", "targets", "receiving_yards"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    return df.sort_values(["season", "week"]).reset_index(drop=True)


def load_injuries(raw: Path = RAW) -> pd.DataFrame:
    fs = sorted(glob.glob(str(raw / "injuries_*.csv")))
    df = pd.concat([pd.read_csv(f, usecols=["season", "week", "team", "gsis_id", "report_status"]) for f in fs])
    return df[df.report_status == "Out"].drop_duplicates(["season", "week", "gsis_id"])


# ---------------------------------------------------------------- (a) alt-line probability
SPECS = {"QB pass yds": ("QB", "passing_yards", 150.0, "attempts", 15),
         "WR/TE rec yds": (("WR", "TE"), "receiving_yards", 25.0, "targets", 3),
         "RB rush yds": ("RB", "rushing_yards", 25.0, "carries", 6)}
KS = (0.7, 1.0, 1.3, 1.6)  # alt line = round-to-.5 of k * trailing-mean; fixed a priori, not tuned


def _alt_rows(df: pd.DataFrame, pos, stat: str, min_mu: float, vol: str, min_vol: int, window: int = 6) -> pd.DataFrame:
    d = df[df.position.isin([pos] if isinstance(pos, str) else list(pos))]
    d = d.sort_values(["season", "week"]).copy()
    # mu and the volume filter use ONLY earlier games of this player (shift(1)); same-game volume is never used
    # to select rows, because it is known only after the game and correlates with the outcome.
    d["mu"] = d.groupby("player_id")[stat].transform(lambda s: s.shift(1).rolling(window, min_periods=3).mean())
    d["vol_prior"] = d.groupby("player_id")[vol].transform(lambda s: s.shift(1).rolling(window, min_periods=3).mean())
    d = d[(d.vol_prior >= min_vol) & (d.mu >= min_mu)].copy()
    d["y"] = d[stat]
    return d[["player_id", "season", "week", "mu", "y"]]


def alt_line_calibration(df: pd.DataFrame, test_seasons=(2022, 2023, 2024, 2025, 2026)) -> pd.DataFrame:
    """For each test season, the ratio pool (y/mu) comes only from earlier seasons (walk-forward).
    Model: P(y>=X)=share of pool ratios >= X/mu. Baseline: P(y>=X) from the raw pool of y (ignores the player)."""
    out = []
    for name, (pos, stat, min_mu, vol, mv) in SPECS.items():
        d = _alt_rows(df, pos, stat, min_mu, vol, mv)
        for ts in test_seasons:
            tr, te = d[d.season < ts], d[d.season == ts]
            if len(tr) < 500 or te.empty:
                continue
            ratios = np.sort((tr.y / tr.mu).to_numpy()); raw = np.sort(tr.y.to_numpy())
            for k in KS:
                X = np.floor(te.mu.to_numpy() * k) + 0.5
                p_m = 1 - np.searchsorted(ratios, X / te.mu.to_numpy(), side="left") / len(ratios)
                p_b = 1 - np.searchsorted(raw, X, side="left") / len(raw)
                hit = (te.y.to_numpy() >= X).astype(float)
                out.append(pd.DataFrame({"market": name, "test_season": ts, "week": te.week.to_numpy(),
                                         "player_id": te.player_id.to_numpy(), "k": k, "p_model": p_m, "p_base": p_b,
                                         "hit": hit}))
    return pd.concat(out, ignore_index=True)


def summarize_alt(cal: pd.DataFrame) -> pd.DataFrame:
    g = cal.groupby(["market", "k"])
    r = g.apply(lambda x: pd.Series({
        "n": len(x), "mean_p_model": x.p_model.mean(), "hit_rate": x.hit.mean(),
        "brier_model": ((x.p_model - x.hit) ** 2).mean(), "brier_base": ((x.p_base - x.hit) ** 2).mean()}))
    r["brier_skill_vs_base"] = 1 - r.brier_model / r.brier_base
    return r.reset_index()


# ---------------------------------------------------------------- shared: trailing-usage state
def _trailing(df: pd.DataFrame, stat: str, w: int = 4) -> pd.DataFrame:
    d = df.sort_values(["season", "week"]).copy()
    d["roll"] = d.groupby("player_id")[stat].transform(lambda s: s.rolling(w, min_periods=3).mean())
    return d


# ---------------------------------------------------------------- (b) workload redistribution
def redistribution_events(df: pd.DataFrame, inj: pd.DataFrame, stat: str, positions, n_boot: int = 2000,
                          seed: int = 7) -> dict:
    """Holder = top trailing-4 usage player (positions) from the team's previous game, same season.
    Event = holder listed Out that week; control = holder played (stat row with usage>0).
    Metric per team-week: mean over other players (prior share >= 0.08) of (share_w - prior_share)."""
    d = _trailing(df, stat)
    team_tot = d.groupby(["season", "week", "team"])[stat].sum().rename("tot")
    out_set = set(zip(inj.season, inj.week, inj.gsis_id))
    rows = []
    for (s, t), g in d.groupby(["season", "team"]):
        weeks = sorted(g.week.unique())
        for prev, w in zip(weeks[:-1], weeks[1:]):
            pr = g[(g.week == prev) & g.position.isin(positions) & g.roll.notna()]
            if len(pr) < 3 or pr.roll.sum() <= 0:
                continue
            pr = pr.assign(ps=pr.roll / pr.roll.sum())
            top = pr.loc[pr.ps.idxmax()]
            if top.ps < 0.2:
                continue
            cur = g[(g.week == w) & g.position.isin(positions)]
            holder_cur = cur[cur.player_id == top.player_id]
            is_out = (s, w, top.player_id) in out_set
            played = (not holder_cur.empty) and holder_cur[stat].iloc[0] > 0
            if not is_out and not played:
                continue  # ambiguous absence (not on report): excluded from both arms
            if is_out and not holder_cur.empty and holder_cur[stat].iloc[0] > 0:
                continue
            tot = team_tot.get((s, w, t), 0)
            if tot <= 0:
                continue
            oth = pr[(pr.player_id != top.player_id) & (pr.ps >= 0.08)]
            if oth.empty:
                continue
            cur_share = cur.set_index("player_id")[stat] / tot
            delta = [cur_share.get(pid, 0.0) - ps for pid, ps in zip(oth.player_id, oth.ps)]
            same = [dl for dl, pos in zip(delta, oth.position) if pos == top.position]
            rows.append({"event": is_out, "holder_prior_share": top.ps, "d_all": np.mean(delta),
                         "d_same_pos": np.mean(same) if same else np.nan})
    r = pd.DataFrame(rows)
    rng = np.random.default_rng(seed)
    res = {"stat": stat, "n_event": int(r.event.sum()), "n_control": int((~r.event).sum())}
    for col in ("d_all", "d_same_pos"):
        e = r[r.event][col].dropna().to_numpy(); c = r[~r.event][col].dropna().to_numpy()
        if len(e) < 5:
            res[col] = None; continue
        diffs = [rng.choice(e, len(e)).mean() - rng.choice(c, len(c)).mean() for _ in range(n_boot)]
        res[col] = {"event_mean": float(e.mean()), "control_mean": float(c.mean()), "n_event": len(e),
                    "diff": float(e.mean() - c.mean()), "ci95": [float(np.percentile(diffs, 2.5)),
                                                                  float(np.percentile(diffs, 97.5))]}
    res["mean_holder_prior_share_event"] = float(r[r.event].holder_prior_share.mean()) if res["n_event"] else None
    return res


# ---------------------------------------------------------------- (c) correlations
def _corr(x, y) -> dict:
    x = np.asarray(x, float); y = np.asarray(y, float); n = len(x)
    if n < 10:
        return {"n": n, "r": None}
    r = float(np.corrcoef(x, y)[0, 1])
    z = math.atanh(max(min(r, 0.999999), -0.999999)); se = 1 / math.sqrt(n - 3)
    return {"n": n, "r": r, "ci95": [math.tanh(z - 1.96 * se), math.tanh(z + 1.96 * se)]}


def correlations(df: pd.DataFrame) -> dict:
    """Receivers/RB defined by TRAILING usage before the game (no selection on the outcome)."""
    qb = df[(df.position == "QB") & (df.attempts >= 15)].sort_values("attempts").drop_duplicates(
        ["season", "week", "team"], keep="last")[["season", "week", "team", "opponent_team", "passing_yards"]]
    # trailing leaders from previous team game
    def leader(stat, pos):
        t = _trailing(df[df.position.isin(pos)], stat)
        t = t.dropna(subset=["roll"]); t = t.sort_values("roll").drop_duplicates(["season", "week", "team"], keep="last")
        # shift to "next game" within team-season
        t = t.sort_values(["season", "team", "week"])
        t["next_week"] = t.groupby(["season", "team"]).week.shift(-1)
        return t.dropna(subset=["next_week"])[["season", "team", "next_week", "player_id"]].rename(
            columns={"next_week": "week", "player_id": "lead"})
    res = {}
    for label, stat, pos, ycol in [("QB pass yds vs WR1 rec yds", "targets", ["WR"], "receiving_yards"),
                                   ("QB pass yds vs TE1 rec yds", "targets", ["TE"], "receiving_yards"),
                                   ("RB1 rush yds vs own QB pass yds", "carries", ["RB"], "rushing_yards")]:
        L = leader(stat, pos)
        m = L.merge(df[["season", "week", "team", "player_id", ycol]], left_on=["season", "week", "team", "lead"],
                    right_on=["season", "week", "team", "player_id"])
        m = m.merge(qb, on=["season", "week", "team"])
        res[label] = _corr(m.passing_yards, m[ycol])
    a = qb.merge(qb, left_on=["season", "week", "team"], right_on=["season", "week", "opponent_team"])
    a = a[a.team_x < a.team_y]
    res["Opposing QBs pass yds"] = _corr(a.passing_yards_x, a.passing_yards_y)
    return res


def run_all(raw: Path = RAW) -> str:
    df = load_stats(raw); inj = load_injuries(raw)
    cal = alt_line_calibration(df); s = summarize_alt(cal)
    lines = ["## (a) Alt-line calibration (walk-forward by season)", s.round(4).to_string(index=False), ""]
    lines.append("## (b) Workload redistribution when the top holder is Out")
    for stat, pos in (("targets", ["WR", "TE", "RB"]), ("carries", ["RB"])):
        lines.append(str(redistribution_events(df, inj, stat, pos)))
    lines += ["", "## (c) Correlations (Pearson, Fisher 95% CI)"]
    for k, v in correlations(df).items():
        lines.append(f"{k}: {v}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(run_all())
