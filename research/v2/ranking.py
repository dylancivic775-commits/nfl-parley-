"""Stage 5 candidate ranking: SEPARATE metrics per candidate, documented classification rules, rankings A-F.  Research only.

No outcome tuning: every threshold below is fixed a priori and listed in RULES.  There is no combined score.  Classification
never uses the user's preferences; preferences (`apply_preferences`) filter PRESENTATION only and never change a probability.

Per-candidate metrics (columns): p_model, p_champion, agreement=|p_model-p_champion|, p_conservative=p_model-margin, breakeven,
fair_lo/mid/hi, gap=p_model-fair_mid, ev, ev_cons, boost_ev, opp_cv + snap_last3 (workload stability), matchup ratio/label,
evidence grade (vs baseline AND vs champion), data completeness, availability flag.

Calibration margin (documented derivation): from results/workload.json, cell '<market>|pooled_2025_2026', method 'compound',
the decile calibration bin containing p_model: margin = max(0, pred - obs) + sqrt(obs(1-obs)/n).  One binomial standard error is
added; it understates uncertainty because events of one player-game are correlated, so it is a floor, not a bound.  Bins with
n < 30 give no margin (-> data incomplete).  The same bin table is applied to Over and Under probabilities.
Evidence grade: the compound engine and the production champion are PEER models; neither is presented as superior (Stage 2 verdict: no improvement over the
champion demonstrated). Grade B = both peers beat the season baseline in the 2026 holdout cell (both game- and player-clustered CIs exclude 0); C = both beat it only in the
pooled 2025-26 cell (development-era, exploratory, uncorrected for multiplicity) or only one does; D = neither/worse/market not covered. A is never assigned.
Model-agreement tiers: |p_model - p_champion| > 0.08 -> 'models disagree'; if both models, each minus its own calibration margin, clear break-even -> tier 'strongest'.
Grades describe forecast accuracy on
conditional-on-played outcomes; none is evidence of profitability (no historical prop prices exist)."""
import json, math, os
import numpy as np
import pandas as pd

try:
    from . import paths as P
except ImportError:
    import paths as P

RULES = {
    "research_candidate": "ev_cons >= 0 AND |p_model - market_fair_mid| <= 0.12 AND |p_model - p_champion| <= 0.08 AND data complete",
    "high_probability_but_overpriced": "p_model >= 0.75 AND ev < 0",
    "promotional_value_only": "ev < 0 AND boost_ev >= 0 for an available promo (boost applies per its terms)",
    "insufficient_information": "< 4 qualifying games OR team-volume/QB contamination OR questionable/doubtful/out status OR snap share (last 3) < 0.35 OR market not covered by a validated engine OR missing champion/calibration margin",
    "models_disagree": "|p_model - p_champion| > 0.08 (peer models: compound engine vs production champion), checked right after insufficient information",
    "avoid": "otherwise: ev_cons < 0, ev < -0.10, or model-market gap outside +/-0.12 (a large gap is read as probable model error, not an edge)",
    "production_qualified": "never assigned here: requires all production gates and the forward gate (see PRODUCTION_REASONS)",
}
PRODUCTION_REASONS = [
    "V2 has no market-validated edge: no historical sportsbook prop prices exist, so profitability is untested.",
    "No frozen V2 version; nflbet/frozen_versions.json is unchanged and V2 has not been independently approved for production.",
    "The production forward gate needs a prospective record that this paper ledger has only just started (0 settled V2 entries before this game).",
    "Production gates (12-pt gate, lineup gate, role check) were not run on V2 output, so no candidate can be called gate-qualified.",
]
MIN_GAMES = 4
MIN_SNAP = 0.35
UNAVAILABLE = ("questionable", "doubtful", "out", "ir", "pup", "suspended")
GRADE_RANK = {"A": 0, "B": 1, "C": 2, "D": 3}
NONQUAL = ("insufficient information",)


def load_workload(path=None):
    return json.load(open(path or os.path.join(P.RESULTS, "workload.json")))


def calibration_margin(wl, market, p, method="compound"):
    """(margin, info) or (None, reason).  See module docstring for the derivation."""
    cell = wl["cells"].get(f"{market}|pooled_2025_2026")
    if cell is None or p is None or (isinstance(p, float) and math.isnan(p)):
        return None, "no calibration cell"
    cal = cell["methods"].get(method, {}).get("calibration")
    if cal is None:
        return None, f"no {method} calibration"
    lo = min(math.floor(p * 10) / 10, 0.9)
    for k, v in cal.items():
        if abs(abs(float(k[:-5])) - lo) < 1e-9:
            if v["n"] < 30:
                return None, f"bin {k} has n={v['n']} < 30"
            obs = v["obs"]
            m = max(0.0, v["pred"] - obs) + math.sqrt(obs * (1 - obs) / v["n"])
            return m, f"bin {k}: pred {v['pred']:.3f}, obs {obs:.3f}, n={v['n']}"
    return None, "bin not found"


