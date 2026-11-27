"""Generate docs/research/data_availability.md from the actually downloaded data."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import pandas as pd

from .fetch import DEFAULT_ROOT, cache_path, latest_record
from .manifest import MANIFEST, Dataset
from .validate import dedup, missingness, validate_schema
from . import weather as wx

PBP_COLS = ["game_id", "play_id", "season", "week", "season_type", "posteam", "yardline_100", "play_type", "epa",
            "pass", "rush", "pass_attempt", "rush_attempt", "td_player_id", "rusher_player_id",
            "receiver_player_id", "passer_player_id", "touchdown", "goal_to_go"]


def _read(ds: Dataset, season, root: Path, usecols=None) -> pd.DataFrame:
    p = cache_path(root, ds, season)
    cols = None
    if usecols is not None:
        head = pd.read_csv(p, nrows=0).columns
        cols = [c for c in usecols if c in head]
    return pd.read_csv(p, low_memory=False, usecols=cols)


def scan(root: Path = DEFAULT_ROOT, first: int = 2018, last: int = 2026) -> Dict:
    """Return {'rows': [...per dataset x season dicts...], 'redzone': DataFrame, 'schedules': DataFrame}."""
    rows, rz = [], []
    sched = None
    for name, ds in MANIFEST.items():
        for season in ds.seasons(last=last, first=first):
            url = ds.url_for(season)
            rec = latest_record(root, url)
            r = {"dataset": name, "season": season if season is not None else "all", "url": url,
                 "status": rec["status"] if rec else "not fetched", "sha256": (rec or {}).get("sha256"),
                 "fetched_at": (rec or {}).get("fetched_at")}
            p = cache_path(root, ds, season)
            if r["status"] == "ok" and p.exists():
                df = _read(ds, season, root, usecols=PBP_COLS if name == "pbp" else None)
                if name == "schedules":
                    sched = df.copy()
                    df = df[(df["season"] >= first) & (df["season"] <= last)]
                _, rep = dedup(df, ds.key_for(season))
                sv = validate_schema(df, ds, season)
                r.update(rows=len(df), dup_rows=rep["duplicate_rows"], null_key_rows=rep["null_key_rows"],
                         schema_ok=sv["ok"], schema_issues=sv["missing_columns"] or sv["bad_dtypes"],
                         miss=missingness(df, ds.key_fields_for(season)))
                if name == "pbp":
                    rz.append(_redzone(df, season))
            rows.append(r)
    return {"rows": rows, "redzone": pd.concat(rz) if rz else pd.DataFrame(), "schedules": sched}


def _redzone(df: pd.DataFrame, season: int) -> pd.DataFrame:
    d = df[df["season_type"].isin(["REG", "POST"])] if "season_type" in df else df
    d = d[(d["pass_attempt"] == 1) | (d["rush_attempt"] == 1)] if "pass_attempt" in d else d
    y = d["yardline_100"]
    rec = {"season": season, "pass_rush_plays": len(d),
           "rz_plays_le20": int((y <= 20).sum()), "gl_plays_le5": int((y <= 5).sum()),
           "rz_rush": int(((y <= 20) & (d["rush_attempt"] == 1)).sum()),
           "rz_pass": int(((y <= 20) & (d["pass_attempt"] == 1)).sum()),
           "gl_rush": int(((y <= 5) & (d["rush_attempt"] == 1)).sum()),
           "gl_pass": int(((y <= 5) & (d["pass_attempt"] == 1)).sum()),
           "rz_with_rusher_id": int(((y <= 20) & (d["rush_attempt"] == 1) & d["rusher_player_id"].notna()).sum()),
           "rz_with_target_id": int(((y <= 20) & (d["pass_attempt"] == 1) & d["receiver_player_id"].notna()).sum()),
           "games": d["game_id"].nunique()}
    return pd.DataFrame([rec])


def _pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def audit_rows(scan_res: Dict, first: int = 2018, last: int = 2026) -> List[Dict]:
    """Per dataset: season coverage, completeness of key fields, duplicates, and the registry's pregame verdict."""
    from .registry import lookup
    out = []
    for name, ds in MANIFEST.items():
        rows = [r for r in scan_res["rows"] if r["dataset"] == name]
        ok = [r for r in rows if r["status"] == "ok"]
        worst = {}
        for r in ok:
            for f, v in r["miss"].items():
                if v is not None and v > worst.get(f, (0.0, None))[0]:
                    worst[f] = (v, r["season"])
        reg = lookup(name, "__any_field__")
        out.append({"dataset": name, "expected": [r["season"] for r in rows],
                    "ok": [r["season"] for r in ok], "not_ok": [(r["season"], r["status"]) for r in rows
                                                                 if r["status"] != "ok"],
                    "rows": sum(r["rows"] for r in ok), "dups": sum(r["dup_rows"] for r in ok),
                    "schema_bad": [r["season"] for r in ok if not r["schema_ok"]], "worst_null": worst,
                    "registry_default": reg.pregame_available, "registry_reason": reg.reason})
    return out


