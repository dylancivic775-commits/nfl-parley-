"""One daily command: pregame data + owner-supplied prices -> ranked research report (+ optional paper-ledger entries).  Research only.

    sh scripts/run_py.sh research/v2/daily.py --game 2026_12_CAR_TB --lines research/v2/lines/2026-11-30_CAR-at-TB_fanduel.csv \
        --out docs/v2/acceptance/2026-11-30_CAR-at-TB_v2.md [--ledger data/research/v2/ledger.jsonl] [--snapshot research/v2/ledger/X.jsonl]

No network, no odds pulls: prices come ONLY from the --lines CSV (see research/v2/README.md for the format).
Pregame data only: rows from the game's week onward are dropped before any feature is built."""
import argparse, json, os, sys, zlib
from datetime import timezone
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
if os.path.dirname(HERE) not in sys.path:
    sys.path.insert(0, os.path.dirname(HERE))
try:
    from . import paths as P, workload as W, market as M, ranking as R, report as REP, ledger as L, validate_workload as VW
except ImportError:
    from v2 import paths as P, workload as W, market as M, ranking as R, report as REP, ledger as L, validate_workload as VW
from nflbet.models import props as CP  # production champion, read-only

MODEL_VERSION = "v2-stage2-compound (research, unfrozen, not production)"
N_SIMS = 20000
PASS_VOL = ("passing_yards", "receiving_yards", "receptions")
CONTAM_FRAC = 0.25            # share of the team's prior games with the announced starter under 60% of team attempts
STARTER_MIN_SHARE = 0.60
STAT_OPP = {"receiving_yards": "team_tgts", "receptions": "team_tgts", "rushing_yards": "team_car", "passing_yards": "team_att"}


def kickoff_utc(g):
    from zoneinfo import ZoneInfo
    t = pd.Timestamp(f"{g.gameday} {g.gametime}").tz_localize(ZoneInfo("America/New_York"))
    return t.tz_convert("UTC").to_pydatetime().replace(tzinfo=timezone.utc)


def read_lines(path):
    d = pd.read_csv(path, comment="#", dtype={"status": str, "note": str})
    need = {"kind", "market", "side", "line", "odds"}
    miss = need - set(d.columns)
    if miss:
        raise SystemExit(f"lines CSV missing columns {sorted(miss)}")
    for c in ("player", "team", "line_type", "timestamp", "sportsbook", "status", "note", "p_model", "p_source"):
        if c not in d.columns: d[c] = np.nan
    return d


def team_facts(A, team, opp, week):
    """Measured facts from prior 2026 games only."""
    x = A[(A.season == 2026) & (A.team == team)].groupby("game_id")[["team_att", "team_car", "team_tgts"]].first()
    return {"games": int(len(x)), "att": float(x.team_att.mean()), "car": float(x.team_car.mean()), "tgts": float(x.team_tgts.mean())}


def allowed_ratio(A, defense, stat):
    """Prior-only opponent-allowed ratio: mean of the stat conceded per game by `defense` (2026, earlier weeks), shrunk to league with 4 pseudo-games."""
    X = A[A.season == 2026].groupby(["game_id", "team", "opp"])[stat].sum().reset_index()
    lg = X[stat].mean(); d = X[X.opp == defense][stat]
    return float((d.sum() + 4 * lg) / (len(d) + 4) / lg) if lg > 0 else float("nan")


def starter_contamination(A, team, starter_id):
    x = A[(A.season == 2026) & (A.team == team)]
    tot = x.groupby("game_id").attempts.sum(); mine = x[x.gsis_id == starter_id].groupby("game_id").attempts.sum().reindex(tot.index).fillna(0)
    share = (mine / tot.replace(0, np.nan)).dropna()
    bad = int((share < STARTER_MIN_SHARE).sum())
    return bad, int(len(share)), bad / max(len(share), 1)


