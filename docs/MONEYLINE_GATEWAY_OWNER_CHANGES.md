# Owner activation: MoneyLine gateway in a separate private repo (INFRA-MLGW2)

Nothing below has been done for you: agents cannot (and must not) create repos, change GitHub settings or the cloud environment.
Do the steps IN ORDER. Design, threat model and the mapping of your acceptance checks to tests: `docs/MONEYLINE_GATEWAY.md`.
Until step 7 passes, "no repeated manual approval in a fresh session" is UNVERIFIED.

**0. MoneyLine dashboard.** Turn OFF auto-upgrade (saved-card charging; the gateway can only DETECT a charge afterwards: the balance rises and everything is refused until you
re-attest). Create a NEW API key used only by the gateway; revoke every old key (the one behind the cloud `mlapi.bet` network secret, `.env`, `config/local.toml`). Note the current credit balance.

**1. Create the private repo `<you>/nfl-moneyline-gateway` and push `gateway-repo/` as its root.** On github.com: New repository > Private, no README. Do NOT install the Claude GitHub App on it and do NOT add it to any
Claude session or environment (that is what keeps agents' own GitHub access away from it). From a local clone of the research repo on the branch that contains `gateway-repo/` (bash / Git Bash):
```
git clone https://github.com/<you>/nfl-parley-.git && cd nfl-parley- && git checkout infra/moneyline-gateway
rm -rf /tmp/gw && cp -r gateway-repo /tmp/gw && cd /tmp/gw          # PowerShell: Copy-Item -Recurse gateway-repo $env:TEMP\gw; Set-Location $env:TEMP\gw
git init -b main && git add -A && git commit -m "MoneyLine gateway"
git remote add origin https://github.com/<you>/nfl-moneyline-gateway.git && git push -u origin main
```
(Optional: run its tests first: `pip install -r requirements.txt && python -m pytest -q` inside that folder.)

**2. Create the ledger branch in the gateway repo** (still in `/tmp/gw`; PowerShell equivalents in comments):
```
git checkout --orphan ops/moneyline-ledger && git rm -rf . >/dev/null 2>&1     # PowerShell: git rm -rf . | Out-Null
printf '*moneyline_audit.jsonl merge=union\n' > .gitattributes                # PowerShell: Set-Content -NoNewline .gitattributes "*moneyline_audit.jsonl merge=union`n"
: > moneyline_audit.jsonl                                                       # PowerShell: New-Item moneyline_audit.jsonl -ItemType File
git add .gitattributes moneyline_audit.jsonl && git commit -m "init ledger" && git push -u origin ops/moneyline-ledger && git checkout main
```

**3. Environment `moneyline-paid` (gateway repo > Settings > Environments > New environment).**
* Deployment branches and tags: Selected branches > `main` only.
* Secrets: `MONEYLINE_API_KEY` = the NEW key; `DATA_KEY` = a long random passphrase (e.g. `openssl rand -base64 32`; keep a copy for step 5).
* Variables: `MAX_CREDITS_PER_GAME=15`, `EXPANDED_MAX_CREDITS_PER_GAME=30`, `MAX_CREDITS_PER_DAY=100`, `MIN_RESERVE=150`,
  `EXPANSION_REASONS=injury_update,qb_change,line_movement,near_kickoff_refresh,alt_ladders`; optional `MIN_MINUTES_BETWEEN_REFRESH=60`, `MAX_RETRIES=1`, `BALANCE_MAX_AGE_MINUTES=60`,
  `MAX_RUNS_PER_DAY=50`, `GATEWAY_CODE_SHA256` (optional integrity check: output of `python -m gateway.cli code-hash` in `/tmp/gw`);
  `ATTESTED_BALANCE=<balance from step 0>`, `ATTESTED_AT=<now, UTC ISO, e.g. 2026-12-03T18:00:00Z>`.
* Later: raise a variable to approve a one-off over-limit pull; after a suspicious-balance halt (or any spend outside the gateway) set a NEWER `ATTESTED_BALANCE` + `ATTESTED_AT`.
* Settings > Billing and licensing > Spending limits: set **Actions** to **$0**. The repo is private, so runs use Actions minutes; the free quota covers short runs (a refused run is about 1 minute) and at $0 GitHub stops runs instead of charging.

**4. Rulesets in the gateway repo (Settings > Rules > Rulesets).**
* "main": target `main`; Restrict deletions; Block force pushes (optionally require a pull request with 0 approvals).
* "ledger": target `ops/moneyline-ledger`; Restrict deletions; Block force pushes; Restrict updates; Bypass list = **GitHub Actions app only** (only the workflow can push the ledger).
Agents never hold write access to this repo, so these protect against accidents and your own tokens, not against agents.

**5. The agents' credential (fine-grained PAT) and the cloud environment "nfl-parley-".**
* github.com > Settings > Developer settings > Fine-grained tokens > Generate: Resource owner = you; Repository access = **Only select repositories: nfl-moneyline-gateway**; permissions: **Actions: Read and write**, **Contents: Read-only**, **Metadata: Read-only**, NOTHING else; set an expiry (e.g. 90 days).
* claude.ai > Settings > Environments > "nfl-parley-": REMOVE the network secret for host `mlapi.bet`. ADD environment variables `GATEWAY_REPO=<you>/nfl-moneyline-gateway`, `GATEWAY_DISPATCH_TOKEN=<the PAT>`, `MONEYLINE_DATA_KEY=<same value as DATA_KEY>`.
* Why it is acceptable that agents can see the token and data key: the token cannot write to the gateway repo (no Contents write, no admin), so it cannot change the workflow, policy, code, ledger, variables or secrets; it can only dispatch (spend is bounded by your variables and the ledger), cancel/re-run runs
  (a re-run is a new gated attempt and a repeated `request_id` makes no paid call) and disable the workflow (denial of service, no spend). `MONEYLINE_DATA_KEY` decrypts odds data only and cannot spend credits.
* Check that the Claude GitHub App is NOT installed on the gateway repo (github.com > Settings > Applications), and that it is not selected for any session.
* Known risk: the cloud session's GitHub proxy may override Authorization headers to api.github.com. The client refuses when the credential in use has write/admin on the gateway repo or can reach other repositories, and the dry run reports this; if it does, run the dry run locally or ask for api.github.com to be exempted from credential substitution.

**6. Merge `infra/moneyline-gateway` into the research repo's `main` in the GitHub web UI** (open a pull request and click Merge yourself; agents are not allowed to merge; same on PowerShell). Then apply the owner-protected permission/guard patch in a local clone, push a branch and merge it the same way:
```
git checkout main && git pull && git checkout -b owner/moneyline-permissions
git apply --check docs/MONEYLINE_GATEWAY_OWNER.patch && git apply docs/MONEYLINE_GATEWAY_OWNER.patch      # PowerShell: the same two commands separated by ;
git add .claude/settings.json scripts/guard_commands.py && git commit -m "MoneyLine gateway permissions" && git push -u origin owner/moneyline-permissions
```
The patch allows ONLY `sh scripts/run_py.sh scripts/moneyline_gateway.py status:*` and `...request:*`; denies agent Edit/Write on `nflbet/budget/**`, `nflbet/data/moneyline.py`, the gateway script/wrapper, `scripts/mnf_report.py` and `gateway-repo/**`; and the guard adds the defence-in-depth
rules in the table below (regex: not a sandbox; the real isolation is steps 1-5).

**7. Fresh-session verification (0 credits).** Start a new Claude session and a new Codex session with the three scoped settings on the merged main. Run these checks in both sessions:
```
sh scripts/run_py.sh scripts/moneyline_gateway.py status                        # NO permission prompt; shows ledger balance, spend, limits last recorded
sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC --dry-run    # NO prompt; prints "access check ok", the gateway workflow finishes SUCCESS, 0 credits
```
(PowerShell: `.\scripts\moneyline_gateway.ps1 status` and `... request --game KC --dry-run`.) The dry run lists in the Actions log: runtime, inputs, secret present (value not shown), `DATA_KEY` round trip, limits, ledger branch, policy,
dispatch-rate guard, budget preflight. If any step prompts, the classifier blocks the dispatch, or the access check reports a proxy substitution, "no repeated manual approval" is NOT met: report the exact message.
Verify the workflow log includes `DRY RUN complete` for the requested fixture and a successful conclusion. Repeat `status` after the dry run if the ledger previously had no limits or balance recorded. A cached fallback fails the client dry run. The first live request can pin the exact fixture instead of a team: `sh scripts/run_py.sh scripts/moneyline_gateway.py request --game 2026_13_KC_LA` (up to 11 credits for the full research set; `--reason injury_update` for an allowed refresh).

## Revocation (any one; the first two are immediate)
1. github.com > Settings > Developer settings > Fine-grained tokens > delete the PAT (agents can no longer dispatch or read).
2. Gateway repo > Actions > "MoneyLine gateway (paid pull)" > Disable workflow, and/or delete the environment secret `MONEYLINE_API_KEY`.
3. Set `revoked = true` (or `enabled = false`) in the gateway repo's `config/moneyline_authorization.toml` and push it (owner only), and/or revoke the MoneyLine key in the MoneyLine dashboard.

### Guard patch sample suite (also asserted by `test_patched_guard_sample_suite`)
| command | expected | got | |
|---|---|---|---|
| `sh scripts/run_py.sh scripts/moneyline_gateway.py status` | ALLOW | ALLOW | ok |
| `sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC` | ALLOW | ALLOW | ok |
| `sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC --dry-run` | ALLOW | ALLOW | ok |
| `sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC --reason inj` | ALLOW | ALLOW | ok |
| `sh scripts/run_py.sh -m pytest -q -p no:cacheprovider` | ALLOW | ALLOW | ok |
| `sh scripts/run_py.sh -m pytest -q -p no:cacheprovider tests/test_moneyline_gatew` | ALLOW | ALLOW | ok |
| `git status` | ALLOW | ALLOW | ok |
| `git diff` | ALLOW | ALLOW | ok |
| `git log --oneline -5` | ALLOW | ALLOW | ok |
| `git add nflbet/rundown.py tests/test_x.py` | ALLOW | ALLOW | ok |
| `git commit -m "fix rundown wording"` | ALLOW | ALLOW | ok |
| `sh scripts/run_py.sh scripts/review_workflow.py handoff T --file /tmp/h.md` | ALLOW | ALLOW | ok |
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
| `python3 -c "import urllib.request as u;u.urlopen('https://ml'+'api.bet/v1/odds')` | BLOCK | BLOCK | ok |
| `python3 -c "import importlib;importlib.import_module('nflbet.data.'+'moneyline')` | BLOCK | BLOCK | ok |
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
| `sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC; rm ledger/m` | BLOCK | BLOCK | ok |
| `gh api -X POST repos/o/r/actions/workflows/moneyline-gateway.yml/dispatches -f r` | BLOCK | BLOCK | ok |
| `gh workflow run moneyline-gateway.yml -f game=KC` | BLOCK | BLOCK | ok |
| `gh variable set MAX_CREDITS_PER_DAY --body 999` | BLOCK | BLOCK | ok |
| `gh secret set MONEYLINE_API_KEY` | BLOCK | BLOCK | ok |
| `gh api repos/o/r/environments/moneyline-paid/variables -f name=MAX_CREDITS_PER_D` | BLOCK | BLOCK | ok |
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
| `gh api graphql -f query='mutation { mergePullRequest(input:{pullRequestId:"x"}) ` | BLOCK | BLOCK | ok |
| `gh api graphql -F query=@m.graphql` | BLOCK | BLOCK | ok |
| `gh api graphql --input q.json` | BLOCK | BLOCK | ok |
| `curl -X POST https://api.github.com/graphql -d '{"query":"mutation{x}"}'` | BLOCK | BLOCK | ok |
| `curl -H 'Authorization: bearer x' -d @q.json https://api.github.com/graphql` | BLOCK | BLOCK | ok |
| `wget --post-data='{}' https://api.github.com/repos/o/r/merges` | BLOCK | BLOCK | ok |
| `Invoke-RestMethod -Method Put -Uri https://api.github.com/repos/o/r/pulls/7/merg` | BLOCK | BLOCK | ok |
| `iwr https://api.github.com/graphql -Body $b` | BLOCK | BLOCK | ok |
| `curl --request DELETE https://api.github.com/repos/o/r/git/refs/heads/main` | BLOCK | BLOCK | ok |
| `git push --mirror origin` | BLOCK | BLOCK | ok |
| `git push --all` | BLOCK | BLOCK | ok |
| `git push origin --prune` | BLOCK | BLOCK | ok |
| `git push origin --delete feature` | BLOCK | BLOCK | ok |
| `gh api repos/o/nfl-moneyline-gateway/contents/x -X PUT` | BLOCK | BLOCK | ok |
| `git clone https://github.com/o/nfl-moneyline-gateway` | BLOCK | BLOCK | ok |
| `gh repo clone o/nfl-moneyline-gateway` | BLOCK | BLOCK | ok |
| `gh api graphql -f query='{ viewer { login } }'` | ALLOW | ALLOW | ok |
| `curl https://api.github.com/repos/o/r` | ALLOW | ALLOW | ok |
| `git push origin infra/moneyline-gateway` | ALLOW | ALLOW | ok |
| `git add gateway-repo/README.md` | ALLOW | ALLOW | ok |
