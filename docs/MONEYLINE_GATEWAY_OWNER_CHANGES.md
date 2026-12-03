# Owner changes for INFRA-MLGW (not applied: agents are denied editing these files)

Everything below needs the owner. Until applied, the gateway works but: the gateway command prompts for approval each time,
and nothing stops an agent editing the policy, gateway or ledger except the existing review process. **A regex guard is
defence in depth, not a sandbox**, and permission deny rules only bind Claude Code tool calls. Agent-proof protection of the
policy and ledger needs OS-level read-only permissions on the owner's machine and/or branch protection or CODEOWNERS on
GitHub (optional steps below).

## What the patch changes (`docs/MONEYLINE_GATEWAY_OWNER.patch`, verified with `git apply --check` and by a test)
* `.claude/settings.json`: allow only `status` and `run` of the gateway (`attest-balance`, `revoke`, `pull-history` stay
  prompt-gated); deny Edit/Write on the policy, `nflbet/budget/**`, `nflbet/data/moneyline.py`, the gateway script and `.ps1`,
  `scripts/mnf_report.py` and `results/credits/**`. `MONEYLINE_API_KEY=""` stays in `env`.
* `scripts/guard_commands.py`: allows exactly the gateway `status|run|pull-history` command and the ledger commit
  (`git add results/credits/moneyline_audit.jsonl [&& git commit -m "..."]`). It blocks, even with `REVIEW_BUDGET_OK=1`:
  any command naming the policy/ledger/gateway/client files together with a mutating verb or inline interpreter; rm/mv/cp/
  checkout/restore/reset/clean of `results` or `config` or the whole tree; inline python (`-c`, `-`, heredoc) that
  mentions moneyline/mlapi/credits, or combines network libraries with string obfuscation; importlib/`__import__` of project
  modules; curl/wget/Invoke-WebRequest with variable or quote-split URLs. It also blocks `MoneyLine(`, `nflbet.data.moneyline`
  and `moneylineapp`.

### Honest limits of the guard
It matches text. A determined process can still evade it (encodings, files written by other tools, a script written then run,
renamed copies). It also over-blocks some rare legitimate commands (e.g. `rm` of a file under `results/`); the owner can run those
by hand. The key point: the **gateway itself** (in-process checks, ledger, fail-closed) is the real control for Python code;
the guard only makes shell-level bypass harder.

### Sample suite run through the patched `check()` (39 commands; also run as a test)
| command | expected | got | |
|---|---|---|---|
| sh scripts/run_py.sh scripts/moneyline_gateway.py status | ALLOW | ALLOW | ok |
| sh scripts/run_py.sh scripts/moneyline_gateway.py run --game KC | ALLOW | ALLOW | ok |
| sh scripts/run_py.sh -m pytest -q -p no:cacheprovider | ALLOW | ALLOW | ok |
| sh scripts/run_py.sh -m pytest -q -p no:cacheprovider tests/test_money | ALLOW | ALLOW | ok |
| git status | ALLOW | ALLOW | ok |
| git diff | ALLOW | ALLOW | ok |
| git log --oneline -5 | ALLOW | ALLOW | ok |
| git add nflbet/rundown.py tests/test_x.py | ALLOW | ALLOW | ok |
| git commit -m "fix rundown wording" | ALLOW | ALLOW | ok |
| sh scripts/run_py.sh scripts/review_workflow.py handoff T --file /tmp/ | ALLOW | ALLOW | ok |
| git add results/credits/moneyline_audit.jsonl && git commit -m "MoneyL | ALLOW | ALLOW | ok |
| git diff main -- docs/MONEYLINE_GATEWAY.md | ALLOW | ALLOW | ok |
| ls results | ALLOW | ALLOW | ok |
| cat config/moneyline_authorization.toml | ALLOW | ALLOW | ok |
| python -m nflbet.cli rundown --game KC | BLOCK | BLOCK | ok |
| curl https://mlapi.bet/v1/odds | BLOCK | BLOCK | ok |
| python3 - <<'EOF' ... | BLOCK | BLOCK | ok |
| cd config && rm moneyline_authorization.toml | BLOCK | BLOCK | ok |
| rm -rf results | BLOCK | BLOCK | ok |
| git checkout origin/main -- config | BLOCK | BLOCK | ok |
| python3 -c "import urllib.request as u;u.urlopen('https://ml'+'api.bet | BLOCK | BLOCK | ok |
| python3 -c "import importlib;importlib.import_module('nflbet.data.'+'m | BLOCK | BLOCK | ok |
| echo revoked=false > config/moneyline_authorization.toml | BLOCK | BLOCK | ok |
| sed -i s/11/99/ config/moneyline_authorization.toml | BLOCK | BLOCK | ok |
| REVIEW_BUDGET_OK=1 rm config/moneyline_authorization.toml | BLOCK | BLOCK | ok |
| git checkout -- results/credits/moneyline_audit.jsonl | BLOCK | BLOCK | ok |
| cp /tmp/x.toml config/moneyline_authorization.toml | BLOCK | BLOCK | ok |
| mv results/credits/moneyline_audit.jsonl /tmp/ | BLOCK | BLOCK | ok |
| python - <<'EOF' ... | BLOCK | BLOCK | ok |
| sh scripts/run_py.sh -c "from nflbet.data.moneyline import MoneyLine" | BLOCK | BLOCK | ok |
| curl https://ml""api.bet/v1/odds | BLOCK | BLOCK | ok |
| H=mlapi; curl https://$H.bet/v1/odds | BLOCK | BLOCK | ok |
| git reset --hard origin/main | BLOCK | BLOCK | ok |
| git restore . | BLOCK | BLOCK | ok |
| tee results/credits/moneyline_audit.jsonl < /dev/null | BLOCK | BLOCK | ok |
| Set-Content config/moneyline_authorization.toml 'x' | BLOCK | BLOCK | ok |
| rm nflbet/budget/gateway.py | BLOCK | BLOCK | ok |
| git apply evil.patch && echo nflbet/budget | BLOCK | BLOCK | ok |
| sh scripts/run_py.sh scripts/moneyline_gateway.py run --game KC; rm re | BLOCK | BLOCK | ok |

