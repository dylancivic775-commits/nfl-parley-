"""Runner, raw pull, hash and isolation tests for the gateway repo (no network: the MoneyLine API is faked)."""
import io
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from gateway import budget as G
from gateway import cli
from gateway import client as ML
from gateway import crypt
from gateway import runner as AX
from conftest import FIXTURE_ID, schedule_row
from gateway.teams import to_abbr

ROOT = Path(__file__).resolve().parents[1]
POLICY = (ROOT / "config" / "moneyline_authorization.toml").read_text()
DATA_KEY = "unit-test-data-key-0123456789"
LIMIT_ENV = {"MAX_CREDITS_PER_GAME": "15", "EXPANDED_MAX_CREDITS_PER_GAME": "30", "MAX_CREDITS_PER_DAY": "100",
             "MIN_RESERVE": "150", "EXPANSION_REASONS": "injury_update,qb_change,line_movement,near_kickoff_refresh,alt_ladders"}


class FakeResp(io.BytesIO):
    def __init__(self, raw, headers):
        super().__init__(raw)
        self.headers = headers

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def api_env(tmp_path, **extra):
    d = {"GITHUB_ACTIONS": "true", "MONEYLINE_GATEWAY_RUNTIME": "actions", "MONEYLINE_API_KEY": "sekret-key-value-123456",
         "DATA_KEY": DATA_KEY, "GITHUB_WORKSPACE": str(tmp_path), "ATTESTED_BALANCE": "5000",
         "ATTESTED_AT": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(), **LIMIT_ENV}
    d.update(extra)
    return d


def fake_mlapi(monkeypatch, start_time, fixture_id=FIXTURE_ID):
    """The whole MoneyLine API, mocked at urlopen: tracks balance and returns plausible raw payloads."""
    state = {"bal": 5000, "paths": []}
    ko = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
    monkeypatch.setattr(AX.fixtures, "load_schedule", lambda: [
        schedule_row(ko, fixture_id), schedule_row(ko, "2026_13_DEN_NE"),
    ])
    away, home = fixture_id.split("_")[2:]
    cost = {"/events": 1, "odds": 3, "player-props": 4, "injuries": 1, "odds-history": 1}

    def fake(req, timeout=0):
        path = req.full_url.split("/v1", 1)[1].split("?")[0]
        state["paths"].append(path)
        c = cost["/events"] if path == "/events" else cost[path.rsplit("/", 1)[1]]
        state["bal"] -= c
        if path == "/events":
            body = {"success": True, "data": [{"eventId": "evt-001", "startTime": start_time, "homeTeamName": AX.ABBR_TO_FULL[home],
                                               "awayTeamName": AX.ABBR_TO_FULL[away]}]}
        elif path.endswith("/odds"):
            body = {"success": True, "data": {"eventId": "evt-001", "bookmakers": [{"SECRET-ODDS": "ODDS-PLAINTEXT-MARKER"}]}}
        elif path.endswith("/injuries"):
            body = {"success": True, "data": {"players": []}}
        else:
            body = {"success": True, "data": {"eventId": "evt-001", "snapshots": []}}
        return FakeResp(json.dumps(body).encode(), {"X-Credits-Remaining": str(state["bal"]), "X-Credits-Cost": str(c)})
    monkeypatch.setattr(ML.urllib.request, "urlopen", fake)
    monkeypatch.setattr(ML.time, "sleep", lambda s: None)
    return state


