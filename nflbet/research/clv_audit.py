"""Independent audit of the reported week-10 price-gap result ("59 bets, CLV +2.27 pts [+1.41, +3.25]",
docs/results/market_gap_week10.md). The script that produced that report is not in the repository, so the rule is
re-implemented here from its written description and run on the raw MoneyLine odds history kept on the
``odds-history`` branch (read with ``git show``; no API calls, no files written outside the output directory).

Rule as documented: a line-side is flagged when the best price on offer beats the consensus no-vig fair price
(MoneyLine fairOdds) by >= 2 probability points; each line-side is bet once, at its first pre-kickoff flag, for
1 unit, at that best price; graded from nflverse; players who did not play are void.

CLV (probability points) = 100 x (closing consensus no-vig P(side) - implied probability of the flagged price).
Identity used for the selection-bias check: CLV = gap at flag + market move, where gap = fair_at_flag - implied
(>= 2 pts by construction) and move = close_fair - fair_at_flag.
"""
from __future__ import annotations

import json
import subprocess
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from .. import odds as O
from ..data import history as H
from ..teams import to_abbr
from .data_access import ROOT
from .metrics import cluster_mean_ci

THRESHOLD = 0.02
KEY = ["market", "alternate", "player", "point", "outcome"]
REPORTED = {"bets": 59, "clv_pp": 2.27, "clv_lo": 1.41, "clv_hi": 3.25, "beat_close": 0.82, "wins": 22, "losses": 37,
            "roi": -0.174, "main_bets": 21, "main_clv_pp": 3.06, "ballybet": 28, "receptions": 42, "move_pp": -0.9}


def _git(*args) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True, timeout=60).stdout


def load_history_from_git(ref: str = "origin/odds-history") -> dict:
    """{"commit", "events": [...], "files": {name: (blob_sha, payload)}} from the odds-history branch."""
    import gzip
    commit = _git("rev-parse", ref).decode().strip()
    names = _git("ls-tree", "--name-only", ref).decode().split()
    files = {}
    for n in names:
        if n.startswith("hist_") and n.endswith(".json.gz"):
            blob = _git("rev-parse", f"{ref}:{n}").decode().strip()
            files[n] = (blob, json.loads(gzip.decompress(_git("show", f"{ref}:{n}"))))
    events = json.loads(_git("show", f"{ref}:events_wk10.json"))["data"]
    return {"commit": commit, "events": events, "files": files}


def reconstruct(events: List[dict], payloads: Dict[str, dict], threshold: float = THRESHOLD) -> tuple:
    """(flags DataFrame, notes). One row per flagged line-side, with its matched close (or NaN)."""
    kick = {e["eventId"]: pd.Timestamp(e["startTime"]) for e in events}
    teams = {e["eventId"]: (to_abbr(e["awayTeamName"]), to_abbr(e["homeTeamName"]),
                            e["awayTeamName"], e["homeTeamName"]) for e in events}
    frames, notes = [], []
    for name, payload in sorted(payloads.items()):
        eid = "nfl-odds-" + name.split("nfl-odds-")[1].split(".json")[0]
        rows = H.rows_from_payload(payload)
        if rows.empty:
            notes.append(f"{name}: history empty (no snapshots): game cannot contribute")
            continue
        ko = kick[eid]
        pre = rows[rows["snapshot_ts"] < ko].copy()
        pre["fair"] = pre["fair_odds"].map(H.fair_prob)
        pre = pre.dropna(subset=["fair", "best_price"])
        pre["implied"] = 1 / pre["best_price"].astype(float).map(O.american_to_decimal)
        pre["gap"] = pre["fair"] - pre["implied"]
        flags = pre[pre["gap"] >= threshold].sort_values("snapshot_ts").groupby(KEY, dropna=False).head(1)
        close = H.closing_lines(rows, ko)
        c = close[KEY + ["fair_prob", "snapshot_ts", "best_book"]].rename(
            columns={"fair_prob": "close_fair", "snapshot_ts": "close_ts", "best_book": "close_best_book"})
        f = flags.merge(c, on=KEY, how="left", validate="one_to_one")
        # a close must come strictly AFTER the flag; a flag made at the closing snapshot itself has no observed move
        f["self_matched_close"] = f["close_ts"].notna() & (f["close_ts"] <= f["snapshot_ts"])
        f.loc[f["self_matched_close"], "close_fair"] = np.nan
        f["event_id"], f["kickoff"] = eid, ko
        f["away"], f["home"], f["away_name"], f["home_name"] = teams[eid]
        frames.append(f)
    F = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if len(F):
        F["gap_pp"] = 100 * F["gap"]
        F["clv_pp"] = 100 * (F["close_fair"] - F["implied"])
        F["move_pp"] = 100 * (F["close_fair"] - F["fair"])
        F["minutes_flag_before_kickoff"] = (F["kickoff"] - F["snapshot_ts"]).dt.total_seconds() / 60
    return F, notes


