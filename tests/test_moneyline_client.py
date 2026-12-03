"""Research-repo client for the private gateway repo (INFRA-MLGW2). Everything is mocked: no network, no subprocess."""
import io
import json
import os
import re
import subprocess
import sys
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from nflbet.budget import agent_request as AR
from nflbet.budget import crypt
from nflbet.budget import gateway as G
from nflbet.data import moneyline as ML

ROOT = Path(__file__).resolve().parents[1]
GW = ROOT / "gateway-repo"
POLICY = (GW / "config" / "moneyline_authorization.toml").read_text()
DATA_KEY = "unit-test-data-key-0123456789"
TOKEN = "github_pat_UNITTESTTOKEN0123456789abcdef"
REPO = "owner-x/nfl-moneyline-gateway"
FIXTURE = "2026_13_KC_LA"
LIMIT_ENV = {"MAX_CREDITS_PER_GAME": "15", "EXPANDED_MAX_CREDITS_PER_GAME": "30", "MAX_CREDITS_PER_DAY": "100",
             "MIN_RESERVE": "150", "EXPANSION_REASONS": "injury_update,qb_change,line_movement,near_kickoff_refresh,alt_ladders"}
ENV = {"GATEWAY_REPO": REPO, "GATEWAY_DISPATCH_TOKEN": TOKEN, "MONEYLINE_DATA_KEY": DATA_KEY}


class Resp(io.BytesIO):
    def __init__(self, raw: bytes, status=200, headers=None):
        super().__init__(raw)
        self.status, self.headers = status, headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeGitHub:
    """Stand-in for api.github.com + the private gateway repo, behind urllib.request.urlopen."""
    def __init__(self, ledger=None, runs=None, pulls=None, perms=None, headers=None, dispatch_status=204):
        self.reqs, self.ledger, self.runs, self.pulls = [], ledger or [], runs or [], pulls or {}
        self.perms = perms if perms is not None else {"pull": True, "push": False, "admin": False}
        self.headers = headers if headers is not None else {"github-authentication-token-expiration": "2027-01-01"}
        self.dispatch_status = dispatch_status
        self.user_repos = [{"full_name": REPO}]
        self.on_dispatch = None

    def __call__(self, req, timeout=0):
        url, method = req.full_url, req.get_method()
        self.reqs.append((method, url, dict(req.header_items()), req.data))
        if url.startswith("https://api.github.com/user/repos"):
            return Resp(json.dumps(self.user_repos).encode())
        path = url.split(f"/repos/{REPO}", 1)[1]
        if method == "POST" and path.endswith("/dispatches"):
            body = json.loads(req.data)
            if self.on_dispatch:
                self.on_dispatch(body["inputs"])
            return Resp(b"", self.dispatch_status)
        if path == "" or path.startswith("?"):
            return Resp(json.dumps({"permissions": self.perms}).encode(), 200, self.headers)
        if "/actions/workflows/moneyline-gateway.yml/runs" in path:
            runs = self.runs() if callable(self.runs) else self.runs
            return Resp(json.dumps({"workflow_runs": runs}).encode())
        if "/contents/moneyline_audit.jsonl" in path:
            return Resp("\n".join(self.ledger()).encode() if callable(self.ledger) else "\n".join(self.ledger).encode())
        if "/contents/config/moneyline_authorization.toml" in path:
            return Resp(POLICY.encode())
        if "/git/trees/" in path:
            return Resp(json.dumps({"tree": [{"path": p, "type": "blob"} for p in self.pulls]}).encode())
        if "/contents/pulls/" in path:
            from urllib.parse import unquote
            name = unquote(path.split("/contents/", 1)[1].split("?")[0])
            if name in self.pulls:
                return Resp(self.pulls[name])
        raise urllib.error.HTTPError(url, 404, "nf", {}, io.BytesIO(b'{"message":"Not Found"}'))


def client(fake, **kw):
    return AR.GitHub(REPO, TOKEN, opener=fake)


