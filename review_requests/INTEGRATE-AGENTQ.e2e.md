# Coordinator record of the end-to-end test (2026-11-27, cloud Claude Code session; facts only)
Environment limits: this cloud session has no authenticated `gh` for writes (gh is search-only here), so the GitHub side of
claim/publish was performed with the GitHub MCP tools using exactly the label and comment formats scripts/agent_queue.py writes;
the local-file side used agent_queue's own functions (authorise, request_text, secret_hit, task_key/KEY_RE, build_result,
validate_result, result_path, cmd_status). The `gh`-backed CLI paths themselves remain untested against live GitHub.
1. Create: issue #29 "[agent] Correct CLAUDE.md scheduling rule for the dispatch-only agent workflow", label agent-task, body in the
   issue-form section layout, task-key marker 1523340baf29 (= agent_queue.task_key(title)). Created 2026-11-27T18:23:57Z by the owner account.
2. Retrieve: list open issues labelled agent-task -> #29 (author dylancivic775-commits, OWNER).
3. Claim: labels set to agent-task + agent-running, verified by re-reading labels, THEN claim comment with
   `<!-- agent-claim session=ccr-e2e-1 host=claude-cloud-session at=2026-11-27T18:25:00Z -->`.
4. Register: agent_ci.authorise -> '' (allowed); secret_hit(request_text) -> False; key matches; review_requests/ISSUE-29.md written;
   review_workflow start ISSUE-29 (commit 40cc9ba).
5. Implement: implementer subagent (task id only) changed only the CLAUDE.md Scheduling bullet; 494 passed; handoff recorded (commit f53a9bd).
6. Review: independent-reviewer (task id + base only) PASS, no findings; checked .github/workflows/agent-task.yml directly.
7. Publish: build_result -> validate_result [] errors, secret_hit False -> results/tasks/ISSUE-29.json (schema v1); cmd_status regenerated
   docs/PROJECT_STATUS.md; pushed (d987cf2); result comment posted on #29; labels set to agent-needs-approval.
8. Retrieve: get_file_contents results/tasks/ISSUE-29.json @ infra/agent-queue returned the JSON; issue labels read back = agent-needs-approval.
Not tested: ChatGPT's own GitHub connector (reading or creating issues) - untested; the local `gh` CLI path on the owner's machine - untested;
Actions agent - disabled by design. Known stale doc noted by ISSUE-29 reviewer: docs/AGENT_CLOUD.md may still describe the old label trigger.
Since then (for PROJECT_STATUS manual section): PR #27 (stages 1-2) and PR #28 (weather hardening) merged to main; research/prospective
(PROSPECTIVE-1 PASS, 315 week-12 predictions created 2026-11-27T18:18:58Z, pushed 18:19:58Z before the first kickoff); weather still 226/892
(Open-Meteo daily limit, paused); STAGE3-FIX, TD-BASELINES, SIM-FIX in progress/review.
