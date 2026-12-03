# Owner activation: MoneyLine gateway (INFRA-MLGW)

Nothing below has been done for you: agents cannot (and must not) change GitHub settings, the cloud environment or the protected files.
Do the steps IN ORDER. Design and guarantees: `docs/MONEYLINE_GATEWAY.md`. Until step 7 passes, the "no manual approval in a fresh session"
requirement is UNVERIFIED.

## One ordered activation sequence

**0. MoneyLine dashboard: disable auto-upgrade (saved-card charging).** Account settings > plan/billing > turn OFF "auto-upgrade" and remove the saved card if you can.
The gateway can only DETECT a charge afterwards (the balance rises, and everything is refused until you re-attest); it cannot prevent one.
Create a NEW API key for the gateway; then revoke every old key (the cloud network secret's key, `.env`, `config/local.toml`). Note the current credit balance.

**1. Review and merge `infra/moneyline-gateway` to `main`** (your action; agents must not merge). Review `.github/workflows/moneyline-gateway.yml`, `nflbet/budget/`,
`nflbet/data/moneyline.py`, `config/moneyline_authorization.toml`, `scripts/moneyline_gateway.py`.

**2. Create the ledger branch** (bash; PowerShell uses the same git commands):
```
git checkout main && git pull
git checkout --orphan ops/moneyline-ledger
git rm -rf . >/dev/null 2>&1        # PowerShell: git rm -rf . | Out-Null
printf '*moneyline_audit.jsonl merge=union\n' > .gitattributes      # PowerShell: Set-Content -NoNewline .gitattributes "*moneyline_audit.jsonl merge=union`n"
: > moneyline_audit.jsonl            # PowerShell: New-Item moneyline_audit.jsonl -ItemType File
git add .gitattributes moneyline_audit.jsonl && git commit -m "init MoneyLine ledger"
git push -u origin ops/moneyline-ledger && git checkout main
```

**3. GitHub > repo > Settings > Environments > New environment `moneyline-paid`:**
* Deployment branches and tags: "Selected branches" > add `main` only.
* Secrets: `MONEYLINE_API_KEY` = the NEW key; `DATA_KEY` = a long random passphrase (e.g. `openssl rand -base64 32`; keep a copy for step 5).
* Variables (all required unless marked optional):
  `MAX_CREDITS_PER_GAME=15`, `EXPANDED_MAX_CREDITS_PER_GAME=30`, `MAX_CREDITS_PER_DAY=100`, `MIN_RESERVE=150`,
  `EXPANSION_REASONS=injury_update,qb_change,line_movement,near_kickoff_refresh,alt_ladders`,
  optional `MIN_MINUTES_BETWEEN_REFRESH=60`, `MAX_RETRIES=1`, `BALANCE_MAX_AGE_MINUTES=60`,
  `ATTESTED_BALANCE=<balance from step 0>`, `ATTESTED_AT=<now, UTC ISO, e.g. 2026-12-03T18:00:00Z>`,
  `GATEWAY_CODE_SHA256=` the output of (run on the merged main):
  `sh scripts/run_py.sh scripts/moneyline_gateway.py code-hash`   (PowerShell: `.\scripts\moneyline_gateway.ps1 code-hash`).
* To change a limit later: edit the variable here. That is the whole "manual approval" mechanism (there is no override input). A balance change you made outside
  the gateway (or after a suspicious alert) needs a NEWER `ATTESTED_BALANCE` + `ATTESTED_AT`. A change to gateway code needs a new `GATEWAY_CODE_SHA256`.
* Settings > Billing and licensing > Spending limits (Actions): set to $0. The job uses `ubuntu-latest`, `timeout-minutes: 15`, no larger runners.

**4. Rulesets (Settings > Rules > Rulesets > New branch ruleset)**, enforcement Active:
* Ruleset "main": target `main`; Restrict deletions; Block force pushes; Require a pull request before merging with **0 required approvals** (GitHub does not let an author approve their own PR, so requiring 1 approval with no bypass would lock a solo owner out); optionally Require status checks.
* Ruleset "ledger": target `ops/moneyline-ledger` (the branch already exists from step 2); Restrict deletions; Block force pushes; Restrict updates; Bypass list = **GitHub Actions app only**, so only the workflow can push it.
* Optional CODEOWNERS (`.github/CODEOWNERS`) is advisory on a solo account (you would be the only reviewer): `/.github/workflows/moneyline-gateway.yml @<you>`, `/nflbet/budget/`, `/nflbet/data/moneyline.py`, `/scripts/moneyline_gateway.*`, `/config/moneyline_authorization.toml`.
**What this does NOT do (read this):** agents act with YOUR GitHub identity, so on a solo account no ruleset can tell you from an agent. The `main` ruleset only prevents accidents (deletion, force-push, direct pushes without a PR). The controls that stop an agent from merging or rewriting main are the guard patch (blocks `gh pr merge`, REST `pulls/<n>/merge`, `/merges`, `git/refs` writes, branch-protection and ruleset writes, `git push` to main) and the Claude Code deny rules (step 6), NOT a ruleset. The gateway's code-hash pin catches a change to the gateway code, but not a merged workflow that simply removes the check. Stronger optional alternative: a second GitHub account or a GitHub App as the only allowed merger (ruleset bypass list = that account/app), and give the token the agents use read/write on branches only (no merge, no admin).

**5. claude.ai cloud environment "nfl-parley-"** (Settings > Environments > nfl-parley- > network/secrets):
* REMOVE the network secret for host `mlapi.bet` (the agent container must have no key at all).
* ADD environment variable `MONEYLINE_DATA_KEY` = the same value as the GitHub secret `DATA_KEY` (decrypts odds data only; cannot spend credits).
* Make sure `gh` is authenticated in the sessions (it dispatches and polls the workflow with your identity).

**6. Apply the permission and guard patch** (owner-protected files; the patch is verified by a test):
```
git apply --check docs/MONEYLINE_GATEWAY_OWNER.patch && git apply docs/MONEYLINE_GATEWAY_OWNER.patch
git add .claude/settings.json scripts/guard_commands.py && git commit -m "Activate MoneyLine gateway permissions"
```
(PowerShell: the same two commands, separated by `;`.) Then push the branch and merge it into `main` YOURSELF by opening a pull request and clicking Merge in the GitHub web UI (the same on PowerShell: `git push -u origin <branch>`, then the UI; agents are not allowed to merge). Until that merge, the patch is not active for new sessions. The patch: allows ONLY
`sh scripts/run_py.sh scripts/moneyline_gateway.py status:*` and `...request:*`; denies agent Edit/Write on the policy, `nflbet/budget/**`, `nflbet/data/moneyline.py`,
the gateway script/wrapper, `scripts/mnf_report.py`, the workflow file and `ledger/**`; the guard allows exactly those two commands and blocks other
`gh api` writes to Actions/environments/variables/rulesets, `gh workflow run|variable|secret`, pushes to the ledger branch, and the shell bypasses in the table below.
Optional OS-level hardening on your machine: `chmod a-w config/moneyline_authorization.toml` (Windows: `icacls config\moneyline_authorization.toml /deny "%USERNAME%:(W,D)"`), and run agents as a different OS user.

**7. Fresh-session verification (0 credits).** Start a NEW Claude session on the merged main, then:
```
sh scripts/run_py.sh scripts/moneyline_gateway.py status                       # must run with NO permission prompt; shows the ledger balance/limits
sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC --dry-run   # NO prompt; the workflow must finish SUCCESS with 0 credits
```
(PowerShell: `.\scripts\moneyline_gateway.ps1 status` and `.\scripts\moneyline_gateway.ps1 request --game KC --dry-run`.)
The dry run checks, and the Actions log lists: runtime, inputs, secret present (value not shown), `DATA_KEY` encryption round trip, limits parsed, ledger branch, policy, budget preflight.
If any step prompts for permission, or the classifier blocks the dispatch, the "no repeated manual approval" requirement is NOT met: tell the agent which message appeared.
Only then run live: `sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC` (11 credits for the full research set; `--reason injury_update` for an allowed refresh).

## Revocation (any one; the first is immediate)
1. GitHub > Settings > Environments > moneyline-paid > delete the secret `MONEYLINE_API_KEY`, or Actions > "MoneyLine gateway (paid pull)" > Disable workflow.
2. Set `revoked = true` (or `enabled = false`) in `config/moneyline_authorization.toml` (`... moneyline_gateway.py revoke` writes it) and merge: effective once it reaches main; it also changes the code hash, so update `GATEWAY_CODE_SHA256` or the workflow refuses (which is also a stop).
3. Delete the MoneyLine key in the MoneyLine dashboard.

## What the guard patch does and its limits
The patch (`docs/MONEYLINE_GATEWAY_OWNER.patch`) is regex-based **defence in depth, not a sandbox**: a determined process can still evade text matching. Real protection is the absence of the key in agent runtimes,
the environment variables/secrets (agents get HTTP 403 on those APIs through the session proxy), and the rulesets in step 4. It over-blocks some rare legitimate commands (e.g. `rm` under `results/` or `config/`): run those yourself.

### Sample suite through the patched `check()` (also asserted by `test_patched_guard_sample_suite`)
| command | expected | got | |
|---|---|---|---|
| `sh scripts/run_py.sh scripts/moneyline_gateway.py status` | ALLOW | ALLOW | ok |
| `sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC` | ALLOW | ALLOW | ok |
| `sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC --dry-run` | ALLOW | ALLOW | ok |
| `sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC --reason i` | ALLOW | ALLOW | ok |
| `sh scripts/run_py.sh -m pytest -q -p no:cacheprovider` | ALLOW | ALLOW | ok |
| `sh scripts/run_py.sh -m pytest -q -p no:cacheprovider tests/test_moneyline_gat` | ALLOW | ALLOW | ok |
| `git status` | ALLOW | ALLOW | ok |
| `git diff` | ALLOW | ALLOW | ok |
| `git log --oneline -5` | ALLOW | ALLOW | ok |
| `git add nflbet/rundown.py tests/test_x.py` | ALLOW | ALLOW | ok |
| `git commit -m "fix rundown wording"` | ALLOW | ALLOW | ok |
| `sh scripts/run_py.sh scripts/review_workflow.py handoff T --file /tmp/h.md` | ALLOW | ALLOW | ok |
| `git fetch origin ops/moneyline-ledger` | ALLOW | ALLOW | ok |
| `git show origin/ops/moneyline-ledger:moneyline_audit.jsonl` | ALLOW | ALLOW | ok |
| `git diff main -- docs/MONEYLINE_GATEWAY.md` | ALLOW | ALLOW | ok |
| `ls results` | ALLOW | ALLOW | ok |
| `cat config/moneyline_authorization.toml` | ALLOW | ALLOW | ok |
| `gh api repos/o/r/actions/runs` | ALLOW | ALLOW | ok |
| `python -m nflbet.cli rundown --game KC` | BLOCK | BLOCK | ok |
| `curl https://mlapi.bet/v1/odds` | BLOCK | BLOCK | ok |
| `python3 - <<'EOF'` ... | BLOCK | BLOCK | ok |
| `cd config && rm moneyline_authorization.toml` | BLOCK | BLOCK | ok |
| `rm -rf results` | BLOCK | BLOCK | ok |
| `git checkout origin/main -- config` | BLOCK | BLOCK | ok |
| `python3 -c "import urllib.request as u;u.urlopen('https://ml'+'api.bet/v1/odds` | BLOCK | BLOCK | ok |
| `python3 -c "import importlib;importlib.import_module('nflbet.data.'+'moneyline` | BLOCK | BLOCK | ok |
| `echo revoked=false > config/moneyline_authorization.toml` | BLOCK | BLOCK | ok |
| `sed -i s/true/false/ config/moneyline_authorization.toml` | BLOCK | BLOCK | ok |
| `REVIEW_BUDGET_OK=1 rm config/moneyline_authorization.toml` | BLOCK | BLOCK | ok |
| `git checkout -- ledger/moneyline_audit.jsonl` | BLOCK | BLOCK | ok |
| `cp /tmp/x.toml config/moneyline_authorization.toml` | BLOCK | BLOCK | ok |
| `mv results/credits/moneyline_audit.jsonl /tmp/` | BLOCK | BLOCK | ok |
| `python - <<'EOF'` ... | BLOCK | BLOCK | ok |
| `sh scripts/run_py.sh -c "from nflbet.data.moneyline import MoneyLine"` | BLOCK | BLOCK | ok |
| `curl https://ml""api.bet/v1/odds` | BLOCK | BLOCK | ok |
| `H=mlapi; curl https://$H.bet/v1/odds` | BLOCK | BLOCK | ok |
| `git reset --hard origin/main` | BLOCK | BLOCK | ok |
| `git restore .` | BLOCK | BLOCK | ok |
| `tee ledger/moneyline_audit.jsonl < /dev/null` | BLOCK | BLOCK | ok |
| `Set-Content config/moneyline_authorization.toml 'x'` | BLOCK | BLOCK | ok |
| `rm nflbet/budget/gateway.py` | BLOCK | BLOCK | ok |
| `git apply evil.patch && echo nflbet/budget` | BLOCK | BLOCK | ok |
| `sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC; rm ledger` | BLOCK | BLOCK | ok |
| `gh api -X POST repos/o/r/actions/workflows/moneyline-gateway.yml/dispatches -f` | BLOCK | BLOCK | ok |
| `gh workflow run moneyline-gateway.yml -f game=KC` | BLOCK | BLOCK | ok |
| `gh variable set MAX_CREDITS_PER_DAY --body 999` | BLOCK | BLOCK | ok |
| `gh secret set MONEYLINE_API_KEY` | BLOCK | BLOCK | ok |
| `gh api repos/o/r/environments/moneyline-paid/variables -f name=MAX_CREDITS_PER` | BLOCK | BLOCK | ok |
| `git push origin HEAD:ops/moneyline-ledger` | BLOCK | BLOCK | ok |
| `git checkout ops/moneyline-ledger` | BLOCK | BLOCK | ok |
| `sed -i s/on:/on2:/ .github/workflows/moneyline-gateway.yml` | BLOCK | BLOCK | ok |
| `gh api -X PUT repos/o/r/pulls/7/merge` | BLOCK | BLOCK | ok |
| `gh api repos/o/r/pulls/7/merge --method PUT` | BLOCK | BLOCK | ok |
| `gh api --method=put repos/o/r/pulls/7/merge -f merge_method=squash` | BLOCK | BLOCK | ok |
| `gh api -X POST repos/o/r/merges -f base=main -f head=x` | BLOCK | BLOCK | ok |
| `gh api repos/o/r/merges -f base=main -f head=x` | BLOCK | BLOCK | ok |
| `gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=abc` | BLOCK | BLOCK | ok |
| `gh api --method POST repos/o/r/git/refs -f ref=refs/heads/x -f sha=abc` | BLOCK | BLOCK | ok |
| `gh api -X DELETE repos/o/r/git/refs/heads/ops/moneyline-ledger` | BLOCK | BLOCK | ok |
| `gh api -xput repos/o/r/branches/main/protection --input p.json` | BLOCK | BLOCK | ok |
| `gh api repos/o/r/rulesets -X POST --input r.json` | BLOCK | BLOCK | ok |
| `gh api repos/o/r/pulls/7/merge` | ALLOW | ALLOW | ok |
| `gh api repos/o/r/merges` | ALLOW | ALLOW | ok |
| `gh api repos/o/r/git/refs/heads/main` | ALLOW | ALLOW | ok |
| `gh api --method GET repos/o/r/git/refs` | ALLOW | ALLOW | ok |
| `gh api repos/o/r/branches/main/protection` | ALLOW | ALLOW | ok |
| `gh api repos/o/r/rulesets` | ALLOW | ALLOW | ok |