def test_live_run_makes_the_full_rundown_and_encrypts_the_raw_pull(tmp_path, monkeypatch):
    (tmp_path / "ledger" / ".git").mkdir(parents=True)
    for k, v in api_env(tmp_path).items():
        monkeypatch.setenv(k, v)
    start = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    state = fake_mlapi(monkeypatch, start)
    pubs = []
    rc = AX.run("KC", "req12345", False, tmp_path / "ledger", env=dict(__import__("os").environ),
                policy_path=tmp_path / "pol.toml" if (tmp_path / "pol.toml").write_text(POLICY) else None,
                publisher=lambda p, m: pubs.append(m))
    assert rc == 0
    assert state["paths"][0] == "/events" and len(state["paths"]) == 6          # 1 + 3 + 4 + 2 + 1 = 11 credits
    assert state["bal"] == 5000 - 11
    encs = list((tmp_path / "ledger" / "pulls").rglob(f"{FIXTURE_ID}-req12345.enc"))
    assert len(encs) == 1 and b"ODDS-PLAINTEXT-MARKER" not in encs[0].read_bytes()
    raw = json.loads(crypt.decrypt(encs[0].read_bytes(), DATA_KEY))
    assert raw["team"] == "KC" and raw["request_id"] == "req12345" and raw["event"]["eventId"] == "evt-001"
    assert "ODDS-PLAINTEXT-MARKER" in json.dumps(raw["event_odds"]) and set(raw["injuries"]) == {"BUF", "KC"}
    ledger = (tmp_path / "ledger" / "moneyline_audit.jsonl").read_text()
    assert "ODDS-PLAINTEXT-MARKER" not in ledger and "sekret-key-value" not in ledger and "x-api-key" not in ledger.lower()
    assert pubs[0].startswith("reserve") and pubs[-1].startswith("final")


def test_live_run_stays_within_the_per_game_budget_on_repeat(tmp_path, monkeypatch):
    (tmp_path / "ledger" / ".git").mkdir(parents=True)
    for k, v in api_env(tmp_path).items():
        monkeypatch.setenv(k, v)
    pol = tmp_path / "pol.toml"; pol.write_text(POLICY)
    start = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    state = fake_mlapi(monkeypatch, start)
    env = dict(__import__("os").environ)
    assert AX.run("KC", "req12345", False, tmp_path / "ledger", env=env, policy_path=pol, publisher=lambda p, m: None) == 0
    n = len(state["paths"])
    assert AX.run("KC", "req67890", False, tmp_path / "ledger", env=env, policy_path=pol, publisher=lambda p, m: None) == 0   # cache fresh
    assert len(state["paths"]) == n                                         # second request made no paid call


def test_history_mode_pulls_one_endpoint(tmp_path, monkeypatch):
    (tmp_path / "ledger" / ".git").mkdir(parents=True)
    for k, v in api_env(tmp_path).items():
        monkeypatch.setenv(k, v)
    pol = tmp_path / "pol.toml"; pol.write_text(POLICY)
    state = fake_mlapi(monkeypatch, "2026-12-30T00:00:00Z")
    prior = tmp_path / "ledger" / "pulls" / "2026-12-02"
    prior.mkdir(parents=True)
    (prior / "prior.enc.json").write_text(json.dumps({
        "mode": "rundown", "event_id": "evt-123456", "game": FIXTURE_ID,
    }))
    rc = AX.run("XX", "req12345", False, tmp_path / "ledger", mode="history", event_id="evt-123456",
                env=dict(__import__("os").environ), policy_path=pol, publisher=lambda p, m: None)
    assert rc == 0 and state["paths"] == ["/events/evt-123456/odds-history"]
    enc = next((tmp_path / "ledger" / "pulls").rglob("HIST-evt-123456-req12345.enc"))
    assert json.loads(crypt.decrypt(enc.read_bytes(), DATA_KEY))["event_id"] == "evt-123456"