def evidence_grade(wl, market):
    """Peer-model grade (see module docstring).  Returns (grade, info)."""
    def v(cell, key):
        c = wl["cells"].get(cell)
        return None if c is None else c["paired"].get(key, {}).get("verdict")
    h, pl = f"{market}|2026", f"{market}|pooled_2025_2026"
    if pl not in wl["cells"]:
        return "D", "market not covered by the Stage 2 validation"
    hc, hq, pc, pq = v(h, "compound_minus_season_ratio"), v(h, "champion_pinned_minus_season_ratio"), v(pl, "compound_minus_season_ratio"), v(pl, "champion_pinned_minus_season_ratio")
    vs = v(h, "compound_minus_champion_pinned")
    if "worse" in (hc, hq): g = "D"
    elif hc == "better" and hq == "better": g = "B"
    elif pc == "better" or pq == "better": g = "C"
    else: g = "D"
    note = ""
    if v(f"{market}|2024", "compound_minus_champion_pinned") == "worse": note = "; champion significantly better than compound in 2024 (development season)"
    return g, (f"2026 holdout (partial) vs season baseline: compound {hc}, champion {hq}; compound vs champion {vs}. Pooled 2025-26 (exploratory, uncorrected): compound {pc}, champion {pq}{note}. "
               "Peer models; no improvement over the champion demonstrated")


def matchup_label(ratio):
    if ratio is None or (isinstance(ratio, float) and math.isnan(ratio)): return "unknown"
    return "favorable" if ratio >= 1.08 else "unfavorable" if ratio <= 0.92 else "neutral"


def insufficient_reasons(r):
    out = []
    if r.get("unsupported"): out.append("market not covered by a validated engine")
    if r.get("n_games") is not None and r["n_games"] < MIN_GAMES: out.append(f"only {r['n_games']} qualifying games (<{MIN_GAMES})")
    if r.get("contaminated"): out.append(r.get("contam_note") or "team-volume/QB contamination")
    if str(r.get("status") or "").lower() in UNAVAILABLE: out.append(f"availability: {r.get('status')}")
    s = r.get("snap_last3")
    if s is not None and not (isinstance(s, float) and math.isnan(s)) and s < MIN_SNAP: out.append(f"snap share last 3 = {s:.2f} (<{MIN_SNAP}): role too small/unstable")
    if not out:
        for k, why in (("p_champion", "no production-champion comparison available"), ("margin", "no validated calibration margin")):
            v = r.get(k)
            if v is None or (isinstance(v, float) and math.isnan(v)): out.append(why)
    return out


def classify(r, promo_available=False):
    """Return (classification, reason).  Pure function of the row's separate metrics."""
    why = insufficient_reasons(r)
    if why: return "insufficient information", "; ".join(why)
    gap = r["p_model"] - r["fair_mid"]; agree = abs(r["p_model"] - r["p_champion"])
    if agree > 0.08:
        return "models disagree", f"compound {r['p_model']:.3f} vs champion {r['p_champion']:.3f} (|diff| {agree:.3f} > 0.08)"
    if r["ev_cons"] >= 0 and abs(gap) <= 0.12 and agree <= 0.08:
        return "research candidate", f"conservative EV {r['ev_cons']:+.3f}, gap {gap:+.3f}, champion agreement {agree:.3f}"
    if r["p_model"] >= 0.75 and r["ev"] < 0:
        return "high-probability but overpriced", f"p {r['p_model']:.3f} but break-even {r['breakeven']:.3f} (EV {r['ev']:+.3f})"
    if r["ev"] < 0 and promo_available and r.get("boost_ev") is not None and r["boost_ev"] >= 0:
        return "promotional value only", f"EV {r['ev']:+.3f} unboosted, {r['boost_ev']:+.3f} with the promo"
    bits = []
    if r["ev_cons"] < 0: bits.append(f"conservative EV {r['ev_cons']:+.3f}")
    if abs(gap) > 0.12: bits.append(f"model-market gap {gap:+.3f} (probable model error)")
    if agree > 0.08: bits.append(f"champion disagreement {agree:.3f}")
    return "avoid", "; ".join(bits) or "not meeting the research-candidate rule"


