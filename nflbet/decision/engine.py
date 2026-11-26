"""Turn the latest odds snapshots into ELIGIBLE / WATCHLIST / PASS decisions with explicit reasons.

Probability used for EV ("final"):
* Game markets: the backtest-fitted stack of no-vig market consensus and the team model, if a backtest
  artifact exists; otherwise the market consensus alone. Never the raw model.
* Props: the market consensus (other books, no-vig) blended with the prop model at
  ``decision.prop_model_weight``. There is no historical prop-odds backtest, so this weight is NOT validated.

ELIGIBLE requires, in addition to every data check:
* the market passed validation (game markets: backtest selected a threshold; props: market in the
  supported list from the prop evaluation), unless ``decision.allow_unvalidated`` is true, and
* conservative EV (probability shrunk by z * sd) >= threshold at the ACTUAL offered FanDuel price.

Anything else with positive point EV is WATCHLIST; the rest PASS. Every candidate keeps its reasons.
"""
from __future__ import annotations

import json
import logging
import re
import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from .. import odds as O
from ..evaluation import metrics as M
from ..models import props as P
from ..models import score_dist as SD
from ..models import team_strength as TS

log = logging.getLogger(__name__)
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def norm_name(name: str) -> str:
    toks = re.sub(r"[^a-z ]", "", (name or "").lower().replace("-", " ").replace(".", "")).split()
    return " ".join(t for t in toks if t not in SUFFIXES)


def forward_ok(fe: dict, dc: dict) -> bool:
    """Forward paper evidence for a prop market. ALL are required:
    * at least ``prop_forward_min_bets`` settled bets (default 200);
    * at least ``prop_forward_min_games`` distinct games, counted by stable game id (default 50);
    * game-clustered bootstrap P(ROI <= 0) below ``prop_forward_max_p_loss`` (default 0.10).
    The sample-size minimums alone never qualify a market; missing or NaN evidence fails."""
    bets, games, p_loss = fe.get("bets", 0), fe.get("games", 0), fe.get("p_roi_le_0")
    if p_loss is None or not np.isfinite(p_loss):
        return False
    return (bets >= dc.get("prop_forward_min_bets", 200) and games >= dc.get("prop_forward_min_games", 50)
            and p_loss < dc.get("prop_forward_max_p_loss", 0.10))


@dataclass
class Candidate:
    game_id: str
    event_id: str
    commence_time: str
    matchup: str
    market: str
    selection: str           # home/away/over/under
    label: str
    player: str
    point: Optional[float]
    book: str
    price_american: float
    price_published_at: Optional[str]
    price_ingested_at: str
    is_demo: bool
    model_prob: Optional[float] = None      # P(win | no push) from the model
    model_push: float = 0.0
    prob_sd: float = 0.0
    market_prob: Optional[float] = None     # no-vig consensus P(win | no push)
    market_books: int = 0
    final_prob: Optional[float] = None
    conservative_prob: Optional[float] = None
    ev: Optional[float] = None
    conservative_ev: Optional[float] = None
    ev_vs_market: Optional[float] = None
    fair_american: Optional[float] = None
    min_american: Optional[float] = None
    status: str = "pass"
    reasons: List[str] = field(default_factory=list)
    factors: List[str] = field(default_factory=list)
    risks: List[str] = field(default_factory=list)
    stake: float = 0.0
    scenarios: Dict[str, float] = field(default_factory=dict)
    role_status: str = ""                   # set by decision.role_check (labels only; never changes the numbers)
    role_notes: List[str] = field(default_factory=list)


def load_artifacts(reports_dir: str) -> dict:
    """Backtest outputs from reports/backtest, falling back to the committed copies in docs/results."""
    committed = Path(__file__).resolve().parent.parent.parent / "docs" / "results"
    out = {}
    for name, fn in (("game", "model_artifact.json"), ("game_report", "game_backtest.json"),
                     ("props", "prop_backtest.json")):
        for d in (Path(reports_dir) / "backtest", committed):
            if (d / fn).exists():
                out[name] = json.loads((d / fn).read_text())
                break
    return out


