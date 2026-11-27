"""Drive-level simulator, version SIM-V2 (research only). Same drive/play mechanics as v1 (engine.py, kept untouched as the
failed baseline SIM-V1) plus three historically estimated mechanisms:
  1. early exit / backup substitution for QB1, RB1, WR1 (exits.py; rates and timing from pbp, fit seasons only);
  2. per-game latent team-strength noise around the market expectation (shock in points, estimated from residual
     variance of simulated vs actual team points on development data, mapped to the imp_adj feature by the measured slope);
  3. overtime (NFL modified sudden-death rules, 10 minutes) using the same drive sampler.
No constant yard multiplier exists: team yards still come from drive pools; QB yards are accounted per active QB.
Down and distance: NOT modelled (documented in docs/research/sim_correction.md)."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .engine import (DTD, EOH, FG, PUNT, TD, TO, GameInput, _bk, game_seed, points_for_td)
from .model import K_OUT, Mechanics, _ybucket, drive_features, lead_bin, play_features, softmax

VERSION = "SIM-V2-exit-latent-ot"
OT_SECONDS = 600.0


@dataclass
class V2Params:
    exits: dict = field(default_factory=dict)      # slot -> {"p_exit": float, "times": array of elapsed fractions}
    sd_common: float = 0.0                         # points, shared by both teams in a game
    sd_team: float = 0.0                           # points, independent per team
    pts_per_imp: float = 1.0                       # simulated points per unit of the imp_adj feature
    ot: bool = True
    version: str = VERSION


def sample_exit_gsr(p: V2Params, slot: str, rng):
    """Game seconds remaining at which the starter leaves (3600 = never plays), or None for a full game."""
    e = p.exits.get(slot)
    if not e or len(e["times"]) == 0 or rng.random() >= e["p_exit"]:
        return None
    return 3600.0 * (1.0 - float(rng.choice(e["times"])))


def _norm(w, active0):
    w = w.copy()
    if not active0:
        w[0] = 0.0
    s = w.sum()
    return w / s if s > 0 else np.full(len(w), 1.0 / len(w))


def simulate_once(mech: Mechanics, gi: GameInput, rng, conc: float, params: V2Params):
    T = (gi.home, gi.away)
    rw = [rng.dirichlet(conc * t.rec_share + 0.02) for t in T]
    uw = [rng.dirichlet(conc * t.rush_share + 0.02) for t in T]
    ex = [{s: sample_exit_gsr(params, s, rng) for s in ("QB", "RB1", "WR1")} for _ in T]
    zc, zt = rng.normal(), rng.normal(size=2)
    shock = [(params.sd_common * zc + params.sd_team * zt[i]) / max(params.pts_per_imp, 1e-9) for i in range(2)]
    nrec = [len(t.rec_ids) for t in T]
    nru = [len(t.rush_ids) for t in T]
    rec_yd = [np.zeros(n) for n in nrec]
    rec_n = [np.zeros(n) for n in nrec]
    rec_tg = [np.zeros(n) for n in nrec]
    ru_yd = [np.zeros(n) for n in nru]
    ru_n = [np.zeros(n) for n in nru]
    qb_yd = np.zeros((2, 2))                      # [team, (QB1, backup)]
    tds = [np.zeros(nrec[i] + nru[i]) for i in range(2)]
    st = {"score": [0, 0], "plays": [0, 0], "n_drives": 0, "min_clock": 0.0}
    outc = np.zeros((2, K_OUT))
    passrun = np.zeros((5, 2))

    def active(i, slot, clk):
        e = ex[i][slot]
        return e is None or clk > e

    def drive(poss, yl, half_rem, qtr, clk):
        score = st["score"]
        sd = score[poss] - score[1 - poss]
        t, o = T[poss], T[1 - poss]
        X = drive_features(yl, sd, half_rem, t.off_adj, t.def_adj, t.imp_adj + shock[poss])
        cls = int(rng.choice(K_OUT, p=softmax(X, mech.W_out)[0]))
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
        wr_ok, rb_ok, qb_ok = active(poss, "WR1", clk), active(poss, "RB1", clk), active(poss, "QB", clk)
        rwe, uwe = _norm(rw[poss], wr_ok), _norm(uw[poss], rb_ok)
        if npass:
            att = sack == 0
            na = int(att.sum())
            if na:
                ri = rng.choice(nrec[poss], size=na, p=rwe)
                y = yds_p[att] * scale * t.rec_eff[ri]
                rec_yd[poss] += np.bincount(ri, weights=y, minlength=nrec[poss])
                rec_n[poss] += np.bincount(ri, weights=comp[att], minlength=nrec[poss])
                rec_tg[poss] += np.bincount(ri, minlength=nrec[poss])
                qb_yd[poss, 0 if qb_ok else 1] += float(y.sum())
        if nrun:
            ui = rng.choice(nru[poss], size=nrun, p=uwe)
            ru_yd[poss] += np.bincount(ui, weights=ry * scale * t.rush_eff[ui], minlength=nru[poss])
            ru_n[poss] += np.bincount(ui, minlength=nru[poss])
        st["plays"][poss] += n
        passrun[int(_bk(sd)), 0] += npass
        passrun[int(_bk(sd)), 1] += n
        outc[poss, cls] += 1
        st["n_drives"] += 1
        if cls == TD:
            score[poss] += points_for_td(rng, mech.xp)
            if npass and (nrun == 0 or rng.random() < pp):
                tds[poss][int(rng.choice(nrec[poss], p=rwe))] += 1
            else:
                tds[poss][nrec[poss] + int(rng.choice(nru[poss], p=uwe))] += 1
        elif cls == FG:
            score[poss] += 3
        elif cls == DTD:
            score[1 - poss] += points_for_td(rng, mech.xp)
        return cls, el

    def nxt(poss, cls):
        if cls == DTD:
            return poss, float(rng.choice(mech.start_pools[0]))
        return 1 - poss, float(rng.choice(mech.start_pools[0 if cls in (TD, FG) else 1 if cls == PUNT else 2]))

    gsr = 3600.0
    first = int(rng.integers(2))
    poss, h2 = first, False
    yl = float(rng.choice(mech.start_pools["kick"]))
    while gsr > 0:
        if gsr <= 1800 and not h2:
            h2, poss = True, 1 - first
            yl = float(rng.choice(mech.start_pools[0]))
        half_rem = gsr - 1800 if gsr > 1800 else gsr
        qtr = min(4, 1 + int((3600 - gsr) // 900))
        cls, el = drive(poss, yl, half_rem, qtr, gsr)
        gsr = max(0.0, gsr - el)
        poss, yl = nxt(poss, cls)
        st["min_clock"] = min(st["min_clock"], gsr)
    reg = list(st["score"])
    ot = False
    if params.ot and reg[0] == reg[1]:
        ot, rem, k, state = True, OT_SECONDS, 0, "first"
        poss = int(rng.integers(2))
        yl = float(rng.choice(mech.start_pools["kick"]))
        while rem > 0 and k < 30:
            before = tuple(st["score"])
            cls, el = drive(poss, yl, rem, 4, -(OT_SECONDS - rem))
            k += 1
            rem = max(0.0, rem - el)
            changed = tuple(st["score"]) != before
            if state == "first":
                if changed and cls in (TD, DTD):
                    break
                state = "second" if (changed and cls == FG) else "sudden"
            elif state == "second":
                if not changed or cls in (TD, DTD):
                    break
                state = "sudden"
            elif changed:
                break
            poss, yl = nxt(poss, cls)
    return {"score": st["score"], "reg_score": reg, "ot": ot, "plays": st["plays"], "outc": outc, "passrun": passrun,
            "n_drives": st["n_drives"], "rec_yd": rec_yd, "rec_n": rec_n, "rec_tg": rec_tg, "ru_yd": ru_yd,
            "ru_n": ru_n, "tds": tds, "qb_yd": qb_yd, "min_clock": st["min_clock"]}


def simulate_game(mech, gi, n_sims, conc, params: V2Params, seed: int | None = None):
    rng = np.random.default_rng(game_seed(gi.game_id) if seed is None else seed)
    runs = [simulate_once(mech, gi, rng, conc, params) for _ in range(n_sims)]
    out = {k: np.array([r[k] for r in runs]) for k in ("score", "reg_score", "ot", "plays", "outc", "passrun",
                                                       "n_drives", "qb_yd")}
    out["min_clock"] = min(r["min_clock"] for r in runs)
    for k in ("rec_yd", "rec_n", "rec_tg", "ru_yd", "ru_n", "tds"):
        out[k] = [np.array([r[k][i] for r in runs]) for i in range(2)]
    return out
