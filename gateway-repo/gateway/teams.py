"""Team identifiers. nflverse abbreviations are canonical."""
from __future__ import annotations

from typing import Optional

FULL_TO_ABBR = {
    "Arizona Cardinals": "ARI", "Atlanta Falcons": "ATL", "Baltimore Ravens": "BAL",
    "Buffalo Bills": "BUF", "Carolina Panthers": "CAR", "Chicago Bears": "CHI",
    "Cincinnati Bengals": "CIN", "Cleveland Browns": "CLE", "Dallas Cowboys": "DAL",
    "Denver Broncos": "DEN", "Detroit Lions": "DET", "Green Bay Packers": "GB",
    "Houston Texans": "HOU", "Indianapolis Colts": "IND", "Jacksonville Jaguars": "JAX",
    "Kansas City Chiefs": "KC", "Las Vegas Raiders": "LV", "Los Angeles Chargers": "LAC",
    "Los Angeles Rams": "LA", "Miami Dolphins": "MIA", "Minnesota Vikings": "MIN",
    "New England Patriots": "NE", "New Orleans Saints": "NO", "New York Giants": "NYG",
    "New York Jets": "NYJ", "Philadelphia Eagles": "PHI", "Pittsburgh Steelers": "PIT",
    "San Francisco 49ers": "SF", "Seattle Seahawks": "SEA", "Tampa Bay Buccaneers": "TB",
    "Tennessee Titans": "TEN", "Washington Commanders": "WAS",
}
ABBR_TO_FULL = {v: k for k, v in FULL_TO_ABBR.items()}
# Other spellings seen in feeds, and historical franchise codes mapped to the current franchise.
ALIASES = {
    "LAR": "LA", "WSH": "WAS", "JAC": "JAX", "OAK": "LV", "SD": "LAC", "STL": "LA",
    "Washington Football Team": "WAS", "Washington Redskins": "WAS", "Oakland Raiders": "LV",
    "San Diego Chargers": "LAC", "St. Louis Rams": "LA", "St Louis Rams": "LA",
}
ALL = set(ABBR_TO_FULL)


def to_abbr(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    n = str(name).strip()
    if n in ALL:
        return n
    if n in FULL_TO_ABBR:
        return FULL_TO_ABBR[n]
    if n in ALIASES:
        return ALIASES[n]
    if n.upper() in ALL:
        return n.upper()
    if n.upper() in ALIASES:
        return ALIASES[n.upper()]
    return None
