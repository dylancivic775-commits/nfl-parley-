"""Gateway cycle-2 tests: owner limits, expansion, daily cap, Actions runtime, write-ahead, encryption, request client,
workflow structure. Everything is mocked: no network, no subprocess to GitHub, zero paid credits."""
import importlib.util
import io
import json
import re
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from gateway import runner as AX
from gateway import crypt
from gateway import budget as G
from gateway import client as ML

ROOT = Path(__file__).resolve().parents[1]
POLICY = (ROOT / "config" / "moneyline_authorization.toml").read_text()
T0 = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
LIMIT_ENV = {"MAX_CREDITS_PER_GAME": "15", "EXPANDED_MAX_CREDITS_PER_GAME": "30", "MAX_CREDITS_PER_DAY": "100",
             "MIN_RESERVE": "150",
             "EXPANSION_REASONS": "injury_update,qb_change,line_movement,near_kickoff_refresh,alt_ladders"}
DATA_KEY = "unit-test-data-key-0123456789"


class Clock:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


@pytest.fixture(autouse=True)
def runtime(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("MONEYLINE_GATEWAY_RUNTIME", "actions")
    for k, v in LIMIT_ENV.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def env(tmp_path):
    pol = tmp_path / "policy.toml"
    pol.write_text(POLICY)
    clock = Clock()
    gw = G.Gateway(pol, tmp_path / "ledger.jsonl", clock)        # limits read from the environment, like production
    gw.attest_balance(5000, clock().isoformat())
    return types.SimpleNamespace(gw=gw, clock=clock, pol=pol, tmp=tmp_path)


def pull(gw, game, path, bal, cost, reason=None, first=True):
    r = gw.authorize(path, game, expand_reason=reason, first=first)
    return gw.reconcile(r, remaining=bal, cost=cost)


def spend(env, game, n, start):
    """n 1-credit injury calls for ``game``; returns the new balance."""
    b = start
    for i in range(n):
        b -= 1
        pull(env.gw, game, f"/teams/{game}{i}x/injuries", b, 1, first=False)
    return b


# ---------------------------------------------------------------- limits and expansion
def test_standard_15_then_refused_without_reason(env):
    b = spend(env, "KC", 15, 5000)
    with pytest.raises(G.GatewayError, match="standard 15.*expand_reason"):
        pull(env.gw, "KC", "/teams/z/injuries", b - 1, 1, first=False)


def test_expansion_only_with_allowlisted_reason_up_to_30(env):
    b = spend(env, "KC", 15, 5000)
    with pytest.raises(G.GatewayError, match="not allowlisted"):
        env.gw.authorize("/teams/q/injuries", "KC", expand_reason="because", first=False)
    for i in range(15):                                   # 16..30 with an allowlisted reason
        b -= 1
        pull(env.gw, "KC", f"/teams/e{i}/injuries", b, 1, reason="injury_update", first=False)
    assert env.gw.status()["spent_by_game"]["KC"] == 30
    with pytest.raises(G.GatewayError, match="expanded 30"):
        env.gw.authorize("/teams/over/injuries", "KC", expand_reason="injury_update", first=False)


def test_manual_approval_message_and_no_override_input(env):
    b = spend(env, "KC", 15, 5000)
    with pytest.raises(G.GatewayError, match="owner raises the GitHub environment variable"):
        env.gw.authorize("/teams/z/injuries", "KC", first=False)
    assert "override" not in (ROOT / ".github/workflows/moneyline-gateway.yml").read_text().replace("no override", "")


def test_daily_100_across_games(env):
    b, n = 5000, 0
    for g in range(7):                                    # 7 games x 15 = 105 > 100
        game = f"G{g}"
        for i in range(15):
            try:
                b -= 1
                pull(env.gw, game, f"/teams/{game}-{i}/injuries", b, 1, first=False)
                n += 1
            except G.GatewayError as e:
                assert "daily maximum of 100" in str(e)
                break
    assert n == 100 and env.gw.status()["spent_today"] == 100


def test_daily_total_resets_next_utc_day(env):
    spend(env, "A", 15, 5000); spend(env, "B", 15, 4985); spend(env, "C", 15, 4970)
    spend(env, "D", 15, 4955); spend(env, "E", 15, 4940); spend(env, "F", 15, 4925); spend(env, "H", 10, 4910)
    with pytest.raises(G.GatewayError, match="daily"):
        env.gw.authorize("/teams/n/injuries", "I", first=False)
    env.clock.t += timedelta(days=1)
    env.gw.attest_balance(4800, env.clock().isoformat())
    env.gw.authorize("/teams/n/injuries", "I", first=False)


def test_reserve_floor_from_owner_variable(env, monkeypatch):
    env.gw.attest_balance(153, (T0 + timedelta(minutes=1)).isoformat())
    env.clock.t += timedelta(minutes=1)
    env.gw.authorize("/events", "KC")                                  # 153 - 1 >= 150
    with pytest.raises(G.GatewayError, match="reserve"):
        env.gw.authorize("/events/e/odds", "KC", first=False)         # 153 - (1 + 3) < 150
    monkeypatch.setenv("MIN_RESERVE", "100")                           # owner lowers it: effective without a code change
    env.gw.authorize("/events/e/odds", "KC", first=False)


def test_limit_variable_change_takes_effect_without_code_change(env, monkeypatch):
    b = spend(env, "KC", 15, 5000)
    monkeypatch.setenv("MAX_CREDITS_PER_GAME", "20")
    pull(env.gw, "KC", "/teams/more/injuries", b - 1, 1, first=False)


@pytest.mark.parametrize("name,val", [
    ("MAX_CREDITS_PER_GAME", None), ("EXPANDED_MAX_CREDITS_PER_GAME", None), ("MAX_CREDITS_PER_DAY", None),
    ("MIN_RESERVE", None), ("EXPANSION_REASONS", None),
    ("MAX_CREDITS_PER_GAME", "abc"), ("MAX_CREDITS_PER_GAME", "-1"), ("MAX_CREDITS_PER_GAME", "1.5"),
    ("MAX_CREDITS_PER_GAME", "0"), ("MAX_CREDITS_PER_GAME", "5000"), ("MAX_CREDITS_PER_DAY", "100000"),
    ("MAX_CREDITS_PER_DAY", "20"), ("EXPANDED_MAX_CREDITS_PER_GAME", "10"), ("MIN_RESERVE", "x"),
    ("EXPANSION_REASONS", "Bad Reason!"), ("EXPANSION_REASONS", ""), ("MAX_RETRIES", "9")])
def test_invalid_or_missing_limit_variables_fail_closed(env, monkeypatch, name, val):
    if val is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, val)
    with pytest.raises(G.GatewayError):
        env.gw.authorize("/events", "KC")
    with pytest.raises(G.GatewayError):
        G.Limits.from_env()


