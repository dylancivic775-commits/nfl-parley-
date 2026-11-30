"""Stage 2 workload engine: opportunity x efficiency ("compound") simulation.  Research only.

Per player-game (all inputs prior-only: strictly earlier weeks of the same season, plus parameters fitted on EARLIER seasons):
  1. team volume forecast  = team's prior mean of targets / carries / pass attempts, shrunk to the league mean with 4 pseudo-games
  2. player share          = 50/50 blend of recency-0.84 share and cumulative share (shrunk to a position prior)
  3. opportunity           = NegBin(mean share*team volume, dispersion fitted on training seasons only)
  4. production            = sum of per-unit outcomes resampled from TRAINING-season play-by-play (rec yds per target incl.
     incompletions, by position; rush yds per carry for RBs; pass yds per attempt excl. sacks), rescaled by the player's shrunk
     prior yards-per-unit relative to the pooled mean.  Receptions = Binomial(targets, shrunk catch rate).
  5. optional QB partial-game mixture (injury/benching/blowout): with training-estimated probability the QB's attempts are drawn
     from the empirical distribution of (attempts / prior mean) among his training-season partial games.
API: simulate(...) -> samples; prob_at_least(samples, thresholds) is monotone non-increasing in the threshold by construction.
Outcomes are conditional on the player having played (did_not_play rows are not in the table used here)."""
import os
import numpy as np
import pandas as pd

try:
    from . import paths as P
except ImportError:
    import paths as P

PLAYED = ("played_with_stats", "played_zero_stats")
# stat: (opp col, team opp col, share prior by pos, K share, eff prior by pos, K eff, positions, line floor)
SPEC = {
    "receiving_yards": ("targets", "team_tgts", {"WR": .14, "TE": .11, "RB": .08}, 40, {"WR": 8.0, "TE": 7.0, "RB": 6.0}, 30, ["WR", "TE", "RB"], 15),
    "receptions": ("targets", "team_tgts", {"WR": .14, "TE": .11, "RB": .08}, 40, {"WR": .62, "TE": .70, "RB": .77}, 30, ["WR", "TE", "RB"], 1.5),
    "rushing_yards": ("carries", "team_car", {"RB": .45}, 60, {"RB": 4.3}, 50, ["RB"], 20),
    "passing_yards": ("attempts", "team_att", {"QB": .97}, 20, {"QB": 6.6}, 100, ["QB"], 120),
}
LEAGUE_TEAM_VOL = {"team_tgts": 33., "team_car": 25., "team_att": 34.}
TEAM_K = 4
FRACS = [0.2, 0.4, 0.6, 0.8, 1.0, 1.2, 1.4]
MIN_PRIOR = 4
N_SIMS = 2000
BASE_COLS = ["targets", "carries", "attempts", "receiving_yards", "receptions", "rushing_yards", "passing_yards"]


def thresholds(stat, pm, fracs=FRACS):
    """Event lines from the prior season-to-date mean pm (same rounding as the prototype)."""
    if stat == "receptions":
        return sorted({max(1, int(round(pm * f))) for f in fracs})
    return sorted({max(5, int(round(pm * f / 5)) * 5) for f in fracs})


# ------------------------------------------------------------------------------------------ features --
def build_features(A):
    """Prior-only features on played rows.  Every feature at (player, season, week w) uses only weeks < w of the same season."""
    A = A[A.status.isin(PLAYED)].copy()
    A = A.sort_values(["season", "week", "game_id", "gsis_id"], kind="mergesort").reset_index(drop=True)
    for c in BASE_COLS:
        A[c] = A[c].astype(float)
    A["team_tgts"] = A.groupby(["game_id", "team"]).targets.transform("sum")
    A["team_car"] = A.groupby(["game_id", "team"]).carries.transform("sum")
    A["team_att"] = A.groupby(["game_id", "team"]).attempts.transform("sum")
    g = A.groupby(["gsis_id", "season"], sort=False)
    A["n_prior"] = g.cumcount()
    for c in BASE_COLS + ["team_tgts", "team_car", "team_att"]:
        A["cs_" + c] = g[c].cumsum() - A[c]
        A["ew_" + c] = g[c].transform(lambda s: s.shift().ewm(alpha=.16).mean())
        A["pm_" + c] = np.where(A.n_prior > 0, A["cs_" + c] / A.n_prior.clip(lower=1), np.nan)
    for tc, lg in LEAGUE_TEAM_VOL.items():
        t = A.groupby(["team", "season", "game_id"], sort=False)[[tc, "week"]].first().reset_index().sort_values(["season", "week"], kind="mergesort")
        gg = t.groupby(["team", "season"], sort=False)
        t["tn"] = gg.cumcount()
        t["tp"] = (gg[tc].cumsum() - t[tc]) / t.tn.clip(lower=1)
        t.loc[t.tn == 0, "tp"] = np.nan
        t["fc_" + tc] = (t.tp.fillna(lg) * t.tn + lg * TEAM_K) / (t.tn + TEAM_K)
        A = A.merge(t[["game_id", "team", "fc_" + tc]], on=["game_id", "team"], how="left")
    return A


