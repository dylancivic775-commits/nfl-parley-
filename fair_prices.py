"""
Fair-price sheet: the research model with NO odds feed.

For every skill player in this week's games it asks the same research model the
bot uses (game logs, snap role, matchup, game script, weather, injuries, plus
Athena if reachable) how likely each side of a few common lines is, and prints
the worst price that is still worth taking:

    Samaje Perine  Under 1.5 receptions   76%   take it at -270 or better

You compare that with the price in the FanDuel app. Nothing here knows what
the sportsbook is offering, so it cannot tell you a price is available.

  python fair_prices.py                      # next 3 days of games, print only
  python fair_prices.py --webhook URL        # also post to Discord
  python fair_prices.py --no-athena --no-weather   # offline-ish quick run
"""
import argparse
import json
import math
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from research import Research, TEAM_ABBR, TEAM_ABBR_SR, _num

FULL = {}
for _name, _abbr in TEAM_ABBR.items():
    FULL.setdefault(_abbr, _name)

# market -> (stat column, volume column, min recent volume, line step, positions)
MARKETS = {
    "player_receptions": ("receptions", "targets", 2.0, 1.0, {"WR", "TE", "RB"}),
    "player_reception_yds": ("receiving_yards", "targets", 3.0, 5.0, {"WR", "TE", "RB"}),
    "player_rush_attempts": ("carries", "carries", 5.0, 1.0, {"RB"}),
    "player_rush_yds": ("rushing_yards", "carries", 5.0, 5.0, {"RB"}),
}
LABEL = {"player_receptions": "receptions", "player_reception_yds": "receiving yds",
         "player_rush_attempts": "rush attempts", "player_rush_yds": "rushing yds"}
SAFETY = 0.03  # shave the probability before quoting a price: these are estimates


def american(p: float) -> int:
    p = min(max(p, 0.02), 0.98)
    return int(round(-100 * p / (1 - p))) if p >= 0.5 else int(round(100 * (1 - p) / p))


def fmt_price(a: int) -> str:
    return f"+{a}" if a > 0 else str(a)


def kickoff_utc(g: dict) -> datetime:
    t = (g.get("gametime") or "13:00").strip() or "13:00"
    local = datetime.strptime(f"{g['gameday']} {t}", "%Y-%m-%d %H:%M")
    return local.replace(tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)


def ladder(mean: float, step: float) -> list:
    """Three x.5 lines around the player's recent average."""
    if step == 1.0:
        c = math.floor(mean)
        lines = [c - 1 + 0.5, c + 0.5, c + 1 + 0.5]
    else:
        c = round(mean / step) * step
        lines = [c - step + 0.5, c + 0.5, c + step + 0.5]
    return [x for x in lines if x > 0]


def players_for(research: Research, team: str) -> list:
    out = []
    for name, weeks in research.stats.items():
        if not weeks:
            continue
        latest = max(weeks)
        if weeks[latest].get("team") == team and research.pos.get(name) in {"WR", "TE", "RB", "FB"}:
            out.append((name, weeks, latest))
    return out


