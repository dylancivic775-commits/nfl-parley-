"""nflbet research dashboard.   Run:  streamlit run dashboard/app.py

Read-only views of the SQLite store and backtest reports, plus a parlay checker. It never places bets.
Demo data is shown only when explicitly selected and is bannered everywhere.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nflbet import odds as O  # noqa: E402
from nflbet.config import load_config  # noqa: E402
from nflbet.decision import parlays  # noqa: E402
from nflbet.storage import Store  # noqa: E402

SERIES = {"model": "#2a78d6", "market": "#eb6834", "stack": "#1baf7a"}   # validated categorical slots 1-3
REF = "#9a9a94"

st.set_page_config(page_title="NFL Betting Research", layout="wide")
cfg = load_config()
store = Store(cfg["general"]["db_path"])
reports = Path(cfg["general"]["reports_dir"]) / "backtest"


def load_json(name):
    p = reports / name
    return json.loads(p.read_text()) if p.exists() else None


game_bt, prop_bt, artifact = load_json("game_backtest.json"), load_json("prop_backtest.json"), load_json("model_artifact.json")

st.title("NFL betting research")
st.caption("Paper trading only. Nothing here is a guarantee or an instruction to bet. "
           "“No bet” is a normal, correct output.")

with st.sidebar:
    st.header("Data")
    show_demo = st.toggle("Show DEMO data", value=False,
                          help="Synthetic prices for exercising the pipeline. Never a real market.")
    if artifact:
        st.write(f"**Model** `{artifact['model_version']}`")
        st.write(f"Trained through season {artifact['trained_through_season']}")
        thr = artifact.get("selected_threshold")
        st.write("Game-market threshold: " + (f"{thr:.0%}" if thr is not None else "**none - no validated edge**"))
    else:
        st.warning("No backtest artifact. Run `python -m nflbet.cli backtest-games`.")
    if prop_bt:
        st.write("Prop markets passing predictive check: " + (", ".join(prop_bt["supported_markets"]) or "none"))
        st.caption("Passing means the distribution beats a naive baseline - not that it beats sportsbook prices.")

if show_demo:
    st.error("DEMO DATA IS VISIBLE - synthetic prices, not a market. Any 'edge' shown against them is meaningless.")

demo_clause = "" if show_demo else "AND is_demo = 0"
tab_slate, tab_parlay, tab_ledger, tab_bt, tab_data = st.tabs(
    ["Slate", "Parlay checker", "Paper ledger", "Backtest & calibration", "Data & provenance"])

# --------------------------------------------------------------------------- slate --
with tab_slate:
    runs = store.df(f"SELECT run_id, MAX(created_at) AS created_at, MAX(is_demo) AS demo FROM recommendations "
                    f"WHERE 1=1 {demo_clause} GROUP BY run_id ORDER BY created_at DESC")
    if runs.empty:
        st.info("No evaluated slate yet. Ingest odds (`ingest-odds --api` or `--csv`) and run `slate`.")
    else:
        run = st.selectbox("Run", runs["run_id"], format_func=lambda r: f"{r}  ({runs.set_index('run_id').loc[r, 'created_at']})"
                           + ("  DEMO" if runs.set_index('run_id').loc[r, 'demo'] else ""))
        recs = store.df("SELECT * FROM recommendations WHERE run_id = ?", (run,))
        if recs["is_demo"].any():
            st.error("DEMO run: synthetic prices.")
        recs["label"] = recs["factors"].map(lambda f: json.loads(f or "{}").get("label", ""))
        recs["why"] = recs["reasons"].map(lambda r: "; ".join(json.loads(r or "[]")))
        c1, c2, c3 = st.columns(3)
        status = c1.multiselect("Status", ["eligible", "watchlist", "pass"], ["eligible", "watchlist"])
        markets = c2.multiselect("Market", sorted(recs["market"].unique()), sorted(recs["market"].unique()))
        games = c3.multiselect("Game", sorted(recs["matchup"].unique()))
        v = recs[recs["status"].isin(status) & recs["market"].isin(markets)]
        if games:
            v = v[v["matchup"].isin(games)]
        k1, k2, k3 = st.columns(3)
        k1.metric("Eligible", int((recs["status"] == "eligible").sum()))
        k2.metric("Watchlist", int((recs["status"] == "watchlist").sum()))
        k3.metric("Pass", int((recs["status"] == "pass").sum()))
        if (recs["status"] == "eligible").sum() == 0:
            st.success("No eligible bets in this run. That is the system working as intended when evidence is insufficient.")
        cols = ["id", "status", "label", "matchup", "commence_time", "book", "price_american", "price_ingested_at",
                "final_prob", "prob_sd", "market_prob", "model_prob", "ev", "conservative_ev", "fair_american",
                "min_american", "stake", "why"]
        st.dataframe(v[cols], hide_index=True, width="stretch", column_config={
            "final_prob": st.column_config.NumberColumn("P (final)", format="%.3f"),
            "prob_sd": st.column_config.NumberColumn("± sd", format="%.3f"),
            "market_prob": st.column_config.NumberColumn("market no-vig", format="%.3f"),
            "model_prob": st.column_config.NumberColumn("model", format="%.3f"),
            "ev": st.column_config.NumberColumn("EV/unit", format="%.3f"),
            "conservative_ev": st.column_config.NumberColumn("cons. EV", format="%.3f"),
            "fair_american": st.column_config.NumberColumn("fair", format="%+.0f"),
            "min_american": st.column_config.NumberColumn("min price", format="%+.0f"),
            "price_american": st.column_config.NumberColumn("FD price", format="%+.0f"),
            "price_ingested_at": "price seen at (UTC)"})
        pick = st.selectbox("Details for", v["id"], format_func=lambda i: v.set_index("id").loc[i, "label"]) if len(v) else None
        if pick is not None:
            r = v.set_index("id").loc[pick]
            f = json.loads(r["factors"] or "{}")
            a, b = st.columns(2)
            a.markdown("**Supporting factors**\n" + "\n".join(f"- {x}" for x in f.get("factors", [])))
            b.markdown("**Material risks**\n" + "\n".join(f"- {x}" for x in f.get("risks", [])))
            if f.get("scenarios"):
                st.markdown("**Injury/role scenarios** (P win | no push): " +
                            ", ".join(f"{k} {val:.1%}" for k, val in f["scenarios"].items()))
            st.markdown("**Why not eligible / pass reasons**\n" + "\n".join(f"- {x}" for x in json.loads(r["reasons"] or "[]")))

# -------------------------------------------------------------------------- parlay --
with tab_parlay:
    st.markdown("Straight bets are the default. Parlays: 2-3 legs from **different games**, priced against the "
                "sportsbook's **actual parlay quote**. Same-game parlays are disabled (no validated joint model).")
    latest = store.df(f"SELECT * FROM recommendations WHERE status != 'pass' {demo_clause} ORDER BY id DESC LIMIT 300")
    if latest.empty:
        st.info("No watchlist/eligible legs available.")
    else:
        latest["label"] = latest["factors"].map(lambda f: json.loads(f or "{}").get("label", ""))
        ids = st.multiselect("Legs", latest["id"], format_func=lambda i: f"#{i} {latest.set_index('id').loc[i, 'label']} "
                             f"({latest.set_index('id').loc[i, 'matchup']})", max_selections=3)
        quote = st.number_input("FanDuel parlay quote (American, from the bet slip). 0 = none", value=0, step=5)
        if len(ids) >= 2:
            legs = latest.set_index("id").loc[ids].reset_index()
            legs_d = [{"game_id": x.game_id, "final_prob": x.final_prob, "model_push": x.model_push, "status": x.status,
                       "label": x.label, "reasons": x.reasons, "market": x.market} for x in legs.itertuples()]
            open_games = set(store.df("SELECT game_id FROM paper_bets WHERE status='open'")["game_id"].dropna())
            res = parlays.evaluate(legs_d, cfg, quote if abs(quote) >= 100 else None, open_games)
            (st.success if res.status == "supported" else st.warning)(f"Status: {res.status}")
            if res.joint_prob is not None:
                st.write(f"Joint probability {res.joint_prob:.1%}; fair price {res.fair_american:+.0f}")
            if res.ev is not None:
                st.write(f"EV at quoted {res.quote_american:+.0f}: **{res.ev:+.1%}** per unit")
            for x in res.reasons + [f"assumption: {a}" for a in res.assumptions]:
                st.write("- " + x)
            if res.overlapping_games:
                st.warning(f"Overlaps open paper bets on: {', '.join(res.overlapping_games)} (counts toward per-game caps)")

# -------------------------------------------------------------------------- ledger --
with tab_ledger:
    bets = store.df(f"SELECT * FROM paper_bets WHERE 1=1 {demo_clause} ORDER BY created_at")
    if bets.empty:
        st.info("Paper ledger is empty.")
    else:
        bets["type"] = bets["notes"].fillna("").map(lambda n: "shadow (watchlist)" if n.startswith("shadow") else "paper")
        kind = st.radio("Show", ["paper", "shadow (watchlist)"], horizontal=True)
        b = bets[bets["type"] == kind]
        s = b[b["status"] == "settled"]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Open", int((b["status"] == "open").sum()))
        c2.metric("Settled", len(s))
        c3.metric("Net units", f"{s['profit'].sum():+.2f}" if len(s) else "-")
        c4.metric("ROI", f"{s['profit'].sum() / s['stake'].sum():+.1%}" if len(s) else "-")
        if len(s) and len(s) < 200:
            st.caption(f"{len(s)} settled bets is far too few to distinguish skill from luck.")
        if len(s):
            s = s.assign(cum=s["profit"].cumsum(), n=range(1, len(s) + 1))
            st.altair_chart(alt.Chart(s).mark_line(strokeWidth=2, color=SERIES["model"]).encode(
                x=alt.X("n:Q", title="settled bet #"), y=alt.Y("cum:Q", title="cumulative units"),
                tooltip=["description", "result", alt.Tooltip("profit:Q", format="+.2f"), alt.Tooltip("cum:Q", format="+.2f")]
            ).properties(height=260), width="stretch")
            clv = s.dropna(subset=["closing_price_american"])
            if len(clv):
                clv = clv.assign(clv=clv.apply(lambda r: O.american_to_decimal(r.price_american) /
                                               O.american_to_decimal(r.closing_price_american) - 1, axis=1))
                st.write(f"Closing-line value (price-based, {len(clv)} bets with a timestamped close): "
                         f"mean {clv['clv'].mean():+.2%}")
            else:
                st.caption("CLV: no timestamped closing snapshots yet (ingest odds within 30 min of kickoff).")
        from nflbet import paper as _paper
        st.markdown("**By market / side / line size** (early warning only; never makes a bet eligible)")
        st.dataframe(_paper.paper_breakdown(store), hide_index=True, width="stretch")
        st.dataframe(b[["id", "created_at", "description", "book", "price_american", "stake", "final_prob", "ev",
                        "status", "result", "profit", "closing_price_american", "notes"]], hide_index=True,
                     width="stretch")

# ------------------------------------------------------------------------ backtest --
with tab_bt:
    if not game_bt:
        st.info("Run `python -m nflbet.cli backtest-games` to populate this view.")
    else:
        st.markdown(f"**Price basis:** {game_bt['price_basis']}.  \n**CLV:** {game_bt['clv']}.")
        if game_bt["selected_threshold"] is None:
            st.warning("No EV threshold survived validation. Game-market recommendations are disabled.")
        period = st.radio("Period", [p for p in ("validation", "test", "forward") if p in game_bt], horizontal=True)
        sec = game_bt[period]
        rows = []
        for mk, v in sec["probability_scores"].items():
            rows.append({"market": mk, "n": v["n"], "market LL": v["market"]["log_loss"], "model LL": v["model"]["log_loss"],
                         "stack LL": v["stack"]["log_loss"], "stack - market": v["stack_minus_market_logloss"]["mean"],
                         "CI lo": v["stack_minus_market_logloss"]["lo"], "CI hi": v["stack_minus_market_logloss"]["hi"]})
        st.markdown("**Probability quality** (log loss; lower is better)")
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.markdown("**Simulated betting at the close** (flat 1 unit)")
        bt_rows = []
        for name, key in (("stack (market+model)", "bets_stack"), ("raw model", "bets_raw_model"), ("market only", "bets_market_baseline")):
            x = sec[key]
            bt_rows.append({"strategy": name, "bets": x.get("bets"), "units": x.get("net_units"), "ROI": x.get("roi"),
                            "ROI 95% lo": x.get("roi_lo"), "ROI 95% hi": x.get("roi_hi"), "P(ROI<=0)": x.get("p_roi_le_0"),
                            "max drawdown": x.get("max_drawdown"), "longest losing streak": x.get("longest_losing_streak")})
        st.dataframe(pd.DataFrame(bt_rows), hide_index=True, width="stretch")
        for col, rows_ in (sec.get("breakdown_stack") or {}).items():
            with st.expander(f"Stack bets by {col.replace('_', ' ')}"):
                st.dataframe(pd.DataFrame(rows_), hide_index=True, width="stretch")
        st.markdown("**Calibration** (all markets pooled, side A; diagonal = perfect)")
        cal = []
        for name, tbl in sec["calibration"].items():
            for r in tbl:
                cal.append({"source": name, **r})
        cal = pd.DataFrame(cal)
        if not cal.empty:
            diag = alt.Chart(pd.DataFrame({"x": [0, 1], "y": [0, 1]})).mark_line(color=REF, strokeDash=[4, 4], strokeWidth=1).encode(x="x", y="y")
            lines = alt.Chart(cal).mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=64, filled=True)).encode(
                x=alt.X("mean_pred:Q", title="predicted probability", scale=alt.Scale(domain=[0, 1])),
                y=alt.Y("obs_rate:Q", title="observed frequency", scale=alt.Scale(domain=[0, 1])),
                color=alt.Color("source:N", scale=alt.Scale(domain=list(SERIES), range=list(SERIES.values())),
                                legend=alt.Legend(title=None, orient="top")),
                tooltip=["source", "bin", "n", alt.Tooltip("mean_pred:Q", format=".3f"), alt.Tooltip("obs_rate:Q", format=".3f")])
            st.altair_chart((diag + lines).properties(height=340), width="stretch")
            with st.expander("Calibration table"):
                st.dataframe(cal, hide_index=True)
        st.markdown("**Threshold selection on validation seasons**")
        st.dataframe(pd.DataFrame(game_bt["threshold_selection_validation"]), hide_index=True, width="stretch")
    if prop_bt:
        st.divider()
        st.markdown(f"### Player props - {prop_bt['type']}")
        st.caption(prop_bt["line_basis"])
        p = st.radio("Prop period", [x for x in ("development", "test", "forward") if prop_bt.get(x)], horizontal=True)
        rows = [{"market": mk, "n": v["n"], "over rate": v["over_rate"], "mean P(over)": v["mean_p_over"],
                 "model LL": v["model"]["log_loss"], "naive LL": v["naive_hit_rate"]["log_loss"],
                 "diff": v["model_minus_naive_logloss"]["mean"], "CI hi": v["model_minus_naive_logloss"]["hi"],
                 "ECE": v["model"]["ece"], "50% cov": v["coverage_50"], "80% cov": v["coverage_80"]}
                for mk, v in prop_bt[p].items()]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

# ---------------------------------------------------------------------------- data --
with tab_data:
    log = store.df("SELECT source, location, ingested_at, rows, is_demo, notes FROM ingestion_log ORDER BY id DESC LIMIT 200")
    if log.empty:
        st.info("Nothing ingested yet.")
    else:
        st.markdown("**Ingestion log** (provenance of every fetch/import)")
        st.dataframe(log, hide_index=True, width="stretch")
    snap = store.df(f"SELECT source, book, market, is_demo, COUNT(*) AS rows, MAX(ingested_at) AS latest "
                    f"FROM odds_snapshots WHERE 1=1 {demo_clause} GROUP BY 1,2,3,4 ORDER BY latest DESC")
    if not snap.empty:
        now = pd.Timestamp.now(tz="UTC")
        snap["age_min"] = (now - pd.to_datetime(snap["latest"], utc=True)).dt.total_seconds() / 60
        snap["fresh"] = snap["age_min"] <= cfg["data"]["odds_max_age_minutes"]
        st.markdown(f"**Odds freshness** (stale after {cfg['data']['odds_max_age_minutes']} min)")
        st.dataframe(snap, hide_index=True, width="stretch")
    st.markdown("Known data limitations are listed in `docs/DATA.md`.")