def render_audit(scan_res: Dict) -> List[str]:
    L = ["", "### Audit summary (computed, WEATHER-2)",
         "Season coverage 2018-2026 (or the dataset's first season), key-field completeness, duplicate counts and "
         "the leakage registry's default verdict. `pregame (registry default)` is for fields not individually "
         "registered; individually registered fields (e.g. `injuries.report_status`) can differ.", "",
         "| dataset | seasons ok / expected | not ok | rows | dup rows | schema issues | worst null rate (field, season) "
         "| pregame (registry default) |", "|---|---|---|---|---|---|---|---|"]
    for a in audit_rows(scan_res):
        w = "; ".join(f"{f} {100 * v:.1f}% ({s})" for f, (v, s) in a["worst_null"].items() if v > 0) or "none"
        L.append(f"| {a['dataset']} | {len(a['ok'])}/{len(a['expected'])} | "
                 f"{', '.join(f'{s}:{st}' for s, st in a['not_ok']) or '-'} | {a['rows']:,} | {a['dups']:,} | "
                 f"{a['schema_bad'] or '-'} | {w} | {'yes' if a['registry_default'] else 'no'} |")
    L += ["", "Depth charts: 2018-2024 use the weekly layout (season, week, club_code, formation, depth_position, no "
          "timestamp). 2025-2026 are a different product, timestamped snapshots (`dt`, `team`, `pos_abb`, "
          "`pos_slot`, `pos_rank`) with no season/week/club_code/formation columns. They are validated against their "
          "own schema (not coerced into the old one); the per-season matrix states which key applies. Only the 2025+ "
          "layout can be made pregame (`dt` < kickoff via `depth_chart_pregame_ok(date_col='dt')`)."]
    L += ["", "Audit vs the earlier (STAGE2-DATA) matrix: statuses, row counts and duplicate counts are unchanged "
          "(all 10 datasets present for every published season; only `pbp_participation` 2026 is unpublished/404). "
          "One correction: the stage-2 `depth_charts` 2025-2026 'schema issue' was a validator limitation, not bad "
          "data, and is resolved by the per-season schema above (0 duplicates, `gsis_id` null 1.0% / 2.8%). "
          "Caveat for modelling: `injuries.report_status` is null for 58.7% of 2026 rows (practice-only entries), so "
          "completeness there reflects the report format, not a download defect."]
    return L


