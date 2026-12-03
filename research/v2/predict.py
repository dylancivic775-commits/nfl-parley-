"""/predict orchestrator: game resolution -> free-data refresh -> team metrics -> analog game model -> player projections (compound engine +
production champion as PEER models) -> optional market ranking (owner-supplied lines CSV) -> report + audit + hash-chained ledger -> later review.

    sh scripts/run_py.sh research/v2/predict.py resolve tonight|today|2026-12-03|KC|"KC at LA"
    sh scripts/run_py.sh research/v2/predict.py run --game 2026_13_KC_LA [--lines CSV] [--sims 100000] [--no-refresh]
    sh scripts/run_py.sh research/v2/predict.py review [--date D | --game ID]
    sh scripts/run_py.sh research/v2/predict.py refresh

Research only.  No bets, no validated picks.  ZERO paid credits: the only network use is the FREE nflverse refresh (skip with --no-refresh).
This module never calls a MoneyLine / Odds API endpoint.  Prices come only from an owner-supplied --lines CSV or the consensus lines already in
data/raw/games.csv.  The V2 platform has NO demonstrated improvement over the production champion and NO market validation; every output says so."""
import argparse, json, math, os, re, subprocess, sys, zlib
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
if os.path.dirname(HERE) not in sys.path:
    sys.path.insert(0, os.path.dirname(HERE))
try:
    from . import paths as P, workload as W, market as M, ranking as R, report as REP, ledger as L, validate_workload as VW, daily as D, tam as TAM
except ImportError:
    from v2 import paths as P, workload as W, market as M, ranking as R, report as REP, ledger as L, validate_workload as VW, daily as D, tam as TAM
from nflbet.models import props as CP  # production champion, read-only

ET = ZoneInfo("America/New_York")
MODEL_VERSION = "v2-predict-orchestrator (analog game model + compound/champion peer props; research, unfrozen, not production)"
DEFAULT_LEDGER = L.DEFAULT_PATH
PRED_ROOT = os.path.join(P.ROOT, "docs", "predictions")
SEASON_WINDOW = 15            # analog training seasons (as the prototype)
H_S, H_T = 2.5, 5.0           # analog bandwidths tuned on 2012-15 in the prototype (not re-tuned here)
POS = ("QB", "RB", "WR", "TE")
POS_STATS = {"QB": ["passing_yards"], "RB": ["rushing_yards", "receiving_yards", "receptions"], "WR": ["receiving_yards", "receptions"], "TE": ["receiving_yards", "receptions"]}
GRID_FRACS = [round(x, 2) for x in np.arange(0.2, 1.65, 0.1)]
HONESTY = ("V2 has NO demonstrated improvement over the production champion and NO market validation (no historical sportsbook prop prices exist). "
           "The game model is anchored to the market line by construction. Nothing here is a validated pick; labels are price-gap / opinion, no proven edge. Same-game parlays stay disabled.")
UNAVAIL = ("out", "doubtful", "questionable", "ir", "pup", "suspended")

TEAMS = {"ARI": "cardinals arizona", "ATL": "falcons atlanta", "BAL": "ravens baltimore", "BUF": "bills buffalo", "CAR": "panthers carolina", "CHI": "bears chicago",
         "CIN": "bengals cincinnati", "CLE": "browns cleveland", "DAL": "cowboys dallas", "DEN": "broncos denver", "DET": "lions detroit", "GB": "packers",
         "HOU": "texans houston", "IND": "colts indianapolis", "JAX": "jaguars jacksonville jags jac", "KC": "chiefs", "LA": "rams lar", "LAC": "chargers",
         "LV": "raiders", "MIA": "dolphins miami", "MIN": "vikings minnesota", "NE": "patriots", "NO": "saints", "NYG": "giants", "NYJ": "jets",
         "PHI": "eagles philadelphia", "PIT": "steelers pittsburgh", "SEA": "seahawks seattle", "SF": "49ers niners", "TB": "buccaneers bucs tampa", "TEN": "titans tennessee",
         "WAS": "commanders washington wsh"}
ALIAS = {}
for _t, _names in TEAMS.items():
    ALIAS[_t.lower()] = _t
    for _n in _names.split():
        ALIAS[_n] = _t


# ------------------------------------------------------------------------------------------ resolution --
def load_games(path=None):
    g = pd.read_csv(path or os.path.join(P.RAW, "games.csv"), low_memory=False)
    return g


def kickoff_et(row):
    gt = row["gametime"] if isinstance(row["gametime"], str) and row["gametime"] else None
    return pd.Timestamp(f"{row['gameday']} {gt or '13:00'}").tz_localize(ET), gt is None


def ko_utc(g):
    k, _ = kickoff_et(g)
    return k.tz_convert("UTC").to_pydatetime().replace(tzinfo=timezone.utc)


def _annotate(df, now):
    out = []
    for _, r in df.iterrows():
        k, guessed = kickoff_et(r)
        out.append(dict(game_id=r.game_id, away=r.away_team, home=r.home_team, week=int(r.week), season=int(r.season), gameday=str(r.gameday),
                        kickoff_et=k.isoformat(), kickoff_utc=k.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ"), kickoff_time_guessed=guessed,
                        started=bool(k.to_pydatetime() <= now), final=bool(pd.notna(r.home_score))))
    return out


def resolve(arg, games=None, now=None):
    """Return a list of game dicts for: tonight | today | YYYY-MM-DD | TEAM | 'AWAY at HOME' (names or abbreviations).  now is an aware datetime (tests)."""
    games = load_games() if games is None else games
    now = now or datetime.now(timezone.utc)
    now_et = now.astimezone(ET)
    a = (arg or "").strip().lower()
    reg = games[games.game_type.eq("REG")] if "game_type" in games.columns else games
    if a in ("tonight", "today"):
        day = str(now_et.date())
        day_g = reg[reg.gameday.astype(str) == day]
        if a == "tonight":
            eve = day_g[[kickoff_et(r)[0].hour >= 17 for _, r in day_g.iterrows()]]
            day_g = eve if len(eve) else day_g
        return _annotate(day_g.sort_values("gametime"), now)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", a):
        return _annotate(reg[reg.gameday.astype(str) == a].sort_values("gametime"), now)
    toks = re.findall(r"[a-z0-9]+", a)
    teams = []
    for t in toks:
        c = ALIAS.get(t)
        if c and c not in teams:
            teams.append(c)
    if not teams:
        return []
    m = reg[reg.away_team.isin(teams) | reg.home_team.isin(teams)]
    if len(teams) >= 2:
        m = reg[(reg.away_team.isin(teams)) & (reg.home_team.isin(teams))]
    if m.empty:
        return []
    ks = {i: kickoff_et(r)[0] for i, r in m.iterrows()}
    up = [i for i in m.index if ks[i].to_pydatetime() > now]
    pick = min(up, key=lambda i: ks[i]) if up else max(m.index, key=lambda i: ks[i])      # next upcoming, else most recent
    return _annotate(m.loc[[pick]], now)


# ------------------------------------------------------------------------------------------ gateway --
GATEWAY_SCRIPT = os.path.join("scripts", "moneyline_gateway.py")
GATEWAY_ENV = ("GATEWAY_REPO", "GATEWAY_DISPATCH_TOKEN", "MONEYLINE_DATA_KEY")


def gateway_detect():
    """Presence only (never prints secrets): script in the checkout AND the three env vars set."""
    return {"script_present": os.path.exists(os.path.join(P.ROOT, GATEWAY_SCRIPT)), "env_present": {k: bool(os.environ.get(k)) for k in GATEWAY_ENV}}


