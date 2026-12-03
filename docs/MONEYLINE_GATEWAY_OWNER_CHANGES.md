# Owner changes for INFRA-MLGW (not applied: agents are denied editing these files)

Everything below needs the owner. Until applied, the gateway works but the policy/ledger/code are not protected from
agent edits and the gateway command prompts for approval each time.

## 1. `.claude/settings.json`
* Allow (narrow): `status` and `run` only. `attest-balance` and `revoke` deliberately stay prompt-gated.
* Deny Edit/Write on the policy, gateway package, MoneyLine client, gateway CLI/wrapper and ledger.
* Keep `MONEYLINE_API_KEY=""` in `env`. Cloud: the network secret for host mlapi.bet injects x-api-key at the proxy, so
  agents never see the key (the client sends the placeholder `proxy-injected`). Windows: the key stays in your own
  environment variable / `config/local.toml` (agents cannot read it); the gateway reads it in-process only. Unsetting the
  blanking in `env` would put the key in agent shells: do not.

## 2. `scripts/guard_commands.py`
Allows exactly `sh scripts/run_py.sh scripts/moneyline_gateway.py (status|run ...)` (no shell metacharacters); blocks any other
mention of moneylineapp, `nflbet.data.moneyline`, `MoneyLine(`, curl/wget/urllib/requests/Invoke-WebRequest against mlapi/moneyline,
and shell writes (`>`, tee, sed -i, cp, mv, rm, git checkout/restore, python -c, Set-Content ...) to the protected paths.
**Pattern-based, not a sandbox**; it raises the bar for accidents and casual bypass only.

## 3. `CLAUDE.md`
Already updated on this branch (short "Standing MoneyLine authorization" note).

## 4. Consolidated activation block
Save the patch below as `mlgw.patch` in the repo root (or extract it: `sed -n '/^--- BEGIN PATCH/,/^--- END PATCH/p' docs/MONEYLINE_GATEWAY_OWNER_CHANGES.md | sed '1d;$d' > mlgw.patch`).

