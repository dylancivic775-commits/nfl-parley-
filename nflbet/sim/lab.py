"""Synthetic Football Simulation Lab, first vertical slice.

Pipeline (one command, ``python -m nflbet.sim run``):

1. **World.** 32 fictional teams with hidden true offence/defence strengths that drift weekly, one starting
   QB per team with a hidden true attempts mean and yards-per-attempt.
2. **History.** ``n_seasons`` regular seasons of 17 weeks are simulated. Every game result and QB stat line
   goes into a HIDDEN outcome vault. Only a SHA-256 commitment of the vault is published before any
   prediction is made.
3. **Fictional market.** For each game, a fictional book posts a moneyline and a QB passing-yards line. The
   prices are built from the hidden truth plus noise and a vig, so the market is informative but imperfect.
4. **Chronological predictions.** For each week, ``as_of`` is one hour before the week's first kickoff. Only
   results revealed before ``as_of`` are public. The EXISTING, unchanged models are fitted on that public view:
   ``nflbet.models.team_strength.fit``, ``score_dist.moneyline_probs`` and ``props.build`` (``passing_yards``).
5. **Saved pregame tickets.** A fixed, predeclared rule (``RULE``, hashed into every ticket file) selects
   paper tickets when the model's probability beats the de-vigged market by ``RULE['min_edge']``. Each
   week's tickets are written and hash-chained BEFORE that week's outcomes are revealed.
6. **Reveal and settlement.** After the week, its outcomes are revealed from the vault, checked against the
   commitment, settled at the posted prices, and added to the public history.
7. **Held-out evaluation.** Seasons are split in advance into development (all but the last) and held-out
   (the last season). The rule is never tuned: it is a constant fixed before the run. Metrics per split:
   log loss and Brier of the model against the de-vigged market, ticket count, flat-stake ROI with a bootstrap
   95% interval.

Fictional team names are mapped to internal slot codes only because the unchanged team model indexes by
slot. Every output uses the fictional names.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from ..models import props as P
from ..models import score_dist as SD
from ..models import team_strength as TS

FICTIONAL_TEAMS = [
    "Harbor City Gulls", "Ironvale Forgers", "Pine Hollow Elk", "Redwater Herons", "Saltmarsh Otters",
    "Granite Peak Rams", "Sunfield Larks", "Coldbrook Lynx", "Ember Bay Foxes", "Northgate Owls",
    "Willow Creek Badgers", "Stonebridge Wardens", "Copper Plains Bison", "Mistral Coast Pelicans",
    "Ashford Hornets", "Bluewater Marlins", "Highmoor Stags", "Driftwood Crabs", "Kestrel Valley Hawks",
    "Lantern Harbor Squids", "Oakshire Boars", "Quarry Town Moles", "Riverbend Beavers", "Thornfield Wolves",
    "Velvet Ridge Moths", "Westmarch Ospreys", "Yellowstone Flats Coyotes", "Briarwood Hedgehogs",
    "Cinder Falls Salamanders", "Dunmore Puffins", "Elmstead Ravens", "Frostgate Walruses",
]
SLOT = dict(zip(FICTIONAL_TEAMS, TS.TEAMS))          # fictional name -> internal model slot (never shown)
NAME = {v: k for k, v in SLOT.items()}

# Predeclared selection rule. Changing it is a new experiment, never a re-tune after seeing results.
RULE = {"min_edge": 0.04, "markets": ["moneyline", "passing_yards"], "stake": 1.0, "max_per_week": 6}
EPOCH = pd.Timestamp("2041-09-08 17:00", tz="UTC")    # fictional calendar, far from any real season
LIVE_DIRS = ("data", "reports", "config")


def american(p: float, vig: float) -> int:
    """Price a probability with a proportional vig, as an American price."""
    q = min(max(p * (1 + vig), 0.02), 0.98)
    return int(round(-100 * q / (1 - q))) if q >= 0.5 else int(round(100 * (1 - q) / q))


def implied(price: int) -> float:
    return -price / (-price + 100) if price < 0 else 100 / (price + 100)


def decimal(price: int) -> float:
    return 1 + (100 / -price if price < 0 else price / 100)


def sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def safe_out(out: Path) -> Path:
    """Refuse to write simulator output into the live repository data/report/config folders."""
    out = Path(out).resolve()
    repo = Path(__file__).resolve().parents[2]
    for d in LIVE_DIRS:
        live = (repo / d).resolve()
        if out == live or live in out.parents:
            raise ValueError(f"simulator output may not go under live folder {live}")
    return out


@dataclass
class World:
    seed: int
    n_seasons: int

    def __post_init__(self):
        r = np.random.default_rng(self.seed)
        self.rng = r
        self.off = r.normal(0, 3.5, 32)
        self.dfn = r.normal(0, 3.5, 32)
        self.qb_att = r.normal(34, 3, 32).clip(26, 42)
        self.qb_ypa = r.normal(7.0, 0.6, 32).clip(5.5, 8.6)

    def drift(self):
        self.off = 0.97 * self.off + self.rng.normal(0, 0.45, 32)
        self.dfn = 0.97 * self.dfn + self.rng.normal(0, 0.45, 32)
        self.qb_ypa = (self.qb_ypa + self.rng.normal(0, 0.05, 32)).clip(5.5, 8.6)

    def true_pts(self, h, a):
        return 22.0 + 1.5 + self.off[h] - self.dfn[a], 22.0 + self.off[a] - self.dfn[h]

    def true_home_win(self, h, a):
        mh, ma = self.true_pts(h, a)
        pmf = SD.margin_pmf(mh - ma, 13.5, SD.default_weights())
        hw, aw, t = SD.moneyline_probs(pmf)
        return hw / (hw + aw)

    def qb_dist(self, t, n=4000):
        att = self.rng.negative_binomial(40, 40 / (40 + self.qb_att[t]), n)
        return att * self.qb_ypa[t] + self.rng.normal(0, 1, n) * np.sqrt(att) * 6.5


def simulate(seed: int = 7, n_seasons: int = 4):
    """Build the world, the fictional market and the hidden vault. Returns (games, market, vault)."""
    w = World(seed, n_seasons)
    r = w.rng
    games, market, vault = [], [], {}
    for s in range(1, n_seasons + 1):
        for wk in range(1, 18):
            w.drift()
            order = r.permutation(32)
            kick0 = EPOCH + pd.Timedelta(days=364 * (s - 1) + 7 * (wk - 1))
            for i in range(16):
                h, a = int(order[2 * i]), int(order[2 * i + 1])
                gid = f"S{s}_W{wk:02d}_{i:02d}"
                kick = kick0 + pd.Timedelta(hours=3 * (i % 3))
                mh, ma = w.true_pts(h, a)
                hs = max(int(round(r.normal(mh, 9.6))), 0)
                as_ = max(int(round(r.normal(ma, 9.6))), 0)
                ph = w.true_home_win(h, a)
                pm = float(np.clip(ph + r.normal(0, 0.035), 0.03, 0.97))   # imperfect market view
                ml_h, ml_a = american(pm, 0.024), american(1 - pm, 0.024)
                qb = {}
                for side, t in (("home", h), ("away", a)):
                    sims = w.qb_dist(t)
                    line = float(np.floor(np.median(sims) + r.normal(0, 9)) + 0.5)
                    att = int(r.negative_binomial(40, 40 / (40 + w.qb_att[t])))
                    yds = int(round(att * w.qb_ypa[t] + r.normal(0, 1) * np.sqrt(max(att, 1)) * 6.5))
                    qb[side] = dict(player_id="QB_" + FICTIONAL_TEAMS[t].replace(" ", "_"), line=line, att=att, yds=yds)
                    market.append(dict(game_id=gid, market="passing_yards", player_id=qb[side]["player_id"],
                                       team=FICTIONAL_TEAMS[t], line=line, over=-110, under=-110))
                games.append(dict(game_id=gid, season=s, week=wk, kickoff=kick,
                                  result_available_at=kick + pd.Timedelta(hours=4),
                                  home=FICTIONAL_TEAMS[h], away=FICTIONAL_TEAMS[a]))
                market.append(dict(game_id=gid, market="moneyline", home_price=ml_h, away_price=ml_a))
                vault[gid] = dict(home_score=hs, away_score=as_,
                                  qb={qb[k]["player_id"]: dict(attempts=qb[k]["att"], passing_yards=qb[k]["yds"])
                                      for k in qb})
    return pd.DataFrame(games), pd.DataFrame(market), vault


class Vault:
    """Hidden outcomes. Only a commitment is visible until ``reveal`` is called for a finished game."""

    def __init__(self, outcomes: dict):
        self._o = outcomes
        self.commitment = sha(outcomes)
        self.revealed = set()

    def reveal(self, game_id: str, now: pd.Timestamp, available_at: pd.Timestamp) -> dict:
        if now < available_at:
            raise TS.LeakageError(f"{game_id} outcome requested before it is available")
        self.revealed.add(game_id)
        return self._o[game_id]

    def verify(self) -> bool:
        return sha(self._o) == self.commitment


def run(out: Path, seed: int = 7, n_seasons: int = 4, warmup_seasons: int = 1) -> dict:
    out = safe_out(out)
    out.mkdir(parents=True, exist_ok=True)
    games, market, outcomes = simulate(seed, n_seasons)
    vault = Vault(outcomes)
    del outcomes                                            # the run loop only sees the vault
    rule_hash = sha(RULE)
    (out / "commitment.json").write_text(json.dumps(
        {"vault_sha256": vault.commitment, "rule": RULE, "rule_sha256": rule_hash, "seed": seed,
         "n_seasons": n_seasons, "fictional": True}, indent=2))
    holdout = n_seasons
    public_games, public_qb = [], []
    tickets, preds, chain = [], [], "genesis"
    params = None
    for (s, wk), wkg in games.groupby(["season", "week"], sort=True):
        as_of = wkg.kickoff.min() - pd.Timedelta(hours=1)
        pg = pd.DataFrame(public_games)
        if s > warmup_seasons:
            if params is None or wk == 1:                    # prop dispersion: completed seasons only
                qs = pd.DataFrame(public_qb)
                params = P.fit_params(qs, sorted(qs.season.unique()))
            tm = TS.fit(pg.assign(played=True, neutral=0, rest_diff=0.0), as_of)
            qs = pd.DataFrame(public_qb).sort_values("kickoff")
            week_tix = []
            for g in wkg.itertuples():
                m = tm.predict(SLOT[g.home], SLOT[g.away])
                hw, aw, _ = SD.moneyline_probs(SD.margin_pmf(m["margin"], 13.5, SD.default_weights()))
                p_home = hw / (hw + aw)
                ml = market[(market.game_id == g.game_id) & (market.market == "moneyline")].iloc[0]
                ih, ia = implied(int(ml.home_price)), implied(int(ml.away_price))
                mkt_home = ih / (ih + ia)
                preds.append(dict(game_id=g.game_id, season=s, market="moneyline", model_p=p_home,
                                  market_p=mkt_home, as_of=as_of.isoformat()))
                for side, p, mp, price in (("home", p_home, mkt_home, int(ml.home_price)),
                                           ("away", 1 - p_home, 1 - mkt_home, int(ml.away_price))):
                    week_tix.append(dict(game_id=g.game_id, market="moneyline",
                                         selection=g.home if side == "home" else g.away, side=side,
                                         model_p=p, market_p=mp, edge=p - mp, price=price))
                for pm in market[(market.game_id == g.game_id) & (market.market == "passing_yards")].itertuples():
                    h = P.history(qs[qs.player_id == pm.player_id], as_of)
                    dist = P.build("passing_yards", h, "QB", params)
                    if dist is None:
                        continue
                    over, _ = dist.prob("over", pm.line)
                    preds.append(dict(game_id=g.game_id, season=s, market="passing_yards", model_p=over,
                                      market_p=0.5, as_of=as_of.isoformat(), player_id=pm.player_id,
                                      line=pm.line))
                    for side, p, price in (("over", over, pm.over), ("under", 1 - over, pm.under)):
                        week_tix.append(dict(game_id=g.game_id, market="passing_yards", player_id=pm.player_id,
                                             selection=f"{pm.team} QB {side} {pm.line}", side=side, line=pm.line,
                                             model_p=p, market_p=0.5, edge=p - 0.5, price=int(price)))
            chosen = sorted([t for t in week_tix if t["edge"] >= RULE["min_edge"]],
                            key=lambda t: -t["edge"])[:RULE["max_per_week"]]
            record = dict(season=s, week=wk, recorded_at=as_of.isoformat(), rule_sha256=rule_hash,
                          prev=chain, tickets=chosen, revealed_before_write=sorted(
                              gid for gid in vault.revealed if gid in set(wkg.game_id)))
            assert not record["revealed_before_write"], "outcome revealed before pregame ticket write"
            chain = sha(record)
            record["sha256"] = chain
            with (out / "tickets.jsonl").open("a") as f:
                f.write(json.dumps(record, default=str) + "\n")
            tickets.extend(dict(t, season=s, week=wk) for t in chosen)
        # reveal this week's outcomes only after its tickets are saved
        reveal_time = wkg.result_available_at.max()
        for g in wkg.itertuples():
            o = vault.reveal(g.game_id, reveal_time, g.result_available_at)
            public_games.append(dict(game_id=g.game_id, season=s, kickoff=g.kickoff,
                                     result_available_at=g.result_available_at, home_team=SLOT[g.home],
                                     away_team=SLOT[g.away], home_score=o["home_score"],
                                     away_score=o["away_score"]))
            for pid, st in o["qb"].items():
                public_qb.append(dict(player_id=pid, season=s, position="QB", kickoff=g.kickoff,
                                      result_available_at=g.result_available_at, attempts=st["attempts"],
                                      passing_yards=st["passing_yards"], passing_tds=0, targets=0,
                                      receptions=0, receiving_yards=0, carries=0, rushing_yards=0))
    assert vault.verify(), "vault changed after commitment"
    res = pd.DataFrame(public_games).set_index("game_id")
    qb_res = {}
    for gid, o in ((g, vault._o[g]) for g in vault.revealed):
        for pid, st in o["qb"].items():
            qb_res[(gid, pid)] = st["passing_yards"]
    settled = [settle(t, res, qb_res) for t in tickets]
    pr = pd.DataFrame(preds)
    pr["y"] = [outcome_y(r, res, qb_res) for r in pr.itertuples()]
    summary = evaluate(pd.DataFrame(settled), pr, holdout, seed)
    summary.update(vault_verified=True, vault_sha256=vault.commitment, rule=RULE, rule_sha256=rule_hash,
                   ticket_chain_head=chain, fictional=True,
                   disclaimer="Fictional league. Says nothing about real NFL accuracy or profitability.")
    pd.DataFrame(settled).to_csv(out / "settled_tickets.csv", index=False)
    pr.to_csv(out / "predictions.csv", index=False)
    (out / "evaluation.json").write_text(json.dumps(summary, indent=2, default=float))
    return summary


def outcome_y(r, res, qb_res):
    g = res.loc[r.game_id]
    if r.market == "moneyline":
        return np.nan if g.home_score == g.away_score else float(g.home_score > g.away_score)
    y = qb_res[(r.game_id, r.player_id)]
    return float(y > r.line)


def settle(t: dict, res: pd.DataFrame, qb_res: dict) -> dict:
    g = res.loc[t["game_id"]]
    if t["market"] == "moneyline":
        if g.home_score == g.away_score:
            result = "push"
        else:
            result = "win" if (g.home_score > g.away_score) == (t["side"] == "home") else "loss"
    else:
        y = qb_res[(t["game_id"], t["player_id"])]
        result = "win" if (y > t["line"]) == (t["side"] == "over") else "loss"
    stake = RULE["stake"]
    pnl = {"win": stake * (decimal(t["price"]) - 1), "loss": -stake, "push": 0.0}[result]
    return dict(t, result=result, pnl=pnl)


def _ll(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def evaluate(st: pd.DataFrame, pr: pd.DataFrame, holdout: int, seed: int) -> dict:
    out = {}
    r = np.random.default_rng(seed + 1)
    for split, sel_t, sel_p in (("development", st.season < holdout if len(st) else [], pr.season < holdout),
                                ("held_out", st.season == holdout if len(st) else [], pr.season == holdout)):
        d = {}
        p = pr[sel_p].dropna(subset=["y"])
        for mk, g in p.groupby("market"):
            d[mk] = dict(n=int(len(g)), model_logloss=_ll(g.model_p, g.y), market_logloss=_ll(g.market_p, g.y),
                         model_brier=float(((g.model_p - g.y) ** 2).mean()),
                         market_brier=float(((g.market_p - g.y) ** 2).mean()))
        t = st[sel_t] if len(st) else st
        if len(t):
            pnl = t.pnl.to_numpy()
            boot = [r.choice(pnl, len(pnl)).mean() for _ in range(2000)]
            d["tickets"] = dict(n=int(len(t)), wins=int((t.result == "win").sum()),
                                roi=float(pnl.mean()), roi_ci95=[float(np.percentile(boot, 2.5)),
                                                                 float(np.percentile(boot, 97.5))])
            d["tickets"]["by_market"] = {mk: dict(n=int(len(g)), roi=float(g.pnl.mean()))
                                         for mk, g in t.groupby("market")}
        else:
            d["tickets"] = dict(n=0)
        out[split] = d
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python -m nflbet.sim", description="Fictional-league simulation lab")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--out", default="sim_lab_runs/run")
    r.add_argument("--seed", type=int, default=7)
    r.add_argument("--seasons", type=int, default=4)
    a = ap.parse_args(argv)
    s = run(Path(a.out), a.seed, a.seasons)
    print(json.dumps(s, indent=2, default=float))
    return 0