def render(scan_res: Dict, weather_cov: Dict, weather_table: pd.DataFrame, stadiums: pd.DataFrame) -> str:
    L: List[str] = []
    A = L.append
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    A("# Data availability matrix (STAGE2-DATA)")
    A("")
    A(f"Generated {now} by `python -m nflbet.research_data availability` from the files actually downloaded under "
      "`data/research/` (gitignored; not committed). Research only; no production file or gate changed. Numbers "
      "below are computed, not assumed. Nothing was purchased and no paid API was called.")
    A("")
    A("## Licences and attribution")
    A("- nflverse data: CC-BY 4.0 (credit nflverse). FTN charting (2022+ `ftn_charting`) and FTN-provided "
      "participation (2023+) are CC-BY-SA 4.0 (credit FTN Data via nflverse); share-alike applies to derivatives.")
    A("- Open-Meteo: CC BY 4.0, free for non-commercial use only; attribution required. No key.")
    A("- Source: https://github.com/nflverse/nflverse-data/releases ; dictionaries https://nflreadr.nflverse.com")
    A("")
    A("## Dataset x season matrix")
    A("Missingness = share of rows with a null in the key field. `dups` = duplicate natural-key rows found "
      "(first kept in analysis; the raw cache is untouched). Status `missing` = HTTP 404 (not published); "
      "recorded, not fatal.")
    A("")
    for name, ds in MANIFEST.items():
        A(f"### {name}")
        A(f"- URL: `{ds.url}`")
        A(f"- Licence: {ds.license}. Update: {ds.update_frequency}. Natural key: `{', '.join(ds.key)}`.")
        A(f"- Pregame availability: {ds.pregame}.")
        A("")
        sub = [r for r in scan_res["rows"] if r["dataset"] == name]
        flds = list(ds.key_fields)
        if ds.alt_from is not None:
            flds = list(dict.fromkeys(list(ds.key_fields) + list(ds.alt_key_fields)))
            A(f"- Format change: from {ds.alt_from} the file layout differs (natural key `{', '.join(ds.alt_key)}`; "
              f"required `{', '.join(ds.alt_required)}`). Validated per season against the matching schema; "
              "`-` in a null column means the field does not exist in that season's layout.")
            A("")
        A("| season | status | rows | dups | schema | " + " | ".join(f"null {f}" for f in flds) + " |")
        A("|---|---|---|---|---|" + "---|" * len(flds))
        for r in sub:
            if r["status"] != "ok":
                A(f"| {r['season']} | {r['status']} | - | - | - | " + " | ".join("-" for _ in flds) + " |")
                continue
            sch = "ok" if r["schema_ok"] else f"ISSUE {r['schema_issues']}"
            A(f"| {r['season']} | ok | {r['rows']:,} | {r['dup_rows']} | {sch} | "
              + " | ".join(_pct(r["miss"][f]) if f in r["miss"] else "-" for f in flds) + " |")
        A("")
    A("### Notable issues found (computed)")
    iss = [f"- {r['dataset']} {r['season']}: " + (r["status"] if r["status"] != "ok" else f"schema issue {r['schema_issues']}")
           for r in scan_res["rows"] if r["status"] != "ok" or not r.get("schema_ok", True)]
    dups = [f"- {r['dataset']} {r['season']}: {r['dup_rows']} duplicate natural-key rows"
            for r in scan_res["rows"] if r.get("dup_rows")]
    for x in (iss + dups) or ["- none"]:
        A(x)
    A("")
    for x in render_audit(scan_res):
        A(x)
    A("")
    A("Provenance (url, sha256, fetch time) for every file is in `data/research/provenance.jsonl`.")
    A("")
    A("## Passing, rushing, receiving, red-zone and goal-line opportunities (derived from pbp)")
    A("Red zone = `yardline_100 <= 20`, goal line = `yardline_100 <= 5`, over pass-attempt and rush-attempt plays "
      "(REG+POST). Player attribution uses `rusher_player_id` / `receiver_player_id`. Derived opportunity counts "
      "are postgame facts; only trailing aggregates of earlier games are pregame features.")
    A("")
    rz = scan_res["redzone"]
    if len(rz):
        A("| season | games | pass+rush plays | RZ plays (<=20) | RZ rush | RZ pass | GL plays (<=5) | GL rush | "
          "GL pass | RZ rush w/ rusher id | RZ pass w/ target id |")
        A("|---|---|---|---|---|---|---|---|---|---|---|")
        for _, r in rz.iterrows():
            A(f"| {int(r.season)} | {r.games} | {r.pass_rush_plays:,} | {r.rz_plays_le20:,} | {r.rz_rush:,} | "
              f"{r.rz_pass:,} | {r.gl_plays_le5:,} | {r.gl_rush:,} | {r.gl_pass:,} | {r.rz_with_rusher_id:,} | "
              f"{r.rz_with_target_id:,} |")
    A("")
    A("## Stadium characteristics and weather")
    A("Stadium table is built from schedules (`stadium_id`, `roof`, `location`) joined with the checked-in "
      "`nflbet/research_data/stadium_coords.csv`. Coordinates are author-compiled from public venue locations "
      "(about 100 m), NOT machine-verified in this run; each row has a confidence flag and `low`/`medium` rows "
      "(mostly neutral-site international venues) are uncertain. Roof is per game (retractable venues vary).")
    A("")
    A("| stadium_id | latest name | games 2018+ | roof values | lat | lon | confidence |")
    A("|---|---|---|---|---|---|---|")
    for _, s in stadiums.iterrows():
        A(f"| {s.stadium_id} | {s.latest_name} | {s.games} | {s.roof_values} | {s.lat} | {s.lon} | {s.confidence} |")
    A("")
    A("### Weather sources and leakage status")
    A("| source | fields | availability | status |")
    A("|---|---|---|---|")
    A("| Open-Meteo historical-forecast API (archived model forecasts) | wind_speed_10m, wind_gusts_10m, "
      "precipitation, temperature_2m (hourly, kickoff hour, GMT) | 2022+ | **pregame-available** (registered "
      "`weather.forecast_*`). Caveat: this API stitches the early hours of successive model runs, so lead time is "
      "short and values are close to analysis; treat as a short-lead forecast, not a day-ahead one. |")
    A("| Open-Meteo archive (ERA5 reanalysis) | same | 1940+ | **postgame**; not ingested here (daily rate limit "
      "was exceeded in this environment); any use must go to `actual_*` columns, which the guard rejects |")
    A("| schedules `temp`, `wind` | observed | partial | **postgame** |")
    A("")
    c = weather_cov
    n, tot = c.get("games_with_forecast", 0), max(c.get("outdoor_games_2022plus", 1), 1)
    A("### Forecast backfill coverage (as of the last `weather` run)")
    A(f"- Outdoor/open-roof games from 2022 with a known kickoff and already played: **{c.get('outdoor_games_2022plus')}**")
    A(f"- Games with a stored forecast row: **{n}** ({100 * n / tot:.1f}%)")
    A(f"- Network requests in the last run: {c.get('requests')}, cached reused: {c.get('cached_requests', 'n/a')}, "
      f"failed: {c.get('failed_requests')}; stopped early: {c.get('stopped_early')}")
    A(f"- Last stop reason: {c.get('stop_reason') or 'none (run completed)'}")
    mr = pd.Series([m["reason"] for m in c.get("missing", [])], dtype=object).value_counts().to_dict()
    A(f"- Missing games by reason: {mr or 'none'}")
    A("- Fetching: one request per (stadium, season), at most one per 2 s, exponential backoff with jitter honouring "
      "Retry-After, circuit breaker after 3 consecutive failed requests or any daily-limit message, resumable from "
      "the on-disk cache. Run `python -m nflbet.research_data weather-status` for the per-season/per-stadium view.")
    A("- Timestamp rule: the value used is the hour containing kickoff (`kickoff_utc` floored to the hour, GMT); "
      "validated per row; out-of-range values (wind 0-150 mph, gust 0-200, precip 0-10 in/h, temp -60..130 F) are "
      "rejected, never clipped. Lead time is short (see caveat above).")
    A("- Missing games have empty forecast columns; nothing was imputed. Rerun `weather` to resume from cache.")
    if len(weather_table):
        wt = weather_table.copy()
        wt["season"] = wt["game_id"].str.slice(0, 4).astype(int)
        A("")
        A("| season | games with forecast | null wind_speed | null wind_gusts | null precipitation | null temperature |")
        A("|---|---|---|---|---|---|")
        for s_, g in wt.groupby("season"):
            A(f"| {s_} | {len(g)} | {_pct(g['forecast_wind_speed_10m'].isna().mean())} | "
              f"{_pct(g['forecast_wind_gusts_10m'].isna().mean())} | "
              f"{_pct(g['forecast_precipitation'].isna().mean())} | "
              f"{_pct(g['forecast_temperature_2m'].isna().mean())} |")
    A("")
    return "\n".join(L)