def test_effective_limits_recorded_in_every_record(env):
    pull(env.gw, "KC", "/events", 4999, 1)
    with pytest.raises(G.GatewayError):
        env.gw.authorize("/events", "KC")
    rows = [json.loads(x) for x in env.gw.ledger.read_text().splitlines()]
    assert [r["type"] for r in rows] == ["attest", "reserve", "reconcile", "refuse"][:len(rows)]
    for r in rows[1:]:
        assert r["limits"]["per_game"] == 15 and r["limits"]["expanded"] == 30 and r["limits"]["per_day"] == 100


def test_redundant_refresh_window(env):
    pull(env.gw, "KC", "/events", 4999, 1)                              # successful pull at T0
    env.clock.t = T0 + timedelta(minutes=10)
    with pytest.raises(G.GatewayError, match="redundant expansion"):
        env.gw.authorize("/events", "KC", expand_reason="line_movement")          # inside the 30 min cache window
    env.clock.t = T0 + timedelta(minutes=35)
    with pytest.raises(G.GatewayError, match="at least 60"):
        env.gw.authorize("/events", "KC", expand_reason="injury_update")          # refresh reasons need 60 min
    with pytest.raises(G.GatewayError, match="at least 60"):
        env.gw.authorize("/events", "KC", expand_reason="qb_change")
    env.gw.attest_balance(4990, env.clock().isoformat())                    # balance went stale: owner re-attests
    r = env.gw.authorize("/events", "KC", expand_reason="line_movement")       # outside the cache window: allowed
    env.gw.reconcile(r, 4989, 1)
    env.clock.t = T0 + timedelta(minutes=100)
    env.gw.attest_balance(4990, env.clock().isoformat())
    env.gw.authorize("/events/x/odds", "KC", expand_reason="near_kickoff_refresh")