```
--- BEGIN PATCH
--- a/.claude/settings.json
+++ b/.claude/settings.json
@@ -35,6 +35,8 @@
     "allow": [
       "Bash(sh scripts/run_py.sh scripts/review_workflow.py:*)",
       "Bash(sh scripts/run_py.sh -m pytest:*)",
+      "Bash(sh scripts/run_py.sh scripts/moneyline_gateway.py status:*)",
+      "Bash(sh scripts/run_py.sh scripts/moneyline_gateway.py run:*)",
       "Bash(git status:*)",
       "Bash(git diff:*)",
       "Bash(git log:*)",
@@ -59,6 +61,18 @@
       "Write(./scripts/review_workflow.py)",
       "Edit(./scripts/run_py.sh)",
       "Write(./scripts/run_py.sh)",
+      "Edit(./config/moneyline_authorization.toml)",
+      "Write(./config/moneyline_authorization.toml)",
+      "Edit(./nflbet/budget/**)",
+      "Write(./nflbet/budget/**)",
+      "Edit(./nflbet/data/moneyline.py)",
+      "Write(./nflbet/data/moneyline.py)",
+      "Edit(./scripts/moneyline_gateway.py)",
+      "Write(./scripts/moneyline_gateway.py)",
+      "Edit(./scripts/moneyline_gateway.ps1)",
+      "Write(./scripts/moneyline_gateway.ps1)",
+      "Edit(./results/credits/**)",
+      "Write(./results/credits/**)",
       "Bash(git add -f:*)",
       "Bash(git add --force:*)"
     ]
--- a/scripts/guard_commands.py
+++ b/scripts/guard_commands.py
@@ -28,12 +28,24 @@
     (r"(^|[;&|]\s*)(printenv|env|set|export\s+-p|declare\s+-x)\s*($|[;&|>])", "would dump environment variables (secrets)"),
     (r"\$\{?(ANTHROPIC_API_KEY|CLAUDE_CODE_OAUTH_TOKEN|GH_TOKEN|GITHUB_TOKEN|ODDS_API_KEY|THE_ODDS_API_KEY|MONEYLINE_API_KEY|SPORTRADAR_API_KEY|DISCORD_WEBHOOK)", "would expose a credential variable"),
     (r"/proc/[^ ]*/environ", "would read process environment (secrets)"),
+    # MoneyLine gateway (INFRA-MLGW): paid calls go ONLY through scripts/moneyline_gateway.py. Pattern-based, not a sandbox.
+    (r"(moneylineapp|nflbet\.data(\.|\s+import\s+)moneyline|nflbet/data/moneyline|\bMoneyLine\s*\()",
+     "direct use of the MoneyLine client; use scripts/moneyline_gateway.py"),
+    (r"\b(curl|wget|Invoke-WebRequest|Invoke-RestMethod|iwr|irm|urllib|requests|httpx)\b[^|;&]*(mlapi|moneyline)",
+     "direct HTTP call to MoneyLine; use scripts/moneyline_gateway.py"),
+    (r"(>>?|\btee\b|\bsed\s+-[a-zA-Z]*i|\bperl\s+-[a-zA-Z]*i|\bcp\b|\bmv\b|\brm\b|\btruncate\b|\bdd\b|\bSet-Content\b|\bAdd-Content\b|\bOut-File\b|\bgit\s+(checkout|restore|rm|apply|stash)\b|\bpython[0-9.]*\s+-c\b|\bopen\()"
+     r"[^|;&]*(config/moneyline_authorization|nflbet/budget|nflbet/data/moneyline|scripts/moneyline_gateway|results/credits)",
+     "would modify the MoneyLine authorization policy, gateway or audit ledger (owner only)"),
 ]
 
+GATEWAY_OK = re.compile(r"^\s*sh scripts/run_py\.sh scripts/moneyline_gateway\.py (status|run)( [A-Za-z0-9_ ./,=\"'-]*)?$")
+
 
 def check(command: str, branch: str = "") -> str:
     if "REVIEW_BUDGET_OK=1" in command and re.search(r"(rundown|ingest-odds|pull-history|mlapi|the-odds-api)", command):
         return ""
+    if GATEWAY_OK.match(command):          # the approved gateway; it enforces policy/budget itself
+        return ""
     for pat, why in RULES:
         if re.search(pat, command):
             return why
--- END PATCH
```

Cloud (bash):
```
git apply --check mlgw.patch && git apply mlgw.patch && rm mlgw.patch
sh scripts/run_py.sh scripts/moneyline_gateway.py status        # policy active, balance null
sh scripts/run_py.sh scripts/moneyline_gateway.py attest-balance <balance from the MoneyLine dashboard>   # once
git add .claude/settings.json scripts/guard_commands.py results/credits/moneyline_audit.jsonl && git commit -m "Activate MoneyLine gateway"
sh scripts/run_py.sh -m pytest -q -p no:cacheprovider tests/test_moneyline_gateway.py
```
Windows PowerShell (Git for Windows provides `git`; `git apply` works as above):
```
git apply --check mlgw.patch; git apply mlgw.patch; Remove-Item mlgw.patch
.\scripts\moneyline_gateway.ps1 status
.\scripts\moneyline_gateway.ps1 attest-balance <balance>
.\scripts\moneyline_gateway.ps1 run --game KC
```
Cloud: confirm the proxy secret for host mlapi.bet is configured in the environment settings.

## 5. Revocation (any one)
1. `sh scripts/run_py.sh scripts/moneyline_gateway.py revoke` (PowerShell: `.\scripts\moneyline_gateway.ps1 revoke`), or
2. edit `config/moneyline_authorization.toml`: `revoked = true` or `enabled = false`, commit, or
3. delete the file (fails closed), and optionally remove the cloud network secret / local key.
Verify: `... moneyline_gateway.py status` shows the policy as revoked/unavailable and `run --game KC` reports a LIMITATION and uses the cache.