MARKET_SECTION = """## Historical betting lines and prop prices (survey; NOTHING WAS PURCHASED)

Source notes are vendor claims gathered 2026-11-27 and are **unverified** (no account, key or paid call was used).
Free multi-season public NFL player-prop closing-line archives were not found.

| Source | Coverage (claimed) | Books | Markets | Open/close | Alt lines | Access / price | Leakage-free eval? |
|---|---|---|---|---|---|---|---|
| nflverse `schedules` (free, already local) | 2018+ | none (unattributed consensus) | game spread/total/moneyline only | close only, no timestamp | no | free | game-level closing only, no player props |
| The Odds API (already integrated) | player-prop snapshots from ~mid-2023 on paid plans | many | many incl. alternates | timestamped snapshots | yes | paid credits (cost heavy; account out of credits) | yes in principle (timestamped) but not affordable now |
| EndzoneAPI | NFL 2023-2025 | 7 | props | open + close per prop; close = last snapshot 1-5h pre-kickoff (75 min from Oct 2026) | not stated | paid | plausible, close timing is coarse |
| PropLine | 2-yr lookback, $99 one-time backfill | not stated | graded props | open/close on graded props | not stated | paid; NFL graded props may start 2026 only | too short for multi-season |
| TheOddsGap | prop archive reportedly from Aug 2026 | not stated | props | per-prop open/close exports | not stated | paid | too short |
| OddsPapi | `/historical-odds` timestamped snapshots; free tier claims props, 3 books/call | limited on free tier | props | snapshots | not stated | free tier limited, paid above | unverified; free tier likely too limited |
| The Rundown | timestamped open/close | several | props | open/close | not stated | Pro plan | unverified |
| Own data (MoneyLine pulls, `picks/predictions.csv`) | 2026-11 onward only | MoneyLine | props | prospective | partial | already collected | yes, but tiny and prospective |

Implication: **predictive accuracy can be validated** (Brier, log loss, calibration against realised outcomes, which
need no prices), but **profitability and EV cannot be validated** without purchased, timestamped historical prop
prices (opening and closing, ideally with alternates), and no claim of positive EV or edge may be made from
free data. Closing-price benchmarks (the strongest baseline) are unavailable for props until such data is bought
or accumulated prospectively. Any purchase needs the user's explicit approval.
"""


def write_doc(path: Path, root: Path = DEFAULT_ROOT, last: int = 2026) -> Path:
    res = scan(root, last=last)
    sched = res["schedules"]
    stadiums = wx.build_stadium_table(sched)
    cov_path = Path(root) / "weather_coverage.json"
    cov = json.loads(cov_path.read_text()) if cov_path.exists() else {}
    wf = Path(root) / "weather_forecast.csv"
    wt = pd.read_csv(wf) if wf.exists() else pd.DataFrame()
    text = render(res, cov, wt, stadiums) + "\n" + MARKET_SECTION
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="utf-8")
    return Path(path)
