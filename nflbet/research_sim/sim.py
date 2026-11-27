"""Drive-level game simulator (research only). Level choice: drive level for the clock/score state machine (outcome,
plays, seconds, field position come from drive-grain empirical pools and a drive-outcome softmax) with play-level
detail only for player allocation inside each drive (run/pass split, target and carry assignment, yards).
Justification: pbp supplies ~24 drives per game with clean outcome labels, so the score/clock identity can be enforced
exactly; a full down-and-distance chain would need first-down, penalty, and fourth-down-decision models that STAGE5
cannot validate in this budget. Down/distance is therefore NOT represented (documented limitation)."""
from __future__ import annotations

import zlib
from dataclasses import dataclass

import numpy as np

from .model import (K_OUT, Mechanics, _ybucket, drive_features, lead_bin, play_features, softmax)

TD, FG, PUNT, TO, DTD, EOH = range(6)
SD_EDGES = [-9, -1, 0, 8]          # pass-rate buckets by drive-start score diff: <=-9, -8..-1, 0, 1..8, >=9
N_SD = 5
TOP_REC, TOP_RUSH = 8, 5
EFF_S_TGT, EFF_S_CAR = 30.0, 60.0


@dataclass
class TeamInput:
    team: str
    off_adj: float
    def_adj: float          # defence faced is the OPPONENT's def_adj; builder stores the opponent's value here
    imp_adj: float
    qb: str
    rec_ids: list           # last element is the 'other' bucket (id None)
    rec_share: np.ndarray
    rec_eff: np.ndarray
    rush_ids: list
    rush_share: np.ndarray
    rush_eff: np.ndarray


@dataclass
class GameInput:
    game_id: str
    home: TeamInput
    away: TeamInput


def _bk(sd):
    if sd <= -9:
        return 0
    if sd < 0:
        return 1
    if sd == 0:
        return 2
    if sd <= 8:
        return 3
    return 4


def sd_bucket_arr(sd):
    sd = np.asarray(sd, float)
    return np.select([sd <= -9, sd < 0, sd == 0, sd <= 8], [0, 1, 2, 3], 4)


def build_team_input(team, off_adj, opp_def_adj, imp_adj, info, mech: Mechanics):
    """info = research_sim.data.trailing_players()[(game, team)] (earlier games only, Out/Doubtful removed)."""
    c, pos = info["stats"], info["pos"]
    qbs = c[(c.att > 0)].sort_values("att", ascending=False)
    qbs = qbs[[pos.get(p) == "QB" for p in qbs.index]]
    if qbs.empty:
        return None
    qb = qbs.index[0]
    rec = c[c.tgt > 0].sort_values("tgt", ascending=False)
    top = rec.iloc[:TOP_REC]
    rest = float(rec.tgt.sum() - top.tgt.sum())
    tot = float(rec.tgt.sum())
    if tot <= 0:
        return None
    rec_ids = list(top.index) + [None]
    rs = np.append(top.tgt.values, max(rest, 0.03 * tot) + 0.5) + 0.5
    rec_eff = np.append(((top.recyd.values + EFF_S_TGT * mech.lg_ypt) / (top.tgt.values + EFF_S_TGT)) / mech.lg_ypt, 1.0)
    ru = c[c.car > 0].sort_values("car", ascending=False)
    topr = ru.iloc[:TOP_RUSH]
    totr = float(ru.car.sum())
    if totr <= 0:
        return None
    restr = float(totr - topr.car.sum())
    rush_ids = list(topr.index) + [None]
    ws = np.append(topr.car.values, max(restr, 0.03 * totr) + 0.5) + 0.5
    rush_eff = np.append(((topr.ryd.values + EFF_S_CAR * mech.lg_ypc) / (topr.car.values + EFF_S_CAR)) / mech.lg_ypc, 1.0)
    rsn, wsn = rs / rs.sum(), ws / ws.sum()
    rec_eff = np.clip(rec_eff, 0.5, 1.6)
    rush_eff = np.clip(rush_eff, 0.5, 1.6)
    # efficiency only redistributes yards between players: share-weighted mean forced to 1 (team yards come from the
    # drive pools; selecting top players otherwise inflates the sum through winner's curse)
    rec_eff, rush_eff = rec_eff / float((rsn * rec_eff).sum()), rush_eff / float((wsn * rush_eff).sum())
    return TeamInput(team, off_adj, opp_def_adj, imp_adj, qb, rec_ids, rsn, rec_eff, rush_ids, wsn, rush_eff)


def game_seed(game_id: str, base: int = 20260101) -> int:
    return (zlib.crc32(game_id.encode()) + base) % (2 ** 32)


def points_for_td(rng, xp):
    u = rng.random()
    return 6 + (1 if u < xp["xp"] else 0) + (2 if xp["two"] > 0 and rng.random() < xp["two"] else 0)


