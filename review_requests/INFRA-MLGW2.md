# INFRA-MLGW2 — owner decision (verbatim answer, 2026-12-03)

Question: "The MoneyLine gateway works and is tested, but agents can still merge a modified workflow into the same repo through GraphQL, curl or mirror pushes, because they use your GitHub identity. How should I close this?"
Owner's answer: "Separate gateway repo (Recommended)" — "Move the paid workflow, policy and ledger into a new private repo that agents can't write to. Agents get a fine-grained token that can only trigger that workflow and read its results. Enforced by GitHub permissions, not regex, so it closes this whole class of bypass. Needs one more build and review round, plus a few extra setup steps for you."

All requirements of INFRA-MLGW (review_requests/INFRA-MLGW.md and review_requests/INFRA-MLGW-addendum.md, including the FINAL ACCEPTANCE CRITERIA: 15/30/100/150 owner-configurable limits, probes/retries/history counted, header reuse, probe never breaches reserve, cache first, protected main/workflow/policy/ledger, safe dedup/queueing, exclusive credential + revocation, no Actions charges/purchases/auto-upgrade, encrypted data return, persistence, zero-credit dry runs before live, zero paid credits during development) continue to apply.
Context: INFRA-MLGW was escalated after 3 correction cycles (out-of-band confirmation reviews recorded); the last confirmation review found the same-repo design bypassable via GraphQL mutations, curl/wget to api.github.com and git push --mirror/--all (findings F1-F3 in that review).

# Owner instruction (verbatim, 2026-12-03) — review acceptance checks for INFRA-MLGW2

Proceed with INFRA-MLGW2 and the separate private gateway repository architecture.

Preserve the approved spending policy:
* 15 credits per game as the standard budget.
* Automatic expansion to 30 credits when justified.
* 100-credit maximum daily consumption.
* 150-credit minimum account reserve.
* Owner-configurable spending limits.
* No automatic purchases, upgrades, or replenishments.

During independent review, verify that:
* Research agents cannot modify the gateway repository through any API, Git command, or credential.
* Re-running workflows cannot bypass spending limits or duplicate paid requests.
* Concurrent requests are safely queued and accounted for.
* The GitHub proxy cannot substitute a credential with broader permissions.
* Excessive workflow triggering cannot generate unexpected GitHub Actions charges.
* Research results automatically return to the requesting Claude session.
* Authorization persists across fresh sessions and restarts.
* All security and functionality tests consume zero paid MoneyLine credits.

Once the independent review passes, provide one consolidated, ordered activation guide with every required owner action.

Avoid further architectural changes unless a material security vulnerability or functional blocker remains.
