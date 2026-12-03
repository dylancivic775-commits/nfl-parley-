"""Export existing gateway-imported FanDuel prices for predict.py. Read-only and offline."""
import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pandas as pd

if __package__:
    from . import paths as P
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from v2 import paths as P

MARKETS = {
    "player_reception_yds": "receiving_yards",
    "player_receptions": "receptions",
    "player_rush_yds": "rushing_yards",
    "player_pass_yds": "passing_yards",
}
COLUMNS = ["kind", "player", "team", "market", "side", "line", "line_type",
           "odds", "timestamp", "sportsbook"]


def export(game, db, player_games, now, max_age_minutes=45):
    """Use the latest gateway import for this unstarted fixture, with timestamp and role checks."""
    with closing(sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        snapshots = pd.read_sql_query(
            """SELECT s.* FROM odds_snapshots AS s
               JOIN ingestion_log AS i ON i.id = s.ingestion_id
               WHERE s.game_id = ? AND s.source = 'moneyline'
                 AND i.location = 'gateway' AND s.is_demo = 0""",
            connection, params=(game,),
        )
    if snapshots.empty:
        return pd.DataFrame(columns=COLUMNS)
    for column in ("ingested_at", "provider_fetched_at", "commence_time"):
        snapshots[column] = pd.to_datetime(snapshots[column], utc=True, errors="coerce", format="mixed")
    snapshots = snapshots[snapshots.ingested_at.le(now)]
    latest = snapshots.ingested_at.max()
    fresh = snapshots[
        snapshots.ingested_at.eq(latest) & snapshots.commence_time.gt(now)
        & snapshots.book.eq("fanduel") & snapshots.market.isin(MARKETS)
        & snapshots.outcome.isin(["over", "under"])
    ].copy()
    price_time = fresh.provider_fetched_at.fillna(fresh.ingested_at)
    # A verified provider poll may confirm a price whose last change was earlier.
    fresh["timestamp"] = price_time
    cutoff = now - pd.Timedelta(minutes=max_age_minutes)
    fresh = fresh[price_time.between(cutoff, now) & fresh.ingested_at.between(cutoff, now)]
    fresh = fresh[fresh.point.mod(1).eq(0.5) & fresh.price_american.abs().ge(100)]
    if fresh.empty:
        return pd.DataFrame(columns=COLUMNS)
    season, week, away, home = game.split("_")
    roster = pd.read_parquet(player_games, columns=["season", "week", "name", "team", "status"])
    roster = roster[
        roster.season.eq(int(season)) & roster.week.lt(int(week))
        & roster.status.isin(["played_with_stats", "played_zero_stats"])
    ].dropna(subset=["name"])
    roster = roster.sort_values("week").drop_duplicates("name", keep="last")
    teams = roster.set_index("name").team
    fresh["team"] = fresh.player.map(teams)
    fresh = fresh[fresh.team.isin([away, home])]
    fresh = fresh.rename(columns={"outcome": "side", "point": "line", "price_american": "odds"})
    fresh["market"] = fresh.market.map(MARKETS)
    fresh["odds"] = fresh.odds.astype(int)
    return fresh.assign(kind="prop", line_type="main", sportsbook="FanDuel")[COLUMNS].drop_duplicates()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", required=True, help="nflverse game ID")
    parser.add_argument("--db", default=str(Path(P.DATA) / "rundown.sqlite"))
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        rows = export(args.game, args.db, P.PLAYER_GAMES, pd.Timestamp.now(tz="UTC"))
    except (OSError, ValueError, sqlite3.Error, pd.errors.DatabaseError) as error:
        parser.exit(1, f"Gateway price export unavailable ({type(error).__name__}).\n")
    if rows.empty:
        parser.exit(1, "No fresh supported FanDuel lines for this game from the gateway cache.\n")
    rows.to_csv(args.out, index=False)
    print(f"Exported {len(rows)} fresh FanDuel prices to {args.out}.")


if __name__ == "__main__":
    main()
