"""One-off game report (LAC @ BAL, 2026-11-16): price gaps, research card, opinion picks.
Usage: python scripts/mnf_report.py LEDGER.sqlite [--api] [--record]   (--api: 2 MoneyLine credits, only inside a gateway session; otherwise raises)
"""
import sys, json, gzip, urllib.request, numpy as np, pandas as pd
sys.path.insert(0, "/home/user/nfl-parley-")
from nflbet.config import load_config
from nflbet.storage import Store
from nflbet.decision.engine import latest_offers, norm_name
from nflbet.decision import market_gap as MG
from nflbet.data import history as H
from nflbet.data.nflverse import load_games, load_player_stats
from nflbet.teams import ABBR_TO_FULL
from nflbet import odds as O
EV = "nfl-odds-35e3bdff558b5d1506251e814986f164"; HOME, AWAY = "BAL", "LAC"
API = "--api" in sys.argv; REC = "--record" in sys.argv
cfg = load_config(); st = Store(sys.argv[1]); now = pd.Timestamp.now(tz="UTC")
if API:   # one-off game: charged to this game's per-game budget; the gateway still refuses on any limit
    from nflbet.budget import gateway as _GW
    _SESSION = _GW.Gateway().session("LAC-BAL-MNF"); _SESSION.__enter__()


def get(path):
    """Gated MoneyLine call: needs an active gateway session (scripts/moneyline_gateway.py); raises otherwise."""
    from nflbet.data.moneyline import MoneyLine
    api = MoneyLine()
    body = api._get(path, 1)
    return body, api.remaining
snaps = st.snapshots(); snaps = snaps[(snaps.event_id == EV) & (snaps.is_demo == 0)]
off = latest_offers(snaps, now)
seen = pd.to_datetime(off.ingested_at, utc=True).max() if len(off) else None
print(f"LAC @ BAL Mon 8:15 PM ET | prices seen {seen.tz_convert('America/New_York').strftime('%-I:%M %p ET') if seen is not None else 'n/a'}")
# 1) price gaps
fl = MG.find(off, cfg, now)
print("\n1) PRICE-GAP BETS")
lines = MG.alert_lines(fl, now, cfg["market_gap"]["min_edge_pp"], cfg["market_gap"]["fees"])
print("\n".join(lines) if lines else "none (no app price 2+ pts over fair)")
if REC: MG.record(st, fl, now)
# 2) research card
print("\n2) RESEARCH CARD")
if API:
    for tid, ab in (("nfl-los-angeles-chargers", "LAC"), ("nfl-baltimore-ravens", "BAL")):
        d, rem = get(f"/teams/{tid}/injuries")
        ps = [p for p in d["data"]["players"] if p["status"] in ("Out", "Doubtful", "Questionable", "IR", "Unknown", "Day-to-Day")] if isinstance(d["data"], dict) else []
        recent = [p for p in ps if pd.Timestamp(p["lastChangedAt"]) >= now - pd.Timedelta(days=10)]
        print(f"{ab} injuries (MoneyLine, updated every 30 min): " + ("; ".join(f"{p['name']} {p['position']} {p['status']}" for p in recent[:10]) or "none new"))
    print(f"   (credits left {rem})")
g = load_games("data/raw/games.csv")
stx = load_player_stats(["data/raw/stats_player_week_2026.csv"], g)
sn = pd.read_csv("data/raw/snap_counts_2026.csv", low_memory=False); sn["nm"] = sn.player.map(norm_name)
for team in (AWAY, HOME):
    t = stx[stx.team == team].sort_values("week")
    wk = sorted(t.week.unique())[-4:]
    t4 = t[t.week.isin(wk)]
    use = t4.groupby(["player_display_name", "position"]).agg(tg=("targets", "sum"), car=("carries", "sum"), att=("attempts", "sum")).reset_index()
    use["u"] = use.tg + use.car + use.att / 3
    main = use.sort_values("u", ascending=False).head(6)
    print(f"{team} last 4 (wk {wk[0]}-{wk[-1]}): tgt / car / snap%")
    for p in main.itertuples():
        r = t4[t4.player_display_name == p.player_display_name].set_index("week")
        s = sn[(sn.nm == norm_name(p.player_display_name)) & (sn.team == team) & sn.week.isin(wk)].set_index("week")
        tg = "/".join(str(int(r.targets.get(w, 0))) for w in wk); ca = "/".join(str(int(r.carries.get(w, 0))) for w in wk)
        sp = "/".join(f"{int(round(s.offense_pct.get(w, 0)*100))}" if w in s.index else "-" for w in wk)
        print(f"   {p.player_display_name:<20} {p.position:<2} tgt {tg:<12} car {ca:<12} snap {sp}")