def role_share(research: Research, name: str) -> float:
    """Median offensive snap share over his last 3 games (0 if unknown)."""
    snaps = research.snaps.get(name, {})
    recent = sorted(_num(snaps[w]["offense_pct"]) for w in sorted(snaps)[-3:])
    return recent[len(recent) // 2] if recent else 0.0


def teammates_out(research: Research, team: str, week: int) -> list:
    """Main pass-catchers/runners on this team who are Out or Doubtful this week:
    [(name, targets per game, carries per game)]. Their work goes to teammates."""
    outs = []
    for name, weeks, latest in players_for(research, team):
        last4 = sorted(weeks)[-4:]
        tgt = sum(_num(weeks[w].get("targets")) for w in last4) / len(last4)
        car = sum(_num(weeks[w].get("carries")) for w in last4) / len(last4)
        if tgt < 5 and car < 10:
            continue
        status = research.injuries.get((name, team, week), "")
        sr = research.sr_injuries.get(name)
        if sr and sr["status"] and TEAM_ABBR_SR.get(sr["team"], sr["team"]) == team:
            status = sr["status"]
        if status in ("Out", "Doubtful"):
            outs.append((name.title(), tgt, car))
    return outs


def candidates(research: Research, game: dict, min_p: float, max_p: float,
               min_snaps: float) -> list:
    home, away = FULL.get(game["home_team"]), FULL.get(game["away_team"])
    if not home or not away:
        return []
    ko = kickoff_utc(game)
    rows = []
    for team in (game["home_team"], game["away_team"]):
        outs = teammates_out(research, team, int(game["week"]))
        for name, weeks, latest in players_for(research, team):
            pos = research.pos.get(name, "")
            pos = "RB" if pos == "FB" else pos
            if role_share(research, name) < min_snaps:
                continue  # barely plays: a line on him isn't worth researching
            last4 = sorted(weeks)[-4:]
            for market, (stat, vol_col, vol_min, step, positions) in MARKETS.items():
                if pos not in positions:
                    continue
                vol = sum(_num(weeks[w].get(vol_col)) for w in last4) / len(last4)
                if vol < vol_min:
                    continue
                mean = sum(_num(weeks[w].get(stat)) for w in last4) / len(last4)
                entries, note = [], ""
                missing = [n for n, t, c in outs if n.lower() != name
                           and ((t >= 5) if vol_col == "targets" else (c >= 10))]
                for line in ladder(mean, step):
                    for side in ("Under", "Over"):
                        if missing and side == "Under":
                            continue  # a teammate's work is up for grabs: no Unders
                        try:
                            res = research.check(market, name.title(), side, line, home, away, ko)
                        except Exception:
                            continue
                        p = res.get("prob")
                        if p is None or not (min_p <= p <= max_p):
                            continue
                        entries.append({"side": side, "line": line, "p": p})
                        note = note or res.get("note", "")
                if missing and entries:
                    note += " | ⚠ " + ", ".join(missing) + " out: more work for him"
                if entries:
                    rows.append({"player": name.title(), "team": team, "market": market,
                                 "entries": sorted(entries, key=lambda e: -e["p"]),
                                 "note": note, "game": f"{game['away_team']} @ {game['home_team']}",
                                 "ko": ko})
    return rows


def build_report(rows: list, top: int) -> str:
    # Rank by how sure the model is of the best line it likes for each player.
    rows = sorted(rows, key=lambda r: -r["entries"][0]["p"])[:top]
    ny = ZoneInfo("America/New_York")
    out = [f"NFL FAIR-PRICE SHEET ({datetime.now(ny):%a %b %d})",
           "No odds feed. Compare each line with the FanDuel app: bet it only if the price there "
           "pays at least the 'min' shown. Probabilities are estimates.", ""]
    if not rows:
        out.append("No props cleared the research filters for these games.")
    for r in rows:
        parts = []
        for e in r["entries"][:3]:
            take = american(max(e["p"] - SAFETY, 0.05))
            parts.append(f"{e['side']} {e['line']:g} {e['p']:.0%} (min {fmt_price(take)})")
        out.append(f"{r['player']} ({r['team']}) {LABEL[r['market']]}: " + " | ".join(parts))
        out.append(f"   {r['game']} {r['ko'].astimezone(ny):%a %-I:%M%p} | {r['note']}")
    out += ["", f"'min' = break-even price after shaving {SAFETY:.0%} off for model error "
                "(-270 or a bigger plus number is fine; -300 is not). The model uses this season's stats, "
                "so it does not know about trades or new roles: sanity-check those. Check inactives before kickoff."]
    return "\n".join(out)


def send_webhook(url: str, text: str) -> None:
    chunks, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > 1800:
            chunks.append(cur)
            cur = ""
        cur += line + "\n"
    if cur.strip():
        chunks.append(cur)
    for c in chunks:
        req = urllib.request.Request(
            url, data=json.dumps({"content": c, "username": "NFL fair prices"}).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "nfl-parlay-bot/4.0"})
        try:
            urllib.request.urlopen(req, timeout=20).read()
        except Exception as e:
            print(f"[webhook] failed: {e}")
            return
    print(f"[webhook] sent ({len(chunks)} message{'s' if len(chunks) > 1 else ''})")


def main() -> int:
    ap = argparse.ArgumentParser(description="Research-only fair prices, no odds feed.")
    ap.add_argument("--days", type=int, default=3, help="games in the next N days")
    ap.add_argument("--min-prob", type=float, default=0.60)
    ap.add_argument("--max-prob", type=float, default=0.80,
                    help="skip lines so lopsided no book would offer a sane price")
    ap.add_argument("--min-snaps", type=float, default=0.25,
                    help="minimum recent offensive snap share (0.25 = 25%) to research a player")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--webhook")
    ap.add_argument("--no-athena", action="store_true")
    ap.add_argument("--no-weather", action="store_true")
    ap.add_argument("--no-sportradar", action="store_true")
    ap.add_argument("--research-data", help="folder of local nflverse CSVs (testing)")
    a = ap.parse_args()

    now = datetime.now(timezone.utc)
    season = now.year if now.month >= 3 else now.year - 1
    athena = None
    if not a.no_athena:
        from athena import Athena
        athena = Athena()
    sr = None
    if not a.no_sportradar and os.environ.get("SPORTRADAR_API_KEY"):
        try:
            from sportradar import Sportradar
            sr = Sportradar()
        except Exception as e:
            print(f"[sportradar] skipped ({e})")
    research = Research(season, data_dir=a.research_data, weather=not a.no_weather,
                        athena=athena, sportradar=sr)

    horizon = now + timedelta(days=a.days)
    games = [g for g in research.games
             if g["home_score"] in ("", "NA") and now - timedelta(hours=4) <= kickoff_utc(g) <= horizon]
    print(f"[fair] {len(games)} games in the next {a.days} days")
    rows = []
    for g in games:
        rows += candidates(research, g, a.min_prob, a.max_prob, a.min_snaps)
    report = build_report(rows, a.top)
    print(report)
    if a.webhook:
        send_webhook(a.webhook, report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