def grade(F: pd.DataFrame, games: pd.DataFrame, stats, snaps) -> pd.Series:
    from ..grading import resolve
    out = []
    for r in F.itertuples():
        g = games[(games["home_team"] == r.home) & (games["away_team"] == r.away)
                  & ((games["kickoff"] - r.kickoff).abs() < pd.Timedelta(hours=36))]
        if g.empty:
            out.append("unmatched game"); continue
        if r.market.startswith("player_") or r.market == "total":
            sel = str(r.outcome).lower()
        else:
            sel = "home" if r.outcome == r.home_name else "away" if r.outcome == r.away_name else None
        if sel is None:
            out.append("unmatched side"); continue
        point = None if pd.isna(r.point) else float(r.point)   # the side's own point, as paper.grade_leg expects
        out.append(resolve({"game_id": g.iloc[0]["game_id"], "market": r.market, "selection": sel,
                            "point": point, "player": r.player}, games, stats, snaps))
    return pd.Series(out, index=F.index)


def summarise(F: pd.DataFrame, reps: int = 4000) -> dict:
    voids = int((F["result"] == O.VOID).sum())
    F = F[F["result"] != O.VOID]                       # a void is not a bet (stake returned): excluded everywhere
    m = F.dropna(subset=["close_fair"])
    dec = F["best_price"].astype(float).map(O.american_to_decimal)
    F = F.assign(profit=np.where(F["result"] == O.WIN, dec - 1, np.where(F["result"] == O.LOSS, -1.0, 0.0)))
    graded = F[F["result"].isin([O.WIN, O.LOSS])]
    rng = np.random.default_rng(0)
    line_ci = (np.percentile([rng.choice(m["clv_pp"].to_numpy(), len(m)).mean() for _ in range(reps)], [2.5, 97.5])
               if len(m) > 1 else [np.nan, np.nan])
    s = {
        "flags": int(len(F)) + voids, "voids": voids, "bets": int(len(F)), "games_with_flags": int(F["event_id"].nunique()),
        "flags_with_close": int(len(m)), "flags_missing_close": int(len(F) - len(m)),
        "self_matched_closes": int(F["self_matched_close"].sum()) if "self_matched_close" in F else 0,
        "games_with_close": int(m["event_id"].nunique()),
        "clv_pp": cluster_mean_ci(m["clv_pp"], m["event_id"], reps), "clv_pp_line_bootstrap_ci": list(map(float, line_ci)),
        "beat_close": float((m["clv_pp"] > 0).mean()) if len(m) else np.nan,
        "gap_at_flag_pp": float(m["gap_pp"].mean()) if len(m) else np.nan,
        "move_pp": cluster_mean_ci(m["move_pp"], m["event_id"], reps),
        "identity_max_error": float((m["clv_pp"] - (m["gap_pp"] + m["move_pp"])).abs().max()) if len(m) else 0.0,
        "results": F["result"].value_counts().to_dict(),
        "wins": int((F["result"] == O.WIN).sum()), "losses": int((F["result"] == O.LOSS).sum()),
        "roi_graded": cluster_mean_ci(graded["profit"], graded["event_id"], reps) if len(graded) else {},
        "main": {"flags": int((F["alternate"] == 0).sum()),
                 "with_close": int((m["alternate"] == 0).sum()),
                 "clv_pp": float(m[m["alternate"] == 0]["clv_pp"].mean()) if (m["alternate"] == 0).any() else np.nan},
        "by_book": F["best_book"].value_counts().to_dict(),
        "by_market": F["market"].value_counts().to_dict(),
        "flags_per_game": F.groupby("event_id").size().describe().to_dict(),
        "missing_close": {"by_market": F[F["close_fair"].isna()]["market"].value_counts().to_dict(),
                          "by_book": F[F["close_fair"].isna()]["best_book"].value_counts().to_dict(),
                          "alternate_share": float(F[F["close_fair"].isna()]["alternate"].mean()) if (F["close_fair"].isna()).any() else np.nan,
                          "mean_gap_pp": float(F[F["close_fair"].isna()]["gap_pp"].mean()) if (F["close_fair"].isna()).any() else np.nan,
                          "mean_minutes_flag_before_kickoff": float(F[F["close_fair"].isna()]["minutes_flag_before_kickoff"].mean()) if (F["close_fair"].isna()).any() else np.nan,
                          "results": F[F["close_fair"].isna()]["result"].value_counts().to_dict()},
        "matched_line_identical": bool(((m["close_ts"] < m["kickoff"]) & (m["close_ts"] > m["snapshot_ts"])).all()) if len(m) else True,
    }
    return s


