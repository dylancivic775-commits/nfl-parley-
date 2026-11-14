import numpy as np
import pandas as pd
import pytest

from nflbet.config import load_config
from nflbet.teams import ALL
from nflbet.timeutil import RESULT_DELAY

TEAMS = sorted(ALL)


def make_games(n_weeks=20, season=2025, start="2025-09-07", seed=0, unplayed_last=1):
    """Synthetic schedule: 16 games per week with known team strengths; last week(s) unplayed."""
    rng = np.random.default_rng(seed)
    strength = {t: rng.normal(0, 4) for t in TEAMS}
    rows = []
    t0 = pd.Timestamp(start, tz="UTC") + pd.Timedelta(hours=17)
    for w in range(n_weeks):
        order = rng.permutation(TEAMS)
        for i in range(16):
            h, a = order[2 * i], order[2 * i + 1]
            ko = t0 + pd.Timedelta(days=7 * w)
            played = w < n_weeks - unplayed_last
            mh = 22 + strength[h] / 2 - strength[a] / 2 + 1.0
            ma = 22 + strength[a] / 2 - strength[h] / 2
            hs = float(max(rng.normal(mh, 9), 0)) // 1 if played else np.nan
            as_ = float(max(rng.normal(ma, 9), 0)) // 1 if played else np.nan
            rows.append({"game_id": f"{season}_{w + 1:02d}_{a}_{h}", "season": season, "week": w + 1,
                         "game_type": "REG", "home_team": h, "away_team": a, "kickoff": ko,
                         "result_available_at": ko + RESULT_DELAY, "neutral": 0, "played": played,
                         "home_score": hs, "away_score": as_, "margin": hs - as_, "total_pts": hs + as_,
                         "rest_diff": 0.0, "spread_line": 1.0, "total_line": 44.0})
    return pd.DataFrame(rows)


@pytest.fixture
def games():
    return make_games()


@pytest.fixture
def cfg(tmp_path):
    c = load_config()
    c["general"]["db_path"] = str(tmp_path / "t.sqlite")
    c["general"]["reports_dir"] = str(tmp_path / "reports")
    return c