# line movement since open
if API:
    d, rem = get(f"/events/{EV}/odds-history?limit=2000")
    R = H.rows_from_payload(d); R["fair_prob"] = R.fair_odds.map(H.fair_prob)
    R = R[R.alternate == 0].sort_values("snapshot_ts")
    def mv(mk, outcome, player=""):
        x = R[(R.market == mk) & (R.outcome == outcome) & (R.player == player)].dropna(subset=["fair_prob"])
        if x.empty: return None
        return x.iloc[0], x.iloc[-1]
    print("Line movement (consensus, open -> now):")
    for mk, oc in (("spread", ABBR_TO_FULL["BAL"]), ("total", "Over"), ("moneyline", ABBR_TO_FULL["BAL"])):
        m = mv(mk, oc)
        if m: print(f"   {mk:<9} BAL/Over {m[0].point if mk!='moneyline' else ''} {m[0].fair_prob:.0%} -> {m[1].point if mk!='moneyline' else ''} {m[1].fair_prob:.0%}")
    MOVE = R
else:
    MOVE = None
roles = [x for x in (pd.read_sql("select reasons from recommendations where event_id=?", st.conn, params=(EV,))["reasons"]) if "ROLE" in (x or "")]
rc = sorted({r for x in roles for r in json.loads(x) if "ROLE" in r})
print("Role changes flagged by the bot:", "; ".join(rc[:5]) if rc else "none")
# 3) opinion picks
print("\n3) OPINION PICKS (opinion, no proven edge)")
run = pd.read_sql("select * from recommendations where event_id=? order by created_at", st.conn, params=(EV,))
if run.empty: print("no evaluated lines yet"); sys.exit()
run = run[run.run_id == run.run_id.iloc[-1]]
ok = run.dropna(subset=["model_prob", "market_prob"])
ok = ok[(ok.model_prob - ok.market_prob).abs() <= 0.12]
ok = ok[~ok.reasons.fillna("").str.contains("STALE|STARTED|INJURY|ROLE|DATA")]
ok = ok[ok.model_prob > ok.market_prob]
picks = []
for r in ok.sort_values("model_prob", ascending=False).itertuples():
    agree = None
    if MOVE is not None:
        oc = r.selection.title() if (r.market.startswith("player_") or r.market == "total") else ABBR_TO_FULL.get(HOME if r.selection == "home" else AWAY)
        x = MOVE[(MOVE.market == r.market) & (MOVE.outcome == oc) & (MOVE.player.map(norm_name) == norm_name(r.player or ""))].dropna(subset=["fair_prob"])
        if r.market != "moneyline": x = x[(x.point - r.point).abs() < 1e-9]
        if len(x) >= 2: agree = x.iloc[-1].fair_prob - x.iloc[0].fair_prob > 0.005
    if agree:
        picks.append(r)
    if len(picks) == 3: break
for r in picks:
    final = 0.5 * r.model_prob + 0.5 * r.market_prob
    take = O.decimal_to_american(O.min_acceptable_decimal(final, 0.0, 0.02))
    lab = json.loads(r.factors)["label"]
    print(f"OPINION: {lab} @ FanDuel {r.price_american:+.0f} | take it at {take:+.0f} or better | model {r.model_prob:.0%} vs market {r.market_prob:.0%}, moved our way since open | opinion, no proven edge")
    if REC:
        leg = {"game_id": r.game_id, "event_id": EV, "market": r.market, "selection": r.selection, "player": r.player, "point": r.point,
               "price_american": r.price_american, "label": lab, "final_prob": final, "model_push": 0.0}
        st.insert("paper_bets", {"created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "model_version": "opinion-v1", "kind": "single",
                                 "game_id": r.game_id, "commence_time": r.commence_time, "description": f"{lab} (LAC @ BAL) opinion",
                                 "legs": json.dumps([leg]), "book": "fanduel", "price_american": r.price_american, "stake": 1.0,
                                 "final_prob": final, "ev": final * O.american_to_decimal(r.price_american) - 1, "notes": "strategy:opinion"})
if not picks: print("none: no model lean inside the 12-pt gate that the market also moved toward")
