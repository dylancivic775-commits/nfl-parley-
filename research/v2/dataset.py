"""Reproducible corrected skill-player game table (research only; never writes to production paths).

Rows = (game_id, gsis_id) for QB/RB/WR/TE/FB in REG games, 2018-2026, from the union of: weekly stats, snap counts,
play-by-play participation (on-field players), pbp-independent injury-report 'Out' listings and (2018-2024) weekly
depth charts.  Status per row:
  played_with_stats : a stats row exists.
  played_zero_stats : no stats row, but on-field plays>0 (participation) or offense_snaps>0 (snap counts).  Only these
                      rows are zero-filled.
  did_not_play      : no stats row, no on-field evidence, listed Out on the injury report or on the weekly depth chart,
                      and the team-game has snap or participation coverage (so absence is informative).  Stats stay NaN.
  unknown           : anything else.  Stats stay NaN (never treated as zero).
Team abbreviations are canonicalised per season to the spelling used in data/raw/games.csv (OAK/LV, LA/LAR/STL, SD/LAC,
JAC/JAX, WSH/WAS) so (gsis_id, game_id) is unique."""
import os, re
import numpy as np
import pandas as pd

try:
    from . import paths as P
except ImportError:  # imported as top-level module
    import paths as P

SKILL = ["QB", "RB", "WR", "TE", "FB"]
STATC = ["completions", "attempts", "passing_yards", "passing_tds", "passing_interceptions", "sacks_suffered",
         "carries", "rushing_yards", "rushing_tds", "targets", "receptions", "receiving_yards", "receiving_tds"]
