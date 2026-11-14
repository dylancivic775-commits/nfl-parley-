"""Plain-language markdown summaries of backtest JSON. Negative results are stated plainly."""
from __future__ import annotations


def _pct(x, d=1):
    try:
        return f"{x * 100:+.{d}f}%"
    except (TypeError, ValueError):
        return "n/a"


def _bets_line(name, b):
    if not b or not b.get("bets"):
        return f"| {name} | 0 | - | - | - | - | - |"
    ci = f"[{_pct(b.get('roi_lo'))}, {_pct(b.get('roi_hi'))}]" if "roi_lo" in b else "-"
    return (f"| {name} | {b['bets']} | {b['net_units']:+.1f} | {_pct(b['roi'])} | {ci} | "
            f"{b.get('p_roi_le_0', float('nan')):.2f} | {b['max_drawdown']:.1f} / {b['longest_losing_streak']} |")


def game_report_md(r: dict) -> str:
    L = ["# Game-market walk-forward evaluation", "",
         f"**Price basis:** {r['price_basis']}. **CLV:** {r['clv']}.", "",
         f"Hyperparameters (tuned on tune seasons only): half-life {r['hyperparameters']['half_life']:g} days, "
         f"ridge lambda {r['hyperparameters']['lam']:g}. No-vig method chosen on validation: **{r['novig_method']}**.", ""]
    sel = r["selected_threshold"]
    if sel is None:
        L += ["**Verdict: no threshold survived validation.** Live game-market recommendations stay disabled "
              "(every candidate is marked UNVALIDATED). The test section below is scored at the best "
              f"validation threshold ({r['threshold_used_for_test']:.0%}) purely as evidence.", ""]
    else:
        L += [f"Selected EV threshold (validation only): **{sel:.0%}**.", ""]
    L += ["## Threshold selection (validation seasons)", "",
          "| conservative EV >= | bets | units | ROI | 95% CI (week-clustered) | P(ROI<=0) | max DD / losing streak |",
          "|---|---|---|---|---|---|---|"]
    for t in r["threshold_selection_validation"]:
        L.append(_bets_line(f"{t['threshold']:.0%}", t))
    for period in ("validation", "test", "forward"):
        s = r.get(period)
        if not s:
            continue
        L += ["", f"## {period.title()} seasons {s['seasons']} ({s['games']} games)", "",
              "### Probability quality (lower is better; push results excluded)", "",
              "| market | n | market log loss | model log loss | stack log loss | stack - market [95% CI] | market Brier | stack Brier |",
              "|---|---|---|---|---|---|---|---|"]
        for mk, v in s["probability_scores"].items():
            d = v.get("stack_minus_market_logloss", {})
            L.append(f"| {mk} | {v['n']} | {v['market']['log_loss']:.4f} | {v['model']['log_loss']:.4f} | "
                     f"{v['stack']['log_loss']:.4f} | {d.get('mean', 0):+.4f} [{d.get('lo', 0):+.4f}, {d.get('hi', 0):+.4f}] | "
                     f"{v['market']['brier']:.4f} | {v['stack']['brier']:.4f} |")
        L += ["", f"### Betting at the close (flat 1 unit, threshold {r['threshold_used_for_test']:.0%})", "",
              "| strategy | bets | units | ROI | 95% CI | P(ROI<=0) | max DD / losing streak |",
              "|---|---|---|---|---|---|---|",
              _bets_line("stack (market+model, conservative)", s["bets_stack"]),
              _bets_line("raw model, no guards", s["bets_raw_model"]),
              _bets_line("market no-vig only", s["bets_market_baseline"])]
        bd = s.get("breakdown_stack") or {}
        for col in ("season", "market", "odds_bucket", "edge_bucket"):
            if col in bd:
                L += ["", f"By {col.replace('_', ' ')}: " + "; ".join(
                    f"{x[col]}: {x['bets']} bets {_pct(x['roi'])}" for x in bd[col])]
        L += ["", "All thresholds (shown for transparency; choosing among them on this period would be cherry-picking): " +
              "; ".join(f"{t['threshold']:.0%}: {t['bets']} bets {_pct(t['roi'])}" for t in s["all_thresholds_stack"])]
    return "\n".join(L) + "\n"


def prop_report_md(r: dict) -> str:
    L = ["# Player-prop predictive evaluation", "", f"**{r['type']}.** Line basis: {r['line_basis']}.", "",
         f"Supported markets for recommendations: **{', '.join(r['supported_markets']) or 'none'}** "
         f"(rule: {r['support_rule']}).", ""]
    for period in ("development", "test", "forward"):
        s = r.get(period)
        if not s:
            continue
        L += [f"## {period.title()}", "",
              "| market | n | over rate | mean P(over) | model LL | naive LL | model - naive [95% CI] | model ECE | 50% / 80% coverage | MAE model / naive |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for mk, v in s.items():
            d = v["model_minus_naive_logloss"]
            L.append(f"| {mk} | {v['n']} | {v['over_rate']:.3f} | {v['mean_p_over']:.3f} | {v['model']['log_loss']:.4f} | "
                     f"{v['naive_hit_rate']['log_loss']:.4f} | {d['mean']:+.4f} [{d['lo']:+.4f}, {d['hi']:+.4f}] | "
                     f"{v['model']['ece']:.3f} | {v['coverage_50']:.2f} / {v['coverage_80']:.2f} | "
                     f"{v['mae_model_mean']:.2f} / {v['mae_naive_mean']:.2f} |")
        L.append("")
    return "\n".join(L) + "\n"