def run(game_id, lines_path, promo, promo_available, injuries, weather, n_sims=N_SIMS):
    games = pd.read_csv(os.path.join(P.RAW, "games.csv"), low_memory=False)
    g = games[games.game_id == game_id].iloc[0]
    wk, season = int(g.week), int(g.season)
    ko = kickoff_utc(g)
    A0 = pd.read_parquet(P.PLAYER_GAMES)
    A0 = A0[A0.status.isin(W.PLAYED)]
    A0 = A0[(A0.season < season) | ((A0.season == season) & (A0.week < wk))].copy()      # pregame only
    lines = read_lines(lines_path)
    props = lines[lines.kind == "prop"].copy()
    # placeholders for the game being predicted (zero stats; features use strictly prior rows only)
    ph, unmatched = [], []
    keys = props[["player", "team"]].drop_duplicates()
    for r in keys.itertuples():
        m = A0[(A0.name == r.player) & (A0.team == r.team)].sort_values(["season", "week"])
        if m.empty:
            unmatched.append(r.player); continue
        last = m.iloc[-1]
        row = {c: np.nan for c in A0.columns}
        row.update(season=season, week=wk, game_id=game_id, gameday=g.gameday, gametime=g.gametime, team=r.team, opp=(g.home_team if r.team == g.away_team else g.away_team),
                   gsis_id=last.gsis_id, name=r.player, position=last.position, status="played_zero_stats")
        for c in W.BASE_COLS: row[c] = 0.0
        ph.append(row)
    A = pd.concat([A0, pd.DataFrame(ph)], ignore_index=True)
    F = W.build_features(A)
    F, frames = VW.champion_frames(F)
    tables = {s: W.stat_table(F, s) for s in VW.STATS}
    pos_by_id = A.drop_duplicates("gsis_id").set_index("gsis_id").position
    ud = W.unit_dists(range(season - 4, season), pos_by_id)
    mdl = W.WorkloadModel(tables, season, ud, qb_tail_frac=None)
    mdl_q = W.WorkloadModel(tables, season, ud, qb_tail_frac=0.3)     # Stage 2 selected tail cutoff (selected on 2024 only)
    pinned = CP.load_params(VW.PIN)
    wl = R.load_workload()
    qb_id = {g.away_team: g.away_qb_id, g.home_team: g.home_qb_id}
    kick_ts = pd.Timestamp(ko).tz_convert(None)
    rows, proj = [], []
    # game markets (prices + externally supplied model probability)
    gm = lines[lines.kind == "game"]
    for r in gm.itertuples():
        other = gm[(gm.market == r.market) & (gm.index != r.Index) & ((gm.line.abs() == abs(r.line)) | (r.market == "moneyline"))]
        fair = M.novig_two_sided(r.odds, other.iloc[0].odds) if len(other) else M.fair_one_sided(r.odds)
        p = float(r.p_model) if r.p_model == r.p_model else None
        i = M.implied(r.odds)
        d = dict(player=f"{r.team} {r.market}", team=r.team, position="GAME", market=r.market, selection=(r.side if r.market == "moneyline" else f"{r.side} {r.line:g}"), side=r.side, line=r.line, odds=int(r.odds),
                 p_model=p, p_champion=None, breakeven=i, fair_lo=fair["lo"], fair_mid=fair["mid"], fair_hi=fair["hi"], fair_kind="two-sided no-vig range" if len(other) else "one-sided assumed-overround range",
                 ev=M.ev(p, r.odds) if p is not None else None, unsupported=True, n_games=None, contaminated=False, status="", snap_last3=None, opp_cv=float("nan"),
                 matchup_ratio=float("nan"), matchup_label="unknown", grade="D", grade_info=f"game lines: {r.p_source}; the analog model did not beat the market on main lines",
                 boost_ev=None, boost_applies=False, margin=None, sportsbook=r.sportsbook, odds_timestamp=r.timestamp, ladder=False)
        if d["p_model"] is not None and d["ev"] is not None and promo and promo_available:
            b = M.boost_ev(p, r.odds, **promo); d["boost_ev"], d["boost_applies"] = b["ev_per_unit"], b["applies"]
        rows.append(d)
    contam_cache = {}
    for (name, team, stat), grp in props.groupby(["player", "team", "market"], sort=False):
        base = dict(player=name, team=team, market=stat)
        pid0 = None if name in unmatched else A[(A.name == name) & (A.team == team)].iloc[-1]
        covered = stat in VW.STATS and pid0 is not None and pid0.position in W.SPEC[stat][6]
        if not covered:
            why = "player not found in pregame data" if name in unmatched else f"market not covered by the validated Stage 2 engine ({'' if pid0 is None else pid0.position} {stat})"
            for r in grp.itertuples():
                rows.append(dict(**base, position="", selection=f"{r.side} {r.line:g}", side=r.side, line=r.line, odds=int(r.odds), p_model=None, p_champion=None, breakeven=M.implied(r.odds),
                                 fair_lo=np.nan, fair_mid=np.nan, fair_hi=np.nan, ev=None, unsupported=True, n_games=None, contaminated=False, status=r.status, snap_last3=None, opp_cv=float("nan"),
                                 matchup_ratio=float("nan"), matchup_label="unknown", grade="D", grade_info=why, boost_ev=None, boost_applies=False, sportsbook=r.sportsbook, odds_timestamp=r.timestamp, ladder=False))
            continue
        X = tables[stat]; oc = W.SPEC[stat][0]
        pid = A[(A.name == name) & (A.team == team)].iloc[-1].gsis_id
        x = X[(X.gsis_id == pid) & (X.season == season) & (X.week == wk)].iloc[0]
        pos = x.position
        prior = X[(X.gsis_id == pid) & (X.season == season) & (X.week < wk)]
        n_games = int(x.n_prior)
        opp_cv = float(prior[oc].std() / max(prior[oc].mean(), 1e-6)) if len(prior) > 1 else float("nan")
        snap = float(prior.offense_pct.tail(3).mean()) if prior.offense_pct.notna().any() else None
        seed = zlib.crc32(f"{name}|{stat}".encode())
        mm = mdl_q if stat == "passing_yards" else mdl
        s = mm.simulate(stat, pos, x.mu, x.eff, getattr(x, "pm_" + oc), n_sims=n_sims, seed=seed)
        # thresholds for this player-market: P(Y >= T)
        thr = {}
        for r in grp.itertuples():
            if r.side != "over" and (str(r.line_type) == "alt"): raise SystemExit("alt ladder rows must be side=over")
            thr[r.Index] = float(np.ceil(r.line)) if str(r.line_type) != "alt" else float(r.line)
        curve = M.alt_curve(s, sorted(set(thr.values())))
        # champion
        h = VW.champ_hist(frames, pid, int(F[(F.gsis_id == pid)].iloc[-1].pidx), kick_ts)
        cd = CP.build(stat, h, pos, pinned)
        pc = lambda T: (float(cd.sf(T - 0.5)) if cd is not None else None)
        # contamination (team pass volume under the announced starter)
        key = team
        if key not in contam_cache:
            contam_cache[key] = starter_contamination(A0, team, qb_id.get(team))
        bad, tot, frac = contam_cache[key]
        contaminated = stat in PASS_VOL and frac >= CONTAM_FRAC
        cnote = (f"team pass volume contaminated: announced starter threw <{STARTER_MIN_SHARE:.0%} of team attempts in {bad} of {tot} prior 2026 games "
                 f"(backup-QB games sit in team volume; QB-conditioned volume not implemented/validated)") if contaminated else ""
        opp = g.home_team if team == g.away_team else g.away_team
        mr = allowed_ratio(A0, opp, stat)
        proj.append(dict(player=name, team=team, position=pos, market=stat, games=n_games, mu_opp=float(x.mu), share=float(x.share), eff=float(x.eff), opp_cv=opp_cv, snap_last3=snap,
                         season_mean=float(prior[stat].mean()) if len(prior) else float("nan"), median=float(np.median(s)), p10=float(np.percentile(s, 10)), p90=float(np.percentile(s, 90)),
                         matchup_ratio=mr, contaminated=contaminated, contam_note=cnote))
        for r in grp.itertuples():
            T = thr[r.Index]; po = curve[T]; pco = pc(T)
            under = r.side == "under"
            p = 1 - po if under else po; pch = (None if pco is None else (1 - pco if under else pco))
            partner = grp[(grp.line == r.line) & (grp.side != r.side) & (grp.line_type.astype(str) != "alt")]
            if len(partner):
                fair = M.novig_two_sided(r.odds, partner.iloc[0].odds); fk = "two-sided no-vig range (proportional..power)"
            else:
                fair = M.fair_one_sided(r.odds); fk = "one-sided: assumed 4.5-8% overround range"
            sel = f"{'U' if under else 'O'}{r.line:g}" if str(r.line_type) != "alt" else f"{r.line:g}+"
            st = r.status if isinstance(r.status, str) else injuries.get(name, "")
            d = dict(player=name, team=team, position=pos, market=stat, selection=sel, side=r.side, line=r.line, odds=int(r.odds), p_model=p, p_champion=pch, breakeven=M.implied(r.odds),
                     fair_lo=fair["lo"], fair_mid=fair["mid"], fair_hi=fair["hi"], fair_kind=fk, ev=M.ev(p, r.odds), unsupported=False, n_games=n_games, contaminated=contaminated, contam_note=cnote,
                     status=st, snap_last3=snap, opp_cv=opp_cv, matchup_ratio=mr, matchup_label=R.matchup_label(mr), boost_ev=None, boost_applies=False,
                     sportsbook=r.sportsbook, odds_timestamp=r.timestamp, ladder=str(r.line_type) == "alt")
            if promo and promo_available:
                b = M.boost_ev(p, r.odds, **promo); d["boost_ev"], d["boost_applies"] = b["ev_per_unit"], b["applies"]
            rows.append(d)
    df = R.build_table(rows, wl, promo_available=bool(promo and promo_available))
    meta = dict(game_id=game_id, away=g.away_team, home=g.home_team, week=wk, season=season, kickoff_utc=L.iso(ko), venue=g.get("stadium", ""), roof=g.get("roof", ""), surface=g.get("surface", ""),
                data_cutoff=f"{season} week <= {wk - 1} (pregame only; played rows)", facts={t: team_facts(F[F.week < wk], t, None, wk) for t in (g.away_team, g.home_team)},
                allowed={f"{t}_def_{s}": allowed_ratio(A0, t, s) for t in (g.away_team, g.home_team) for s in VW.STATS}, contam={t: starter_contamination(A0, t, qb_id.get(t)) for t in (g.away_team, g.home_team)},
                weather=weather, injuries=injuries, promo=promo, promo_available=promo_available, n_sims=n_sims, model_version=MODEL_VERSION, unmatched=unmatched,
                lines_file=os.path.relpath(lines_path, P.ROOT) if os.path.isabs(lines_path) else lines_path, qb_ids=qb_id)
    return df, pd.DataFrame(proj), meta, wl


