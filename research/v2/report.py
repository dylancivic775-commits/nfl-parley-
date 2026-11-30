"""Daily game report generator: markdown sections A-H.  Research only; every section says something even when empty.

A overview (lines, injuries, weather flags)  B football analysis (measured facts only; qualitative items labelled)
C projections (median and 10-90% interval)   D ranked candidate table (rankings A-F)
E high-probability section                   F matchup section
G risks and limitations                      H final decision (best research candidate, explicit production status)"""
import math
import pandas as pd

try:
    from . import ranking as R, market as M
except ImportError:
    import ranking as R, market as M

LABEL = "research only; opinion, no proven edge; no bet is recommended or validated"


def f(x, nd=3, pct=False):
    if x is None or (isinstance(x, float) and math.isnan(x)): return "n/a"
    return f"{x * 100:.1f}%" if pct else f"{x:.{nd}f}"


def fo(o): return f"{int(o):+d}"


def table(df, cols, heads=None):
    heads = heads or cols
    out = ["| " + " | ".join(heads) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        out.append("| " + " | ".join(str(r[c]) for c in cols) + " |")
    return "\n".join(out)


def fmt_rows(d):
    x = pd.DataFrame({
        "player": d.player, "selection": d.market.str.replace("_", " ") + " " + d.selection, "odds": d.odds.map(fo), "p_compound": d.p_model.map(lambda v: f(v, pct=True)), "p_champ": d.p_champion.map(lambda v: f(v, pct=True)), "p_cons": d.p_conservative.map(lambda v: f(v, pct=True)), "break-even": d.breakeven.map(lambda v: f(v, pct=True)),
        "market fair (range)": [f"{f(a, pct=True)}-{f(b, pct=True)}" for a, b in zip(d.fair_lo, d.fair_hi)], "EV": d.ev.map(lambda v: f(v, pct=True)),
        "cons EV": d.ev_cons.map(lambda v: f(v, pct=True)), "boost EV": d.boost_ev.map(lambda v: f(v, pct=True)), "CV": d.opp_cv.map(lambda v: f(v, 2)),
        "snap L3": d.snap_last3.map(lambda v: f(v, 2)), "matchup": d.matchup_label, "grade": d.grade, "class": d.classification, "tier": d.tier})
    return x


SHOW = ["player", "selection", "odds", "p_compound", "p_champ", "p_cons", "break-even", "market fair (range)", "EV", "cons EV", "boost EV", "CV", "snap L3", "matchup", "grade", "class", "tier"]


def block(title, d, note="", n=5):
    s = [f"### {title}", ""]
    if note: s += [note, ""]
    if d is None or len(d) == 0:
        s += ["_No rows qualify under the stated rule (this is a valid result, not an error)._", ""]
    else:
        s += [table(fmt_rows(d), SHOW), ""]
        if len(d) < n: s += [f"_Only {len(d)} of the requested {n} rows qualify under the stated rule; fewer rows is reported rather than padding the list._", ""]
    return s


def render(df, proj, meta, wl, prefs=None):
    away, home = meta["away"], meta["home"]
    L = [f"# {away} @ {home} ({meta['game_id']}): V2 daily research report", "",
         f"**Status:** {LABEL}. Paper analysis only. Same-game parlays stay disabled. Production status: **not qualified** (section H). "
         f"Data cutoff: {meta['data_cutoff']}. Model: {meta['model_version']}. Prices: owner-supplied ({meta['lines_file']}); no odds were pulled.", ""]
    # --- A
    L += ["## A. Game overview", "", f"- Kickoff (UTC): {meta['kickoff_utc']}; venue: {meta.get('venue') or 'n/a'}; roof/surface: {meta.get('roof') or 'n/a'} / {meta.get('surface') or 'n/a'}.",
          f"- Weather: **{meta['weather']}** (flag: not verified; no forecast is assumed).",
          f"- Availability / injuries: " + (", ".join(f"{k}: {v}" for k, v in meta["injuries"].items()) if meta["injuries"] else "no status was supplied for the priced players (**unverified**; check final inactives before kickoff)."), ""]
    gm = df[df.position == "GAME"]
    L += ["**Game markets (owner-supplied FanDuel prices; model probabilities come from the earlier analog model and were not re-run).**", ""]
    if len(gm):
        x = pd.DataFrame({"market": gm.market, "selection": gm.selection, "team": gm.team, "odds": gm.odds.map(fo), "break-even": gm.breakeven.map(lambda v: f(v, pct=True)),
                          "fair (range)": [f"{f(a, pct=True)}-{f(b, pct=True)}" for a, b in zip(gm.fair_lo, gm.fair_hi)], "p_model (analog)": gm.p_model.map(lambda v: f(v, pct=True)),
                          "EV": gm.ev.map(lambda v: f(v, pct=True)), "class": gm.classification})
        L += [table(x, list(x.columns)), "", "Game-line classification is **insufficient information** by rule: V2 has no game-line model, the analog model has no record of beating the market on main lines, and no calibration margin or champion comparison exists for it. Gaps of 1.5-4 points are within that model's known error.", ""]
    else:
        L += ["_No game-market prices were supplied: game markets are insufficient information._", ""]
    # --- B
    L += ["## B. Football analysis (measured facts only)", "", "Measured from 2026 play-by-play/box-score rows before kickoff:", ""]
    for t, fct in meta["facts"].items():
        bad, tot, frac = meta["contam"][t]
        L.append(f"- {t}: {fct['games']} prior games; mean pass attempts {fct['att']:.1f}, carries {fct['car']:.1f}, targets {fct['tgts']:.1f}. Announced starter threw <60% of team attempts in {bad} of {tot} prior games" + (" (**team volume contaminated by backup-QB games**)." if frac >= 0.25 else "."))
    L += ["", "Prior-only opponent-allowed ratios (team-level, shrunk 4 games to league; >1 = concedes more than average):", ""]
    for k, v in meta["allowed"].items(): L.append(f"- {k.replace('_def_', ' defence, ')}: {v:.2f}")
    L += ["", "Qualitative items (labelled; not measured here, not used in any probability): scheme, coverage and pressure matchups, film, individual cornerback assignments, and weather effects are **not accessed or tested** in this report. Stage 3 found opponent-allowed adjustments only helped in the 2025 season and not in 2026, so matchup labels are context, not probability inputs.", ""]
    # --- C
    L += ["## C. Projections (medians and 10-90% intervals; opportunity x efficiency simulation)", ""]
    if len(proj):
        p = pd.DataFrame({"player": proj.player, "team": proj.team, "market": proj.market, "prior games": proj.games, "season mean": proj.season_mean.map(lambda v: f(v, 1)),
                          "median": proj["median"].map(lambda v: f(v, 1)), "10-90%": [f"{a:.0f}-{b:.0f}" for a, b in zip(proj.p10, proj.p90)],
                          "opp mean": proj.mu_opp.map(lambda v: f(v, 1)), "share": proj.share.map(lambda v: f(v, 3)),
                          "note": ["team volume contaminated: do not rely" if c else "" for c in proj.contaminated]})
        L += [table(p, list(p.columns)), ""]
    else:
        L += ["_No player projections could be produced (no priced player had a supported market)._", ""]
    # --- D
    L += ["## D. Ranked candidates", "", "Separate metrics, no combined score. Rules (fixed a priori, not tuned on outcomes):", ""]
    L += [f"- **{k.replace('_', ' ')}**: {v}" for k, v in R.RULES.items()] + ["",
          "p_cons = p_model minus a per-market calibration margin from `results/workload.json` (pooled 2025-26 decile bin; see ranking.py). Market fair is a range: two-sided no-vig (proportional..power) or, for one-sided ladders, an assumed 4.5-8% overround. The compound engine and the production champion are shown as PEER models (no improvement over the champion is demonstrated); `models disagree` = |difference| > 0.08; tier 'strongest' = both models clear break-even after their own calibration margins. Grade B/C/D = forecast evidence vs the season baseline (2026 holdout / exploratory pooled), not profitability.", ""]
    shown = df
    if prefs:
        shown = R.apply_preferences(df, **prefs); L += [f"_User-preference filter applied to presentation only ({prefs}); probabilities and classifications are unchanged. {len(shown)} of {len(df)} rows shown in the rankings._", ""]
    cnt = df.classification.value_counts()
    L += ["Classification counts (all lines, before any presentation filter): " + "; ".join(f"{k}: {v}" for k, v in cnt.items()), ""]
    L += block("Ranking A: highest probability (one row per player-market)", R.rank_A(shown), "High probability is not value: see section E.")
    L += block("Ranking B: best conservative value (conservative EV >= 0 only)", R.rank_B(shown))
    L += block("Ranking C: most reliable", R.rank_C(shown), "Sort key: evidence grade (A first), then champion agreement (rounded to 0.02), then workload CV. Stability (CV, snap share), evidence and agreement are shown as separate columns.")
    L += block("Ranking D: matchup (favorable prior-only opponent-allowed ratio)", R.rank_D(shown), "Context only. Stage 3 found matchup gains in 2025 only.")
    L += block("Ranking E: promotional (profit boost)", R.rank_E(shown), f"Promo terms: {meta['promo']} (available: {meta['promo_available']}). A boost can make a negative-EV price positive-EV; that is the promo, not a model edge.")
    best, why = R.rank_F(shown if prefs else df)
    L += block("Ranking F: best per game", best, why)
    L += ["### Full ranked shortlist (all lines with a model probability, by conservative EV; insufficient-information rows listed last)", ""]
    full = df[df.p_model.notna() & (df.position != "GAME")].copy()
    full["_i"] = (full.classification == "insufficient information").astype(int)
    full = full.sort_values(["_i", "ev_cons"], ascending=[True, False], kind="mergesort")
    L += [table(fmt_rows(full), SHOW), ""]
    ins = df[df.classification == "insufficient information"]
    L += ["### Why rows are insufficient information", ""] + [f"- {r.player} {r.market} {r.selection}: {r.why}" for r in ins.drop_duplicates(["player", "market"]).itertuples()] + [""]
    # --- E
    L += ["## E. High-probability section", ""]
    hp = df[(df.p_model >= 0.75) & df.p_model.notna()]
    L += [f"{len(hp)} lines have p_model >= 75%. Of those, {int((hp.classification == 'high-probability but overpriced').sum())} are classified high-probability but overpriced (price implies at least as much as the model, so no value), "
          f"{int((hp.classification == 'insufficient information').sum())} insufficient information, {int((hp.classification == 'research candidate').sum())} research candidates.", ""]
    L += block("Top high-probability lines (not insufficient)", R.rank_A(df, 5), "A probability near the break-even is not a price gap; where the market is shorter than the model, EV is negative.")
    # --- F
    L += ["## F. Matchup section", ""]
    L += block("Favorable prior-only matchups", R.rank_D(df, 5), "Opponent-allowed ratios are team-level and prior-only (2026 weeks before this game).")
    # --- G
    L += ["## G. Risks and limitations", "",
          "- No historical sportsbook prop prices exist: profitability and model-vs-market accuracy are untested; a model-market gap is as likely model error as price edge.",
          "- Outcomes are conditional on the player playing (voided otherwise); availability is not modelled; final inactives are unverified.",
          "- Evidence grades come from 2025-26 calibration of the engine on prior-only lines, not on the owner's prices; calibration margins are floors (correlated events).",
          "- Passing yards: high-probability lines are the least calibrated (QB partial games; see workload.md).",
          "- Weather unverified; promo terms are as supplied by the owner and unverified.",
          "- Pregame-only acceptance on a single game is not an independent holdout and proves nothing about edge.", ""]
    # --- H
    L += ["## H. Final decision", ""]
    if len(best):
        b = best.iloc[0]
        L += [f"**Best research candidate: {b.player} {b.market.replace('_', ' ')} {b.selection} at {fo(b.odds)}** (compound {f(b.p_model, pct=True)}, conservative {f(b.p_conservative, pct=True)}; champion {f(b.p_champion, pct=True)}, conservative {f(b.p_champ_cons, pct=True)}; break-even {f(b.breakeven, pct=True)}). Tier: {b.tier}. If the tier is single-model, the other peer model does not clear break-even and the case is weak. {LABEL}."]
    else:
        L += [f"**No research candidate qualifies; no best selection is named.** {why} {LABEL}."]
    L += ["", "**Production status: NOT QUALIFIED.** Nothing here is production-eligible, because:", ""] + [f"- {x}" for x in R.PRODUCTION_REASONS] + [""]
    return "\n".join(L) + "\n"
