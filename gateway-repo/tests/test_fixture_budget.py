"""Regression coverage for the fixture spending boundary. All provider calls are mocked."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event

import pytest

from gateway import budget as G
from gateway import fixtures
from gateway import runner
from gateway import client as ML
from test_runner import POLICY, api_env, fake_mlapi

FIXTURE = "2026_13_KC_LA"


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    ledger = tmp_path / "ledger"
    (ledger / ".git").mkdir(parents=True)
    policy = tmp_path / "policy.toml"
    policy.write_text(POLICY)
    now = datetime.now(timezone.utc)
    clock = [now]
    kickoff = (now + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    env = api_env(tmp_path)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    api = fake_mlapi(monkeypatch, kickoff, fixture_id=FIXTURE)
    budget = G.Gateway(policy, ledger / runner.LEDGER_NAME, clock=lambda: clock[0], limits=G.Limits.from_env(env))

    def run(selector, rid, reason="", **kwargs):
        return runner.run(selector, rid, False, ledger, expand_reason=reason, env=env, policy_path=policy,
                          publisher=lambda *_: None, clock=lambda: clock[0], **kwargs)

    return run, budget, api, clock


@pytest.mark.parametrize("selector", [
    "KC", "kc", "Kansas City Chiefs", "Kansas City", "Chiefs", "K.C.", "LA", "LAR", "Rams",
    "Los Angeles Rams", "KC-LAR", "Chiefs @ Rams", "LAR at KC", "kc vs. los angeles rams", FIXTURE,
])
def test_aliases_and_matchup_formats_use_same_fixture(selector, gateway):
    run, budget, api, clock = gateway
    fixture = fixtures.resolve(selector, clock[0], runner.TEAM_ALIASES)
    assert (fixture.id, fixture.away, fixture.home) == (FIXTURE, "KC", "LA")
    assert run(selector, "req-first") == 0
    assert api["bal"] == 4989
    assert budget.status()["spent_by_game"] == {FIXTURE: 11}


def test_duplicate_id_and_opposite_team_do_not_spend_again(gateway):
    run, budget, api, clock = gateway
    assert run("KC", "req-first") == 0
    assert run("LA", "req-second") == 0
    clock[0] += timedelta(hours=3)
    assert run("Rams", "req-first", reason="injury_update") == 0
    assert len(api["paths"]) == 6
    assert budget.status()["spent_by_game"] == {FIXTURE: 11}


def test_fixture_id_does_not_change_with_request_week(monkeypatch):
    from conftest import schedule_row

    monday = datetime(2026, 11, 30, 23, 30, tzinfo=timezone.utc)
    row = schedule_row(datetime(2026, 12, 4, 1, 15, tzinfo=timezone.utc), FIXTURE)
    monkeypatch.setattr(fixtures, "load_schedule", lambda: [row])
    assert fixtures.resolve("KC", monday, runner.TEAM_ALIASES).id == FIXTURE
    assert fixtures.resolve("LA", monday + timedelta(hours=2), runner.TEAM_ALIASES).id == FIXTURE


def test_standard_and_extended_limits_are_shared(gateway, capsys):
    run, budget, api, clock = gateway
    assert run("KC", "req-standard") == 0
    clock[0] += timedelta(minutes=61)
    assert run("LA", "req-over") == 1
    assert "standard 15" in capsys.readouterr().out
    assert run("LA", "req-expanded", reason="injury_update") == 0
    clock[0] += timedelta(minutes=61)
    assert run("Kansas City Chiefs at Los Angeles Rams", "req-over-expanded", reason="injury_update") == 1
    assert "expanded 30" in capsys.readouterr().out
    assert len(api["paths"]) == 12
    assert budget.status()["spent_by_game"] == {FIXTURE: 22}


def test_concurrent_aliases_share_the_outstanding_reservation(gateway, monkeypatch):
    run, budget, api, _ = gateway
    entering_provider = Event()
    release_provider = Event()
    original = ML.urllib.request.urlopen

    def pause_schedule(request, timeout=0):
        if "/events?" in request.full_url:
            entering_provider.set()
            assert release_provider.wait(5)
        return original(request, timeout=timeout)

    monkeypatch.setattr(ML.urllib.request, "urlopen", pause_schedule)
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(run, "KC", "req-first")
        try:
            assert entering_provider.wait(5)
            assert budget.status()["outstanding"] == 1
            second = workers.submit(run, "LA", "req-second")
            assert second.result(timeout=5) == 1
        finally:
            release_provider.set()
        assert first.result(timeout=5) == 0
    assert len(api["paths"]) == 6
    assert budget.status()["spent_by_game"] == {FIXTURE: 11}


def test_wrong_moneyline_fixture_spends_only_reserved_schedule_probe(gateway, monkeypatch):
    run, budget, api, _ = gateway
    original = ML.MoneyLine.events_between

    def other_fixture(self, start, end):
        events = original(self, start, end)
        events[0]["homeTeamName"] = "Los Angeles Chargers"
        return events

    monkeypatch.setattr(ML.MoneyLine, "events_between", other_fixture)
    assert run("KC", "req-first") == 0
    assert api["paths"] == ["/events"]
    assert budget.status()["spent_by_game"] == {FIXTURE: 1}


def test_history_and_rundown_share_same_fixture(gateway):
    run, budget, api, _ = gateway
    assert run("KC", "req-first") == 0
    assert run("XX", "req-hist", mode="history", event_id="evt-001") == 1
    assert run("XX", "req-unknown", mode="history", event_id="evt-unknown") == 1
    assert len(api["paths"]) == 6
    assert budget.status()["spent_by_game"] == {FIXTURE: 11}


def test_legacy_spending_requires_reconciliation(gateway):
    run, budget, api, _ = gateway
    budget.attest_balance(5000, (budget.clock() - timedelta(seconds=30)).isoformat())
    r = budget.authorize("/events", "KC-2026W49")
    budget.reconcile(r, 4999, 1)
    assert run("LA", "req-first") == 1
    assert api["paths"] == []


def test_preflight_budget_does_not_skip_actual_balance_verification(gateway):
    run, budget, api, clock = gateway
    assert run("KC", "req-standard") == 0
    clock[0] += timedelta(minutes=61)
    with pytest.raises(G.GatewayError, match="stale"):
        budget.authorize("/events/evt-001/odds", FIXTURE, expand_reason="injury_update")
    assert len(api["paths"]) == 6