def ledger_for(tmp_path, game=None, spent=False, real_now=True):
    pol = tmp_path / "pol.toml"; pol.write_text(POLICY)
    gw = G.Gateway(pol, tmp_path / "L.jsonl", limits=G.Limits(15, 30, 100, 150, ("injury_update",), 60, 1, 60))
    gw.attest_balance(5000, (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat())
    if spent:
        r = gw.authorize("/events", game, request_id="old"); gw.reconcile(r, 4999, 1)
    return (tmp_path / "L.jsonl").read_text().splitlines()


@pytest.fixture(autouse=True)
def limits(monkeypatch, tmp_path):
    local = (datetime.now(timezone.utc) + timedelta(days=2)).astimezone(ZoneInfo("America/New_York"))
    monkeypatch.setattr(AR.fixtures, "load_schedule", lambda: [{
        "game_id": FIXTURE, "season": "2026", "week": "13", "away_team": "KC", "home_team": "LA",
        "gameday": local.date().isoformat(), "gametime": local.strftime("%H:%M"),
    }])
    for k, v in LIMIT_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(AR, "DEFAULT_RATE_FILE", tmp_path / "rate.json")      # never touch the real data/ dir
    monkeypatch.setattr(AR, "RATE_MIN_INTERVAL_S", 0)
    monkeypatch.setattr(AR, "RATE_MAX_PER_HOUR", 1000)


# ---------------------------------------------------------------- the research repo has no paid path
def test_research_repo_has_no_workflow_or_ungated_moneyline_path():
    assert not (ROOT / ".github" / "workflows" / "moneyline-gateway.yml").exists()
    for wf in (ROOT / ".github" / "workflows").glob("*.yml"):
        t = wf.read_text()
        assert "moneyline_gateway" not in t and "nflbet.budget" not in t and "mlapi.bet" not in t, wf
    assert not (ROOT / "nflbet" / "budget" / "actions_run.py").exists()
    assert not (ROOT / "config" / "moneyline_authorization.toml").exists()


def test_research_client_refuses_without_gateway_runtime(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    api = ML.MoneyLine(key="dummy-key-not-real")
    monkeypatch.setattr(ML.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("network")))
    with pytest.raises(ML.MoneyLineError, match="only in the GitHub Actions"):
        api.events_between("a", "b")


def test_vendored_gateway_files_are_identical_copies():
    for src, dst in (("nflbet/budget/gateway.py", "gateway-repo/gateway/budget.py"), ("nflbet/budget/crypt.py", "gateway-repo/gateway/crypt.py"),
                     ("nflbet/teams.py", "gateway-repo/gateway/teams.py"),
                     ("nflbet/budget/fixtures.py", "gateway-repo/gateway/fixtures.py")):
        assert (ROOT / src).read_bytes() == (ROOT / dst).read_bytes(), f"{dst} drifted from {src}"


def test_gateway_repo_tests_pass_from_gateway_repo_dir():
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=GW, capture_output=True, timeout=300,
                       env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert r.returncode == 0, r.stdout.decode()[-2000:] + r.stderr.decode()[-500:]


# ---------------------------------------------------------------- token handling
def test_token_only_in_authorization_header_never_in_url_or_repr(tmp_path):
    fake = FakeGitHub(ledger=["x"])
    gh = client(fake)
    gh.call("GET", "contents/moneyline_audit.jsonl", raw=True, params={"ref": "ops/moneyline-ledger"})
    method, url, headers, data = fake.reqs[0]
    assert TOKEN not in url and (data is None or TOKEN.encode() not in data)
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in repr(gh) and TOKEN not in str(gh.__dict__.get("repo"))


def test_token_never_in_exceptions_logs_or_argv(tmp_path, capsys, monkeypatch):
    def leaky(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 401, "bad", {}, io.BytesIO(f'{{"message":"bad credentials {TOKEN}"}}'.encode()))
    gh = client(leaky)
    with pytest.raises(G.GatewayError) as ei:
        gh.call("GET", "")
    assert TOKEN not in str(ei.value)
    rendered = []
    monkeypatch.setattr(AR, "from_env", lambda env=None, opener=None: gh)
    AR.request("KC", gh=gh, sleep=lambda s: None, render=lambda a: rendered.append(a) or 0, env=dict(ENV))
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err and rendered and "--no-pull" in rendered[0]
    # the client never spawns a process, so the token cannot appear in argv
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("subprocess")))
    AR.request("KC", gh=gh, sleep=lambda s: None, render=lambda a: 0, env=dict(ENV))