def _gw(args, timeout=900):
    p = subprocess.run(["sh", os.path.join("scripts", "run_py.sh"), GATEWAY_SCRIPT] + args, cwd=P.ROOT, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def gateway_activated(text):
    t = text.lower()
    return "access check ok" in t and "not activated" not in t and "activated" in t


def gateway_credits(text):
    m = re.search(r"credits?\s*(?:consumed|used|spent)\D{0,12}(\d+)", text, re.I) or re.search(r"(\d+)\s+credits?\s*(?:consumed|used|spent)", text, re.I)
    return int(m.group(1)) if m else None


def gateway_request(team, reason=None, runner=None):
    """Optional PAID request through the frozen owner gateway, via its CLI only.  Only called when the user explicitly asked for a prediction
    (the CLI flag --gateway); never from review, tests (they mock `runner`) or discovery.  The gateway enforces the owner's credit policy.
    Returns an audit dict; on any absence/refusal the caller continues with free data and owner-supplied lines and discloses this dict."""
    runner = runner or _gw
    d = gateway_detect(); res = {"detected": d, "requested": False, "credits_consumed": 0, "lines_csv": None}
    if not d["script_present"]:
        res["message"] = "gateway not present in this checkout (scripts/moneyline_gateway.py missing); continuing with free data and owner-supplied lines"; return res
    missing = [k for k, v in d["env_present"].items() if not v]
    if missing:
        res["message"] = f"gateway not configured (env not set: {', '.join(missing)}); continuing with free data and owner-supplied lines"; return res
    rc, out = runner(["status"])
    res["status_rc"], res["status_tail"] = rc, out[-800:]
    if rc != 0 or not gateway_activated(out):
        res["message"] = "gateway status did not report an activated gateway with a passing access check; no request made. Gateway said: " + out[-300:].strip(); return res
    args = ["request", "--game", team] + (["--reason", reason] if reason else [])
    rc, out = runner(args)
    res.update(requested=True, request_rc=rc, request_tail=out[-1200:])
    c = gateway_credits(out)
    if rc != 0:
        res["message"] = "gateway refused or failed: " + out[-300:].strip(); res["credits_consumed"] = c or 0; return res
    res["credits_consumed"] = c if c is not None else "unparsed (see request_tail)"
    m = re.findall(r"([\w./\\:-]+\.csv)", out)
    for cand in m:
        pth = cand if os.path.isabs(cand) else os.path.join(P.ROOT, cand)
        if os.path.exists(pth): res["lines_csv"] = pth; break
    res["message"] = "gateway request completed" + ("" if res["lines_csv"] else "; imported-lines CSV path not found in output, so no imported prices were rendered (supply --lines manually)")
    return res


# ------------------------------------------------------------------------------------------------ data --
def _max_week(path, season=None, col="week", **kw):
    if not os.path.exists(path):
        return None
    try:
        d = pd.read_csv(path, usecols=[col] + ([kw["scol"]] if kw.get("scol") else []), low_memory=False)
        if kw.get("scol") and season is not None:
            d = d[d[kw["scol"]] == season]
        return int(d[col].max()) if len(d) else None
    except Exception:
        return None


def data_freshness(season):
    """Max week present in each free source for `season` (staleness is reported, never hidden)."""
    raw, rr = P.RAW, P.RRAW
    g = load_games(); gs = g[(g.season == season) & g.home_score.notna()]
    out = {"games_csv_max_completed_week": int(gs.week.max()) if len(gs) else None,
           "pbp_data_raw": _max_week(os.path.join(raw, f"pbp_{season}.csv.gz")),
           "pbp_research_raw": _max_week(os.path.join(rr, "pbp", f"pbp_{season}.csv.gz")),
           "snap_counts": _max_week(os.path.join(raw, f"snap_counts_{season}.csv")),
           "injuries": _max_week(os.path.join(raw, f"injuries_{season}.csv")),
           "stats_player_week": _max_week(os.path.join(raw, f"stats_player_week_{season}.csv")),
           "participation_rows_file": os.path.exists(os.path.join(rr, "pbp_participation", f"pbp_participation_{season}.csv"))}
    if os.path.exists(P.PLAYER_GAMES):
        A = pd.read_parquet(P.PLAYER_GAMES, columns=["season", "week", "status"])
        a = A[(A.season == season) & A.status.isin(W.PLAYED)]
        out["player_games_max_played_week"] = int(a.week.max()) if len(a) else None
    return out


def refresh(timeout=1500):
    """FREE nflverse refresh + V2 table rebuild.  Network use is limited to the free public sources; no odds, no paid endpoints."""
    res = {"started_utc": L.iso(L.utcnow()), "steps": []}
    for name, cmd in (("nflbet.cli fetch-data", [sys.executable, "-m", "nflbet.cli", "fetch-data"]),
                      ("nflbet.research_data fetch", [sys.executable, "-m", "nflbet.research_data", "fetch", "--last", str(datetime.now().year)])):
        try:
            p = subprocess.run(cmd, cwd=P.ROOT, capture_output=True, text=True, timeout=timeout)
            res["steps"].append({"step": name, "returncode": p.returncode, "tail": (p.stdout + p.stderr)[-600:]})
        except Exception as e:
            res["steps"].append({"step": name, "returncode": None, "error": f"{type(e).__name__}: {e}"})
    try:
        from v2 import dataset, quality
        A, _ = dataset.build_all(verbose=False)
        dataset.write(A)
        chk = quality.run_all(A)
        res["steps"].append({"step": "rebuild V2 table", "rows": int(len(A)), "quality_failed": [c["name"] for c in chk if not c["passed"]]})
    except Exception as e:
        res["steps"].append({"step": "rebuild V2 table", "error": f"{type(e).__name__}: {e}"})
    res["finished_utc"] = L.iso(L.utcnow())
    return res


# --------------------------------------------------------------------------------------- team metrics --
def pbp_frame(season, upto_week=None):
    best = None
    for p in (os.path.join(P.RRAW, "pbp", f"pbp_{season}.csv.gz"), os.path.join(P.RAW, f"pbp_{season}.csv.gz")):
        if os.path.exists(p):
            d = pd.read_csv(p, low_memory=False)
            if best is None or d.week.max() > best[0].week.max():
                best = (d, p)
    if best is None:
        return None, None
    d = best[0]
    d = d[(d.season_type == "REG") & d.play_type.isin(["pass", "run"]) & d.epa.notna()].copy()
    if upto_week is not None:
        d = d[d.week < upto_week]
    d["expl"] = ((d["pass"] == 1) & (d.yards_gained >= 20)) | ((d.rush == 1) & (d.yards_gained >= 10))
    d["neutral"] = d.wp.between(0.2, 0.8) & (d.game_seconds_remaining > 120)
    return d, os.path.relpath(best[1], P.ROOT)


def _side(df, rz_all, key):
    """Metrics of the plays in df (already filtered to one team's offense or defense)."""
    if len(df) == 0:
        return {}
    db = df[df.qb_dropback == 1]
    r3 = df[df.down == 3]
    conv = r3.third_down_converted.sum(); fail = r3.third_down_failed.sum()
    g = df.game_id.nunique()
    rz = df[df.yardline_100 <= 20].groupby(["game_id", "fixed_drive"]).touchdown.max()
    return {"plays": len(df), "plays_pg": len(df) / max(g, 1), "epa": df.epa.mean(), "sr": df.success.mean(),
            "pass_epa": df[df["pass"] == 1].epa.mean(), "rush_epa": df[df.rush == 1].epa.mean(), "early_down_epa": df[df.down.isin([1, 2])].epa.mean(),
            "expl": df.expl.mean(), "sack_rate": db.sack.mean() if len(db) else np.nan, "rz_td": rz.mean() if len(rz) else np.nan,
            "third_down": conv / (conv + fail) if (conv + fail) > 0 else np.nan, "neutral_proe": df[df.neutral].pass_oe.mean() if "pass_oe" in df else np.nan, "n_games": g}


def team_metrics(p, teams):
    """Per team and window (season, last5): offence and defence metrics, league rank (1 = best), simple opponent-adjusted EPA."""
    allt = sorted(set(p.posteam.dropna()) | set(p.defteam.dropna()))
    lg = p.epa.mean()
    d_season = p.groupby("defteam").epa.mean(); o_season = p.groupby("posteam").epa.mean()
    rows = []
    for t in allt:
        gids = (p[(p.posteam == t) | (p.defteam == t)].groupby("game_id").week.first().sort_values())
        for win, gl in (("season", list(gids.index)), ("last5", list(gids.index[-5:]))):
            po = p[(p.posteam == t) & p.game_id.isin(gl)]; pdf = p[(p.defteam == t) & p.game_id.isin(gl)]
            for side, df in (("off", po), ("def", pdf)):
                m = _side(df, None, side)
                if not m:
                    continue
                gp = df.groupby("game_id").agg(e=("epa", "mean"), opp=("defteam" if side == "off" else "posteam", "first"))
                opp_q = gp.opp.map(d_season if side == "off" else o_season)
                m["epa_adj"] = float((gp.e - (opp_q - lg)).mean())
                rows.append({"team": t, "window": win, "side": side, **m})
    T = pd.DataFrame(rows)
    good_high = {"off": ["epa", "sr", "pass_epa", "rush_epa", "early_down_epa", "expl", "rz_td", "third_down", "epa_adj", "plays_pg"],
                 "def": ["sack_rate"]}
    good_low = {"off": ["sack_rate"], "def": ["epa", "sr", "pass_epa", "rush_epa", "early_down_epa", "expl", "rz_td", "third_down", "epa_adj"]}
    for (win, side), idx in T.groupby(["window", "side"]).groups.items():
        for c in good_high[side]:
            T.loc[idx, "rank_" + c] = T.loc[idx, c].rank(ascending=False, method="min")
        for c in good_low[side]:
            T.loc[idx, "rank_" + c] = T.loc[idx, c].rank(ascending=True, method="min")
    return T[T.team.isin(teams)].reset_index(drop=True)


# ------------------------------------------------------------------------------------------ game model --
def analog_samples(games, game, sims, spread=None, total=None, seed=None):
    """Weighted-analog game model: draw `sims` (home, away) final scores from prior games weighted by similarity in (spread, total)
    and exponentially tilted to the market-implied team scores (v2/tam.py).  spread = nflverse spread_line (positive = home favoured)."""
    S0 = game["spread_line"] if spread is None else spread
    T = game["total_line"] if total is None else total
    if pd.isna(S0) or pd.isna(T):
        return None
    d = games[games.home_score.notna() & games.spread_line.notna() & games.total_line.notna() & (games.season >= int(game["season"]) - SEASON_WINDOW)].copy()
    d = d[d.gameday.astype(str) < str(game["gameday"])]
    fh = (d.spread_line >= 0).values
    Sa = d.spread_line.abs().values; Ta = d.total_line.values
    fav = np.where(fh, d.home_score, d.away_score).astype(int); dog = np.where(fh, d.away_score, d.home_score).astype(int)
    S = abs(float(S0)); Tt = float(T)
    w = TAM.tam_weights(Sa, Ta, fav, dog, S, Tt, H_S, H_T)
    rng = np.random.default_rng(seed if seed is not None else zlib.crc32(str(game["game_id"]).encode()))
    idx = rng.choice(len(d), size=sims, p=w)
    home_fav = float(S0) >= 0
    f, o = fav[idx], dog[idx]
    home = f if home_fav else o; away = o if home_fav else f
    sens = {}
    for nm, (hs, ht, tilt) in {"bandwidth_1.5_3.0": (1.5, 3.0, True), "no_tilt": (H_S, H_T, False)}.items():
        ww = TAM.tam_weights(Sa, Ta, fav, dog, S, Tt, hs, ht, tilt)
        hh = fav if home_fav else dog; aa = dog if home_fav else fav
        sens[nm] = {"home_win": float((ww * ((hh > aa) + 0.5 * (hh == aa))).sum()), "mean_margin": float((ww * (hh - aa)).sum()), "mean_total": float((ww * (hh + aa)).sum())}
    eff_n = float(1.0 / (w ** 2).sum())
    return {"home": home, "away": away, "spread_line": float(S0), "total_line": Tt, "n_train": int(len(d)), "effective_n": eff_n, "sensitivity": sens}


def _pc(x, line, over=True):
    """P(x > line) excluding pushes (pushes reported separately)."""
    gt = float((x > line).mean()); eq = float((x == line).mean())
    return (gt / (1 - eq) if eq < 1 else float("nan")), eq


def game_outputs(samp, away, home):
    h, a = samp["home"], samp["away"]; m = h - a; t = h + a
    S, T = samp["spread_line"], samp["total_line"]
    out = {"market": {"spread_line_home": S, "total_line": T, "implied_home_total": (T + S) / 2, "implied_away_total": (T - S) / 2},
           "n_sims": int(len(h)), "n_train_games": samp["n_train"], "effective_n_weights": samp["effective_n"], "sensitivity": samp["sensitivity"],
           "win": {home: float((m > 0).mean() + 0.5 * (m == 0).mean()), away: float((m < 0).mean() + 0.5 * (m == 0).mean())},
           "percentiles": {k: {str(q): float(np.percentile(v, q)) for q in (5, 10, 25, 50, 75, 90, 95)} for k, v in (("home_score", h), ("away_score", a), ("margin_home", m), ("total", t))},
           "spread": [], "total": [], "team_total": []}
    base = S
    for off in range(-7, 8):
        L_ = base + off
        p, push = _pc(m, L_)      # nflverse: home covers when (home - away) > spread_line
        out["spread"].append({"home_line": float(L_), "label": f"{home} {-L_:+g} / {away} {L_:+g}", "p_home_cover": p, "p_away_cover": (1 - p) if p == p else p, "p_push": push, "is_market": off == 0})
    for off in range(-7, 8):
        L_ = T + off
        p, push = _pc(t, L_)
        out["total"].append({"line": float(L_), "p_over": p, "p_under": 1 - p, "p_push": push, "is_market": off == 0})
    for team, x, mean in ((home, h, (T + S) / 2), (away, a, (T - S) / 2)):
        c = math.floor(mean) + 0.5
        for off in range(-7, 8):
            L_ = c + off
            p, push = _pc(x, L_)
            out["team_total"].append({"team": team, "line": float(L_), "p_over": p, "p_under": 1 - p, "p_push": push, "is_market_implied": off == 0})
    return out


def consensus_lines(g):
    """Consensus game lines/odds as present in games.csv (provenance: nflverse schedule feed; not a FanDuel quote)."""
    def f(c):
        v = g.get(c)
        return None if v is None or pd.isna(v) else float(v)
    return {"source": "data/raw/games.csv (nflverse consensus)", "spread_line_home": f("spread_line"), "total_line": f("total_line"), "home_moneyline": f("home_moneyline"), "away_moneyline": f("away_moneyline"),
            "home_spread_odds": f("home_spread_odds"), "away_spread_odds": f("away_spread_odds"), "over_odds": f("over_odds"), "under_odds": f("under_odds")}


# ------------------------------------------------------------------------------------ player projections --
_UD = {}


def _unit_dists(years, pos_by_id):
    k = tuple(years)
    if k not in _UD:
        _UD[k] = W.unit_dists(years, pos_by_id)
    return _UD[k]


def injury_status(season, week):
    p = os.path.join(P.RAW, f"injuries_{season}.csv")
    if not os.path.exists(p):
        return {}, None
    i = pd.read_csv(p, low_memory=False)
    wk = week if (i.week == week).any() else int(i.week.max())
    i = i[i.week == wk]
    st = {r.gsis_id: (str(r.report_status).lower() if isinstance(r.report_status, str) and r.report_status else "") for r in i.itertuples()}
    return st, wk


def alt_fair_odds(p):
    if p is None or p != p or p <= 0 or p >= 1:
        return None
    return int(round(-100 * p / (1 - p))) if p >= 0.5 else int(round(100 * (1 - p) / p))


def _starter(A0, team, season, qb_id):
    if isinstance(qb_id, str) and qb_id:
        return qb_id, "announced (games.csv)"
    x = A0[(A0.season == season) & (A0.team == team) & (A0.position == "QB")]
    if x.empty:
        return None, "unknown"
    last = x[x.week == x.week.max()].sort_values("attempts", ascending=False)
    return last.iloc[0].gsis_id, "INFERRED from last game's attempts (starter not announced in games.csv)"


def project_players(g, sims, wl, injuries_by_id):
    """Both teams' QB/RB/WR/TE with >= MIN_PRIOR played games this season and a role in the team's last 3 games."""
    game_id, season, wk = g.game_id, int(g.season), int(g.week)
    ko = ko_utc(g); kick_ts = pd.Timestamp(ko).tz_convert(None)
    A0 = pd.read_parquet(P.PLAYER_GAMES)
    A0 = A0[A0.status.isin(W.PLAYED)]
    A0 = A0[(A0.season < season) | ((A0.season == season) & (A0.week < wk))].copy()
    ph, meta = [], {}
    for team in (g.away_team, g.home_team):
        X = A0[(A0.season == season) & (A0.team == team)]
        last3 = sorted(X.groupby("game_id").week.first().sort_values().index[-3:])
        for pid, grp in X[X.position.isin(POS)].groupby("gsis_id"):
            if len(grp) < W.MIN_PRIOR or not grp.game_id.isin(last3).any():
                continue
            last = grp.sort_values("week").iloc[-1]
            row = {c: np.nan for c in A0.columns}
            row.update(season=season, week=wk, game_id=game_id, gameday=g.gameday, gametime=g.gametime, team=team, opp=(g.home_team if team == g.away_team else g.away_team),
                       gsis_id=pid, name=last["name"], position=last.position, status="played_zero_stats")
            for c in W.BASE_COLS: row[c] = 0.0
            ph.append(row)
    if not ph:
        return pd.DataFrame(), pd.DataFrame(), {"note": "no eligible players"}
    A = pd.concat([A0, pd.DataFrame(ph)], ignore_index=True)
    F = W.build_features(A)
    F, frames = VW.champion_frames(F)
    tables = {s: W.stat_table(F, s) for s in VW.STATS}
    pos_by_id = A.drop_duplicates("gsis_id").set_index("gsis_id").position
    ud = _unit_dists(range(season - 4, season), pos_by_id)
    mdl = W.WorkloadModel(tables, season, ud, qb_tail_frac=None)
    mdl_q = W.WorkloadModel(tables, season, ud, qb_tail_frac=0.3)
    pinned = CP.load_params(VW.PIN)
    starters = {g.away_team: _starter(A0, g.away_team, season, g.away_qb_id), g.home_team: _starter(A0, g.home_team, season, g.home_qb_id)}
    contam = {t: D.starter_contamination(A0, t, starters[t][0]) for t in starters}
    proj, curves = [], []
    for r in pd.DataFrame(ph).itertuples():
        pid, team, pos = r.gsis_id, r.team, r.position
        opp = r.opp
        for stat in POS_STATS[pos]:
            X = tables[stat]; oc = W.SPEC[stat][0]
            xs = X[(X.gsis_id == pid) & (X.season == season) & (X.week == wk)]
            if xs.empty:
                continue
            x = xs.iloc[0]
            if int(x.n_prior) < W.MIN_PRIOR:
                continue
            prior = X[(X.gsis_id == pid) & (X.season == season) & (X.week < wk)]
            seed = zlib.crc32(f"{game_id}|{pid}|{stat}".encode())
            s = (mdl_q if stat == "passing_yards" else mdl).simulate(stat, pos, x.mu, x.eff, getattr(x, "pm_" + oc), n_sims=sims, seed=seed)
            hist = F[(F.gsis_id == pid)]
            cd = CP.build(stat, VW.champ_hist(frames, pid, int(hist.iloc[-1].pidx), kick_ts), pos, pinned)
            pm = float(x.pm)
            thr = sorted(set(W.thresholds(stat, pm, fracs=GRID_FRACS)))
            cur = M.alt_curve(s, thr)
            ch = np.minimum.accumulate(np.array([cd.sf(T - 0.5) for T in thr])) if cd is not None else [None] * len(thr)
            cq = VW.champ_quantiles(cd, qs=(0.1, 0.5, 0.9)) if cd is not None else [None, None, None]
            snaps = prior.offense_pct.dropna()
            snap3 = float(snaps.tail(3).mean()) if len(snaps) else None
            snap_season = float(snaps.mean()) if len(snaps) else None
            bad, tot, frac = contam[team]
            contaminated = stat in D.PASS_VOL and frac >= D.CONTAM_FRAC
            status = injuries_by_id.get(pid, "")
            flags = []
            if contaminated: flags.append(f"team pass volume contaminated by backup-QB games ({bad}/{tot} prior games starter <60% of attempts)")
            if pos == "QB" and starters[team][0] != pid: flags.append("not the announced/inferred starting QB: projection assumes he plays his usual role")
            if pos == "QB" and "INFERRED" in starters[team][1] and starters[team][0] == pid: flags.append("starting QB inferred, not announced")
            if status in UNAVAIL: flags.append(f"injury report: {status} (projection is conditional on playing)")
            if snap3 is not None and snap3 < R.MIN_SNAP: flags.append(f"snap share last 3 = {snap3:.2f} (<{R.MIN_SNAP})")
            if snap3 is not None and snap_season is not None and abs(snap3 - snap_season) >= 0.15: flags.append(f"role/snap change: last-3 {snap3:.2f} vs season {snap_season:.2f}")
            n = int(x.n_prior)
            if n < 6: flags.append(f"small sample ({n} games)")
            med = float(np.median(s)); cmed = float(cq[1]) if cd is not None else None
            if cmed is not None and pm > 0 and abs(med - cmed) / pm > 0.25: flags.append(f"models disagree on median ({med:.0f} vs champion {cmed:.0f})")
            mr = D.allowed_ratio(A0, opp, stat)
            last5 = [float(v) for v in prior[stat].tail(5)]
            proj.append(dict(player=r.name, gsis_id=pid, team=team, opp=opp, position=pos, market=stat, games=n, mu_opportunity=float(x.mu), share=float(x.share), eff=float(x.eff),
                             season_mean=pm, last5_mean=float(np.mean(last5)) if last5 else float("nan"), last5_log="|".join(f"{v:g}" for v in last5), snap_last3=snap3, snap_season=snap_season,
                             status=status or "none listed", compound_median=med, compound_p10=float(np.quantile(s, .1)), compound_p90=float(np.quantile(s, .9)), compound_mean=float(s.mean()),
                             champion_median=cmed, champion_p10=cq[0], champion_p90=cq[2], matchup_ratio=mr, matchup_label=R.matchup_label(mr), contaminated=contaminated,
                             flags="; ".join(flags), n_sims=int(sims)))
            for T, p, pc_ in zip(thr, [cur[t] for t in thr], ch):
                curves.append(dict(player=r.name, gsis_id=pid, team=team, position=pos, market=stat, line=T, selection=f"{T:g}+",
                                   p_compound=float(p), p_champion=None if pc_ is None else float(pc_), fair_odds_compound=alt_fair_odds(p), breakeven_note="fair odds only; no price supplied"))
    meta = {"starters": {t: {"gsis_id": v[0], "source": v[1]} for t, v in starters.items()}, "contamination": {t: {"bad": c[0], "total": c[1], "frac": c[2]} for t, c in contam.items()}}
    curves = pd.DataFrame(curves)
    if len(curves): curves["p_champion"] = pd.to_numeric(curves.p_champion)
    return pd.DataFrame(proj), curves, meta


# ----------------------------------------------------------------------------------------------- ledger --
def _game_ledger_rows(g, go, cons, base):
    rows = []
    home, away = g.home_team, g.away_team
    S = go["market"]["spread_line_home"]; T = go["market"]["total_line"]
    def add(market, selection, side, line, p, odds, note_proj):
        rows.append(dict(base, market=market, selection=selection, side=side, line=line, p_model=p, odds_american=odds, player="", team=side if side in (home, away) else "",
                         sportsbook="nflverse consensus" if odds is not None else None, notes=json.dumps({"proj_median": note_proj, "leg": "game"})))
    mm = go["percentiles"]["margin_home"]["50"]; tm = go["percentiles"]["total"]["50"]
    add("moneyline", f"{home} win", home, None, go["win"][home], cons["home_moneyline"], mm)
    add("moneyline", f"{away} win", away, None, go["win"][away], cons["away_moneyline"], -mm)
    ms = next(x for x in go["spread"] if x["is_market"])
    add("spread", f"{home} {-S:+g}", home, -S, ms["p_home_cover"], cons["home_spread_odds"], mm)
    add("spread", f"{away} {S:+g}", away, S, ms["p_away_cover"], cons["away_spread_odds"], -mm)
    mt = next(x for x in go["total"] if x["is_market"])
    add("total", f"over {T:g}", "over", T, mt["p_over"], cons["over_odds"], tm)
    add("total", f"under {T:g}", "under", T, mt["p_under"], cons["under_odds"], tm)
    return rows


def record_ledger(path, g, go, cons, proj, curves, now, daily_df=None, daily_meta=None):
    ko = L.iso(ko_utc(g))
    base = dict(game_id=g.game_id, kickoff_utc=ko, odds_timestamp=None, p_champion=None, classification="no price: fair odds only (no demonstrated edge)", policy_tags=["paper_only", "v2_research"],
                evidence_grade="D", model_version=MODEL_VERSION, data_cutoff=f"{int(g.season)} week <= {int(g.week) - 1} (pregame only; played rows)")
    n, skipped = 0, 0
    allrows = _game_ledger_rows(g, go, cons, base) if go else []
    if len(proj):
        pm = proj.set_index(["gsis_id", "market"])
        for c in curves.itertuples():
            pr = pm.loc[(c.gsis_id, c.market)]
            allrows.append(dict(base, market=c.market, selection=c.selection, side="over", line=c.line, p_model=c.p_compound, p_champion=c.p_champion, odds_american=None, player=c.player, team=c.team,
                                notes=json.dumps({"proj_median": float(pr.compound_median), "champion_median": None if pr.champion_median is None or pr.champion_median != pr.champion_median else float(pr.champion_median),
                                                  "p10": float(pr.compound_p10), "p90": float(pr.compound_p90), "flags": str(pr["flags"])[:160], "leg": "player"})))
    if daily_df is not None:
        try:
            best, _ = R.rank_F(daily_df); top = set(best.index)
            for idx, r in daily_df.iterrows():
                tags = ["paper_only", "v2_research"] + (["research_candidate"] if r.classification == "research candidate" else []) + (["top1_per_game"] if idx in top else [])
                allrows.append(dict(game_id=g.game_id, kickoff_utc=ko, sportsbook=r.get("sportsbook"), odds_timestamp=r.get("odds_timestamp"), player=r.player, team=r.team, market=r.market, selection=r.selection,
                                    side=r.side, line=r.line, odds_american=r.odds, p_model=r.p_model, p_champion=r.p_champion, p_conservative=r.get("p_conservative"), breakeven=r.breakeven,
                                    market_fair_lo=r.fair_lo, market_fair_mid=r.fair_mid, market_fair_hi=r.fair_hi, ev=r.ev, ev_conservative=r.get("ev_cons"), boost_ev=r.boost_ev,
                                    classification=r.classification, policy_tags=tags, evidence_grade=r.grade, model_version=daily_meta["model_version"], data_cutoff=daily_meta["data_cutoff"], notes=str(r.why)[:300]))
        except Exception as e:  # recorded, not hidden
            skipped += 1000
    for r in allrows:
        try:
            L.add_prediction(path, r, now=now); n += 1
        except L.LedgerError as e:
            if "kickoff lock" in str(e):
                return {"recorded": n, "refused": f"{e}", "entries_considered": len(allrows)}
            skipped += 1                       # duplicates are skipped (predictions are never edited)
    ok, bad = L.verify(path)
    return {"recorded": n, "skipped_duplicates": skipped, "entries_considered": len(allrows), "ledger": os.path.relpath(path, P.ROOT) if path.startswith(P.ROOT) else path, "chain_ok": ok, "problems": bad[:5]}


# ------------------------------------------------------------------------------------------- reporting --
def f2(x, nd=3, pct=False):
    return REP.f(x, nd, pct)


def md_table(df, cols, heads=None):
    return REP.table(df, cols, heads) if len(df) else "_none_"


def team_table(T, team):
    rows = []
    for win in ("season", "last5"):
        for side in ("off", "def"):
            r = T[(T.team == team) & (T.window == win) & (T.side == side)]
            if r.empty: continue
            r = r.iloc[0]
            def cell(c, pct=False):
                v = r.get(c); k = r.get("rank_" + c)
                return "n/a" if v is None or v != v else (f"{v * 100:.1f}%" if pct else f"{v:+.3f}") + (f" (#{int(k)})" if k == k and k is not None else "")
            rows.append({"window": f"{win} ({int(r.n_games)}g)", "side": side, "EPA/play": cell("epa"), "EPA adj": cell("epa_adj"), "SR": cell("sr", True), "pass EPA": cell("pass_epa"), "rush EPA": cell("rush_epa"),
                         "early-down EPA": cell("early_down_epa"), "explosive": cell("expl", True), "RZ TD": cell("rz_td", True), "3rd dn": cell("third_down", True), "sack rate": cell("sack_rate", True),
                         "plays/g": f"{r.plays_pg:.1f}", "neutral PROE": f"{r.neutral_proe:+.3f}" if r.neutral_proe == r.neutral_proe else "n/a"})
    X = pd.DataFrame(rows)
    return md_table(X, list(X.columns)) if len(X) else "_no pbp rows_"


def strongest(proj, curves):
    """Research-only shortlist.  Classes: validated positive-EV is NEVER assigned (no market validation)."""
    out = []
    if curves is None or not len(curves):
        return pd.DataFrame()
    c = curves.merge(proj[["gsis_id", "market", "flags", "contaminated", "matchup_label", "season_mean", "compound_median", "champion_median", "games"]], on=["gsis_id", "market"])
    c = c[c.p_champion.notna()]
    c = c.assign(diff=(c.p_compound - c.p_champion).abs())
    hp = c[(c.p_compound >= 0.75) & (c.p_champion >= 0.75) & (c["diff"] <= 0.08) & (~c.contaminated) & (c["flags"] == "")]
    if len(hp):
        hp = hp.sort_values(["player", "market", "line"], ascending=[True, True, False]).drop_duplicates(["player", "market"])      # highest line that still clears 0.75 for both
        hp = hp.assign(klass="high-probability without demonstrated edge (no price; EV unknown)")
        lean = hp[(hp.matchup_label == "favorable") & (hp.compound_median >= hp.season_mean) & (hp.champion_median.fillna(0) >= hp.season_mean)]
        hp.loc[lean.index, "klass"] = "matchup-supported research lean (opinion, no proven edge; EV unknown)"
        out.append(hp)
    return pd.concat(out).sort_values(["p_compound"], ascending=False) if out else pd.DataFrame()


def render_report(ctx):
    g, go, cons, T, proj, curves, aud = ctx["game"], ctx["game_out"], ctx["cons"], ctx["team_metrics"], ctx["proj"], ctx["curves"], ctx["audit"]
    away, home = g.away_team, g.home_team
    ko_et = pd.Timestamp(ctx["kickoff_utc"]).tz_convert(ET)
    L_ = [f"# {away} @ {home} ({g.game_id}): /predict research report", "",
          f"**Status:** research only; opinion, no proven edge; no bet is recommended or validated. {HONESTY}", f"Generated {aud['generated_utc']}; kickoff {ko_et.strftime('%Y-%m-%d %H:%M %Z')} ({ctx['kickoff_utc']}).", ""]
    # 1
    L_ += ["## 1. Executive summary", ""]
    if go:
        w = go["win"]; fav = home if w[home] >= w[away] else away
        L_ += [f"- Consensus line: {home} {-cons['spread_line_home']:+g}, total {cons['total_line']:g} (source: {cons['source']}). Analog model win probability: {home} {w[home]*100:.1f}%, {away} {w[away]*100:.1f}% (model leans {fav}; this is the market line re-expressed, not an independent edge).",
               f"- Score medians: {home} {go['percentiles']['home_score']['50']:.0f}, {away} {go['percentiles']['away_score']['50']:.0f}; total median {go['percentiles']['total']['50']:.0f}; margin 10-90%: {go['percentiles']['margin_home']['10']:+.0f} to {go['percentiles']['margin_home']['90']:+.0f} ({home} perspective)."]
    else:
        L_ += ["- No consensus spread/total in games.csv for this game: the game model was NOT run."]
    L_ += [f"- Player projections: {len(proj)} player-markets for {proj.player.nunique() if len(proj) else 0} players, {aud['sims']:,} simulations each (compound engine) with the production champion as a peer.",
           f"- Market ranking: {'lines CSV supplied (' + os.path.basename(str(ctx['lines'])) + '); see section 4' if ctx['lines'] else 'NO prices supplied: fair-odds-only mode (no EV, no price-based classes)'}.",
           f"- Credits consumed: {aud['credits_consumed']}. Reviews by independent subagents and verification of injuries/inactives/weather: **not performed by this script** (the /predict coordinator must add them; see section 7).", ""]
    # 2
    L_ += ["## 2. Comprehensive matchup breakdown", "", "### Game context (from data)", ""]
    L_ += [f"- Venue: {g.get('stadium')}; roof: {g.get('roof')}; surface: {g.get('surface')}; recorded temp/wind: {g.get('temp')}/{g.get('wind')} (blank = not recorded).",
           f"- Rest days (away/home): {g.get('away_rest')}/{g.get('home_rest')}; divisional: {bool(g.get('div_game') == 1)}; coaches: {g.get('away_coach')} / {g.get('home_coach')}; QBs per games.csv: {g.get('away_qb_name')} / {g.get('home_qb_name')}.",
           f"- Analog-model training: {go['n_train_games'] if go else 'n/a'} prior games (effective weighted n {go['effective_n_weights']:.0f}); bandwidths {H_S}/{H_T} from the prototype tune (2012-15), not re-tuned." if go else "- Game model not run.", ""]
    if go:
        imp_tt = {r['team']: r['line'] for r in go['team_total'] if r['is_market_implied']}
        L_ += ["### Game model (sampled scores)", "", md_table(pd.DataFrame([{"market": f"{r['label']}", "P(home cover)": f2(r['p_home_cover'], pct=True), "P(away cover)": f2(r['p_away_cover'], pct=True), "P(push)": f2(r['p_push'], pct=True), "main": "yes" if r['is_market'] else ""} for r in go["spread"]]),
                                              ["market", "P(home cover)", "P(away cover)", "P(push)", "main"]), "",
               md_table(pd.DataFrame([{"total": f"{r['line']:g}", "P(over)": f2(r['p_over'], pct=True), "P(under)": f2(r['p_under'], pct=True), "main": "yes" if r['is_market'] else ""} for r in go["total"]]), ["total", "P(over)", "P(under)", "main"]), "",
               md_table(pd.DataFrame([{"team": r['team'], "line": f"{r['line']:g}", "P(over)": f2(r['p_over'], pct=True), "implied": "yes" if r['is_market_implied'] else ""} for r in go["team_total"] if round(r['line'] - imp_tt[r['team']]) in (-4, -2, 0, 2, 4)]), ["team", "line", "P(over)", "implied"]), "",
               "Sensitivity (analytic weights): " + "; ".join(f"{k}: {home} win {v['home_win']*100:.1f}%, mean margin {v['mean_margin']:+.1f}, mean total {v['mean_total']:.1f}" for k, v in go["sensitivity"].items()) + ".", ""]
    if T is not None and len(T):
        L_ += ["### Team efficiency (2026 regular season, pregame; rank 1 = best of 32; EPA adj = simple opponent adjustment, includes the game itself in opponent quality)", ""]
        for t in (away, home):
            L_ += [f"**{t}**", "", team_table(T, t), ""]
        L_ += [f"Source: {ctx['pbp_source']} (max week {aud['data_max_weeks'].get('pbp_used')}). Pressure, blitz, coverage, penalties and special teams are not in this pipeline: **not analysed**.", ""]
    L_ += ["### Qualitative verification (NOT done by this script)", "",
           "Injuries/inactives, QB and OL/DL availability, depth-chart and coaching news, weather (wind/gusts/roof) and transactions must be verified by the /predict coordinator from official or reputable sources with timestamps. Until then they are **unverified**; availability flags below come only from the nflverse injury file (listed in section 3).", ""]
    # 3
    L_ += ["## 3. Player projections", "", "Compound engine (opportunity x efficiency) and the production champion are PEER models; neither is shown to be better. Outcomes are conditional on the player playing. Median with 10-90% interval; full alt-line curves in curves.csv.", ""]
    if len(proj):
        for t in (away, home):
            X = proj[proj.team == t].copy()
            if X.empty: continue
            X["compound"] = X.apply(lambda r: f"{r.compound_median:.0f} ({r.compound_p10:.0f}-{r.compound_p90:.0f})", axis=1)
            X["champion"] = X.apply(lambda r: "n/a" if r.champion_median is None or r.champion_median != r.champion_median else f"{r.champion_median:.0f} ({r.champion_p10:.0f}-{r.champion_p90:.0f})", axis=1)
            X["snap L3"] = X.snap_last3.map(lambda v: f2(v, 2)); X["season mean"] = X.season_mean.map(lambda v: f"{v:.1f}")
            X["flags"] = X["flags"].replace("", "-")
            L_ += [f"**{t}**", "", md_table(X, ["player", "position", "market", "games", "season mean", "last5_log", "snap L3", "status", "compound", "champion", "matchup_label", "flags"],
                                             ["player", "pos", "market", "g", "season mean", "last 5", "snap L3", "injury file", "compound med (10-90)", "champion med (10-90)", "matchup", "flags"]), ""]
    else:
        L_ += ["_No eligible players._", ""]
    # 4
    L_ += ["## 4. Ranked market analysis", ""]
    if ctx.get("daily_df") is not None:
        df = ctx["daily_df"]
        L_ += [f"Prices: owner-supplied lines CSV `{ctx['lines']}` (not pulled by this tool). Classification rules: `research/v2/ranking.py` (fixed a priori). Counts: " + ", ".join(f"{k}: {v}" for k, v in df.classification.value_counts().items()) + ".", ""]
        for title, d, note in (("Ranking A: highest probability", R.rank_A(df), ""), ("Ranking B: best conservative value", R.rank_B(df), ""), ("Ranking C: most reliable", R.rank_C(df), "")):
            L_ += REP.block(title, d, note)
        best, why = R.rank_F(df)
        L_ += REP.block("Best research candidate for this game", best, why, n=1)
        L_ += ["Fields per market (odds, model/champion/conservative probability, break-even, no-vig fair range, EV, grade, classification) are in `candidates.csv` and `daily_report.md`. "
               "High probability is not positive EV; a high-probability but overpriced row is labelled as such.", ""]
    else:
        L_ += ["**Fair-odds-only mode**: no prices were supplied, so there is no EV, no break-even comparison and no price-based classification. Consensus game lines are compared with the analog model below; "
               "player alt lines show model fair odds (see curves.csv for all lines).", ""]
        if go and cons["home_moneyline"] is not None and cons["away_moneyline"] is not None:
            nv = M.novig_two_sided(cons["home_moneyline"], cons["away_moneyline"])
            rows = [{"market": "moneyline", "selection": f"{home} win", "consensus odds": f"{int(cons['home_moneyline']):+d}", "no-vig (range)": f"{nv['lo']*100:.1f}-{nv['hi']*100:.1f}%", "model": f2(go['win'][home], pct=True), "gap vs mid": f"{(go['win'][home]-nv['mid'])*100:+.1f} pts"}]
            if cons["home_spread_odds"] and cons["away_spread_odds"]:
                ms = next(x for x in go["spread"] if x["is_market"]); ns = M.novig_two_sided(cons["home_spread_odds"], cons["away_spread_odds"])
                rows.append({"market": "spread", "selection": f"{home} {-cons['spread_line_home']:+g}", "consensus odds": f"{int(cons['home_spread_odds']):+d}", "no-vig (range)": f"{ns['lo']*100:.1f}-{ns['hi']*100:.1f}%", "model": f2(ms['p_home_cover'], pct=True), "gap vs mid": f"{(ms['p_home_cover']-ns['mid'])*100:+.1f} pts"})
            if cons["over_odds"] and cons["under_odds"]:
                mt = next(x for x in go["total"] if x["is_market"]); nt = M.novig_two_sided(cons["over_odds"], cons["under_odds"])
                rows.append({"market": "total", "selection": f"over {cons['total_line']:g}", "consensus odds": f"{int(cons['over_odds']):+d}", "no-vig (range)": f"{nt['lo']*100:.1f}-{nt['hi']*100:.1f}%", "model": f2(mt['p_over'], pct=True), "gap vs mid": f"{(mt['p_over']-nt['mid'])*100:+.1f} pts"})
            X = pd.DataFrame(rows)
            L_ += [md_table(X, list(X.columns)), "", "All game-line rows are classified **insufficient information / no demonstrated edge**: the analog model is tilted to the market, has no record of beating it on main lines, and small gaps are inside its known error. Consensus odds are not a FanDuel quote.", ""]
    # 5
    L_ += ["## 5. Strongest overall findings", ""]
    st = ctx["strongest"]
    if len(st):
        X = st.head(10).copy()
        X["p_compound"] = X.p_compound.map(lambda v: f2(v, pct=True)); X["p_champion"] = X.p_champion.map(lambda v: f2(v, pct=True)); X["fair"] = X.fair_odds_compound.map(lambda v: f"{v:+d}" if v is not None else "n/a")
        L_ += ["Highest line per player-market where BOTH peer models give >= 75% and agree within 8 points, with no contamination or role flags. **No price was used: EV is unknown, so none of these is a value claim.**", "",
               md_table(X, ["player", "market", "selection", "p_compound", "p_champion", "fair", "klass"], ["player", "market", "line", "compound", "champion", "model fair odds", "class"]), ""]
    else:
        L_ += ["No player-market clears the shortlist rule (both peers >= 75%, agreement <= 8 pts, no flags). Zero recommendations is a valid result.", ""]
    if ctx.get("daily_df") is not None:
        best, why = R.rank_F(ctx["daily_df"]); L_ += [f"Priced best candidate: {why}", ""]
    L_ += ["Classes used: validated positive-EV (never assigned: V2 has no market validation); high-probability without demonstrated edge; matchup-supported research lean (favourable prior-only opponent ratio AND both medians >= season mean); insufficient or rejected (everything else, including all game lines).", ""]
    # 6
    L_ += ["## 6. Risk analysis", "", "- " + HONESTY,
           "- Small samples: 2026 has only ~12 games per team; players need >= 4 prior games and many have fewer than 8. Recency bias is limited by shrinkage but not removed.",
           "- Leakage: features use strictly earlier weeks; the champion's pinned parameters were trained on 2018-2025 (2026 is the only out-of-sample season); the analog model's bandwidths were tuned on 2012-15 and its weights are tilted to the market, so it cannot be independent evidence of mispricing.",
           "- Overfitting / selection: dozens of lines are shown; the top of a long list will look good by chance (multiple comparisons).",
           "- Correlation: player and game outcomes are correlated (game script, shared pace); this report makes no joint claim and same-game parlays stay disabled.",
           "- Injury/inactive uncertainty: projections are conditional on playing; the nflverse injury file may lag official reports.", "- Missing: pressure, blitz, coverage, penalty, special-teams and weather effects are not modelled; there is no TD or game-script-conditioned player model.", ""]
    for t, c in ((t, c) for t, c in (ctx.get("pmeta", {}).get("contamination", {}) or {}).items()):
        if c["frac"] >= D.CONTAM_FRAC:
            L_.append(f"- {t}: team pass volume includes backup-QB games ({c['bad']}/{c['total']}); QB-conditioned volume is not implemented.")
    L_ += [""]
    # 7
    L_ += ["## 7. Research audit", "", "```json", json.dumps(aud, indent=1, default=str), "```", "",
           "Not executed by this script: official injury/inactive verification, weather, depth-chart/coaching news, independent subagent reviews, odds from any sportsbook (unless a lines CSV was supplied), MoneyLine gateway. These are the /predict coordinator's responsibility and must be recorded in the final report.", ""]
    return "\n".join(L_) + "\n"


# --------------------------------------------------------------------------------------------- run --
def run(game_id, lines=None, sims=100000, do_refresh=True, out_root=None, ledger_path=None, now=None, write_ledger=True, spread=None, total=None, use_gateway=False, gateway_reason=None, gateway_runner=None):
    now = now or datetime.now(timezone.utc)
    games = load_games()
    gm = games[games.game_id == game_id]
    if gm.empty:
        raise SystemExit(f"unknown game id {game_id}")
    refresh_res = refresh() if do_refresh else {"skipped": True}
    if do_refresh:
        games = load_games(); gm = games[games.game_id == game_id]
    g = gm.iloc[0]
    season, wk = int(g.season), int(g.week)
    gw = {"requested": False, "credits_consumed": 0, "message": "not requested (free data / owner-supplied lines only)"}
    if use_gateway:
        gw = gateway_request(g.home_team, gateway_reason, gateway_runner)
        if gw.get("lines_csv") and not lines: lines = gw["lines_csv"]
    if not os.path.exists(P.PLAYER_GAMES):
        raise SystemExit("data/research/v2/player_games.parquet missing: run without --no-refresh (or research/v2/build.py)")
    fresh = data_freshness(season)
    ko = ko_utc(g)
    out_dir = os.path.join(out_root or PRED_ROOT, f"{g.gameday}_{g.away_team}-at-{g.home_team}")
    os.makedirs(out_dir, exist_ok=True)
    # team metrics
    pbp, pbp_src = pbp_frame(season, upto_week=wk)
    T = team_metrics(pbp, [g.away_team, g.home_team]) if pbp is not None else None
    fresh["pbp_used"] = int(pbp.week.max()) if pbp is not None and len(pbp) else None
    # game model
    cons = consensus_lines(g)
    samp = analog_samples(games, g, sims, spread=spread, total=total)
    go = game_outputs(samp, g.away_team, g.home_team) if samp else None
    if samp and (spread is not None or total is not None):
        cons["source"] = "command-line override (--spread/--total)"; cons["spread_line_home"], cons["total_line"] = samp["spread_line"], samp["total_line"]
    # players
    wl = R.load_workload()
    inj, inj_week = injury_status(season, wk)
    proj, curves, pmeta = project_players(g, sims, wl, inj)
    # optional ranking
    daily_df = daily_meta = None; ranking_note = "not run (no lines CSV: fair-odds-only mode)"
    if lines:
        try:
            names = {r.player: inj.get(r.gsis_id, "") for r in proj.itertuples()} if len(proj) else {}
            daily_df, dproj, daily_meta, dwl = D.run(game_id, lines, None, False, {k: v for k, v in names.items() if v}, "unverified (see report section 2)", n_sims=min(sims, 100000))
            open(os.path.join(out_dir, "daily_report.md"), "w", encoding="utf-8").write(REP.render(daily_df, dproj, daily_meta, dwl))
            daily_df.to_csv(os.path.join(out_dir, "candidates.csv"), index=False)
            ranking_note = f"ranking.py via daily.run on {lines}"
        except BaseException as e:
            ranking_note = f"FAILED: {type(e).__name__}: {e}"; daily_df = None
    st = strongest(proj, curves) if len(proj) else pd.DataFrame()
    now_iso = L.iso(now)
    ledger_path = ledger_path or DEFAULT_LEDGER
    led = {"skipped": True}
    if write_ledger:
        led = record_ledger(ledger_path, g, go, cons, proj, curves, now, daily_df, daily_meta)
    aud = {"generated_utc": now_iso, "game_id": game_id, "kickoff_utc": L.iso(ko), "sims": int(sims), "model_version": MODEL_VERSION, "data_max_weeks": fresh, "injury_report_week_used": inj_week,
           "pbp_source": pbp_src, "refresh": refresh_res, "refresh_note": "FREE nflverse sources only; skipped" if not do_refresh else "FREE nflverse sources only",
           "stale_warnings": [f"{k} max week {v} < expected pregame week {wk - 1}" for k, v in fresh.items()
                              if k in ("pbp_data_raw", "pbp_research_raw", "snap_counts", "injuries", "stats_player_week", "player_games_max_played_week", "pbp_used") and v is not None and v < wk - 1],
           "credits_consumed": gw["credits_consumed"], "remaining_balance": "see gateway output (gateway.request_tail)" if gw.get("requested") else "not queried (no gateway call made)", "gateway_used": bool(gw.get("requested")), "gateway": gw, "cached_vs_fresh": "cached local data" if not do_refresh else "refreshed from free sources (see refresh)",
           "lines_source": str(lines) if lines else f"none; consensus lines from games.csv ({cons['source']})", "market_ranking": ranking_note, "ledger": led,
           "models": ["analog game model (v2/tam.py, tilted weights)", "compound workload engine (v2/workload.py)", "production champion props (nflbet/models/props.py, read-only peer)"],
           "review_status": "none: independent subagent reviews and qualitative verification must be added by the /predict coordinator",
           "components_not_executed": ["official injury/inactive verification", "weather forecast", "depth chart / coaching news", "independent subagent reviews", "MoneyLine gateway", "player TD markets", "game-script-conditioned player model"]}
    ctx = dict(game=g, game_out=go, cons=cons, team_metrics=T, proj=proj, curves=curves, audit=aud, kickoff_utc=L.iso(ko), lines=lines, daily_df=daily_df, strongest=st, pmeta=pmeta, pbp_source=pbp_src)
    report = render_report(ctx)
    open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8").write(report)
    proj.to_csv(os.path.join(out_dir, "projections.csv"), index=False)
    curves.to_csv(os.path.join(out_dir, "curves.csv"), index=False)
    if T is not None: T.to_csv(os.path.join(out_dir, "team_metrics.csv"), index=False)
    json.dump({"game_id": game_id, "consensus": cons, "model": go, "player_meta": pmeta}, open(os.path.join(out_dir, "game.json"), "w"), indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o))
    json.dump(aud, open(os.path.join(out_dir, "audit.json"), "w"), indent=1, default=str)
    return out_dir, aud


