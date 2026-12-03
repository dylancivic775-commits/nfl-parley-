# INFRA-MLGW — owner addendum (verbatim, 2026-12-03, second message)

Continue implementation and independent review. Preserve the owner-level security protections.

Ensure the gateway can securely access the MoneyLine API key without exposing it to research agents. Protect the gateway, spending policy, credit ledger, and authorization configuration from agent modification.

After independent review passes, provide one consolidated set of owner-level commands that I can review and execute to activate permanent authorization.

Verify that authorization persists across new sessions and restarts, and that routine pulls within the 11-credit-per-game limit and 150-credit minimum reserve require no further manual approval.

Also investigate why the Claude–Codex bridge is missing, since we previously implemented one. Do not rebuild it unnecessarily if it exists in another branch or environment.

Consume zero paid API credits during development and testing.

# INFRA-MLGW — owner addendum (verbatim, 2026-12-03, third message)

Continue fixing all four findings. Additionally, implement the following requirements before final approval:

1. Verify the current credit balance before every paid request using a non-billable balance endpoint, if available. If unavailable, use a verified balance with conservative accounting and fail closed when uncertain.
2. Ensure all MoneyLine API requests pass through a single budget-controlled gateway.
3. Protect the API credentials, authorization policy, gateway, and ledger using enforceable runtime access controls. Do not rely solely on regex guards or CODEOWNERS.
4. Ensure failed requests, retries, concurrent sessions, and unexpected shutdowns cannot cause unaccounted spending.
5. Verify that permanent authorization works across fresh Claude sessions without repeated manual approval for requests within my approved budget.
6. Continue using mocked APIs and consume zero paid credits during testing.

After independent review passes, consolidate all remaining owner-level activation steps into one copy-and-paste command sequence appropriate for my actual operating environment.

Do not mark the system complete until these requirements have been verified.

# Coordinator facts for this addendum (verified 2026-12-03)
- MoneyLine docs (https://www.moneylineapp.com/docs/rate-limits): no non-billable balance endpoint is documented. Every response carries x-credits-cost and (on limited plans) x-credits-remaining; "every other data endpoint" costs 1 credit. "Auto-upgrade is on by default: when you pass your plan's credits, your saved card is charged for the next plan" — must be disabled by the owner in the MoneyLine dashboard to honour "zero additional purchases".
- Owner's operating environment for Claude sessions: claude.ai cloud sessions (this environment "nfl-parley-", which holds a proxy network secret for mlapi.bet injecting x-api-key). The repository is PUBLIC; main is not branch-protected. The session proxy blocks agents from GitHub Actions variables/environments APIs (HTTP 403). The Claude Code auto-mode classifier denied an agent workflow-dispatch probe (agents cannot trigger workflows without an owner permission rule).
- Codex bridge: no bridge code exists in any local/remote branch, history or sibling repo; Codex work arrived as codex/* branches on GitHub (codex/moneyline-smoke-20261123, codex/preserve-rundown-blocks, research/codex-nfl-v1) plus the GitHub issue queue (docs/AGENT_QUEUE.md). Not rebuilt.

# INFRA-MLGW — owner addendum (verbatim, 2026-12-03, fourth message) — SUPERSEDES the 11-credit limit

Revise the permanent spending authorization before finalizing implementation.

* Standard budget: 15 credits per game.
* Automatically expandable budget: 30 credits per game when additional research is justified.
* Maximum daily consumption: 100 credits.
* Maintain the 150-credit minimum account reserve.
* Never purchase additional credits or automatically upgrade the subscription.
* Include balance verification and retries in all spending calculations.
* Prioritize cached data and avoid redundant requests.
* Require manual approval only when exceeding the authorized limits.

Make these limits configurable through an owner-controlled policy so I can adjust them in the future without rebuilding the gateway.

The objective is to allow comprehensive research without unnecessary interruptions while preventing wasteful spending.

# INFRA-MLGW — owner FINAL ACCEPTANCE CRITERIA (verbatim, 2026-12-03, fifth message)

Proceed with the GitHub Actions architecture. Include these final acceptance criteria in the independent review:

Flexible spending authorization:
* Standard research budget: 15 credits per game.
* Automatically expandable budget: up to 30 credits per game when additional research is justified, without requiring manual approval.
* Maximum daily consumption: 100 credits.
* Maintain a minimum account reserve of 150 credits.
* Make all budget limits configurable through an owner-controlled policy without requiring changes to the gateway code.
* Count balance verification calls, retries, historical data pulls, and all other billable requests toward the applicable spending limits.
* Require manual approval only when exceeding the authorized limits.
* Do not sacrifice research quality unnecessarily to minimize credit consumption. However, avoid redundant or low-value requests.

Security and automation requirements:
* Reuse credit-balance response headers rather than making redundant balance requests.
* Never allow a balance verification call itself to breach the 150-credit reserve.
* Prioritize cached data when sufficiently current.
* Protect main, the workflow definition, the pinned code hash, the spending policy, and the ledger branch from agent modification.
* Ensure concurrent requests are queued safely, deduplicated, and never interrupt an active paid request.
* Use an exclusive API credential and revoke any old credentials accessible to agents.
* Prevent unexpected GitHub Actions charges, additional credit purchases, and automatic MoneyLine upgrades.
* Return completed research data automatically to the requesting Claude session without exposing credentials.
* Ensure standing authorization persists across sessions and restarts without repeated manual approval.
* Verify everything through zero-credit dry runs before enabling live requests.

Once the independent review passes, provide the consolidated owner activation instructions. Avoid unnecessary additional development cycles unless a material security issue remains.

The ultimate objective is comprehensive, fully automated NFL research with flexible credit consumption, minimal manual intervention, and enforceable financial safeguards.
