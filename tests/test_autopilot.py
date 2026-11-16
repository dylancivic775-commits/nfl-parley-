import pandas as pd

from nflbet.autopilot import plan

T = lambda s: pd.Timestamp(s, tz="America/New_York").tz_convert("UTC")
SUNDAY = [T("2026-11-15 13:00")] * 8 + [T("2026-11-15 16:05")] * 2 + [T("2026-11-15 16:25")] * 4 + [T("2026-11-15 20:20")]


def test_pre_kickoff_full_pull_for_multi_game_window():
    mode, why = plan(SUNDAY, [], T("2026-11-15 12:22"))
    assert mode == "full" and "8 game" in why


def test_window_not_repriced_after_a_pull():
    assert plan(SUNDAY, [T("2026-11-15 12:20")], T("2026-11-15 12:37"))[0] == "skip"


def test_late_or_skipped_runs_still_catch_the_window():
    # scheduler was late: first run at 12:52 still pulls before the 1 PM kickoff
    assert plan(SUNDAY, [], T("2026-11-15 12:52"))[0] == "full"


def test_too_early_or_too_late_spends_nothing():
    assert plan(SUNDAY, [T("2026-11-15 10:10")], T("2026-11-15 11:07"))[0] == "skip"   # 113 min away
    assert plan(SUNDAY, [T("2026-11-15 10:10")], T("2026-11-15 12:57"))[0] == "skip"   # 3 min away


def test_overlapping_kickoffs_share_one_pull():
    assert plan(SUNDAY, [], T("2026-11-15 15:22"))[0] == "full"                       # 4:05 window
    assert plan(SUNDAY, [T("2026-11-15 15:22")], T("2026-11-15 15:37"))[0] == "skip"  # covers 4:25 too


def test_single_game_window_is_lines_only():
    mode, _ = plan(SUNDAY, [], T("2026-11-15 19:37"))
    assert mode == "lines"


def test_sunday_morning_pull_once():
    assert plan(SUNDAY, [], T("2026-11-15 10:07"))[0] == "full"
    assert plan(SUNDAY, [T("2026-11-15 10:07")], T("2026-11-15 10:22"))[0] == "skip"
    assert plan(SUNDAY, [], T("2026-11-15 08:52"))[0] == "skip"


def test_sunday_morning_pull_can_be_disabled():
    assert plan(SUNDAY, [], T("2026-11-15 10:07"), sunday_morning=False)[0] == "skip"
    assert plan(SUNDAY, [], T("2026-11-15 12:22"), sunday_morning=False)[0] == "full"   # pre-kick pulls unaffected


def test_single_game_endpoints_for_small_windows():
    # TNF/SNF/MNF and small Sunday-late windows -> per-game pulls with props
    assert plan(SUNDAY, [], T("2026-11-15 19:37"), single_max=4)[0] == "single"         # SNF (1 game)
    assert plan(SUNDAY, [], T("2026-11-15 15:22"), single_max=4)[0] == "full"           # 4:05 + 4:25 = 6 games
    small = [T("2026-11-15 16:05")] * 2 + [T("2026-11-15 16:25")] * 2
    assert plan(small, [], T("2026-11-15 15:22"), single_max=4)[0] == "single"           # 4 games: 28 < 30 credits
    assert plan(SUNDAY, [], T("2026-11-15 12:22"), single_max=4)[0] == "full"           # 1 PM slate: bulk