# ------------------------------------------------------------------------------------------- review --
def _outcome(p, line_type, actual, line, side):
    return None


def settle_and_review(ledger_path=None, date=None, game=None, write_settlements=True, now=None, out_dir=None):
    """Settle unsettled past predictions against nflverse results (append-only) and compute accuracy statistics over ALL settled entries in scope."""
    ledger_path = ledger_path or DEFAULT_LEDGER
    now = now or L.utcnow()
    es = L.read(ledger_path)
    preds = [e for e in es if e["type"] == "prediction"]
    if game: preds = [e for e in preds if e["game_id"] == game]
    if date: preds = [e for e in preds if e["kickoff_utc"][:10] == date or e["game_id"] in set(load_games().query("gameday == @date").game_id)]
    games = load_games().set_index("game_id")
    A = pd.read_parquet(P.PLAYER_GAMES) if os.path.exists(P.PLAYER_GAMES) else pd.DataFrame()
    settled = {e["ref"]: e for e in es if e["type"] == "settlement"}
    pending = 0; new = 0
    for e in preds:
        if e["entry_id"] in settled:
            continue
        if L.parse_ts(e["kickoff_utc"]) > now or e["game_id"] not in games.index or pd.isna(games.loc[e["game_id"]].home_score):
            pending += 1; continue
        gr = games.loc[e["game_id"]]; hs, as_ = float(gr.home_score), float(gr.away_score)
        actual = outcome = None
        if e["player"]:
            sub = A[(A.game_id == e["game_id"])] if len(A) else A
            if len(sub) == 0:
                pending += 1; continue           # player table not yet built for that game
            r = sub[(sub.name == e["player"]) & (sub.team == e["team"]) & sub.status.isin(W.PLAYED)]
            if r.empty:
                outcome, actual = "void", None
            else:
                actual = float(r.iloc[0][e["market"]])
                outcome = "win" if (actual >= e["line"] if e["side"] != "under" else actual < e["line"]) else "loss"
        else:
            m = e["market"]; home, away = gr.home_team, gr.away_team
            if m == "moneyline":
                actual = hs - as_; won = (actual > 0) if e["side"] == home else (actual < 0)
                outcome = "push" if actual == 0 else ("win" if won else "loss")
            elif m == "spread":
                mg = (hs - as_) if e["side"] == home else (as_ - hs); actual = mg; v = mg + e["line"]
                outcome = "push" if v == 0 else ("win" if v > 0 else "loss")
            elif m == "total":
                actual = hs + as_; v = actual - e["line"]
                outcome = "push" if v == 0 else ("win" if (v > 0) == (e["side"] == "over") else "loss")
            else:
                continue
        if write_settlements:
            L.add_settlement(ledger_path, e["entry_id"], actual, outcome, now=now, note="nflverse result")
            new += 1
    es = L.read(ledger_path)
    settled = {e["ref"]: e for e in es if e["type"] == "settlement"}
    ids = {e["entry_id"] for e in preds}
    rows = []
    for e in preds:
        s = settled.get(e["entry_id"])
        if not s or s["outcome"] not in ("win", "loss", "push"):
            continue
        try: nt = json.loads(e.get("notes") or "{}")
        except Exception: nt = {}
        rows.append(dict(entry_id=e["entry_id"], game_id=e["game_id"], player=e["player"], market=e["market"], classification=e["classification"], p=e["p_model"], pc=e.get("p_champion"),
                         y=1.0 if s["outcome"] == "win" else 0.0, push=s["outcome"] == "push", odds=e.get("odds_american"), actual=s["actual"], proj=nt.get("proj_median"), champ=nt.get("champion_median")))
    R_ = pd.DataFrame(rows)
    rep = {"ledger": ledger_path, "scope": {"date": date, "game": game}, "predictions_in_scope": len(preds), "newly_settled": new, "pending_or_unavailable": pending, "scored_binary": 0,
           "note": "CLV is not available: no closing lines are recorded. Hypothetical returns are unit-stake paper arithmetic on recorded odds, NOT bets or advice. Past entries are never edited; settlements are appended."}
    if len(R_):
        B = R_[~R_.push & R_.p.notna()].copy()
        rep["scored_binary"] = int(len(B))
        def stats(d):
            p = np.clip(d.p.values.astype(float), 1e-4, 1 - 1e-4); y = d.y.values
            o = {"n": int(len(d)), "accuracy_at_0.5": float(((p >= .5) == (y == 1)).mean()), "brier": float(np.mean((p - y) ** 2)), "log_loss": float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))), "mean_pred": float(p.mean()), "base_rate": float(y.mean())}
            q = d[d.odds.notna()]
            if len(q):
                dec = q.odds.map(M.decimal_odds); ret = np.where(q.y == 1, dec - 1, -1.0)
                o["hypothetical_unit_return"] = {"n": int(len(q)), "total": float(ret.sum()), "per_unit": float(ret.mean())}
            return o
        rep["overall"] = stats(B)
        rep["by_market"] = {k: stats(v) for k, v in B.groupby("market")}
        rep["by_classification"] = {k: stats(v) for k, v in B.groupby("classification")}
        b = pd.cut(B.p, np.linspace(0, 1, 11), include_lowest=True)
        rep["calibration"] = {str(k): {"n": int(len(v)), "pred": float(v.p.mean()), "obs": float(v.y.mean())} for k, v in B.groupby(b, observed=True)}
        PJ = R_[R_.proj.notna() & R_.actual.notna()].drop_duplicates(["game_id", "player", "market"]) if "proj" in R_ else pd.DataFrame()
        rep["projection_mae"] = {k: {"n": int(len(v)), "mae": float((v.proj - v.actual).abs().mean())} for k, v in PJ.groupby("market")} if len(PJ) else {}
    rep["recurring_weaknesses"] = "Do not change a model from one result. Weaknesses are only meaningful once calibration bins and per-market errors hold enough settled entries (rule of thumb: >= 30 per bin)."
    out_dir = out_dir or os.path.join(PRED_ROOT, "reviews")
    os.makedirs(out_dir, exist_ok=True)
    tag = (game or date or "all").replace("/", "-")
    path = os.path.join(out_dir, f"review_{tag}_{now.strftime('%Y%m%dT%H%M%SZ')}.json")
    json.dump(rep, open(path, "w"), indent=1, default=str)
    rep["written"] = path
    return rep