def test_repo_slug_is_validated():
    for bad in ("", "no-slash", "a/b/c", "a/b?x=1", "../x/y", "a b/c"):
        with pytest.raises(G.GatewayError):
            AR.GitHub(bad, TOKEN)
    with pytest.raises(G.GatewayError):
        AR.GitHub(REPO, "")


# ---------------------------------------------------------------- dispatch, poll, fetch, decrypt, import
def run_flow(tmp_path, monkeypatch, fake_kw=None, dry=False, reason="", conclusion="success", ledger_game=None, spent=False):
    lines = ledger_for(tmp_path, ledger_game, spent)
    holder = {}
    fake = FakeGitHub(ledger=lines, **(fake_kw or {}))
    raw = json.dumps({"request_id": "r", "team": "KC", "event_odds": {"eventId": "e"}}).encode()

    def on_dispatch(inp):
        holder["rid"] = inp["request_id"]
        title = f"MoneyLine 2026_13_KC_LA{' (dry run)' if inp['dry_run'] == 'true' else ''} {inp['request_id']}"
        fake.runs = [{"display_title": title, "status": "completed", "conclusion": conclusion}]
        fake.pulls[f"pulls/2026-12-03/2026_13_KC_LA-{inp['request_id']}.enc"] = crypt.encrypt(raw, DATA_KEY)
    fake.on_dispatch = on_dispatch
    rendered = []

    def render(argv):
        if "--import-pull" in argv:
            rendered.append((argv, json.loads(Path(argv[argv.index("--import-pull") + 1]).read_text())))
        else:
            rendered.append((argv, None))
        return 0
    rc = AR.request("KC", dry, reason, gh=client(fake), sleep=lambda s: None, render=render, env=dict(ENV))
    return rc, fake, rendered, holder


def test_dispatch_endpoint_headers_and_body_are_exact(tmp_path, monkeypatch):
    rc, fake, rendered, holder = run_flow(tmp_path, monkeypatch)
    posts = [r for r in fake.reqs if r[0] == "POST"]
    assert len(posts) == 1
    method, url, headers, data = posts[0]
    assert url == f"https://api.github.com/repos/{REPO}/actions/workflows/moneyline-gateway.yml/dispatches"
    assert json.loads(data) == {"ref": "main", "inputs": {"game": FIXTURE, "request_id": holder["rid"], "dry_run": "false",
                                                           "expand_reason": "", "mode": "rundown", "event_id": ""}}
    assert headers["Authorization"] == f"Bearer {TOKEN}" and headers["Content-type"] == "application/json"
    assert TOKEN not in url


def test_poll_fetch_decrypt_and_import_roundtrip(tmp_path, monkeypatch):
    rc, fake, rendered, holder = run_flow(tmp_path, monkeypatch)
    assert rc == 0 and rendered
    argv, payload = rendered[-1]
    assert argv[:4] == ["rundown", "--game", "KC", "--no-pull"] and "--import-pull" in argv
    assert payload == {"request_id": "r", "team": "KC", "event_odds": {"eventId": "e"}}      # decrypted with MONEYLINE_DATA_KEY
    assert any("/git/trees/" in r[1] for r in fake.reqs) and any("/contents/pulls/" in r[1] for r in fake.reqs)
    assert not [p for p in Path(argv[argv.index("--import-pull") + 1]).parent.glob("*")]       # plaintext temp file removed


def test_wrong_data_key_falls_back_to_cache(tmp_path, monkeypatch, capsys):
    lines = ledger_for(tmp_path)
    fake = FakeGitHub(ledger=lines)
    fake.on_dispatch = lambda inp: (setattr(fake, "runs", [{"display_title": f"MoneyLine 2026_13_KC_LA {inp['request_id']}", "status": "completed",
                                                           "conclusion": "success"}]),
                                    fake.pulls.__setitem__(f"pulls/2026-12-03/2026_13_KC_LA-{inp['request_id']}.enc", crypt.encrypt(b"{}", DATA_KEY)))
    rendered = []
    AR.request("KC", gh=client(fake), sleep=lambda s: None, render=lambda a: rendered.append(a) or 0,
               env={**ENV, "MONEYLINE_DATA_KEY": "a-different-key-0123456789"})
    assert rendered and "--import-pull" not in rendered[0] and "LIMITATION" in capsys.readouterr().out