def latest_offers(snaps: pd.DataFrame, now: pd.Timestamp) -> pd.DataFrame:
    """Current offers as of ``now``: for each (event, book, market, player) take the most recent pull at or
    before now, and keep every line (point) quoted in that pull. Lines a book has since removed disappear
    instead of lingering as stale rows; for game lines this is the one current line per side."""
    s = snaps.copy()
    s["ingested_ts"] = pd.to_datetime(s["ingested_at"], utc=True)
    s = s[s["ingested_ts"] <= now]
    if s.empty:
        return s
    key = ["event_id", "book", "market", "player"]
    last = s.groupby(key)["ingested_ts"].transform("max")
    s = s[s["ingested_ts"] == last].sort_values("ingested_ts")
    return s.drop_duplicates(key + ["outcome", "point"], keep="last")


def consensus(offers: pd.DataFrame, row, primary: str, method: str, min_books: int) -> tuple:
    """No-vig consensus P(selection) from other books quoting the same line. Falls back to the primary
    book's own two-sided no-vig price if too few others quote it (flagged)."""
    other = {"home": "away", "away": "home", "over": "under", "under": "over"}[row.outcome]
    same = offers[(offers["event_id"] == row.event_id) & (offers["market"] == row.market)
                  & (offers["player"] == row.player)]
    probs, books = [], []
    for book, grp in same.groupby("book"):
        a = grp[grp["outcome"] == row.outcome]
        b = grp[grp["outcome"] == other]
        if a.empty or b.empty:
            continue
        a, b = a.iloc[0], b.iloc[0]
        if row.market == "spread":
            if pd.isna(a.point) or abs(a.point - row.point) > 1e-9 or abs(b.point + row.point) > 1e-9:
                continue
        elif row.market != "moneyline":
            if abs(a.point - row.point) > 1e-9 or abs(b.point - row.point) > 1e-9:
                continue
        probs.append((book, O.novig([a.price_decimal, b.price_decimal], method)[0]))
    others = [p for bk, p in probs if bk != primary]
    if len(others) >= min_books:
        return float(statistics.median(others)), len(others), "consensus"
    own = [p for bk, p in probs if bk == primary]
    if own:
        return float(own[0]), 0, "primary-book no-vig only"
    if others:
        return float(statistics.median(others)), len(others), "thin consensus"
    return None, 0, "no two-sided market"


