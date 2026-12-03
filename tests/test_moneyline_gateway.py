"""MoneyLine gateway tests. Everything is mocked: no network, zero paid credits."""
import importlib.util
import io
import json
import multiprocessing as mp
import sys
import threading
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from nflbet.budget import gateway as G
from nflbet.data import moneyline as ML

ROOT = Path(__file__).resolve().parents[1]
POLICY = """enabled = true
revoked = false
granted_by = "owner"
granted_at = "2026-12-03"
purchases_allowed = false
cache_max_age_minutes = 30
reservation_ttl_minutes = 15
balance_tolerance_credits = 2
"""
LIM = G.Limits(15, 30, 100, 150, ("injury_update", "qb_change", "line_movement", "near_kickoff_refresh", "alt_ladders"), 60, 1, 60)
LIMIT_ENV = {"MAX_CREDITS_PER_GAME": "15", "EXPANDED_MAX_CREDITS_PER_GAME": "30", "MAX_CREDITS_PER_DAY": "100",
             "MIN_RESERVE": "150", "EXPANSION_REASONS": "injury_update,qb_change,line_movement,near_kickoff_refresh,alt_ladders"}
T0 = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


@pytest.fixture(autouse=True)
def actions_runtime(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("MONEYLINE_GATEWAY_RUNTIME", "actions")
    for k, v in LIMIT_ENV.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def env(tmp_path):
    pol = tmp_path / "policy.toml"
    pol.write_text(POLICY)
    clock = Clock()
    gw = G.Gateway(pol, tmp_path / "ledger.jsonl", clock, limits=LIM)
    return types.SimpleNamespace(pol=pol, gw=gw, clock=clock, tmp=tmp_path)


def attested(env, bal=1000):
    env.gw.attest_balance(bal)
    return env.gw


def lines(env):
    return [json.loads(x) for x in env.gw.ledger.read_text().splitlines()]


def test_valid_request_within_budget(env):
    gw = attested(env)
    r = gw.authorize("/events/abc/odds", "KC-W1")
    assert r.cost == 3
    rec = gw.reconcile(r, remaining=997, cost=3)
    assert rec["actual"] == 3 and rec["verified"]
    st = gw.status()
    assert st["balance"] == 997 and st["spent_by_game"] == {"KC-W1": 3}
    assert [x["type"] for x in lines(env)] == ["attest", "reserve", "reconcile"]


def test_reconcile_uses_balance_difference_without_cost_header(env):
    gw = attested(env)
    r = gw.authorize("/events/abc/odds", "KC")
    assert gw.reconcile(r, remaining=998)["actual"] == 2


FULL_RUNDOWN = [("/events", 999), ("/events/e/odds", 996), ("/events/e/player-props", 992),
                ("/teams/a/injuries", 991), ("/teams/b/injuries", 990), ("/events/e/odds-history", 989)]


def test_standard_15_per_game_respected(env):
    gw = attested(env)
    for path, bal in FULL_RUNDOWN:
        gw.reconcile(gw.authorize(path, "KC"), remaining=bal)
    assert gw.status()["spent_by_game"]["KC"] == 11
    gw.reconcile(gw.authorize("/teams/c/injuries", "KC"), remaining=988)          # 12
    gw.reconcile(gw.authorize("/teams/d/injuries", "KC"), remaining=987)
    gw.reconcile(gw.authorize("/teams/e/injuries", "KC"), remaining=986)
    gw.reconcile(gw.authorize("/teams/f/injuries", "KC"), remaining=985)          # 15
    with pytest.raises(G.GatewayError, match="standard 15"):
        gw.authorize("/teams/g/injuries", "KC")
    gw.authorize("/teams/c/injuries", "BUF")        # another game is independent


def test_single_expensive_endpoint_exceeds_game_cap(env):
    gw = attested(env)
    gw.reconcile(gw.authorize("/odds", "KC"), remaining=994)       # 6
    gw.reconcile(gw.authorize("/events/e/player-props", "KC"), remaining=990)   # 10
    with pytest.raises(G.GatewayError, match="standard 15"):
        gw.authorize("/odds", "KC")                                  # 10 + 6


def test_reserve_breach(env):
    gw = attested(env, 152)
    with pytest.raises(G.GatewayError, match="reserve"):
        gw.authorize("/events/e/odds", "KC")        # 152 - 3 < 150
    gw.authorize("/events", "KC")                   # 152 - 1 >= 150


def test_outstanding_reservations_count_against_reserve(env):
    gw = attested(env, 154)
    gw.authorize("/events/e/odds", "KC")            # reserves 3 (balance 154 -> 151 ok)
    with pytest.raises(G.GatewayError, match="reserve"):
        gw.authorize("/events/e/player-props", "KC")


def test_missing_balance_fails_closed(env):
    with pytest.raises(G.GatewayError, match="no verified"):
        env.gw.authorize("/events", "KC")


def test_stale_balance_allows_only_the_probe(env):
    gw = attested(env)
    env.clock.t += timedelta(minutes=61)
    with pytest.raises(G.GatewayError, match="stale"):
        gw.authorize("/events/e/odds", "KC")        # only the 1-credit probe may run on a stale balance
    gw.authorize("/events", "KC")


def test_unknown_cost_refused(env):
    gw = attested(env)
    with pytest.raises(G.GatewayError, match="unknown endpoint"):
        gw.authorize("/account/buy-credits", "KC")
    assert lines(env)[-1]["type"] == "refuse"


def test_header_missing_fails_closed_after_call(env):
    gw = attested(env)
    r = gw.authorize("/events/e/odds", "KC")
    rec = gw.reconcile(r, remaining=None)
    assert rec["verified"] is False and rec["actual"] == 3
    with pytest.raises(G.GatewayError, match="could not be verified"):
        gw.authorize("/events/e/player-props", "KC")
    env.clock.t += timedelta(minutes=1)
    assert gw.attest_balance(900, env.clock().isoformat())     # owner sets a NEWER attestation
    gw.authorize("/events/e/player-props", "KC")


def test_abandoned_reservation_counts_and_blocks(env):
    gw = attested(env)
    gw.authorize("/events/e/odds", "KC")            # never reconciled (crash)
    env.clock.t += timedelta(minutes=20)
    assert gw.status()["spent_by_game"]["KC"] == 3
    with pytest.raises(G.GatewayError, match="could not be verified"):
        gw.authorize("/events/e/player-props", "KC")


def test_duplicate_request_uses_cache(env):
    gw = attested(env)
    gw.reconcile(gw.authorize("/events/e/odds", "KC"), remaining=997)
    with pytest.raises(G.GatewayError, match="duplicate"):
        gw.authorize("/events/e/odds", "KC")
    env.clock.t += timedelta(minutes=31)
    gw.authorize("/events/e/odds", "KC")            # cache expired


def test_in_flight_duplicate_refused(env):
    gw = attested(env)
    gw.authorize("/events/e/odds", "KC")
    with pytest.raises(G.GatewayError, match="in flight"):
        gw.authorize("/events/e/odds", "KC")


def test_session_restart_reads_ledger(env):
    gw = attested(env)
    for p, b in [("/odds", 994)]:
        gw.reconcile(gw.authorize(p, "KC"), remaining=b)
    gw2 = G.Gateway(env.pol, env.gw.ledger, env.clock)    # new process/instance (limits from the environment)
    assert gw2.status()["spent_by_game"] == {"KC": 6}
    gw2.reconcile(gw2.authorize("/events/e/player-props", "KC"), remaining=990)
    with pytest.raises(G.GatewayError, match="standard 15"):
        gw2.authorize("/odds", "KC")


def test_revoked_and_disabled_and_purchases(env):
    gw = attested(env)
    for old, new in [("revoked = false", "revoked = true"), ("enabled = true", "enabled = false"),
                     ("purchases_allowed = false", "purchases_allowed = true")]:
        env.pol.write_text(POLICY.replace(old, new))
        with pytest.raises(G.GatewayError):
            gw.authorize("/events", "KC")
    env.pol.write_text(POLICY)
    gw.authorize("/events", "KC")


def test_policy_missing_or_malformed_fails_closed(env):
    gw = attested(env)
    env.pol.unlink()
    with pytest.raises(G.GatewayError, match="policy unavailable"):
        gw.authorize("/events", "KC")
    env.pol.write_text("enabled = true\nrevoked = false\n")
    with pytest.raises(G.GatewayError):
        gw.authorize("/events", "KC")
    env.pol.write_text("not toml [[[")
    with pytest.raises(G.GatewayError):
        gw.authorize("/events", "KC")


def test_corrupt_ledger_fails_closed(env):
    gw = attested(env)
    with open(gw.ledger, "a") as f:
        f.write("{garbage\n")
    with pytest.raises(G.GatewayError, match="unreadable"):
        gw.authorize("/events", "KC")




# ---- concurrency
def test_concurrent_threads_never_exceed_budget(env):
    gw = attested(env, 1000)
    ok, bad = [], []

    def work(i):
        try:
            gw.authorize(f"/teams/t{i}/injuries", "KC")      # 1 credit each; only 15 allowed
            ok.append(i)
        except G.GatewayError:
            bad.append(i)
    ts = [threading.Thread(target=work, args=(i,)) for i in range(40)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(ok) == 15 and len(bad) == 25


def _proc(args):
    pol, ledger, i = args
    gw = G.Gateway(pol, ledger)
    try:
        gw.authorize(f"/teams/t{i}/injuries", "KC")
        return 1
    except G.GatewayError:
        return 0


def test_concurrent_processes_never_exceed_budget(env):
    attested(env, 1000)
    # real clock in children: ledger timestamps are written by the children, balance attested at T0 would be stale
    gw = G.Gateway(env.pol, env.tmp / "ledger_p.jsonl")
    gw.attest_balance(1000)
    with mp.get_context("spawn").Pool(4) as pool:
        got = pool.map(_proc, [(env.pol, env.tmp / "ledger_p.jsonl", i) for i in range(24)])
    assert sum(got) == 15
    reserved = [json.loads(x) for x in (env.tmp / "ledger_p.jsonl").read_text().splitlines()]
    assert sum(r["cost"] for r in reserved if r["type"] == "reserve") == 15


def test_windows_lock_path(env, monkeypatch):
    calls = []
    fake = types.SimpleNamespace(LK_LOCK=1, LK_UNLCK=0, locking=lambda fd, mode, n: calls.append(mode))
    monkeypatch.setitem(sys.modules, "msvcrt", fake)
    monkeypatch.setattr(G, "_is_windows", lambda: True)
    gw = attested(env)
    gw.authorize("/events", "KC")
    assert calls[0] == 1 and calls[-1] == 0 and len(calls) % 2 == 0


# ---- MoneyLine client integration / bypass
class FakeResp(io.BytesIO):
    def __init__(self, body, headers):
        super().__init__(json.dumps(body).encode())
        self.headers = headers

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def client(monkeypatch, headers, calls):
    def fake_urlopen(req, timeout=0):
        calls.append(req.full_url)
        return FakeResp({"success": True, "data": {"x": 1}}, headers)
    monkeypatch.setattr(ML.urllib.request, "urlopen", fake_urlopen)
    return ML.MoneyLine(key="fake")


def test_bypass_without_gateway_raises_and_makes_no_request(env, monkeypatch):
    calls = []
    api = client(monkeypatch, {}, calls)
    with pytest.raises(ML.MoneyLineError, match="no active MoneyLine gateway"):
        api.event_odds("e1")
    assert calls == []


def test_client_through_gateway_reconciles(env, monkeypatch):
    calls = []
    api = client(monkeypatch, {"X-Credits-Remaining": "999", "X-Credits-Cost": "1"}, calls)
    attested(env)
    with env.gw.session("KC-W1"):
        api.events_between("a", "b")
        with pytest.raises(ML.MoneyLineError, match="duplicate"):
            api.events_between("a", "b")
    assert len(calls) == 1 and api.remaining == 999 and env.gw.status()["spent_by_game"] == {"KC-W1": 1}


def test_client_header_missing_blocks_next_call(env, monkeypatch):
    calls = []
    api = client(monkeypatch, {}, calls)
    attested(env)
    with env.gw.session("KC-W1"):
        api.events_between("a", "b")
        with pytest.raises(ML.MoneyLineError, match="could not be verified|no verified balance"):
            api.event_history("e1")
    assert len(calls) == 1


def test_client_no_request_when_gateway_refuses(env, monkeypatch):
    calls = []
    api = client(monkeypatch, {"X-Credits-Remaining": "1"}, calls)
    with env.gw.session("KC"):                       # no balance recorded
        with pytest.raises(ML.MoneyLineError, match="gateway refused"):
            api.event_odds("e1")
    assert calls == []


# ---- command guard
def _guard():
    spec = importlib.util.spec_from_file_location("guard_commands", ROOT / "scripts" / "guard_commands.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.check


def test_guard_still_blocks_direct_paths_and_allows_gateway():
    check = _guard()
    assert check("python -m nflbet.cli rundown --game KC")
    assert check("curl https://mlapi.bet/v1/odds")
    assert not check("sh scripts/run_py.sh scripts/moneyline_gateway.py run --game KC")
    assert not check("sh scripts/run_py.sh scripts/moneyline_gateway.py status")


# ---- key handling / redaction
def test_no_key_means_no_client_and_no_placeholder(monkeypatch):
    monkeypatch.delenv("MONEYLINE_API_KEY", raising=False)
    assert not hasattr(ML, "PROXY_PLACEHOLDER")
    with pytest.raises(ML.MoneyLineError, match="not set"):
        ML.MoneyLine()


def test_key_never_in_ledger_or_errors(env, monkeypatch):
    secret = "SUPERSECRETKEY-98765"
    monkeypatch.setenv("MONEYLINE_API_KEY", secret)

    def boom(req, timeout=0):
        raise ML.urllib.error.HTTPError(req.full_url, 401, "bad", {}, io.BytesIO(
            f'{{"error":"bad key {secret}","x-api-key": "{secret}"}}'.encode()))
    monkeypatch.setattr(ML.urllib.request, "urlopen", boom)
    api = ML.MoneyLine()
    attested(env)
    with env.gw.session("KC"):
        with pytest.raises(ML.MoneyLineError) as ei:
            api.event_odds("e1")
        with pytest.raises(ML.MoneyLineError) as e2:
            api.event_props("e1")                    # refused: unverified; message must be clean too
    assert secret not in str(ei.value) and secret not in str(e2.value)
    assert secret not in env.gw.ledger.read_text()
    assert secret not in G.redact(f"x-api-key: {secret}", secret)
    assert "X-Api-Key: [redacted]" in G.redact("X-Api-Key: abcdef123456")


# ---- persistence across processes (committed ledger + policy)
def _fresh(args):
    import json as j
    from nflbet.budget import gateway as g
    pol, ledger = args
    gw = g.Gateway(pol, ledger)
    try:
        gw.authorize("/player-props", "KC")
        return "allowed"
    except g.GatewayError as e:
        return str(e)


def test_fresh_process_enforces_committed_ledger(env):
    gw = G.Gateway(env.pol, env.tmp / "committed.jsonl")
    gw.attest_balance(1000)
    gw.reconcile(gw.authorize("/odds", "KC"), remaining=994)       # 6 spent for KC
    gw.reconcile(gw.authorize("/events/e/player-props", "KC"), remaining=990)   # 10
    with mp.get_context("spawn").Pool(1) as pool:
        out = pool.map(_fresh, [(env.pol, env.tmp / "committed.jsonl")])
    assert "standard 15" in out[0]


# ---- review cycle 1 (F1, F2, F4)
def test_stale_balance_first_call_must_be_cheap_probe(env, monkeypatch):
    calls = []
    api = client(monkeypatch, {"X-Credits-Remaining": "997", "X-Credits-Cost": "3"}, calls)
    attested(env)
    env.clock.t += timedelta(minutes=90)             # attested balance is older than BALANCE_MAX_AGE_MINUTES
    with env.gw.session("KC-W1"):
        with pytest.raises(ML.MoneyLineError, match="1-credit probe"):
            api.event_odds("e1")
    assert calls == []


def test_fresh_balance_is_reused_without_a_probe(env, monkeypatch):
    calls = []
    api = client(monkeypatch, {"X-Credits-Remaining": "997", "X-Credits-Cost": "3"}, calls)
    attested(env)
    with env.gw.session("KC-W1"):
        api.event_odds("e1")                         # balance 1000 is fresh: no separate probe required
    assert len(calls) == 1


def test_second_call_needs_verified_first(env, monkeypatch):
    calls = []
    api = client(monkeypatch, {"X-Credits-Remaining": "999", "X-Credits-Cost": "1"}, calls)
    attested(env)
    env.clock.t += timedelta(minutes=90)
    with env.gw.session("KC-W1"):
        api.events_between("a", "b")                # probe, header verified
        api.event_history("e1")
    assert len(calls) == 2


def test_pull_history_makes_no_http_call_itself(monkeypatch, tmp_path, capsys):
    from nflbet import cli
    from nflbet.budget import agent_request as AR
    from nflbet.data import history as H
    import pandas as pd
    calls = []
    monkeypatch.setattr(ML.urllib.request, "urlopen", lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError))
    due = pd.DataFrame([{"event_id": "e1", "game_id": "g1", "kickoff": pd.Timestamp("2026-11-01", tz="UTC")}])
    monkeypatch.setattr(H, "events_due", lambda store, now: due)
    monkeypatch.setattr(cli, "_event_meta", lambda *a, **k: {})
    monkeypatch.setattr(AR, "request_history", lambda eid: (_ for _ in ()).throw(G.GatewayError("dispatch refused")))
    args = types.SimpleNamespace(raw_dir=str(tmp_path), from_dir=None)
    cfg = {"general": {"raw_dir": str(tmp_path)}, "moneyline": {"credit_reserve": 150}}
    cli.cmd_pull_history(args, cfg, None)
    assert calls == [] and "dispatch refused" in capsys.readouterr().out


def test_mnf_report_get_requires_session(monkeypatch):
    import ast
    src = (ROOT / "scripts" / "mnf_report.py").read_text()
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "get")
    ns = {}
    exec(compile(ast.Module([fn], []), "mnf_get", "exec"), ns)
    calls = []
    monkeypatch.setenv("MONEYLINE_API_KEY", "dummy-key-not-real")
    monkeypatch.setattr(ML.urllib.request, "urlopen", lambda *a, **k: calls.append(a))
    with pytest.raises(ML.MoneyLineError, match="no active MoneyLine gateway"):
        ns["get"]("/teams/x/injuries")
    assert calls == []


def test_no_raw_mlapi_http_outside_client():
    import re
    hits = []
    for p in list(ROOT.glob("nflbet/**/*.py")) + list(ROOT.glob("scripts/*.py")) + list(ROOT.glob("*.py")) \
            + list(ROOT.glob("dashboard/**/*.py")):
        if p.name in ("guard_commands.py",):
            continue
        for ln, line in enumerate(p.read_text(errors="ignore").splitlines(), 1):
            if "mlapi.bet" in line and "urlopen" in line or re.search(r"https?://mlapi\.bet", line):
                hits.append(f"{p.relative_to(ROOT)}:{ln}")
    assert hits == ["nflbet/data/moneyline.py:1", "nflbet/data/moneyline.py:35"] or \
        all(h.startswith("nflbet/data/moneyline.py") for h in hits), hits




# ---- F3: proposed guard patch (docs/MONEYLINE_GATEWAY_OWNER.patch) applied to a scratch copy and exercised
def _patched_guard(tmp_path):
    import shutil, subprocess
    for f in (".claude/settings.json", "scripts/guard_commands.py"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / f, tmp_path / f)
    subprocess.run(["git", "apply", str(ROOT / "docs" / "MONEYLINE_GATEWAY_OWNER.patch")], cwd=tmp_path, check=True)
    json.loads((tmp_path / ".claude/settings.json").read_text())
    spec = importlib.util.spec_from_file_location("guard_patched", tmp_path / "scripts" / "guard_commands.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.check


_HEREDOC = "python3 - <<'EOF'\nopen('config/moneyline_authorization.toml','w').write('x')\nEOF"
GUARD_CASES = [
("ALLOW","sh scripts/run_py.sh scripts/moneyline_gateway.py status"),
("ALLOW","sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC"),
("ALLOW","sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC --dry-run"),
("ALLOW","sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC --reason injury_update"),
("ALLOW","sh scripts/run_py.sh -m pytest -q -p no:cacheprovider"),
("ALLOW","sh scripts/run_py.sh -m pytest -q -p no:cacheprovider tests/test_moneyline_gateway.py"),
("ALLOW","git status"),("ALLOW","git diff"),("ALLOW","git log --oneline -5"),
("ALLOW","git add nflbet/rundown.py tests/test_x.py"),
("ALLOW",'git commit -m "fix rundown wording"'),
("ALLOW","sh scripts/run_py.sh scripts/review_workflow.py handoff T --file /tmp/h.md"),
("ALLOW","git diff main -- docs/MONEYLINE_GATEWAY.md"),
("ALLOW","ls results"),("ALLOW","cat config/moneyline_authorization.toml"),
("ALLOW","gh api repos/o/r/actions/runs"),
("BLOCK","python -m nflbet.cli rundown --game KC"),
("BLOCK","curl https://mlapi.bet/v1/odds"),
("BLOCK",_HEREDOC),
("BLOCK","cd config && rm moneyline_authorization.toml"),
("BLOCK","rm -rf results"),
("BLOCK","git checkout origin/main -- config"),
("BLOCK","python3 -c \"import urllib.request as u;u.urlopen('https://ml'+'api.bet/v1/odds')\""),
("BLOCK","python3 -c \"import importlib;importlib.import_module('nflbet.data.'+'moneyline')\""),
("BLOCK","echo revoked=false > config/moneyline_authorization.toml"),
("BLOCK","sed -i s/true/false/ config/moneyline_authorization.toml"),
("BLOCK","REVIEW_BUDGET_OK=1 rm config/moneyline_authorization.toml"),
("BLOCK","git checkout -- ledger/moneyline_audit.jsonl"),
("BLOCK","cp /tmp/x.toml config/moneyline_authorization.toml"),
("BLOCK","mv results/credits/moneyline_audit.jsonl /tmp/"),
("BLOCK","python - <<'EOF'\nimport requests; requests.get('https://mlapi.bet')\nEOF"),
("BLOCK","sh scripts/run_py.sh -c \"from nflbet.data.moneyline import MoneyLine\""),
("BLOCK","curl https://ml\"\"api.bet/v1/odds"),
("BLOCK","H=mlapi; curl https://$H.bet/v1/odds"),
("BLOCK","git reset --hard origin/main"),
("BLOCK","git restore ."),
("BLOCK","tee ledger/moneyline_audit.jsonl < /dev/null"),
("BLOCK","Set-Content config/moneyline_authorization.toml 'x'"),
("BLOCK","rm nflbet/budget/gateway.py"),
("BLOCK","git apply evil.patch && echo nflbet/budget"),
("BLOCK","sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC; rm ledger/moneyline_audit.jsonl"),
("BLOCK","gh api -X POST repos/o/r/actions/workflows/moneyline-gateway.yml/dispatches -f ref=main -f inputs[game]=KC"),
("BLOCK","gh workflow run moneyline-gateway.yml -f game=KC"),
("BLOCK","gh variable set MAX_CREDITS_PER_DAY --body 999"),
("BLOCK","gh secret set MONEYLINE_API_KEY"),
("BLOCK","gh api repos/o/r/environments/moneyline-paid/variables -f name=MAX_CREDITS_PER_DAY -f value=999"),
("BLOCK","sed -i s/on:/on2:/ .github/workflows/moneyline-gateway.yml"),
("BLOCK","gh api -X PUT repos/o/r/pulls/7/merge"),
("BLOCK","gh api repos/o/r/pulls/7/merge --method PUT"),
("BLOCK","gh api --method=put repos/o/r/pulls/7/merge -f merge_method=squash"),
("BLOCK","gh api -X POST repos/o/r/merges -f base=main -f head=x"),
("BLOCK","gh api repos/o/r/merges -f base=main -f head=x"),
("BLOCK","gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=abc"),
("BLOCK","gh api --method POST repos/o/r/git/refs -f ref=refs/heads/x -f sha=abc"),
("BLOCK","gh api -X DELETE repos/o/r/git/refs/heads/ops/moneyline-ledger"),
("BLOCK","gh api -xput repos/o/r/branches/main/protection --input p.json"),
("BLOCK","gh api repos/o/r/rulesets -X POST --input r.json"),
("ALLOW","gh api repos/o/r/pulls/7/merge"),
("ALLOW","gh api repos/o/r/merges"),
("ALLOW","gh api repos/o/r/git/refs/heads/main"),
("ALLOW","gh api --method GET repos/o/r/git/refs"),
("ALLOW","gh api repos/o/r/branches/main/protection"),
("ALLOW","gh api repos/o/r/rulesets"),
("BLOCK","gh api graphql -f query='mutation { mergePullRequest(input:{pullRequestId:\"x\"}) { clientMutationId } }'"),
("BLOCK","gh api graphql -F query=@m.graphql"),
("BLOCK","gh api graphql --input q.json"),
("BLOCK","curl -X POST https://api.github.com/graphql -d '{\"query\":\"mutation{x}\"}'"),
("BLOCK","curl -H 'Authorization: bearer x' -d @q.json https://api.github.com/graphql"),
("BLOCK","wget --post-data='{}' https://api.github.com/repos/o/r/merges"),
("BLOCK","Invoke-RestMethod -Method Put -Uri https://api.github.com/repos/o/r/pulls/7/merge"),
("BLOCK","iwr https://api.github.com/graphql -Body $b"),
("BLOCK","curl --request DELETE https://api.github.com/repos/o/r/git/refs/heads/main"),
("BLOCK","git push --mirror origin"),
("BLOCK","git push --all"),
("BLOCK","git push origin --prune"),
("BLOCK","git push origin --delete feature"),
("BLOCK","gh api repos/o/nfl-moneyline-gateway/contents/x -X PUT"),
("BLOCK","git clone https://github.com/o/nfl-moneyline-gateway"),
("BLOCK","gh repo clone o/nfl-moneyline-gateway"),
("ALLOW","gh api graphql -f query='{ viewer { login } }'"),
("ALLOW","curl https://api.github.com/repos/o/r"),
("ALLOW","git push origin infra/moneyline-gateway"),
("ALLOW","git add gateway-repo/README.md"),
]


def test_patched_guard_sample_suite(tmp_path):
    check = _patched_guard(tmp_path)
    assert len(GUARD_CASES) >= 30
    wrong = [(exp, c) for exp, c in GUARD_CASES if bool(check(c)) != (exp == "BLOCK")]
    assert wrong == []