def to_ledger(df, meta, path, now=None):
    best, _ = R.rank_F(df)
    top = set(best.index)
    n = 0
    for idx, r in df.iterrows():
        tags = ["paper_only"]
        if r.classification == "research candidate": tags.append("research_candidate")
        if idx in top: tags.append("top1_per_game")
        L.add_prediction(path, dict(game_id=meta["game_id"], kickoff_utc=meta["kickoff_utc"], sportsbook=r.get("sportsbook"), odds_timestamp=r.get("odds_timestamp"), player=r.player, team=r.team,
                                    market=r.market, selection=r.selection, side=r.side, line=r.line, odds_american=r.odds, p_model=r.p_model, p_champion=r.p_champion, p_conservative=r.get("p_conservative"),
                                    breakeven=r.breakeven, market_fair_lo=r.fair_lo, market_fair_mid=r.fair_mid, market_fair_hi=r.fair_hi, ev=r.ev, ev_conservative=r.get("ev_cons"), boost_ev=r.boost_ev,
                                    classification=r.classification, policy_tags=tags, evidence_grade=r.grade, model_version=meta["model_version"], data_cutoff=meta["data_cutoff"],
                                    notes=str(r.why)[:300]), now=now)
        n += 1
    return n


def parse_promo(s):
    if not s: return None
    d = {}
    for kv in s.split(","):
        k, v = kv.split("="); d[k.strip()] = None if v.strip() in ("", "none") else float(v)
    return {"boost_pct": d.get("boost"), "max_stake": d.get("max_stake"), "min_odds": d.get("min_odds")}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--game", required=True); ap.add_argument("--lines", required=True); ap.add_argument("--out")
    ap.add_argument("--promo", help="e.g. boost=25,max_stake=,min_odds=  (actual terms; blank = unknown)"); ap.add_argument("--promo-available", action="store_true")
    ap.add_argument("--injuries", help="CSV player,status,source (optional)"); ap.add_argument("--weather", default="unverified (no free forecast source reachable)")
    ap.add_argument("--ledger", help="append predictions to this JSONL (refused after kickoff)"); ap.add_argument("--snapshot", help="copy the ledger to this committed path")
    ap.add_argument("--append-md", help="markdown file appended to the report (acceptance comparison)")
    ap.add_argument("--prefs", help="JSON presentation prefs: odds_min, odds_max, min_prob, positions, markets")
    a = ap.parse_args(argv)
    inj = {}
    if a.injuries:
        di = pd.read_csv(a.injuries); inj = dict(zip(di.player, di.status))
    df, proj, meta, wl = run(a.game, a.lines, parse_promo(a.promo), a.promo_available, inj, a.weather)
    prefs = json.loads(a.prefs) if a.prefs else None
    md = REP.render(df, proj, meta, wl, prefs=prefs)
    if a.append_md: md += "\n" + open(a.append_md, encoding="utf-8").read()
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True); open(a.out, "w", encoding="utf-8").write(md)
        df.to_csv(os.path.splitext(a.out)[0] + "_candidates.csv", index=False); proj.to_csv(os.path.splitext(a.out)[0] + "_projections.csv", index=False)
    else:
        print(md)
    if a.ledger:
        n = to_ledger(df, meta, a.ledger); ok, bad = L.verify(a.ledger); print(f"ledger: appended {n}; verify={'OK' if ok else bad}")
        if a.snapshot:
            os.makedirs(os.path.dirname(os.path.abspath(a.snapshot)), exist_ok=True)
            import shutil; shutil.copyfile(a.ledger, a.snapshot); print("snapshot", a.snapshot, L.verify(a.snapshot)[0])
    print(df.classification.value_counts().to_string())


if __name__ == "__main__":
    main()