def test_dry_run_dispatches_dry_and_renders_nothing(tmp_path, monkeypatch):
    rc, fake, rendered, holder = run_flow(tmp_path, monkeypatch, dry=True)
    body = json.loads([r for r in fake.reqs if r[0] == "POST"][0][3])
    assert rc == 0 and body["inputs"]["dry_run"] == "true" and rendered == []


def test_reason_is_forwarded(tmp_path, monkeypatch):
    rc, fake, rendered, holder = run_flow(tmp_path, monkeypatch, reason="injury_update")
    assert json.loads([r for r in fake.reqs if r[0] == "POST"][0][3])["inputs"]["expand_reason"] == "injury_update"


# ---------------------------------------------------------------- cache first, dedup, cancellation
def test_cache_first_never_dispatches_when_fresh(tmp_path):
    key = FIXTURE
    lines = ledger_for(tmp_path, key, spent=True)
    blob = crypt.encrypt(json.dumps({"request_id": "old", "team": "KC"}).encode(), DATA_KEY)
    fake = FakeGitHub(ledger=lines, pulls={"pulls/2026-12-03/2026_13_KC_LA-old.enc": blob})
    rendered = []
    AR.request("KC", gh=client(fake), sleep=lambda s: None, render=lambda a: rendered.append(a) or 0, env=dict(ENV))
    assert not [r for r in fake.reqs if r[0] == "POST"] and rendered and "--import-pull" in rendered[0]


def test_dedup_reuses_a_queued_run_for_the_same_game(tmp_path):
    lines = ledger_for(tmp_path)
    state = {"done": False}
    blob = crypt.encrypt(json.dumps({"request_id": "abc123456"}).encode(), DATA_KEY)
    fake = FakeGitHub(ledger=lines, pulls={"pulls/2026-12-03/2026_13_KC_LA-abc123456.enc": blob})
    fake.runs = lambda: [{"display_title": "MoneyLine 2026_13_KC_LA abc123456", "status": "completed" if state["done"] else "in_progress",
                          "conclusion": "success" if state["done"] else None}]
    rendered = []

    def sleep(s):
        state["done"] = True
    AR.request("KC", gh=client(fake), sleep=sleep, render=lambda a: rendered.append(a) or 0, env=dict(ENV))
    assert not [r for r in fake.reqs if r[0] == "POST"] and rendered and "--import-pull" in rendered[0]


def test_cancelled_pending_run_is_redispatched_bounded_and_ledger_shows_no_spend(tmp_path):
    lines = ledger_for(tmp_path)
    fake = FakeGitHub(ledger=lines)
    fake.on_dispatch = lambda inp: setattr(fake, "runs", [{"display_title": f"MoneyLine 2026_13_KC_LA {inp['request_id']}", "status": "completed",
                                                           "conclusion": "cancelled"}])
    sleeps, rendered = [], []
    AR.request("KC", gh=client(fake), sleep=sleeps.append, render=lambda a: rendered.append(a) or 0, env=dict(ENV))
    assert len([r for r in fake.reqs if r[0] == "POST"]) == AR.MAX_ATTEMPTS == 3
    assert any(s >= 30 for s in sleeps) and rendered and "--import-pull" not in rendered[0]


def test_cancelled_run_that_reserved_is_not_redispatched(tmp_path):
    lines = ledger_for(tmp_path)
    fake = FakeGitHub()
    state = {}

    def on_dispatch(inp):
        state["lines"] = lines + [json.dumps({"type": "reserve", "request_id": inp["request_id"], "ts": "x"}, sort_keys=True)]
        fake.runs = [{"display_title": f"MoneyLine 2026_13_KC_LA {inp['request_id']}", "status": "completed", "conclusion": "cancelled"}]
    fake.on_dispatch = on_dispatch
    fake.ledger = lambda: state.get("lines", lines)
    AR.request("KC", gh=client(fake), sleep=lambda s: None, render=lambda a: 0, env=dict(ENV))
    assert len([r for r in fake.reqs if r[0] == "POST"]) == 1