def report_md(s: dict, prov: dict, notes: List[str], books_note: Dict[str, dict]) -> str:
    c = s["clv_pp"]
    rep = REPORTED
    roi = s["roi_graded"]
    mv = s["move_pp"]
    move_txt = ("the consensus moved AWAY from the flagged side" if mv["hi"] < 0 else
                "the consensus moved TOWARD the flagged side" if mv["lo"] > 0 else
                "no clear direction (CI includes 0)") if np.isfinite(mv.get("lo", np.nan)) else "not measurable"
    ci_txt = ("entirely above 0" if c["lo"] > 0 else "entirely below 0" if c["hi"] < 0 else "including 0") \
        if np.isfinite(c.get("lo", np.nan)) else "not computable (fewer than 2 games)"
    alt = s["missing_close"]["alternate_share"]
    alt_txt = ("Mostly alternate lines whose exact line was no longer quoted after the flag." if np.isfinite(alt) and alt > 0.5
               else "A mix of main and alternate lines." if np.isfinite(alt) else "")
    top_book = max(s["by_book"], key=s["by_book"].get) if s["by_book"] else "n/a"
    checks = {"bets": (s["bets"], rep["bets"]), "W–L": ((s["wins"], s["losses"]), (rep["wins"], rep["losses"])),
              "ROI": (round(roi.get("mean", np.nan), 3), round(rep["roi"], 3)),
              "beat-close rate": (round(s["beat_close"], 2), rep["beat_close"]),
              "main-line count": (s["main"]["flags"], rep["main_bets"]),
              "main-line CLV": (round(s["main"]["clv_pp"], 2), rep["main_clv_pp"]),
              "Bally Bet count": (s["by_book"].get("ballybet", 0), rep["ballybet"]),
              "receptions count": (s["by_market"].get("player_receptions", 0), rep["receptions"]),
              "mean CLV": (round(c["mean"], 2), rep["clv_pp"])}
    agree = [k for k, (a_, b_) in checks.items() if a_ == b_]
    differ = [f"{k} ({a_} vs reported {b_})" for k, (a_, b_) in checks.items() if a_ != b_]
    L = ["# Audit: week-10 price-gap CLV (reported +2.27 pts over 59 bets)", "",
         f"Source: raw MoneyLine odds history on branch `odds-history` at commit `{prov['commit'][:10]}` "
         f"({prov['files']} game files); nflverse results from the local cache. 0 credits. The original script is not in "
         "the repository, so the rule was re-implemented from its written description.", ""]
    L += [f"> {n}" for n in notes] + [""]
    L += ["## Reproduction", "",
          "| quantity | reported | reproduced |", "|---|---|---|",
          f"| flagged bets | {rep['bets']} | {s['bets']} ({s['flags']} flags minus {s['voids']} void), in {s['games_with_flags']} games |",
          f"| bets with a matched close | not stated | **{s['flags_with_close']}** ({s['flags_missing_close']} have no close, "
          f"including {s['self_matched_closes']} flagged AT the closing snapshot: no move observable, excluded) |",
          f"| mean CLV (pts) | +{rep['clv_pp']} [+{rep['clv_lo']}, +{rep['clv_hi']}] | {c['mean']:+.2f} game-clustered "
          f"[{c['lo']:+.2f}, {c['hi']:+.2f}] over {c['clusters']} games; line-level CI [{s['clv_pp_line_bootstrap_ci'][0]:+.2f}, "
          f"{s['clv_pp_line_bootstrap_ci'][1]:+.2f}] |",
          f"| beat the close | {rep['beat_close']:.0%} | {s['beat_close']:.0%} (of bets with a close) |",
          f"| W–L | {rep['wins']}–{rep['losses']} | {s['wins']}–{s['losses']} (all results: {s['results']}) |",
          f"| ROI | {rep['roi']:+.1%} | {roi.get('mean', float('nan')):+.1%} [{roi.get('lo', float('nan')):+.1%}, {roi.get('hi', float('nan')):+.1%}] (graded, game-clustered) |",
          f"| main lines | {rep['main_bets']} at +{rep['main_clv_pp']} | {s['main']['flags']} flags, {s['main']['with_close']} with close, {s['main']['clv_pp']:+.2f} |",
          f"| Bally Bet flags | {rep['ballybet']} | {s['by_book'].get('ballybet', 0)} |",
          f"| receptions bets | {rep['receptions']} | {s['by_market'].get('player_receptions', 0)} |",
          f"| market move after flag (pts) | {rep['move_pp']} | {s['move_pp']['mean']:+.2f} [{s['move_pp']['lo']:+.2f}, {s['move_pp']['hi']:+.2f}] |", ""]
    L += ["## Checks", "",
          "- **Units.** CLV is in probability points: 100 × (closing no-vig P(side) − implied P of the flagged price). "
          "It is not cents, not a percentage ROI, and not American-odds points.",
          f"- **Same line, market and side.** Flag and close are joined on (market, alternate, player, point, outcome) with a "
          f"one-to-one merge (a duplicate would raise). Every matched close is a pre-kickoff snapshot taken strictly after "
          f"the flag: {s['matched_line_identical']}.",
          f"- **Identity.** CLV = gap at flag + market move holds to {s['identity_max_error']:.1e} pts.",
          f"- **Distinct games.** {s['games_with_flags']} games with flags; {s['games_with_close']} with at least one matched close. "
          f"Flags per game: mean {s['flags_per_game'].get('mean', float('nan')):.1f}, max {s['flags_per_game'].get('max', float('nan')):.0f}. "
          "Bets within a game (often the same player at several lines) are dependent, so the honest interval is the "
          "game-clustered one, which is wider than the line-level one.",
          f"- **Agreement with the report.** Matching exactly: {', '.join(agree) or 'none'}. Differing: "
          f"{', '.join(differ) or 'none'}. The original code is not available, so the cause of any difference cannot "
          "be established.", ""]
    mc = s["missing_close"]
    L += ["## Selection bias", "",
          f"1. **The CLV is mostly the selection threshold.** A bet is only placed when the price is ≥ 2 pts better than fair, so "
          f"CLV starts at the gap (mean {s['gap_at_flag_pp']:+.2f} pts) and then changes by the market's move "
          f"({s['move_pp']['mean']:+.2f} pts [{s['move_pp']['lo']:+.2f}, {s['move_pp']['hi']:+.2f}]: {move_txt}). "
          "Positive CLV here means the flagged prices were better than the consensus at the close; only the move could "
          "show that the market itself was wrong.",
          f"2. **Missing closes are not random.** {s['flags_missing_close']} of {s['bets']} bets have no matched close (by "
          f"market {mc['by_market']}; by flagged book {mc['by_book']}; alternate-line share {mc['alternate_share']:.0%}; mean gap "
          f"at flag {mc['mean_gap_pp']:+.2f} pts; flagged on average {mc['mean_minutes_flag_before_kickoff']:.0f} min before "
          f"kickoff; results {mc['results']}). {alt_txt} CLV is undefined for them, so the reported CLV describes only the surviving "
          "lines. The direction of the resulting bias cannot be measured from this data; it widens the real uncertainty "
          "beyond the interval shown.",
          f"3. **Who offered the price.** Flags by best book: {s['by_book']}. History names only the single best book, so a bet "
          "assumes that book was available to you, would accept the stake, and would not void the price. None of that can be "
          "verified from history.", ""]
    L += ["## Sensitivity: books", "", "| subset | flags | with close | mean CLV (pts) [game-clustered CI] | W–L |", "|---|---|---|---|---|"]
    for k, v in books_note.items():
        L.append(f"| {k} | {v['flags']} | {v['with_close']} | {v['clv']} | {v['wl']} |")
    L += ["", "## Conclusion", "",
          f"Mean CLV is {c['mean']:+.2f} pts with a game-clustered CI {ci_txt}, computed on {s['flags_with_close']} of "
          f"{s['bets']} bets (those whose line was still quoted after the flag and before kickoff). It is driven by the "
          f"2-pt entry threshold; the market move after the flag was {move_txt}. Flags come mainly from "
          f"{top_book}, whose prices may not be available to you or honoured. Realised ROI is "
          f"{roi.get('mean', float('nan')):+.1%} [{roi.get('lo', float('nan')):+.1%}, {roi.get('hi', float('nan')):+.1%}] "
          f"over {s['games_with_flags']} games of one week. **This is not evidence of a proven edge.** At most it justifies a "
          "pre-registered prospective CLV test on books you can actually use, with closes stored for every flag.", ""]
    return "\n".join(L) + "\n"