class Engine:
    def __init__(self, cfg: dict, data: dict, artifacts: dict, now: pd.Timestamp,
                 forward: Optional[Dict[str, dict]] = None):
        self.cfg, self.data, self.art, self.now = cfg, data, artifacts, now
        # forward paper evidence per prop market: {"player_reception_yds": {"bets": n, "games": g, "p_roi_le_0": p}}
        self.forward = forward or {}
        self.games = data["games"]
        self.dc = cfg["decision"]
        ga = artifacts.get("game")
        hl = ga["half_life"] if ga else cfg["model"]["half_life_days"]
        lam = ga["lam"] if ga else cfg["model"]["ridge_lambda"]
        self.team_model = TS.fit(self.games, now, hl, lam, cfg["model"]["use_rest"])
        if ga:
            self.kw = SD.KeyWeights(np.array(ga["margin_w"]), np.array(ga["total_w"]), ga["margin_sd"], ga["total_sd"])
            self.model_version = ga["model_version"]
        else:
            self.kw = SD.default_weights()
            self.model_version = "team-ridge-v1|no-backtest-artifact"
        self.novig_method = ga["novig_method"] if ga else cfg["odds"]["novig_method"]
        self.game_threshold = ga.get("selected_threshold") if ga else None
        pr = artifacts.get("props") or {}
        self.supported_props = set(pr.get("supported_markets", []))
        self.prop_params = None
        self.stats_by_name = {}
        if "stats" in data:
            seasons = sorted(data["stats"]["season"].unique())
            pin = cfg.get("props", {}).get("pinned_params")
            if pin:     # frozen parameters: the data download no longer moves the model (or its fingerprint)
                pin_path = Path(pin)
                if not pin_path.is_absolute():
                    pin_path = Path(__file__).resolve().parents[2] / pin_path
                self.prop_params = P.load_params(pin_path)
            else:
                self.prop_params = P.fit_params(data["stats"], seasons[:-1] if len(seasons) > 1 else seasons)
            for pid, g in data["stats"].groupby("player_id"):
                last = g.iloc[-1]
                self.stats_by_name.setdefault((norm_name(last["player_display_name"]), last["team"]), []).append(g)
        self.injuries = data.get("injuries")

    # ------------------------------------------------------------------- shared --

    def _min_ev(self, market: str = "") -> float:
        if market in ("moneyline", "spread", "total") and self.game_threshold is not None:
            return float(self.game_threshold)
        return float(self.dc["min_ev"])

    def _finish(self, c: Candidate, validated: bool, validation_note: str) -> Candidate:
        if c.final_prob is None:
            c.status = "pass"
            return c
        pw = c.final_prob * (1 - c.model_push)
        dec = O.american_to_decimal(c.price_american)
        c.ev = O.expected_value(pw, dec, c.model_push)
        c.conservative_prob = max(c.final_prob - self.dc["z_conservative"] * c.prob_sd, 0.0)
        c.conservative_ev = O.expected_value(c.conservative_prob * (1 - c.model_push), dec, c.model_push)
        if c.market_prob is not None:
            c.ev_vs_market = O.expected_value(c.market_prob * (1 - c.model_push), dec, c.model_push)
        c.fair_american = O.decimal_to_american(O.fair_decimal(pw, c.model_push)) if 0 < pw < 1 else None
        min_dec = O.min_acceptable_decimal(c.conservative_prob * (1 - c.model_push), c.model_push, self._min_ev(c.market)) \
            if c.conservative_prob > 0 else float("inf")
        c.min_american = O.decimal_to_american(min_dec) if np.isfinite(min_dec) and min_dec > 1 else None
        if c.ev > self.dc.get("max_plausible_ev", 0.12):
            c.reasons.append(f"DATA: implausibly large edge (EV {c.ev:+.1%}); usually a stale or mismatched line")
        if not validated and not self.dc.get("allow_unvalidated", False):
            c.reasons.append(validation_note)
        hard = list(c.reasons)
        if not hard and c.conservative_ev >= self._min_ev(c.market):
            c.status = "eligible"
        elif c.ev > self.dc["watchlist_ev"] and all(not r.startswith(("STALE", "DATA", "INJURY", "STARTED")) for r in hard):
            c.status = "watchlist"
            if c.conservative_ev < self._min_ev(c.market):
                c.reasons.append(f"conservative EV {c.conservative_ev:+.1%} below threshold {self._min_ev(c.market):.1%}")
        else:
            c.status = "pass"
            if c.ev <= self.dc["watchlist_ev"]:
                c.reasons.append(f"no edge at offered price (EV {c.ev:+.1%})")
        return c

    def _base(self, row, game) -> Candidate:
        c = Candidate(game_id=row.game_id, event_id=row.event_id, commence_time=row.commence_time,
                      matchup=f"{game.away_team} @ {game.home_team}", market=row.market, selection=row.outcome,
                      label="", player=row.player or "", point=None if pd.isna(row.point) else float(row.point),
                      book=row.book, price_american=float(row.price_american),
                      price_published_at=row.published_at, price_ingested_at=row.ingested_at,
                      is_demo=bool(row.is_demo))
        seen = pd.Timestamp(row.ingested_at)
        fetched = getattr(row, "provider_fetched_at", None)
        if isinstance(fetched, str) and fetched:
            seen = min(seen, pd.Timestamp(fetched))   # the provider's last poll of the book bounds freshness
        age = (self.now - seen).total_seconds() / 60
        if age > self.cfg["data"]["odds_max_age_minutes"]:
            c.reasons.append(f"STALE: price is {age:.0f} min old (max {self.cfg['data']['odds_max_age_minutes']})")
        if pd.Timestamp(row.commence_time) <= self.now:
            c.reasons.append("STARTED: game has kicked off")
        if c.is_demo:
            c.risks.append("DEMO DATA: synthetic prices, not a real market")
        return c

    def _team_injuries(self, game) -> Dict[str, List[str]]:
        out = {game.home_team: [], game.away_team: []}
        inj = self.injuries
        if inj is None:
            return out
        x = inj[(inj["season"] == game.season) & (inj["week"] == game.week)
                & inj["team"].isin(out) & inj["report_status"].isin(["Out", "Doubtful", "Questionable"])]
        for r in x.itertuples():
            out[r.team].append(f"{r.full_name} ({r.position}) {r.report_status}")
        return out

    # --------------------------------------------------------------- game lines --

    def game_candidates(self, offers: pd.DataFrame) -> List[Candidate]:
        primary = self.cfg["odds"]["primary_book"]
        res = []
        fd = offers[(offers["book"] == primary) & offers["market"].isin(["moneyline", "spread", "total"])]
        gidx = self.games.set_index("game_id")
        for row in fd.itertuples():
            game = gidx.loc[row.game_id]
            game = game if isinstance(game, pd.Series) else game.iloc[0]
            game = game.copy(); game["game_id"] = row.game_id
            g = pd.Series(game)
            c = self._base(row, g)
            side = {"home": g.home_team, "away": g.away_team}.get(row.outcome, row.outcome.title())
            c.label = {"moneyline": f"{side} ML", "spread": f"{side} {c.point:+g}" if c.point is not None else side,
                       "total": f"{row.outcome.title()} {c.point:g}" if c.point is not None else "total"}[row.market]
            pred = self.team_model.predict(g.home_team, g.away_team, int(g.neutral),
                                           0.0 if pd.isna(g.rest_diff) else float(g.rest_diff))
            mp = SD.margin_pmf(pred["margin"], self.kw.margin_sd, self.kw)
            tp = SD.total_pmf(pred["total"], self.kw.total_sd, self.kw)
            pw, pp = SD.outcome_probs(row.market, row.outcome, c.point, mp, tp)
            key = "margin" if row.market != "total" else "total"
            sdp = pred[f"{key}_sd_param"]
            hi = SD.outcome_probs(row.market, row.outcome, c.point,
                                  SD.margin_pmf(pred["margin"] + sdp, self.kw.margin_sd, self.kw),
                                  SD.total_pmf(pred["total"] + sdp, self.kw.total_sd, self.kw))
            lo = SD.outcome_probs(row.market, row.outcome, c.point,
                                  SD.margin_pmf(pred["margin"] - sdp, self.kw.margin_sd, self.kw),
                                  SD.total_pmf(pred["total"] - sdp, self.kw.total_sd, self.kw))
            c.model_prob, c.model_push = pw / (1 - pp), pp
            model_sd = abs(hi[0] / (1 - hi[1]) - lo[0] / (1 - lo[1])) / 2
            mkt, nb, how = consensus(offers, row, primary, self.novig_method, self.cfg["odds"]["min_books_for_consensus"])
            c.market_prob, c.market_books = mkt, nb
            if mkt is None:
                c.reasons.append("DATA: no two-sided market to benchmark against")
                res.append(self._finish(c, False, ""))
                continue
            if how != "consensus":
                c.risks.append(f"market benchmark is {how}")
            ga = self.art.get("game")
            if ga and self.dc.get("blend_with_market", True):
                b = np.array(ga["stack_coefs"][row.market])
                # stack coefficients were fitted on side A (home/over); flip for side B
                a_mkt = mkt if row.outcome in ("home", "over") else 1 - mkt
                a_mod = c.model_prob if row.outcome in ("home", "over") else 1 - c.model_prob
                pa = float(M.sigmoid(b @ np.array([1.0, M.logit(a_mkt), M.logit(a_mod)])))
                c.final_prob = pa if row.outcome in ("home", "over") else 1 - pa
                pm = min(max(c.model_prob, 1e-4), 1 - 1e-4)
                c.prob_sd = abs(b[2]) * model_sd / (pm * (1 - pm)) * c.final_prob * (1 - c.final_prob)
            else:
                c.final_prob, c.prob_sd = mkt, 0.0
                c.risks.append("no backtest artifact: using market consensus only")
            if abs(c.model_prob - mkt) > self.dc["max_model_market_gap"]:
                c.risks.append(f"model and market disagree by {abs(c.model_prob - mkt):.0%}: likely information "
                               f"the model lacks (injuries, QB change)")
            c.factors += [f"team model: {g.home_team} {pred['home_pts']:.1f} - {g.away_team} {pred['away_pts']:.1f} "
                          f"(margin sd of mean {pred['margin_sd_param']:.1f})",
                          f"model P={c.model_prob:.1%} vs market {mkt:.1%} ({nb} books, {self.novig_method} no-vig)"]
            if c.model_push > 0.02:
                c.factors.append(f"push probability {c.model_push:.1%}")
            if not pd.isna(g.rest_diff) and abs(g.rest_diff) >= 3:
                c.factors.append(f"rest difference (home - away) {g.rest_diff:+.0f} days")
            inj = self._team_injuries(g)
            for team, lst in inj.items():
                for s_ in lst:
                    if "(QB)" in s_:
                        c.reasons.append(f"INJURY: {team} {s_}: team model cannot price a QB change")
                if lst:
                    c.risks.append(f"{team} injury report: " + "; ".join(lst[:6]) + (" ..." if len(lst) > 6 else ""))
            c.risks.append("team model ignores injuries, depth charts and weather")
            validated = self.game_threshold is not None
            res.append(self._finish(c, validated,
                                    "UNVALIDATED: game-market backtest found no edge that survived validation"))
        return res

    # -------------------------------------------------------------------- props --

    def prop_candidates(self, offers: pd.DataFrame) -> List[Candidate]:
        primary = self.cfg["odds"]["primary_book"]
        res = []
        if self.prop_params is None:
            return res
        fd = offers[(offers["book"] == primary) & offers["market"].str.startswith("player_")]
        gidx = self.games.set_index("game_id")
        for row in fd.itertuples():
            g = gidx.loc[row.game_id]
            g = (g if isinstance(g, pd.Series) else g.iloc[0]).copy()
            g["game_id"] = row.game_id
            c = self._base(row, g)
            market = P.ODDS_MARKET.get(row.market)
            c.label = f"{row.player} {row.outcome.title()} {c.point:g} {market.replace('_', ' ')}"
            hits = [h for team in (g.home_team, g.away_team) for h in self.stats_by_name.get((norm_name(row.player), team), [])]
            if len(hits) != 1:
                c.reasons.append("DATA: player not found (or ambiguous) on either team's recent stats")
                res.append(c); continue
            hist_all = hits[0]
            team = hist_all.iloc[-1]["team"]
            pos = hist_all.iloc[-1]["position"]
            h = P.history(hist_all, self.now)
            if len(h) < self.cfg["props"]["min_prior_games"]:
                c.reasons.append(f"DATA: only {len(h)} recent games")
                res.append(c); continue
            dist = P.build(market, h, pos, self.prop_params)
            if dist is None:
                c.reasons.append(f"DATA: {market} not modelled for position {pos}")
                res.append(c); continue
            opp = P.SPEC[market][0]
            rc = P.role_check(h, opp)
            if rc:
                c.reasons.append(f"INJURY/ROLE: {rc}")
            status = self._player_status(row.player, team, g)
            pw, pp = dist.prob(row.outcome, c.point)
            c.model_prob, c.model_push = pw / max(1 - pp, 1e-9), pp
            # scenario: reduced role (60% of usual opportunity)
            d2 = P.PropDist(dist.market, dist.opp_mean * 0.6, dist.eff, dist.n_games,
                            P._nb_pmf(dist.opp_mean * 0.6, self.prop_params.nb_k.get(opp, 5.0), P.NMAX[opp]),
                            dist.kind, dist.shift, dist.unit_var, dist.game_var)
            pw2, pp2 = d2.prob(row.outcome, c.point)
            c.scenarios = {"full_role": c.model_prob, "reduced_role_60pct": pw2 / max(1 - pp2, 1e-9)}
            if status in ("Out", "Doubtful"):
                c.reasons.append(f"INJURY: listed {status}")
            elif status == "Questionable":
                dec = O.american_to_decimal(c.price_american)
                if min(O.expected_value(p * (1 - c.model_push), dec, c.model_push) for p in c.scenarios.values()) <= 0:
                    c.reasons.append("INJURY: Questionable and EV is not positive in the reduced-role scenario")
                else:
                    c.risks.append("Questionable: EV positive in both role scenarios")
            mates = self._teammates_out(team, pos, g, row.player)
            if mates:
                c.reasons.append("INJURY/ROLE: teammate(s) out, role may change: " + ", ".join(mates))
            mkt, nb, how = consensus(offers, row, primary, self.novig_method, self.cfg["odds"]["min_books_for_consensus"])
            c.market_prob, c.market_books = mkt, nb
            w = self.dc.get("prop_model_weight", 0.5)
            if mkt is None:
                c.reasons.append("DATA: no two-sided market to benchmark against")
                c.final_prob = c.model_prob
            else:
                c.final_prob = (1 - w) * mkt + w * c.model_prob
                if how != "consensus":
                    c.risks.append(f"market benchmark is {how}")
                if abs(c.model_prob - mkt) > self.dc["max_model_market_gap"] * 1.5:
                    c.reasons.append(f"DATA: model and market disagree by {abs(c.model_prob - mkt):.0%}; "
                                     "treating as missing information, not edge")
            # uncertainty: sampling error of the opportunity mean and efficiency from few games
            c.prob_sd = w * 0.5 * abs(c.scenarios["full_role"] - c.scenarios["reduced_role_60pct"]) / np.sqrt(len(h))
            c.factors += [f"{pos} {team}: {opp} {dist.opp_mean:.1f}/game expected (last {len(h)} games, pooled)",
                          f"efficiency {dist.eff:.3g} per {dict(targets='target', carries='carry', attempts='attempt')[opp]}; model mean {dist.mean():.1f}",
                          f"model P={c.model_prob:.1%}" + (f" vs market {mkt:.1%} ({nb} books)" if mkt is not None else "")]
            c.risks.append("prop blend weight is not validated (no historical prop odds)")
            fe = self.forward.get(row.market, {})
            need = self.dc.get("prop_forward_min_bets", 200)
            need_g = self.dc.get("prop_forward_min_games", 50)
            fwd_ok = forward_ok(fe, self.dc)
            if market not in self.supported_props:
                note = f"UNVALIDATED: {market} not in supported prop markets from the predictive evaluation"
            elif not fwd_ok:
                note = (f"PAPER-ONLY: {market} distribution beats a naive baseline, but there is no evidence yet of an "
                        f"edge vs sportsbook prices ({fe.get('bets', 0)}/{need} settled forward paper bets, "
                        f"{fe.get('games', 0)}/{need_g} games)")
            else:
                note = ""
            res.append(self._finish(c, market in self.supported_props and fwd_ok, note))
        return res

    def _player_status(self, player: str, team: str, g) -> str:
        inj = self.injuries
        if inj is None:
            return ""
        x = inj[(inj["season"] == g.season) & (inj["week"] == g.week) & (inj["team"] == team)]
        x = x[x["full_name"].map(norm_name) == norm_name(player)]
        return str(x.iloc[-1]["report_status"]) if len(x) else ""

    def _teammates_out(self, team: str, pos: str, g, player: str) -> List[str]:
        inj = self.injuries
        if inj is None:
            return []
        x = inj[(inj["season"] == g.season) & (inj["week"] == g.week) & (inj["team"] == team)
                & inj["report_status"].isin(["Out", "Doubtful"])]
        group = {"WR": {"WR", "TE"}, "TE": {"WR", "TE"}, "RB": {"RB"}, "QB": {"WR", "TE", "QB"}}.get(pos, {pos})
        if pos in ("WR", "TE", "RB"):
            group = group | {"QB"}
        st = self.data["stats"]
        recent = st[(st["team"] == team) & (st["kickoff"] >= self.now - pd.Timedelta(days=60))]
        share = recent.groupby("player_display_name")[["targets", "carries", "attempts"]].mean().sum(axis=1)
        out = []
        for r in x.itertuples():
            if r.position in group and norm_name(r.full_name) != norm_name(player):
                if r.position == "QB" or share.get(r.full_name, 0) >= 4:
                    out.append(f"{r.full_name} ({r.position} {r.report_status})")
        return out

    def run(self, offers: pd.DataFrame) -> List[Candidate]:
        cands = self.game_candidates(offers) + self.prop_candidates(offers)
        for c in cands:
            c.reasons = [r for r in c.reasons if r]
        order = {"eligible": 0, "watchlist": 1, "pass": 2}
        cands.sort(key=lambda c: (order[c.status], -(c.conservative_ev if c.conservative_ev is not None else -9)))
        return cands