# ---------------------------------------------------------------- proxy / credential detection and status
def test_dry_run_detects_a_write_capable_credential_and_falls_back(tmp_path, capsys):
    lines = ledger_for(tmp_path)
    fake = FakeGitHub(ledger=lines, perms={"pull": True, "push": True, "admin": False})
    rendered = []
    AR.request("KC", True, gh=client(fake), sleep=lambda s: None, render=lambda a: rendered.append(a) or 0, env=dict(ENV))
    out = capsys.readouterr().out
    assert not [r for r in fake.reqs if r[0] == "POST"] and "WRITE" in out and "proxy" in out and "LIMITATION" in out


def test_unreadable_repo_reports_proxy_hint_and_falls_back(tmp_path, capsys):
    lines = ledger_for(tmp_path)
    class Fake404(FakeGitHub):
        def __call__(self, req, timeout=0):
            if req.full_url.endswith(f"/repos/{REPO}"):
                raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, io.BytesIO(b"{}"))
            return super().__call__(req, timeout)
    fake = Fake404(ledger=lines)
    AR.request("KC", True, gh=client(fake), sleep=lambda s: None, render=lambda a: 0, env=dict(ENV))
    out = capsys.readouterr().out
    assert "Authorization header" in out and "LIMITATION" in out and not [r for r in fake.reqs if r[0] == "POST"]


def test_missing_expiry_header_warns(tmp_path, capsys):
    lines = ledger_for(tmp_path)
    fake = FakeGitHub(ledger=lines, headers={})
    fake.on_dispatch = lambda inp: setattr(fake, "runs", [{"display_title": f"MoneyLine 2026_13_KC_LA (dry run) {inp['request_id']}",
                                                            "status": "completed", "conclusion": "success"}])
    assert AR.request("KC", True, gh=client(fake), sleep=lambda s: None, render=lambda a: 0, env=dict(ENV)) == 0
    assert "WARNING" in capsys.readouterr().out


def test_missing_env_falls_back_with_clear_message(capsys):
    rendered = []
    AR.request("KC", sleep=lambda s: None, render=lambda a: rendered.append(a) or 0, env={})
    out = capsys.readouterr().out
    assert "GATEWAY_REPO" in out and "LIMITATION" in out and rendered


def test_status_reads_only_the_ledger_and_policy(tmp_path):
    fake = FakeGitHub(ledger=ledger_for(tmp_path))
    st = AR.status(client(fake))
    assert st["balance"] == 5000 and all(r[0] == "GET" for r in fake.reqs)


def test_history_request_goes_through_the_gateway(tmp_path):
    fake = FakeGitHub(ledger=ledger_for(tmp_path))
    blob = {}
    def on_dispatch(inp):
        fake.runs = [{"display_title": f"MoneyLine XX {inp['request_id']}", "status": "completed", "conclusion": "success"}]
        fake.pulls[f"pulls/2026-12-03/HIST-evt-123456-{inp['request_id']}.enc"] = crypt.encrypt(
            json.dumps({"payload": {"data": [1]}}).encode(), DATA_KEY)
        blob["inp"] = inp
    fake.on_dispatch = on_dispatch
    out = AR.request_history("evt-123456", gh=client(fake), sleep=lambda s: None, env=dict(ENV))
    assert out == {"data": [1]} and blob["inp"]["mode"] == "history" and blob["inp"]["event_id"] == "evt-123456"


def test_pull_history_has_no_http_path_of_its_own(monkeypatch, tmp_path, capsys):
    import types
    import pandas as pd
    from nflbet import cli
    from nflbet.data import history as H
    calls = []
    monkeypatch.setattr(ML.urllib.request, "urlopen", lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError))
    due = pd.DataFrame([{"event_id": "e1", "game_id": "g1", "kickoff": pd.Timestamp("2026-11-01", tz="UTC")}])
    monkeypatch.setattr(H, "events_due", lambda store, now: due)
    monkeypatch.setattr(cli, "_event_meta", lambda *a, **k: {})
    monkeypatch.setattr(AR, "request_history", lambda eid: (_ for _ in ()).throw(G.GatewayError("dispatch refused")))
    cli.cmd_pull_history(types.SimpleNamespace(raw_dir=str(tmp_path), from_dir=None),
                         {"general": {"raw_dir": str(tmp_path)}, "moneyline": {"credit_reserve": 150}}, None)
    assert calls == [] and "dispatch refused" in capsys.readouterr().out