def test_no_game_found_costs_only_the_schedule_call(tmp_path, monkeypatch):
    (tmp_path / "ledger" / ".git").mkdir(parents=True)
    for k, v in api_env(tmp_path).items():
        monkeypatch.setenv(k, v)
    pol = tmp_path / "pol.toml"; pol.write_text(POLICY)
    state = fake_mlapi(monkeypatch, (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert AX.run("DEN", "req12345", False, tmp_path / "ledger", env=dict(__import__("os").environ), policy_path=pol,
                  publisher=lambda p, m: None) == 0
    assert state["paths"] == ["/events"]


def test_team_helpers():
    assert to_abbr("Kansas City Chiefs") == "KC" and AX.team_id("BAL") == "nfl-baltimore-ravens"


def test_code_hash_is_deterministic_and_normalises_crlf(tmp_path):
    h = cli.code_hash()
    assert h == cli.code_hash() and re.fullmatch(r"[0-9a-f]{64}", h)
    files = {p.relative_to(ROOT).as_posix() for p in cli.code_files()}
    assert {"config/moneyline_authorization.toml", ".github/workflows/moneyline-gateway.yml", "gateway/budget.py",
            "gateway/runner.py", "gateway/client.py"} <= files
    root = tmp_path / "r"
    for f in files:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_bytes((ROOT / f).read_bytes())
    base = cli.code_hash(root)
    g = root / "gateway/budget.py"
    g.write_bytes(g.read_bytes().replace(b"\n", b"\r\n"))
    assert cli.code_hash(root) == base
    g.write_bytes(g.read_bytes() + b"# x\n")
    assert cli.code_hash(root) != base


def test_gateway_repo_is_self_contained_and_never_touches_the_research_repo():
    for p in list((ROOT / "gateway").glob("*.py")) + [ROOT / ".github/workflows/moneyline-gateway.yml"]:
        t = p.read_text()
        assert "import nflbet" not in t and "from nflbet" not in t, p
    wf = (ROOT / ".github/workflows/moneyline-gateway.yml").read_text()
    assert "repository:" not in wf and "git clone" not in wf


def test_cli_mismatched_ledger_dir_is_refused(tmp_path, monkeypatch, capsys):
    (tmp_path / "other").mkdir()
    (tmp_path / "ledger" / ".git").mkdir(parents=True)
    pol = tmp_path / "p.toml"; pol.write_text(POLICY)
    rc = AX.run("KC", "req12345", True, tmp_path / "other", env=api_env(tmp_path), policy_path=pol, publisher=lambda p, m: None)
    assert rc == 1 and "ledger-dir" in capsys.readouterr().out


# ---------------------------------------------------------------- re-runs, dispatch-rate guard, fast precheck
def _live(tmp_path, monkeypatch, rid, pol, clock=None, **extra):
    for k, v in api_env(tmp_path, **extra).items():
        monkeypatch.setenv(k, v)
    return AX.run("KC", rid, False, tmp_path / "ledger", env=dict(__import__("os").environ), policy_path=pol,
                  publisher=lambda p, m: None, clock=clock)


def test_rerun_of_the_same_request_id_makes_no_paid_call_even_after_the_cache_expires(tmp_path, monkeypatch, capsys):
    (tmp_path / "ledger" / ".git").mkdir(parents=True)
    pol = tmp_path / "pol.toml"; pol.write_text(POLICY)
    state = fake_mlapi(monkeypatch, (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert _live(tmp_path, monkeypatch, "req12345", pol) == 0
    n = len(state["paths"])
    later = lambda: datetime.now(timezone.utc) + timedelta(hours=3)             # cache window long expired
    assert _live(tmp_path, monkeypatch, "req12345", pol, clock=later) == 0       # GitHub "re-run" = same inputs, same request_id
    assert len(state["paths"]) == n and "ALREADY IN THE LEDGER" in capsys.readouterr().out


def test_authorize_refuses_a_reused_request_id_per_endpoint(tmp_path):
    pol = tmp_path / "p.toml"; pol.write_text(POLICY)
    gw = G.Gateway(pol, tmp_path / "L.jsonl", limits=G.Limits(15, 30, 100, 150, ("injury_update",), 60, 1, 60))
    gw.attest_balance(5000, (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat())
    r = gw.authorize("/events", "KC", request_id="req-1"); gw.reconcile(r, 4999, 1)
    with pytest.raises(G.GatewayError, match="already used"):
        gw.authorize("/events", "KC", request_id="req-1", expand_reason="injury_update")      # even with a reason / other window
    gw.authorize("/events/e/odds", "KC", request_id="req-1")                                 # another endpoint of the same run is fine
    assert G.request_seen((tmp_path / "L.jsonl").read_text().splitlines(), "req-1")


def test_cancelled_reservation_does_not_block_a_retry_of_the_request_id(tmp_path):
    pol = tmp_path / "p.toml"; pol.write_text(POLICY)
    gw = G.Gateway(pol, tmp_path / "L.jsonl", limits=G.Limits(15, 30, 100, 150, ("injury_update",), 60, 1, 60))
    gw.attest_balance(5000, (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat())
    gw.publisher = lambda p, m: (_ for _ in ()).throw(RuntimeError("push rejected"))
    with pytest.raises(G.GatewayError):
        gw.authorize("/events", "KC", request_id="req-2")
    gw.publisher = None
    gw.authorize("/events", "KC", request_id="req-2")


def test_dispatch_rate_guard_counts_runs_in_the_ledger(tmp_path, monkeypatch, capsys):
    (tmp_path / "ledger" / ".git").mkdir(parents=True)
    pol = tmp_path / "pol.toml"; pol.write_text(POLICY)
    for k, v in api_env(tmp_path, MAX_RUNS_PER_DAY="2").items():
        monkeypatch.setenv(k, v)
    env = dict(__import__("os").environ)
    rcs = [AX.run("KC", f"req0000{i}", True, tmp_path / "ledger", env=env, policy_path=pol, publisher=lambda p, m: None, precheck=True)
           for i in range(4)]
    assert rcs == [0, 0, 1, 1] and "dispatch-rate guard" in capsys.readouterr().out
    assert AX.run("KC", "req00000", True, tmp_path / "ledger", env=env, policy_path=pol, publisher=lambda p, m: None, precheck=True) == 0
    ledger = (tmp_path / "ledger" / "moneyline_audit.jsonl").read_text()
    assert ledger.count('"type": "run"') == 3                                   # refused runs are not recorded


def test_precheck_needs_no_secret_and_signals_skip(tmp_path, monkeypatch):
    (tmp_path / "ledger" / ".git").mkdir(parents=True)
    pol = tmp_path / "pol.toml"; pol.write_text(POLICY)
    out = tmp_path / "gh_output"
    env = {k: v for k, v in api_env(tmp_path).items() if k not in ("MONEYLINE_API_KEY", "DATA_KEY")}
    env["GITHUB_OUTPUT"] = str(out)
    pubs = []
    rc = AX.run("KC", "req12345", False, tmp_path / "ledger", env=env, policy_path=pol, publisher=lambda p, m: pubs.append(m), precheck=True)
    assert rc == 0 and out.read_text() == f"resolved_game={FIXTURE_ID}\n" and pubs == ["run req12345"]            # proceed: no skip output, run recorded
    gw = G.Gateway(pol, tmp_path / "ledger" / "moneyline_audit.jsonl", limits=G.Limits.from_env(env))
    r = gw.authorize("/events", FIXTURE_ID, request_id="req12345"); gw.reconcile(r, 4999, 1)
    assert AX.run("KC", "req99999", False, tmp_path / "ledger", env=env, policy_path=pol, publisher=lambda p, m: None, precheck=True) == 0
    assert "skip=true" in out.read_text()                                       # cache fresh: heavy steps skipped


def test_workflow_refuses_fast_before_any_setup_heavy_step():
    t = (ROOT / ".github/workflows/moneyline-gateway.yml").read_text()
    order = [t.index(x) for x in ("Require main", "Validate inputs", "Check out the ledger branch", "Precheck (stdlib only, no secrets)",
                                  "actions/setup-python", "Install dependencies", "Run the gateway")]
    assert order == sorted(order)
    pre = t[t.index("Precheck"): t.index("actions/setup-python")]
    assert "timeout-minutes: 3" in pre and "secrets." not in pre and "--precheck" in pre and "python3 -m gateway.cli" in pre
    assert t.count("if: steps.pre.outputs.skip != 'true'") == 3
    assert "timeout-minutes: 15" in t and "ubuntu-latest" in t and "MAX_RUNS_PER_DAY" in t


def test_precheck_runs_on_stdlib_only(tmp_path):
    """The precheck must not import the third-party package (it runs before pip install)."""
    import subprocess, sys
    code = ("import sys; sys.modules['cryptography'] = None; import gateway.runner, gateway.cli, gateway.budget; print('ok')")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert r.stdout.strip() == "ok", r.stderr