_GROUPS = [("OAK", "LV"), ("LA", "LAR", "STL"), ("SD", "LAC"), ("JAC", "JAX"), ("WSH", "WAS")]
ALIAS_GROUP = {a: g for g in _GROUPS for a in g}
norm = lambda s: re.sub(r"[^a-z]", "", re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", "", str(s).lower()))


def canon_team(team, valid):
    """Season-aware alias resolution: map any alias to the member of its group that games.csv uses that season."""
    if team in valid or team is None or (isinstance(team, float) and np.isnan(team)):
        return team
    for a in ALIAS_GROUP.get(team, ()):
        if a in valid:
            return a
    return team


def canon_series(s, valid):
    m = {t: canon_team(t, valid) for t in pd.unique(s.dropna())}
    return s.map(m)


def load_games(y):
    g = pd.read_csv(os.path.join(P.RAW, "games.csv"), low_memory=False)
    g = g[(g.season == y) & (g.game_type == "REG")].copy()
    teams = pd.concat([
        g[["game_id", "week", "home_team", "away_team", "gameday", "gametime", "overtime"]].rename(columns={"home_team": "team", "away_team": "opp"}).assign(home=1),
        g[["game_id", "week", "away_team", "home_team", "gameday", "gametime", "overtime"]].rename(columns={"away_team": "team", "home_team": "opp"}).assign(home=0)],
        ignore_index=True)
    valid = set(g.home_team) | set(g.away_team)
    return g, teams, valid


def _players():
    p = pd.read_csv(os.path.join(P.RRAW, "players", "players.csv"), low_memory=False, usecols=["gsis_id", "pfr_id", "position", "display_name"])
    return p


def _pbp(y, valid):
    cols = ["game_id", "play_id", "posteam", "play_type", "qb_dropback", "pass_attempt", "rush_attempt", "complete_pass",
            "receiver_player_id", "season_type", "qtr"]
    p = pd.read_csv(os.path.join(P.RRAW, "pbp", f"pbp_{y}.csv.gz"), low_memory=False, usecols=cols)
    p = p[p.season_type == "REG"].copy()
    p["posteam"] = canon_series(p.posteam, valid)
    return p


def _team_volume(p):
    q = p[p.posteam.notna()]
    vol = q.groupby(["game_id", "posteam"]).agg(
        team_dropbacks=("qb_dropback", "sum"), team_pass_att=("pass_attempt", "sum"), team_rush_att=("rush_attempt", "sum"),
        team_plays=("play_type", lambda s: s.isin(["pass", "run"]).sum())).reset_index().rename(columns={"posteam": "team"})
    ot = p.groupby("game_id").qtr.max().gt(4).astype(int).rename("overtime").reset_index()
    return vol.merge(ot, on="game_id", how="left")


def build_season(y, players=None, return_meta=False):
    meta = {"season": y}
    g, gteams, valid = load_games(y)
    gid_key = gteams.set_index(["week", "team"]).game_id
    players = _players() if players is None else players
    pos_map = players.dropna(subset=["gsis_id"]).drop_duplicates("gsis_id").set_index("gsis_id").position
    pfr_map = players.dropna(subset=["pfr_id", "gsis_id"]).drop_duplicates("pfr_id").set_index("pfr_id").gsis_id

    # --- stats ---
    st = pd.read_csv(os.path.join(P.RAW, f"stats_player_week_{y}.csv"), low_memory=False)
    st = st[st.season_type == "REG"]
    st = st[["player_id", "player_display_name", "position", "week"] + STATC + ["team"]].rename(columns={"player_id": "gsis_id", "player_display_name": "name"})
    meta["stats_raw_teams_unresolved"] = sorted(set(canon_series(st.team, valid).dropna()) - valid)
    meta["stats_alias_rows"] = int((~st.team.isin(valid)).sum())
    st["team"] = canon_series(st.team, valid)
    st = st[st.position.isin(SKILL)]
    st["game_id"] = [gid_key.get((w, t), np.nan) for w, t in zip(st.week, st.team)]
    meta["stats_rows_no_game"] = int(st.game_id.isna().sum())
    st = st.dropna(subset=["game_id"])
    meta["stats_dup_rows_dropped"] = int(st.duplicated(["game_id", "gsis_id"]).sum())
    st = st.drop_duplicates(["game_id", "gsis_id"], keep="first")

    # --- pbp ---
    p = _pbp(y, valid)
    vol = _team_volume(p)
    rc = p[p.receiver_player_id.notna()]
    pbp_t = rc.groupby(["game_id", "receiver_player_id"]).agg(pbp_targets=("play_id", "size"), pbp_receptions=("complete_pass", "sum")).reset_index().rename(columns={"receiver_player_id": "gsis_id"})

    # --- participation (2018-2025) ---
    on, part_cov = None, pd.DataFrame(columns=["game_id", "team", "part_cov"])
    fpp = os.path.join(P.RRAW, "pbp_participation", f"pbp_participation_{y}.csv")
    if os.path.exists(fpp):
        pp = pd.read_csv(fpp, low_memory=False, usecols=["nflverse_game_id", "play_id", "possession_team", "offense_players"])
        pq = p[["game_id", "play_id", "qb_dropback", "play_type"]]
        pp = pp.merge(pq, left_on=["nflverse_game_id", "play_id"], right_on=["game_id", "play_id"], how="inner")
        pp = pp[pp.play_type.isin(["pass", "run"])]
        pp["possession_team"] = canon_series(pp.possession_team, valid)
        cov = pp.groupby(["game_id", "possession_team"]).agg(n=("play_id", "size"), k=("offense_players", lambda s: s.notna().sum())).reset_index().rename(columns={"possession_team": "team"})
        cov = cov.merge(vol[["game_id", "team", "team_plays"]], on=["game_id", "team"], how="left")
        cov["part_cov"] = (cov.k / cov.team_plays.where(cov.team_plays > 0)).fillna(0) >= 0.5
        part_cov = cov[["game_id", "team", "part_cov"]]
        pp = pp[pp.offense_players.notna()]
        x = pp.assign(gsis_id=pp.offense_players.str.split(";")).explode("gsis_id")
        on = x.groupby(["game_id", "gsis_id", "possession_team"]).agg(onfield_plays=("play_id", "size"), onfield_dropbacks=("qb_dropback", "sum")).reset_index().rename(columns={"possession_team": "team"})
        on["position"] = on.gsis_id.map(pos_map)
        on = on[on.position.isin(SKILL)].drop(columns="position")
        on = on[on.team.notna()]

    # --- depth charts (needed for names/positions and, 2018-2024, weekly listings) ---
    dcf = pd.read_csv(os.path.join(P.RRAW, "depth_charts", f"depth_charts_{y}.csv"), low_memory=False)
    weekly_dc = "week" in dcf.columns
    if weekly_dc:
        dc = dcf[dcf.game_type == "REG"].rename(columns={"club_code": "team", "full_name": "dc_name", "position": "dc_pos"})
        dc["team"] = canon_series(dc.team, valid)
        dc = dc[dc.dc_pos.isin(SKILL) & dc.gsis_id.notna()]
        dc["game_id"] = [gid_key.get((w, t), np.nan) for w, t in zip(dc.week, dc.team)]
        dc = dc.dropna(subset=["game_id"]).sort_values("depth_team").drop_duplicates(["game_id", "gsis_id"])[["game_id", "team", "gsis_id", "depth_team", "dc_pos", "dc_name"]]
    else:
        dc = pd.DataFrame(columns=["game_id", "team", "gsis_id", "depth_team", "dc_pos", "dc_name"])
    meta["weekly_depth_chart"] = bool(weekly_dc)

    # --- snap counts ---
    sn = pd.read_csv(os.path.join(P.RAW, f"snap_counts_{y}.csv"), low_memory=False)
    sn = sn[sn.game_type == "REG"].copy()
    sn["team"] = canon_series(sn.team, valid)
    sn["game_id"] = [gid_key.get((w, t), np.nan) for w, t in zip(sn.week, sn.team)]
    snap_cov = sn.dropna(subset=["game_id"])[["game_id", "team"]].drop_duplicates().assign(snap_cov=True)
    sn = sn[sn.offense_snaps > 0].dropna(subset=["game_id"])
    sn["gsis_id"] = sn.pfr_player_id.map(pfr_map)
    nm = pd.concat([st[["team", "name", "gsis_id"]], dc.rename(columns={"dc_name": "name"})[["team", "name", "gsis_id"]]]).dropna()
    nm["k"] = nm.team + "|" + nm.name.map(norm)
    nm = nm.drop_duplicates("k").set_index("k").gsis_id
    fb = (sn.team + "|" + sn.player.map(norm)).map(nm)
    sn["gsis_id"] = sn.gsis_id.fillna(fb)
    # skill filter on the resolved position (snap-count position labels disagree with players.csv for some FB/TE/WR)
    rpos = sn.gsis_id.map(st.drop_duplicates("gsis_id").set_index("gsis_id").position).fillna(sn.gsis_id.map(pos_map)).fillna(sn.position)
    sn = sn[rpos.isin(SKILL)]
    meta["snap_skill_rows"] = int(len(sn)); meta["snap_mapped_by_pfr"] = int(sn.pfr_player_id.map(pfr_map).notna().sum())
    meta["snap_unmapped_skill_rows"] = int(sn.gsis_id.isna().sum())
    sn = sn.dropna(subset=["gsis_id"]).sort_values("offense_snaps", ascending=False).drop_duplicates(["game_id", "gsis_id"])
    snap = sn[["game_id", "team", "gsis_id", "player", "position", "offense_snaps", "offense_pct"]].rename(columns={"player": "snap_name", "position": "snap_pos"})

    # --- injuries ---
    inj = pd.read_csv(os.path.join(P.RAW, f"injuries_{y}.csv"), low_memory=False)
    inj = inj[inj.game_type == "REG"].copy()
    inj["team"] = canon_series(inj.team, valid)
    inj["practice_status"] = inj.practice_status.where(inj.practice_status.astype(str).str.strip().str.len() > 0)
    inj = (inj.sort_values("date_modified") if "date_modified" in inj.columns else inj).drop_duplicates(["week", "gsis_id"], keep="last").rename(columns={"report_status": "inj_report_status", "practice_status": "inj_practice_status", "position": "inj_pos"})
    inj["game_id"] = [gid_key.get((w, t), np.nan) for w, t in zip(inj.week, inj.team)]
    inj_week = inj[["week", "gsis_id", "inj_report_status", "inj_practice_status"]]
    inj_out = inj[(inj.inj_report_status == "Out") & inj.inj_pos.isin(SKILL) & inj.game_id.notna()][["game_id", "team", "gsis_id"]].assign(inj_out_listed=True)

    # --- keys: union of evidence/listing sources ---
    parts = [st[["game_id", "team", "gsis_id"]], snap[["game_id", "team", "gsis_id"]], dc[["game_id", "team", "gsis_id"]], inj_out[["game_id", "team", "gsis_id"]]]
    if on is not None:
        parts.append(on[["game_id", "team", "gsis_id"]])
    keys = pd.concat(parts, ignore_index=True).drop_duplicates(["game_id", "gsis_id"])
    st = st.assign(has_stats=True)
    T = keys.merge(st.drop(columns=["team", "week"]), on=["game_id", "gsis_id"], how="left")
    T = T.merge(snap.drop(columns="team"), on=["game_id", "gsis_id"], how="left")
    T = T.merge(dc.drop(columns="team"), on=["game_id", "gsis_id"], how="left")
    T = T.merge(inj_out.drop(columns="team"), on=["game_id", "gsis_id"], how="left")
    if on is not None:
        T = T.merge(on.drop(columns="team"), on=["game_id", "gsis_id"], how="left")
    else:
        T["onfield_plays"] = np.nan; T["onfield_dropbacks"] = np.nan
    T = T.merge(gteams[["game_id", "team", "week", "opp", "home", "gameday", "gametime"]], on=["game_id", "team"], how="left")
    T["season"] = y
    T = T.merge(inj_week, on=["week", "gsis_id"], how="left")
    T["inj_out_listed"] = T.inj_out_listed.fillna(False).astype(bool)
    T["dc_listed"] = T.depth_team.notna()
    # position/name resolution: stats > players.csv > snap > depth chart
    T["position"] = T.position.fillna(T.gsis_id.map(pos_map)).fillna(T.snap_pos).fillna(T.dc_pos)
    T = T[T.position.isin(SKILL)].copy()
    T["name"] = T.name.fillna(T.snap_name).fillna(T.dc_name)
    # coverage flags and explicit zeros only where coverage makes absence informative
    T = T.merge(part_cov, on=["game_id", "team"], how="left").merge(snap_cov, on=["game_id", "team"], how="left")
    T["part_cov"] = T.part_cov.fillna(False).astype(bool); T["snap_cov"] = T.snap_cov.fillna(False).astype(bool)
    for c in ("onfield_plays", "onfield_dropbacks"):
        T.loc[T.part_cov & T[c].isna(), c] = 0
    for c in ("offense_snaps", "offense_pct"):
        T.loc[T.snap_cov & T[c].isna(), c] = 0
    has_stats = T.has_stats.fillna(False).astype(bool)
    played = (T.onfield_plays.fillna(0) > 0) | (T.offense_snaps.fillna(0) > 0)
    listed = T.inj_out_listed | T.dc_listed
    informative = T.part_cov | T.snap_cov
    T["status"] = np.select([has_stats, ~has_stats & played, ~has_stats & ~played & listed & informative], ["played_with_stats", "played_zero_stats", "did_not_play"], "unknown")
    T["dnp_evidence"] = np.where(T.status == "did_not_play", np.where(T.inj_out_listed, "injury_out", "depth_chart"), "")
    zf = T.status == "played_zero_stats"
    for c in STATC:
        T.loc[zf, c] = 0.0
    T["participation_source"] = np.select([T.part_cov, T.snap_cov], ["participation", "snap_counts"], "none")
    T = T.merge(vol, on=["game_id", "team"], how="left", suffixes=("", "_v")).merge(pbp_t, on=["game_id", "gsis_id"], how="left", suffixes=("", "_p"))
    T["overtime"] = T.overtime.fillna(0).astype(int)
    T["pbp_targets"] = T.pbp_targets.fillna(0); T["pbp_receptions"] = T.pbp_receptions.fillna(0)
    # pbp receivers (skill) not present in the table
    rec_all = pbp_t.merge(p.dropna(subset=["posteam"])[["game_id", "posteam"]].drop_duplicates().rename(columns={"posteam": "team"}), on="game_id")
    meta["pbp_receivers"] = int(len(pbp_t))
    miss = pbp_t.merge(T[["game_id", "gsis_id"]], on=["game_id", "gsis_id"], how="left", indicator=True)
    miss = miss[miss._merge == "left_only"].merge(players[["gsis_id", "position"]].drop_duplicates("gsis_id"), on="gsis_id", how="left")
    meta["pbp_receivers_missing_from_table_skill"] = int(miss.position.isin(SKILL).sum())
    meta["pbp_receivers_missing_from_table_other_pos"] = int((~miss.position.isin(SKILL)).sum())
    cols = ["season", "week", "game_id", "gameday", "gametime", "team", "opp", "home", "gsis_id", "name", "position", "status", "dnp_evidence"] + STATC + \
           ["onfield_plays", "onfield_dropbacks", "offense_snaps", "offense_pct", "participation_source", "part_cov", "snap_cov",
            "inj_report_status", "inj_practice_status", "inj_out_listed", "dc_listed", "depth_team",
            "team_plays", "team_dropbacks", "team_pass_att", "team_rush_att", "overtime", "pbp_targets", "pbp_receptions"]
    T = T[cols].sort_values(["week", "team", "gsis_id"]).reset_index(drop=True)
    return (T, meta) if return_meta else T


def build_all(seasons=None, verbose=True):
    seasons = seasons or P.SEASONS
    players = _players()
    out, metas = [], []
    for y in seasons:
        T, m = build_season(y, players, return_meta=True)
        out.append(T); metas.append(m)
        if verbose:
            print(y, len(T), T.status.value_counts().to_dict(), flush=True)
    return pd.concat(out, ignore_index=True), metas


def write(A, path=None):
    path = path or P.PLAYER_GAMES
    os.makedirs(os.path.dirname(path), exist_ok=True)
    A.to_parquet(path, index=False)
    return path


def load(path=None):
    return pd.read_parquet(path or P.PLAYER_GAMES)