# ---------------------------------------------------------------------------------------------- CLI --
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("resolve"); r.add_argument("arg", nargs="+")
    sub.add_parser("refresh")
    u = sub.add_parser("run"); u.add_argument("--game", required=True); u.add_argument("--lines"); u.add_argument("--sims", type=int, default=100000); u.add_argument("--no-refresh", action="store_true")
    u.add_argument("--out-root"); u.add_argument("--ledger"); u.add_argument("--no-ledger", action="store_true"); u.add_argument("--spread", type=float, help="override home spread (nflverse sign: positive = home favoured)"); u.add_argument("--total", type=float)
    u.add_argument("--gateway", action="store_true", help="explicit paid research request through the frozen MoneyLine gateway CLI (owner policy enforced there)"); u.add_argument("--gateway-reason")
    v = sub.add_parser("review"); v.add_argument("--date"); v.add_argument("--game"); v.add_argument("--ledger"); v.add_argument("--no-settle", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "resolve":
        gs = resolve(" ".join(a.arg))
        if not gs: print("no games found"); return 1
        for x in gs:
            print(f"{x['game_id']}\t{x['away']}@{x['home']}\tkickoff {x['kickoff_et']} ({x['kickoff_utc']})\t{'FINAL' if x['final'] else ('STARTED' if x['started'] else 'upcoming')}" + ("\t(kickoff time guessed)" if x["kickoff_time_guessed"] else ""))
        return 0
    if a.cmd == "refresh":
        print(json.dumps(refresh(), indent=1)); return 0
    if a.cmd == "run":
        out, aud = run(a.game, a.lines, a.sims, not a.no_refresh, a.out_root, a.ledger, write_ledger=not a.no_ledger, spread=a.spread, total=a.total, use_gateway=a.gateway, gateway_reason=a.gateway_reason)
        print("wrote", out); print("stale warnings:", aud["stale_warnings"] or "none"); print("ledger:", aud["ledger"]); print("gateway:", aud["gateway"].get("message")); print("credits consumed:", aud["credits_consumed"]); return 0
    if a.cmd == "review":
        rep = settle_and_review(a.ledger, a.date, a.game, write_settlements=not a.no_settle)
        print(json.dumps({k: v for k, v in rep.items() if k != "calibration"}, indent=1, default=str)); return 0


if __name__ == "__main__":
    sys.exit(main())