def run(out_dir, games, stats, snaps, ref: str = "origin/odds-history", reps: int = 4000,
        user_books=("fanduel", "draftkings"), exchange_books=("prophetx", "novig", "polymarket", "kalshi")) -> dict:
    from pathlib import Path
    h = load_history_from_git(ref)
    F, notes = reconstruct(h["events"], {n: p for n, (b, p) in h["files"].items()})
    F["result"] = grade(F, games, stats, snaps)
    s = summarise(F, reps)

    def sub(x):
        m = x.dropna(subset=["close_fair"])
        ci = cluster_mean_ci(m["clv_pp"], m["event_id"], reps)
        return {"flags": int(len(x)), "with_close": int(len(m)),
                "clv": f"{ci['mean']:+.2f} [{ci['lo']:+.2f}, {ci['hi']:+.2f}]" if len(m) else "–",
                "wl": f"{int((x['result'] == O.WIN).sum())}–{int((x['result'] == O.LOSS).sum())}"}
    books = {"all books": sub(F), "excluding exchanges / prediction markets": sub(F[~F["best_book"].isin(exchange_books)]),
             "excluding Bally Bet": sub(F[F["best_book"] != "ballybet"]),
             "FanDuel / DraftKings only": sub(F[F["best_book"].isin(user_books)])}
    prov = {"commit": h["commit"], "files": len(h["files"]),
            "blobs": {n: b for n, (b, _) in h["files"].items()}}
    md = report_md(s, prov, notes, books)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    F.drop(columns=["snapshot_at"], errors="ignore").to_csv(out / "clv_audit_flags.csv", index=False)
    (out / "clv_audit.json").write_text(json.dumps({"summary": s, "books": books, "provenance": prov,
                                                    "reported": REPORTED}, indent=2, default=str))
    (out / "clv_audit.md").write_text(md)
    return {"summary": s, "books": books, "report": md, "flags": F}
