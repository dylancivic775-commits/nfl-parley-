# INFRA-MLGW — user request (verbatim, 2026-12-03)

Permanent Budget-Controlled MoneyLine Authorization

Implement a permanent, persistent, budget-controlled authorization mechanism for the NFL betting research platform so that routine paid MoneyLine API pulls can execute automatically within my approved limits, without requiring repeated session-level approval.

1. Standing authorization
I authorize the use of my existing MoneyLine API credits under the following conditions:
* Maximum consumption: 11 credits per NFL game.
* Minimum remaining account reserve: 150 credits.
* Zero additional purchases or automatic replenishments.
* Always prioritize cached data when sufficiently current.
* Prevent duplicate or unnecessary API requests.
* Authorization persists across sessions and restarts until I revoke it.

2. Inspect the existing infrastructure
Inspect the repository and local Claude Code configuration, including: scripts/guard_commands.py, if present; .claude/settings.json; .claude/settings.local.json; Existing permission hooks and rules; MoneyLine API client and credit tracking; Claude–Codex bridge; Automated research pipeline.
Identify the exact source of the current permission block before modifying anything.

3. Implement persistent budget enforcement
Create or extend a dedicated MoneyLine authorization gateway that:
* Verifies available credits before every paid request.
* Accounts for the maximum possible cost of each request.
* Tracks cumulative usage per game across sessions.
* Prevents simultaneous requests from exceeding the budget through atomic reservations and locking.
* Reconciles actual consumption against reserved credits.
* Blocks requests that would breach either spending limit.
* Fails closed if balances, costs, or usage cannot be verified.
* Maintains a persistent audit log.
* Prevents direct API calls from circumventing the gateway.
Keep the authorization policy and enforcement mechanism protected from unauthorized modification by research agents.

4. Configure Claude Code permissions
Configure narrowly scoped, persistent permissions for the approved gateway through Claude Code's supported permission system.
Do not: Disable security hooks. Enable unrestricted Bash access. Enable bypassPermissions. Use --dangerously-skip-permissions. Override administrator-managed restrictions. Automatically approve unrelated paid services.
If an existing permission rule requires an owner-level configuration change, identify the exact change and present it to me for approval.

5. Automated decision logic
For each research request: 1. Check the cache. 2. Determine whether fresh data is necessary. 3. Verify the available credit balance and request cost. 4. Verify cumulative game-specific spending. 5. Reserve the required credits atomically. 6. Execute the authorized request. 7. Reconcile consumption and record the outcome. 8. Continue the research pipeline automatically.
If authorization fails, use available cached data or clearly report the limitation.

6. Validation and testing
Use mocked API responses and simulated balances. Consume ZERO paid API credits during implementation and testing.
Test the following: Valid request within budget. Request exceeding 11 credits per game. Request dropping the reserve below 150 credits. Missing or unverifiable balance. Unknown request cost. Concurrent requests. Duplicate requests. Session restart. Attempted gateway bypass. Revoked authorization. Windows and PowerShell compatibility.
Run the existing regression test suite and obtain an independent Codex review through the existing bridge if available.

7. Completion report
Do not merely propose changes. Implement and test the solution wherever current permissions allow.
Provide: Root cause of the original permission block. Files created and modified. Permission configuration changes. Test results. Paid credits consumed during implementation. Remaining manual actions, if any. Confirmation of whether authorization persists across sessions.

Preserve all existing model validation, research integrity, and security protections.

The objective is fully automated NFL research within explicitly authorized financial limits, not unrestricted agent access.