def stat_table(F, stat):
    """Rows eligible for `stat` with share, mu (opportunity mean), eff (shrunk yards-or-catch-rate per unit)."""
    oc, tc, shp, Ks, effp, Ke, poss, floor = SPEC[stat]
    X = F[F.position.isin(poss)].copy()
    ew_share = (X["ew_" + oc] / X["ew_" + tc].replace(0, np.nan))
    X["share"] = 0.5 * ew_share.fillna(0) + 0.5 * (X["cs_" + oc] + X.position.map(shp) * Ks) / (X["cs_" + tc].fillna(0) + Ks)
    X["mu"] = X.share * X["fc_" + tc]
    num = X["cs_receptions"] if stat == "receptions" else X["cs_" + stat]
    den = X["cs_targets"] if stat == "receptions" else X["cs_" + oc]
    X["eff"] = (num + X.position.map(effp) * Ke) / (den + Ke)
    X["pm"] = X["pm_" + stat]
    return X


# ----------------------------------------------------------------------------------- unit distributions --
def unit_dists(years, pos_by_id, pbp_dir=None):
    """Per-unit outcome arrays from TRAINING-season regular-season pbp."""
    pbp_dir = pbp_dir or os.path.join(P.RRAW, "pbp")
    rec, rush, pas = [], [], []
    cols = ["season_type", "receiver_player_id", "rusher_player_id", "passer_player_id", "complete_pass", "yards_gained", "pass_attempt", "rush_attempt", "sack"]
    for y in years:
        p = pd.read_csv(os.path.join(pbp_dir, f"pbp_{y}.csv.gz"), low_memory=False, usecols=cols)
        p = p[p.season_type == "REG"]
        r = p[p.receiver_player_id.notna()]
        rec.append(np.c_[np.where(r.complete_pass == 1, r.yards_gained, 0.0), r.receiver_player_id.map(pos_by_id).map({"WR": 0, "TE": 1, "RB": 2}).fillna(-1)])
        ru = p[(p.rush_attempt == 1) & p.rusher_player_id.notna()]
        rush.append(ru[ru.rusher_player_id.map(pos_by_id) == "RB"].yards_gained.values)
        pa = p[(p.pass_attempt == 1) & (p.sack == 0) & p.passer_player_id.notna()]
        pas.append(np.where(pa.complete_pass == 1, pa.yards_gained, 0.0))
    R = np.concatenate(rec)
    return {"receiving_yards": {"WR": R[R[:, 1] == 0, 0], "TE": R[R[:, 1] == 1, 0], "RB": R[R[:, 1] == 2, 0]},
            "rushing_yards": {"RB": np.concatenate(rush)}, "passing_yards": {"QB": np.concatenate(pas)}}


# --------------------------------------------------------------------------------------------- the model --
class WorkloadModel:
    """Everything fitted from seasons < test_season.  qb_tail_frac=None disables the QB partial-game mixture."""

    def __init__(self, tables, test_season, ud, qb_tail_frac=None, n_sims=N_SIMS):
        self.test, self.ud, self.n_sims, self.qb_tail_frac = test_season, ud, n_sims, qb_tail_frac
        self.alpha, self.qb_tail = {}, None
        self.base_eff = {s: {p: float(a.mean()) for p, a in d.items()} for s, d in ud.items()}
        for stat, X in tables.items():
            oc = SPEC[stat][0]
            tr = X[(X.season < test_season) & (X.n_prior >= MIN_PRIOR) & (X.mu > 0.5)]
            if stat == "passing_yards" and qb_tail_frac is not None:
                ratio = tr.attempts / tr.pm_attempts
                part = ratio < qb_tail_frac
                ok = tr.pm_attempts >= 15
                self.qb_tail = {"frac": qb_tail_frac, "q": float(part[ok].mean()), "ratios": ratio[ok & part].values, "n_partial": int((ok & part).sum()), "n": int(ok.sum())}
                tr = tr[~(part & ok)]
            v = ((tr[oc] - tr.mu) ** 2).mean()
            self.alpha[stat] = max((v - tr.mu.mean()) / (tr.mu ** 2).mean(), 0.01)

    def simulate(self, stat, position, mu, eff, pm_opp=None, n_sims=None, seed=0):
        """Sample the stat for one player-game.  pm_opp = prior mean opportunity (needed only for the QB tail)."""
        n_sims = n_sims or self.n_sims
        rng = np.random.default_rng(seed)
        mu = max(mu, 0.05); n = 1.0 / self.alpha[stat]
        k = rng.negative_binomial(n, n / (n + mu), n_sims)
        if stat == "passing_yards" and self.qb_tail is not None and pm_opp:
            part = rng.random(n_sims) < self.qb_tail["q"]
            kp = np.rint(pm_opp * rng.choice(self.qb_tail["ratios"], n_sims)).astype(int)
            k = np.where(part, kp, k)
        if stat == "receptions":
            return rng.binomial(k, min(eff, 0.98)).astype(float)
        d = self.ud[stat][position]
        draws = d[rng.integers(0, len(d), int(k.sum()))]
        starts = np.r_[0, np.cumsum(k)[:-1]]
        tot = np.where(k > 0, np.add.reduceat(draws, np.minimum(starts, max(len(draws) - 1, 0))) if len(draws) else 0.0, 0.0)
        return tot * (eff / self.base_eff[stat][position])


def prob_at_least(samples, thr):
    """P(Y >= L) for each threshold; forced non-increasing in L (sorted-threshold cumulative min) so alt-lines are coherent."""
    samples = np.asarray(samples); thr = np.asarray(thr, float)
    order = np.argsort(thr)
    p = (samples[None, :] >= thr[order][:, None]).mean(1)
    p = np.minimum.accumulate(p)
    out = np.empty_like(p); out[order] = p
    return out