def build_table(rows, wl, promo_available=False):
    """rows: list of dicts with raw metrics (see module docstring).  Adds margin, p_conservative, EV columns inputs must already carry
    p_model, odds-derived breakeven/fair_*, ev; this fills margin, grade, ev_cons, classification."""
    out = []
    for r in rows:
        r = dict(r)
        if not r.get("unsupported") and r.get("p_model") is not None and not r.get("margin_given"):
            m, info = calibration_margin(wl, r["market"], r["p_model"]); r["margin"] = m if m is not None else float("nan"); r["margin_info"] = info
        if r.get("p_model") is not None:
            mg = r.get("margin"); mg = float("nan") if mg is None else mg
            r["p_conservative"] = r["p_model"] - mg
            r["ev_cons"] = r["p_conservative"] / r["breakeven"] - 1.0 if r["breakeven"] else float("nan")
            r["agreement"] = abs(r["p_model"] - r["p_champion"]) if r.get("p_champion") is not None and not (isinstance(r["p_champion"], float) and math.isnan(r["p_champion"])) else float("nan")
            r["gap"] = r["p_model"] - r["fair_mid"]
        pcn = r.get("p_champion")
        if r.get("p_model") is not None and pcn is not None and not (isinstance(pcn, float) and math.isnan(pcn)) and not r.get("unsupported"):
            m2, i2 = calibration_margin(wl, r["market"], pcn, "champion_pinned")
            r["p_champ_cons"] = pcn - m2 if m2 is not None else float("nan")
            r["ev_champ_cons"] = r["p_champ_cons"] / r["breakeven"] - 1.0
        else:
            r["p_champ_cons"] = r["ev_champ_cons"] = float("nan")
        if not r.get("grade"):
            r["grade"], r["grade_info"] = evidence_grade(wl, r["market"])
        r["classification"], r["why"] = classify(r, promo_available)
        both = r.get("ev_cons", float("nan")) >= 0 and r.get("ev_champ_cons", float("nan")) >= 0
        r["tier"] = ("strongest: both models clear break-even after margins" if both and r["classification"] == "research candidate"
                     else "single-model: only the compound engine clears" if r["classification"] == "research candidate" else "")
        r["production"] = "not qualified"
        out.append(r)
    return pd.DataFrame(out)


def _best_per(df, key, ascending=False, by=("player", "market")):
    return df.sort_values(key, ascending=ascending, kind="mergesort").drop_duplicates(list(by))


def _ok(df):
    return df[(df.classification != "insufficient information") & df.p_model.notna()]


def rank_A(df, n=5):
    """Highest probability (p_model desc), one row per player-market."""
    return _best_per(_ok(df), "p_model").head(n)


def rank_B(df, n=5):
    """Best conservative value: ev_cons desc (only rows with ev_cons >= 0 are 'value'; fewer/zero rows is a valid answer)."""
    d = _ok(df); d = d[(d.ev_cons >= 0) & (d.classification != "models disagree")].copy()
    d["_t"] = d.tier.str.startswith("strongest").astype(int)
    return _best_per(d, ["_t", "ev_cons"]).drop(columns="_t").head(n)


def rank_C(df, n=5):
    """Most reliable.  Stability, evidence and agreement are separate columns; sort key (lexicographic): evidence grade A<B<C<D,
    then agreement (|p_model-p_champion|, asc, rounded to 0.02), then workload CV (asc)."""
    d = _ok(df).copy(); d["_g"] = d.grade.map(GRADE_RANK); d["_a"] = (d.agreement.fillna(1) / 0.02).round()
    d = d.sort_values(["_g", "_a", "opp_cv"], kind="mergesort").drop_duplicates(["player", "market"])
    return d.drop(columns=["_g", "_a"]).head(n)


def rank_D(df, n=5):
    """Matchup: favorable prior-only opponent-allowed ratio first (ratio desc), then ev_cons.  Context only; Stage 3 found gains in 2025 only."""
    d = _ok(df); d = d[d.matchup_label == "favorable"]
    return d.sort_values(["matchup_ratio", "ev_cons"], ascending=False, kind="mergesort").drop_duplicates(["player", "market"]).head(n)


def rank_E(df, n=5):
    """Promotional: boost_ev desc among rows where the promo applies (price-gap vs promo effect kept separate)."""
    d = _ok(df); d = d[d.boost_applies.fillna(False).astype(bool)]
    return _best_per(d, "boost_ev").head(n)


def rank_F(df):
    """Best per game: the research candidate with the highest conservative EV, else (empty, plus an explanation string)."""
    rc = df[df.classification == "research candidate"]
    if len(rc):
        rc = rc.assign(_t=rc.tier.str.startswith("strongest").astype(int)).sort_values(["_t", "ev_cons"], ascending=False).drop(columns="_t")
        return rc.head(1), "Top research candidate (strongest tier first, then conservative EV); still opinion, no proven edge."
    ok = _ok(df)
    nb = int((df.classification == "insufficient information").sum()); nav = int((df.classification == "avoid").sum()); nh = int((df.classification == "high-probability but overpriced").sum())
    return df.iloc[0:0], (f"No research candidate: of {len(df)} lines, {nb} insufficient information, {nav} avoid, {nh} high-probability but overpriced, "
                          f"{int((df.classification == 'promotional value only').sum())} promotional only. Zero recommendations is a valid result.")


def apply_preferences(df, odds_min=None, odds_max=None, min_prob=None, positions=None, markets=None):
    """Presentation filter only: returns a subset of rows; no column is modified."""
    d = df
    try:
        from .market import decimal_odds
    except ImportError:
        from market import decimal_odds
    dec = d.odds.map(decimal_odds)          # American odds compared on the decimal scale (numeric American order is not monotone across +/-100)
    if odds_min is not None: d = d[dec >= decimal_odds(odds_min)]; dec = d.odds.map(decimal_odds)
    if odds_max is not None: d = d[dec <= decimal_odds(odds_max)]
    if min_prob is not None: d = d[d.p_model >= min_prob]
    if positions: d = d[d.position.isin(positions)]
    if markets: d = d[d.market.isin(markets)]
    return d