def test_expansion_reason_redundancy_checked_once_per_run(env):
    session_gw = env.gw
    pull(session_gw, "KC", "/events", 4999, 1)
    env.clock.t = T0 + timedelta(minutes=70)
    session_gw.attest_balance(4999, env.clock().isoformat())
    with session_gw.session("KC", "injury_update") as s:
        r1 = s.authorize("/events"); s.reconcile(r1, 4998, 1)
        r2 = s.authorize("/events/e/odds"); s.reconcile(r2, 4995, 3)       # later call: no redundancy refusal


# ---------------------------------------------------------------- retries, F5, F6, F8
class FakeResp(io.BytesIO):
    def __init__(self, raw, headers):
        super().__init__(raw)
        self.headers = headers

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def api_with(monkeypatch, responder):
    calls = []

    def fake(req, timeout=0):
        calls.append(req.full_url)
        return responder(req)
    monkeypatch.setattr(ML.urllib.request, "urlopen", fake)
    monkeypatch.setattr(ML.time, "sleep", lambda s: None)
    return ML.MoneyLine(key="dummy-key-not-real"), calls


def http_429(req, headers=None):
    return (_ for _ in ()).throw(ML.urllib.error.HTTPError(req.full_url, 429, "slow", headers or {}, io.BytesIO(b"{}")))


def test_retries_are_reserved_and_counted(env, monkeypatch):
    hdr = {"X-Credits-Remaining": "4999", "X-Credits-Cost": "1"}
    n = {"i": 0}

    def responder(req):
        n["i"] += 1
        if n["i"] == 1:
            raise ML.urllib.error.HTTPError(req.full_url, 429, "slow", hdr, io.BytesIO(b"{}"))
        return FakeResp(b'{"success": true, "data": []}', {"X-Credits-Remaining": "4998", "X-Credits-Cost": "1"})
    api, calls = api_with(monkeypatch, responder)
    with env.gw.session("KC"):
        api.events_between("a", "b")
    rows = [json.loads(x) for x in env.gw.ledger.read_text().splitlines()]
    assert sum(r["type"] == "reserve" for r in rows) == 2 and len(calls) == 2
    assert env.gw.status()["spent_by_game"]["KC"] == 2


def test_no_retry_beyond_max_retries(env, monkeypatch):
    api, calls = api_with(monkeypatch, lambda req: http_429(req, {"X-Credits-Remaining": "4999", "X-Credits-Cost": "1"}))
    monkeypatch.setenv("MAX_RETRIES", "0")
    with env.gw.session("KC"):
        with pytest.raises(ML.MoneyLineError):
            api.events_between("a", "b")
    assert len(calls) == 1


def test_f5_invalid_json_body_reconciles_once_and_ledger_stays_usable(env, monkeypatch):
    api, calls = api_with(monkeypatch, lambda req: FakeResp(b"<html>not json", {"X-Credits-Remaining": "4999", "X-Credits-Cost": "1"}))
    with env.gw.session("KC"):
        with pytest.raises(ML.MoneyLineError, match="not valid JSON"):
            api.events_between("a", "b")
    rows = [json.loads(x) for x in env.gw.ledger.read_text().splitlines()]
    assert sum(r["type"] == "reconcile" for r in rows) == 1
    st = env.gw.status()
    assert st["spent_by_game"] == {"KC": 1} and st["balance"] == 4999
    env.gw.authorize("/events/e/odds", "KC")                               # later request still works


def test_f5_duplicate_reconcile_never_double_counts(env):
    r = env.gw.authorize("/events/e/odds", "KC")
    env.gw.reconcile(r, 4997, 3)
    assert env.gw.reconcile(r, 4997, 3)["duplicate"] is True
    rows = env.gw.ledger.read_text().splitlines()
    dup = [x for x in rows if '"type": "reconcile"' in x][0]
    with open(env.gw.ledger, "a") as f:                                    # hand-injected duplicate record
        f.write(dup + "\n")
    st = env.gw.status()
    assert st["spent_by_game"] == {"KC": 3} and st["balance"] == 4997
    env.gw.authorize("/events/e/player-props", "KC")                       # ledger is not bricked