def simulate_once(mech: Mechanics, gi: GameInput, rng, conc: float):
    T = (gi.home, gi.away)
    rw = [rng.dirichlet(conc * t.rec_share + 0.02) for t in T]       # per-game share uncertainty
    uw = [rng.dirichlet(conc * t.rush_share + 0.02) for t in T]
    nrec = [len(t.rec_ids) for t in T]
    nru = [len(t.rush_ids) for t in T]
    rec_yd = [np.zeros(n) for n in nrec]
    rec_n = [np.zeros(n) for n in nrec]
    rec_tg = [np.zeros(n) for n in nrec]
    ru_yd = [np.zeros(n) for n in nru]
    ru_n = [np.zeros(n) for n in nru]
    tds = [np.zeros(nrec[i] + nru[i]) for i in range(2)]
    score = [0, 0]
    plays = [0, 0]
    outc = np.zeros((2, K_OUT))
    passrun = np.zeros((N_SD, 2))
    n_drives = 0
    gsr = 3600.0
    first = int(rng.integers(2))
    poss, h2 = first, False
    yl = float(rng.choice(mech.start_pools["kick"]))
    min_clock = 0.0
    while gsr > 0:
        if gsr <= 1800 and not h2:
            h2, poss = True, 1 - first
            yl = float(rng.choice(mech.start_pools[0]))
        half_rem = gsr - 1800 if gsr > 1800 else gsr
        sd = score[poss] - score[1 - poss]
        qtr = min(4, 1 + int((3600 - gsr) // 900))
        t, o = T[poss], T[1 - poss]
        X = drive_features(yl, sd, half_rem, t.off_adj, t.def_adj, t.imp_adj)
        p = softmax(X, mech.W_out)[0]
        cls = int(rng.choice(K_OUT, p=p))
        pool = mech.pools[(cls, int(lead_bin(sd, half_rem)))]
        n, el, ratio, _ = pool[int(rng.integers(len(pool)))]
        n = int(max(1, n))
        if cls == EOH:
            el = half_rem
        elif el > half_rem:
            f = half_rem / el
            if rng.random() > f:
                cls = EOH
            n = int(max(1, round(n * f)))
            el = half_rem
        el = float(min(max(el, 1.0), half_rem))
        # ---- play level allocation
        pp = float(softmax(play_features(yl, sd, half_rem, qtr), mech.W_pass)[0, 1])
        npass = int(rng.binomial(n, pp))
        nrun = n - npass
        mid = yl * (1 - 0.5 * min(max(ratio, 0), 1))
        b = int(_ybucket(mid))
        comp = yds_p = sack = np.zeros(0)
        if npass:
            cp, yp, sp = mech.pass_pools[b]
            ix = rng.integers(len(cp), size=npass)
            comp, yds_p, sack = cp[ix], yp[ix], sp[ix]
        ry = np.zeros(0)
        if nrun:
            pool_r = mech.run_pools[b]
            ry = pool_r[rng.integers(len(pool_r), size=nrun)]
        raw = yds_p.sum() + ry.sum()
        target = max(ratio, 0.0) * yl
        scale = float(np.clip(target / raw, 0.0, 6.0)) if raw > 1e-9 and target > 0 else 1.0
        if npass:
            att = sack == 0
            na = int(att.sum())
            if na:
                ri = rng.choice(nrec[poss], size=na, p=rw[poss])
                y = yds_p[att] * scale * t.rec_eff[ri]
                rec_yd[poss] += np.bincount(ri, weights=y, minlength=nrec[poss])
                rec_n[poss] += np.bincount(ri, weights=comp[att], minlength=nrec[poss])
                rec_tg[poss] += np.bincount(ri, minlength=nrec[poss])
        if nrun:
            ui = rng.choice(nru[poss], size=nrun, p=uw[poss])
            ru_yd[poss] += np.bincount(ui, weights=ry * scale * t.rush_eff[ui], minlength=nru[poss])
            ru_n[poss] += np.bincount(ui, minlength=nru[poss])
        plays[poss] += n
        passrun[int(_bk(sd)), 0] += npass
        passrun[int(_bk(sd)), 1] += n
        outc[poss, cls] += 1
        n_drives += 1
        # ---- score
        if cls == TD:
            score[poss] += points_for_td(rng, mech.xp)
            if npass and (nrun == 0 or rng.random() < pp):
                tds[poss][int(rng.choice(nrec[poss], p=rw[poss]))] += 1
            else:
                tds[poss][nrec[poss] + int(rng.choice(nru[poss], p=uw[poss]))] += 1
        elif cls == FG:
            score[poss] += 3
        elif cls == DTD:
            score[1 - poss] += points_for_td(rng, mech.xp)
        # ---- clock, next possession
        gsr = max(0.0, gsr - el)
        if cls == DTD:
            yl = float(rng.choice(mech.start_pools[0]))       # same team receives the kickoff
        else:
            poss = 1 - poss
            yl = float(rng.choice(mech.start_pools[0 if cls in (TD, FG) else 1 if cls == PUNT else 2]))
        min_clock = min(min_clock, gsr)
    return {"score": score, "plays": plays, "outc": outc, "passrun": passrun, "n_drives": n_drives,
            "rec_yd": rec_yd, "rec_n": rec_n, "rec_tg": rec_tg, "ru_yd": ru_yd, "ru_n": ru_n, "tds": tds,
            "min_clock": min_clock}


def simulate_game(mech: Mechanics, gi: GameInput, n_sims: int, conc: float, seed: int | None = None):
    rng = np.random.default_rng(game_seed(gi.game_id) if seed is None else seed)
    runs = [simulate_once(mech, gi, rng, conc) for _ in range(n_sims)]
    out = {"score": np.array([r["score"] for r in runs]), "plays": np.array([r["plays"] for r in runs]),
           "outc": np.array([r["outc"] for r in runs]), "passrun": np.array([r["passrun"] for r in runs]),
           "n_drives": np.array([r["n_drives"] for r in runs]), "min_clock": min(r["min_clock"] for r in runs)}
    for k in ("rec_yd", "rec_n", "rec_tg", "ru_yd", "ru_n", "tds"):
        out[k] = [np.array([r[k][i] for r in runs]) for i in range(2)]
    return out