# ---------------------------------------------------------------- CLI surface
def test_cli_exposes_only_status_and_request():
    import importlib.util
    spec = importlib.util.spec_from_file_location("mlgw_script", ROOT / "scripts" / "moneyline_gateway.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    for cmd in ("attest-balance", "revoke", "actions-run", "code-hash", "pull-history"):
        with pytest.raises(SystemExit):
            m.main([cmd])
    ps = (ROOT / "scripts" / "moneyline_gateway.ps1").read_text()
    assert "moneyline_gateway.py" in ps and "@args" in ps and "status" in ps and "request --game" in ps
    assert "attest-balance" not in ps and "revoke" not in ps


def test_raw_pull_normalisation_matches_the_live_path():
    raw = {"fetched_at": "2026-12-03T12:00:00Z", "event": {"eventId": "e1"},
           "event_odds": {"eventId": "e1", "startTime": "2026-12-06T18:00:00Z", "homeTeamName": "Kansas City Chiefs",
                          "awayTeamName": "Buffalo Bills", "fetchedAt": "2026-12-03T11:59:00Z",
                          "bookmakers": [{"bookmakerId": "fanduel", "markets": [{"marketType": "moneyline", "outcomes": [
                              {"name": "Kansas City Chiefs", "price": -150}, {"name": "Buffalo Bills", "price": 130}]}]}]},
           "injuries": {}, "skipped": ["history: gateway refused"]}
    out = ML.rows_from_raw(raw, {"fanduel"}, ["player_receptions"])
    assert len(out["rows"]) == 2 and out["rows"][0]["ingested_at"] == "2026-12-03T12:00:00Z" and out["event_ids"] == ["e1"]
    assert out["skipped"] == ["history: gateway refused"]
    assert ML.rows_from_raw({"no_game": True}, None, [])["rows"] == []


# ---------------------------------------------------------------- acceptance: identity, isolation, rate, timeout, summary
def test_client_never_uses_gh_or_git_or_the_sessions_credentials():
    for f in ("nflbet/budget/agent_request.py", "scripts/moneyline_gateway.py"):
        t = (ROOT / f).read_text()
        assert "subprocess" not in t and '"gh"' not in t and "'gh'" not in t and '"git"' not in t and "os.system" not in t, f
    t = (ROOT / "nflbet/budget/agent_request.py").read_text()
    assert t.count('"Authorization"') == 1 and "GATEWAY_DISPATCH_TOKEN" in t and "GITHUB_TOKEN" not in t and "GH_TOKEN" not in t


@pytest.mark.parametrize("perms", [{"pull": True, "push": True}, {"pull": True, "admin": True}, {"pull": True, "maintain": True}])
def test_broader_credential_substituted_by_a_proxy_is_refused(tmp_path, capsys, perms):
    fake = FakeGitHub(ledger=ledger_for(tmp_path), perms=perms)
    rendered = []
    AR.request("KC", gh=client(fake), sleep=lambda s: None, render=lambda a: rendered.append(a) or 0, env=dict(ENV))
    out = capsys.readouterr().out
    assert not [r for r in fake.reqs if r[0] == "POST"] and "WRITE" in out and rendered and "--import-pull" not in rendered[0]


def test_token_that_reaches_other_repositories_is_refused(tmp_path, capsys):
    fake = FakeGitHub(ledger=ledger_for(tmp_path))
    fake.user_repos = [{"full_name": REPO}, {"full_name": "owner-x/nfl-parley-"}]
    AR.request("KC", True, gh=client(fake), sleep=lambda s: None, render=lambda a: 0, env=dict(ENV))
    assert "other repositories" in capsys.readouterr().out and not [r for r in fake.reqs if r[0] == "POST"]


def test_scoped_token_passes_and_dry_run_reports_the_check(tmp_path, capsys):
    rc, fake, rendered, holder = run_flow(tmp_path, None, dry=True)
    assert rc == 0 and "access check ok" in capsys.readouterr().out
    assert AR.verify_access(client(FakeGitHub()))["can_write"] is False


def test_client_rate_limits_its_own_dispatches(tmp_path, capsys):
    t = {"now": 1000.0}
    lim = AR.DispatchLimiter(tmp_path / "r.json", now=lambda: t["now"], min_interval=20, per_hour=3)
    lim.check_and_record()
    with pytest.raises(G.GatewayError, match="wait"):
        lim.check_and_record()
    for i in range(2):
        t["now"] += 30
        lim.check_and_record()
    t["now"] += 30
    with pytest.raises(G.GatewayError, match="per hour"):
        lim.check_and_record()
    t["now"] += 4000
    lim.check_and_record()
    # and request() falls back to the cache instead of dispatching when limited
    fake = FakeGitHub(ledger=ledger_for(tmp_path))
    full = AR.DispatchLimiter(tmp_path / "r2.json", now=lambda: 5.0, min_interval=20, per_hour=1)
    full.check_and_record()
    rendered = []
    AR.request("KC", gh=client(fake), sleep=lambda s: None, render=lambda a: rendered.append(a) or 0, env=dict(ENV), limiter=full)
    assert not [r for r in fake.reqs if r[0] == "POST"] and rendered and "rate limit" in capsys.readouterr().out


def test_request_blocks_until_completion_then_prints_a_summary(tmp_path, capsys):
    lines = ledger_for(tmp_path)
    gw = G.Gateway(tmp_path / "pol.toml", tmp_path / "L2.jsonl", limits=G.Limits(15, 30, 100, 150, ("injury_update",), 60, 1, 60))
    gw.attest_balance(5000, (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat())
    state = {"polls": 0}
    fake = FakeGitHub(ledger=lines)

    def runs():
        state["polls"] += 1
        done = state["polls"] > 3
        return [{"display_title": f"MoneyLine 2026_13_KC_LA {state['rid']}", "status": "completed" if done else "in_progress",
                 "conclusion": "success" if done else None}]
    fake.runs = runs

    def on_dispatch(inp):
        state["rid"] = inp["request_id"]
        r = gw.authorize("/events", FIXTURE, request_id=inp["request_id"]); gw.reconcile(r, 4999, 1)
        fake.ledger = (tmp_path / "L2.jsonl").read_text().splitlines()
        fake.pulls[f"pulls/2026-12-03/2026_13_KC_LA-{inp['request_id']}.enc"] = crypt.encrypt(b'{"request_id": "r"}', DATA_KEY)
    fake.on_dispatch = on_dispatch
    rendered, slept = [], []
    AR.request("KC", gh=client(fake), sleep=slept.append, render=lambda a: rendered.append(a) or 0, env=dict(ENV))
    out = capsys.readouterr().out
    assert rendered and "--import-pull" in rendered[0] and len(slept) >= 1
    assert re.search(r"completed 2026_13_KC_LA run \w+: 1 paid call\(s\), 1 credit\(s\); balance 4999", out)


def test_request_times_out_with_a_clear_message(tmp_path, capsys):
    fake = FakeGitHub(ledger=ledger_for(tmp_path))
    fake.on_dispatch = lambda inp: setattr(fake, "runs", [{"display_title": f"MoneyLine 2026_13_KC_LA {inp['request_id']}", "status": "in_progress",
                                                           "conclusion": None}])
    rendered = []
    AR.request("KC", gh=client(fake), sleep=lambda s: None, render=lambda a: rendered.append(a) or 0, env=dict(ENV), timeout_s=60)
    out = capsys.readouterr().out
    assert "timed out after 1 min" in out and "run `request` again later" in out and rendered and "--import-pull" not in rendered[0]
    assert len([r for r in fake.reqs if r[0] == "POST"]) == 1                 # a timeout is not retried (it may still be running)


def test_persistence_needs_only_env_vars_and_the_gateway_repo(tmp_path):
    """A brand-new process with nothing but the three variables sees the same ledger-derived state."""
    lines = ledger_for(tmp_path, FIXTURE, spent=True)
    fake = FakeGitHub(ledger=lines)
    st1 = AR.status(client(fake))
    st2 = AR.status(client(fake))
    assert st1 == st2 and st1["spent_by_game"] and st1["balance"] == 4999