def test_f6_balance_increase_is_suspicious_until_newer_attestation(env):
    r = env.gw.authorize("/events/e/odds", "KC")
    rec = env.gw.reconcile(r, remaining=5000 + 4500, cost=3)               # a top-up/charge happened
    assert "rose" in rec["suspicious"]
    with pytest.raises(G.GatewayError, match="suspicious"):
        env.gw.authorize("/events/e/player-props", "KC")
    assert env.gw.attest_balance(9000, T0.isoformat()) is False             # not newer: ignored
    with pytest.raises(G.GatewayError, match="suspicious"):
        env.gw.authorize("/events/e/player-props", "KC")
    env.clock.t += timedelta(minutes=5)
    assert env.gw.attest_balance(9500, env.clock().isoformat()) is True
    env.gw.authorize("/events/e/player-props", "KC")


def test_f6_unexplained_drop_is_suspicious(env):
    r = env.gw.authorize("/events/e/odds", "KC")
    rec = env.gw.reconcile(r, remaining=4900, cost=3)                      # cost 3 but balance fell 100
    assert "does not match" in rec["suspicious"]
    with pytest.raises(G.GatewayError, match="suspicious"):
        env.gw.authorize("/events/e/player-props", "KC")
    types_ = [json.loads(x)["type"] for x in env.gw.ledger.read_text().splitlines()]
    assert "alert" in types_


def test_f6_small_difference_within_tolerance_is_fine(env):
    r = env.gw.authorize("/events/e/odds", "KC")
    assert "suspicious" not in env.gw.reconcile(r, remaining=4996, cost=3)  # 1 credit off, tolerance 2


def test_f8_two_containers_unaccounted_spend_is_flagged(env, tmp_path):
    """Container A spends through its own ledger copy; container B (stale copy) sees the lower balance at its probe."""
    shutil_copy = (env.gw.ledger).read_text()
    ledger_b = tmp_path / "b.jsonl"
    ledger_b.write_text(shutil_copy)
    gw_b = G.Gateway(env.pol, ledger_b, env.clock)
    for i in range(3):                                                      # A: 3 spends B does not know about
        pull(env.gw, "KC", f"/teams/a{i}/injuries", 4999 - i, 1, first=False)
    r = gw_b.authorize("/events", "KC")
    rec = gw_b.reconcile(r, remaining=4996, cost=1)                         # real balance 4996, B expected 4999
    assert rec.get("suspicious") and "does not match" in rec["suspicious"]
    with pytest.raises(G.GatewayError, match="suspicious"):
        gw_b.authorize("/events/e/odds", "KC")


def test_f8_gitattributes_union_merge_for_ledger():
    ga = (ROOT / ".gitattributes").read_text()
    assert "moneyline_audit.jsonl merge=union" in ga


# ---------------------------------------------------------------- write-ahead, crash recovery, runtime
def test_write_ahead_publish_happens_before_paid_call(env, monkeypatch):
    order = []
    env.gw.publisher = lambda path, msg: order.append(("publish", msg.split()[0]))
    api, calls = api_with(monkeypatch, lambda req: order.append(("http", "")) or
                          FakeResp(b'{"success": true, "data": []}', {"X-Credits-Remaining": "4999", "X-Credits-Cost": "1"}))
    with env.gw.session("KC"):
        api.events_between("a", "b")
    assert order[0] == ("publish", "reserve") and order[1] == ("http", "")


def test_publish_failure_means_no_paid_call(env, monkeypatch):
    def boom(path, msg):
        raise RuntimeError("push rejected")
    env.gw.publisher = boom
    api, calls = api_with(monkeypatch, lambda req: FakeResp(b"{}", {}))
    with env.gw.session("KC"):
        with pytest.raises(ML.MoneyLineError, match="write-ahead"):
            api.events_between("a", "b")
    assert calls == []
    st = env.gw.status()
    assert st["outstanding"] == 0 and st["spent_by_game"] == {}              # cancelled, not spent