## Key handling
* Cloud: the network secret for host mlapi.bet injects x-api-key at the egress proxy; agents never see the key and the client sends
  the placeholder `proxy-injected`. Keep `MONEYLINE_API_KEY=""` in `env` (do not put the key in agent shells).
* Windows: the key stays in your own environment variable or `config/local.toml` (agents are denied reading it); the gateway
  reads it in-process only. The key and any x-api-key text are redacted from the ledger and error messages.

## Single activation sequence
Run from the repo root on the branch/merge that contains INFRA-MLGW. Bash (cloud or Git Bash):
```
git apply --check docs/MONEYLINE_GATEWAY_OWNER.patch && git apply docs/MONEYLINE_GATEWAY_OWNER.patch
# optional hardening (see below): chmod a-w config/moneyline_authorization.toml ; add the CODEOWNERS entry
sh scripts/run_py.sh scripts/moneyline_gateway.py attest-balance <balance from the MoneyLine dashboard>   # once; balance must be re-verified every 24 h by a gateway call or attestation
sh scripts/run_py.sh scripts/moneyline_gateway.py status         # expect policy "active", the attested balance, no spend
sh scripts/run_py.sh -m pytest -q -p no:cacheprovider tests/test_moneyline_gateway.py
git add .claude/settings.json scripts/guard_commands.py results/credits/moneyline_audit.jsonl && git commit -m "Activate MoneyLine gateway"
```
Windows PowerShell:
```
git apply --check docs\MONEYLINE_GATEWAY_OWNER.patch; git apply docs\MONEYLINE_GATEWAY_OWNER.patch
# optional: icacls config\moneyline_authorization.toml /inheritance:r /grant:r "$($env:USERNAME):(R)"
.\scripts\moneyline_gateway.ps1 attest-balance <balance>
.\scripts\moneyline_gateway.ps1 status
sh scripts/run_py.sh -m pytest -q -p no:cacheprovider tests/test_moneyline_gateway.py
git add .claude/settings.json scripts/guard_commands.py results/credits/moneyline_audit.jsonl; git commit -m "Activate MoneyLine gateway"
```
Cloud: also confirm the proxy secret for host mlapi.bet is configured. The first real use is then
`sh scripts/run_py.sh scripts/moneyline_gateway.py run --game KC` (11 credits at most). After each run commit
`results/credits/moneyline_audit.jsonl` (`git add results/credits/moneyline_audit.jsonl && git commit -m "MoneyLine audit ledger"`)
or the next cloud container will not know the spend.

### Optional hardening (owner machine / GitHub)
* Read-only policy: `chmod a-w config/moneyline_authorization.toml` (re-enable write to revoke by hand, or use the `revoke` command
  which needs a writable file) / Windows `icacls ... /deny "%USERNAME%:(W,D)"`. Run agents as a different OS user from the owner for real isolation.
* GitHub: add to `.github/CODEOWNERS` and enable branch protection with "Require review from Code Owners" on main:
```
/config/moneyline_authorization.toml  @<owner>
/nflbet/budget/                       @<owner>
/nflbet/data/moneyline.py             @<owner>
/scripts/moneyline_gateway.*          @<owner>
/results/credits/                     @<owner>
```
(The ledger is appended after every run, so a CODEOWNERS rule on it makes each ledger commit need owner review; drop that line if too noisy.)

## Revocation
1. `sh scripts/run_py.sh scripts/moneyline_gateway.py revoke` (PowerShell: `.\scripts\moneyline_gateway.ps1 revoke`; needs the policy writable), or
2. edit `config/moneyline_authorization.toml`: `revoked = true` or `enabled = false`, commit, or
3. delete the file (fails closed), and optionally remove the cloud network secret / local key.
Verify: `... moneyline_gateway.py status` shows the policy revoked/unavailable; `run --game KC` prints a LIMITATION and uses the cache.