def test_crash_between_call_and_reconcile_counts_max_and_needs_attestation(env):
    env.gw.authorize("/events/e/odds", "KC")                                 # process dies here
    env.clock.t += timedelta(minutes=20)
    st = env.gw.status()
    assert st["spent_by_game"]["KC"] == 3 and st["unverified"] is True
    with pytest.raises(G.GatewayError, match="could not be verified"):
        env.gw.authorize("/events/e/player-props", "KC")
    env.gw.attest_balance(4990, env.clock().isoformat())
    env.gw.authorize("/events/e/player-props", "KC")


def test_client_refuses_outside_actions(env, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS")
    api, calls = api_with(monkeypatch, lambda req: FakeResp(b"{}", {}))
    with env.gw.session("KC"):
        with pytest.raises(ML.MoneyLineError, match="only in the gateway workflow"):
            api.events_between("a", "b")
    monkeypatch.setenv("GITHUB_ACTIONS", "true"); monkeypatch.setenv("MONEYLINE_GATEWAY_RUNTIME", "local")
    with env.gw.session("KC"):
        with pytest.raises(ML.MoneyLineError, match="only in the gateway workflow"):
            api.events_between("a", "b")
    assert calls == []


# ---------------------------------------------------------------- encryption and the Actions runner
def test_encryption_round_trip_and_tamper():
    blob = crypt.encrypt(b'{"odds": [1,2,3]}', DATA_KEY)
    assert b"odds" not in blob and crypt.decrypt(blob, DATA_KEY) == b'{"odds": [1,2,3]}'
    with pytest.raises(crypt.CryptError):
        crypt.decrypt(blob, "another-key-0123456789")
    with pytest.raises(crypt.CryptError):
        crypt.decrypt(blob[:-1] + bytes([blob[-1] ^ 1]), DATA_KEY)
    with pytest.raises(crypt.CryptError):
        crypt.encrypt(b"x", "short")


def actions_env(tmp_path, **extra):
    d = {"GITHUB_ACTIONS": "true", "MONEYLINE_GATEWAY_RUNTIME": "actions", "MONEYLINE_API_KEY": "sekret-key-value-123456",
         "DATA_KEY": DATA_KEY, "GITHUB_WORKSPACE": str(tmp_path), "ATTESTED_BALANCE": "5000", "ATTESTED_AT": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
         **LIMIT_ENV}
    d.update(extra)
    return d


def test_dry_run_checks_everything_and_makes_no_paid_call_or_publish(tmp_path, monkeypatch, capsys):
    (tmp_path / "ledger" / ".git").mkdir(parents=True)
    pol = tmp_path / "p.toml"; pol.write_text(POLICY)
    calls, pubs = [], []
    monkeypatch.setattr(ML.urllib.request, "urlopen", lambda *a, **k: calls.append(a))
    rc = AX.run("KC", "req12345", True, tmp_path / "ledger", env=actions_env(tmp_path), policy_path=pol,
                publisher=lambda p, m: pubs.append(m), pull=lambda api, team, now: calls.append("pull"))
    out = capsys.readouterr().out
    assert rc == 0 and calls == [] and pubs == []
    for name in ("runtime", "secret MONEYLINE_API_KEY present", "encryption round trip", "limits parsed", "ledger branch",
                 "policy enabled", "budget preflight", "DRY RUN complete"):
        assert name in out
    assert "sekret-key-value-123456" not in out and DATA_KEY not in out


@pytest.mark.parametrize("bad", [{"MONEYLINE_API_KEY": ""}, {"DATA_KEY": "short"}, {"MAX_CREDITS_PER_DAY": "abc"},
                                 {"GITHUB_ACTIONS": "false"}, {"ATTESTED_BALANCE": "ten"}])
def test_dry_run_fails_closed_on_bad_configuration(tmp_path, bad, capsys):
    (tmp_path / "ledger" / ".git").mkdir(parents=True)
    pol = tmp_path / "p.toml"; pol.write_text(POLICY)
    rc = AX.run("KC", "req12345", True, tmp_path / "ledger", env=actions_env(tmp_path, **bad), policy_path=pol, publisher=lambda p, m: None)
    assert rc == 1 and "REFUSED" in capsys.readouterr().out




def test_cache_fresh_in_actions_makes_no_paid_call(tmp_path, monkeypatch, capsys):
    (tmp_path / "ledger" / ".git").mkdir(parents=True)
    pol = tmp_path / "p.toml"; pol.write_text(POLICY)
    gw = G.Gateway(pol, tmp_path / "ledger" / "moneyline_audit.jsonl")
    gw.attest_balance(5000, (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat())
    key = "2026_13_KC_BUF"
    r = gw.authorize("/events", key); gw.reconcile(r, 4999, 1)
    calls = []
    rc = AX.run("KC", "req99999", False, tmp_path / "ledger", env=actions_env(tmp_path, ATTESTED_BALANCE="", ATTESTED_AT=""),
                policy_path=pol, publisher=lambda p, m: calls.append(m), pull=lambda api, team, now: calls.append("pull"))
    assert rc == 0 and calls == [] and "CACHE FRESH" in capsys.readouterr().out


# ---------------------------------------------------------------- agent request client (mocked gh / git)






















# ---------------------------------------------------------------- workflow, hash, wrappers
WF = ROOT / ".github" / "workflows" / "moneyline-gateway.yml"


def test_workflow_text_structure():
    t = WF.read_text()
    assert re.search(r"^on:\n  workflow_dispatch:", t, re.M)
    for forbidden in ("schedule:", "push:", "pull_request", "issues:", "workflow_run", "cron"):
        assert forbidden not in t
    assert "environment: moneyline-paid" in t and "group: moneyline-credits" in t and "cancel-in-progress: false" in t
    assert re.search(r"permissions:\n  contents: write\b", t) and t.count("permissions:") == 1
    assert "refs/heads/main" in t and "GATEWAY_CODE_SHA256" in t and "code-hash" in t and "ops/moneyline-ledger" in t
    assert "repository:" not in t and "nflbet" not in t           # never checks out or runs the public research repo
    assert "[[ -n \"$EXPECTED\" ]]" in t                           # code hash is an optional integrity check
    assert "timeout-minutes: 15" in t and "ubuntu-latest" in t and "larger" not in t.replace("no larger runners", "")
    assert t.index("Require main") < t.index("Optional integrity check") < t.index("Check out the ledger branch") < t.index("Run the gateway")
    assert t.count("secrets.MONEYLINE_API_KEY") == 1 and "secrets.DATA_KEY" in t


def test_workflow_yaml_parses():
    yaml = pytest.importorskip("yaml")
    d = yaml.safe_load(WF.read_text())
    assert list(d[True]) == ["workflow_dispatch"]
    assert d["jobs"]["pull"]["environment"] == "moneyline-paid"
    assert d["concurrency"] == {"group": "moneyline-credits", "cancel-in-progress": False}
    assert d["permissions"] == {"contents": "write"}
    ins = d[True]["workflow_dispatch"]["inputs"]
    assert {"game", "request_id", "dry_run", "expand_reason", "mode", "event_id"} <= set(ins) and ins["dry_run"]["default"] is False
    assert "owner_override_credits" not in ins










# ---------------------------------------------------------------- F10: input injection
@pytest.mark.parametrize("field,val", [
    ("game", "KC\n"), ("game", "K\nC"), ("rid", "req12345\n--ledger-dir\n."), ("rid", "req1\r2345"),
    ("reason", "injury_update\n"), ("event_id", "abcdef\n--ledger-dir\n."), ("event_id", "abcdef\r"), ("rid", "-req12345")])
def test_python_validation_rejects_newlines_and_leading_dash(tmp_path, field, val, capsys):
    (tmp_path / "ledger" / ".git").mkdir(parents=True)
    pol = tmp_path / "p.toml"; pol.write_text(POLICY)
    kw = {"game": "KC", "rid": "req12345", "reason": "", "event_id": ""}
    kw[field] = val
    rc = AX.run(kw["game"], kw["rid"], True, tmp_path / "ledger", expand_reason=kw["reason"], event_id=kw["event_id"],
                env=actions_env(tmp_path), policy_path=pol, publisher=lambda p, m: None)
    assert rc == 1 and "invalid" in capsys.readouterr().out


def test_ledger_dir_mismatch_is_refused(tmp_path, capsys):
    (tmp_path / "ledger" / ".git").mkdir(parents=True)
    (tmp_path / "other").mkdir()
    pol = tmp_path / "p.toml"; pol.write_text(POLICY)
    for bad in (tmp_path / "other", tmp_path / "ledger" / ".." / "other"):
        rc = AX.run("KC", "req12345", True, bad, env=actions_env(tmp_path), policy_path=pol, publisher=lambda p, m: None)
        assert rc == 1 and "ledger-dir" in capsys.readouterr().out
    rc = AX.run("KC", "req12345", True, tmp_path / "ledger", env={k: v for k, v in actions_env(tmp_path).items() if k != "GITHUB_WORKSPACE"},
                policy_path=pol, publisher=lambda p, m: None)
    assert rc == 1


def _step_script(name):
    t = WF.read_text()
    i = t.index(f"      - name: {name}")
    j = t.index("        run: |\n", i) + len("        run: |\n")
    k = t.find("\n      - ", j)
    body = t[j:k if k != -1 else len(t)]
    return "\n".join(line[10:] for line in body.splitlines())


def _bash(script, env_extra):
    import os, shutil, subprocess
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash not available")
    env = {"PATH": os.environ["PATH"], "GAME": "KC", "REQUEST_ID": "req12345", "EXPAND_REASON": "", "MODE": "rundown",
           "EVENT_ID": "", "DRY_RUN": "false", "RESOLVED_GAME": "2026_13_KC_LA", **env_extra}
    return subprocess.run([bash, "-e", "-c", script], env=env, capture_output=True, timeout=30)


@pytest.mark.parametrize("extra", [
    {"EVENT_ID": "abcdef\n--ledger-dir\n."}, {"EVENT_ID": "abcdef\n"}, {"REQUEST_ID": "req12345\n--x"},
    {"REQUEST_ID": "req12345\r"}, {"GAME": "KC\nQQ"}, {"EXPAND_REASON": "injury_update\n"}, {"MODE": "rundown\n"},
    {"EVENT_ID": "--ledger-dir"}, {"REQUEST_ID": "-bad12345"}, {"GAME": "KC/@LA"}, {"MODE": "other"}])
def test_workflow_validation_snippet_rejects_injection_in_bash(extra):
    r = _bash(_step_script("Validate inputs"), extra)
    assert r.returncode != 0, extra


def test_workflow_validation_snippet_accepts_valid_inputs_in_bash():
    script = _step_script("Validate inputs")
    assert _bash(script, {}).returncode == 0
    assert _bash(script, {"EVENT_ID": "evt-123456", "EXPAND_REASON": "qb_change", "MODE": "history", "GAME": "XX"}).returncode == 0


def test_workflow_argument_array_never_splits_input_values():
    script = _step_script("Run the gateway").replace("python -m gateway.cli", "printf '%s\\0'")
    nasty = "abcdef\n--ledger-dir\n."
    r = _bash(script, {"EVENT_ID": nasty, "EXPAND_REASON": "injury_update", "DRY_RUN": "true"})   # validation deliberately skipped
    assert r.returncode == 0
    args = r.stdout.decode().split("\0")[:-1]
    assert args[0] == "actions-run" and "--game=2026_13_KC_LA" in args and f"--event-id={nasty}" in args
    assert "--ledger-dir" not in args and args.count("--ledger-dir=ledger") == 1 and "--dry-run" in args


def test_workflow_has_no_unquoted_input_expansions():
    t = WF.read_text()
    assert '"${ARGS[@]}"' in t and "$ARGS" not in t.replace("${ARGS[@]}", "").replace("ARGS+=", "") 
    assert "ARGS=(" in t and "--ledger-dir=ledger" in t and "inputs.ledger" not in t
    blocks = re.findall(r"        run: \|\n((?:          .*\n?)+)", t)
    assert blocks
    for b in blocks:
        for line in b.splitlines():
            stripped = re.sub(r'"[^"]*"', "", line)
            stripped = re.sub(r"#.*", "", stripped)
            assert not re.search(r"\$\{?(GAME|REQUEST_ID|EXPAND_REASON|MODE|EVENT_ID|DRY_RUN|ARGS)\b", stripped), line
    assert "| grep" not in t                                  # no per-line grep validation left
