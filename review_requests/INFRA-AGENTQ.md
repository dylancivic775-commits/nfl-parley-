MASTER AUTHORIZATION (user request, verbatim excerpt; this task = section 4, under sections 1, 11, 12, 13)

## 1. Absolute financial restrictions
My additional spending authorization is $0.00.
- Do not purchase API credits, datasets, subscriptions or services.
- Do not activate separately billed API usage.
- Do not activate paid cloud agents.
- Do not consume existing paid odds API credits without separate authorization.
- Do not enable automatic billing, overages or credit replenishment.
- Use existing subscriptions only within their included usage allowances.
- Use free historical data and free computing resources.
- If a service's billing status cannot be verified, do not activate it.
- If a usage limit is reached, pause rather than incur additional charges.
These restrictions override every other authorization in this document.

## 4. Eliminate manual communication between ChatGPT and Claude
This is a high-priority infrastructure task.
I should no longer need to manually copy lengthy prompts from ChatGPT into Claude and paste Claude's results back into ChatGPT.
Establish GitHub as the shared communication and coordination layer.
Audit the previously developed agent infrastructure before creating anything new.
Implement or complete:
- A persistent GitHub task queue.
- Structured task instructions.
- Task ownership and status tracking.
- Implementer and reviewer coordination.
- Automatic publication of completed results.
- Review findings and blocker reporting.
- Session recovery.
- Duplicate-task prevention.
- Task locking and concurrency controls.
- Persistent progress records.
- A centralized project status document.
- A concise machine-readable task result format.
Investigate whether my locally running Claude Code installation can retrieve and process authorized GitHub tasks using my existing subscription without separately billed API usage.
Prefer a local execution workflow if it avoids additional charges.
Do not assume that subscription authentication, unattended execution or third-party orchestration is permitted or included. Verify the applicable service terms and billing behavior.
Do not activate cloud execution unless it is verified to comply with the $0 additional spending restriction.
ChatGPT should be able to create or retrieve GitHub tasks and read completed results through its available GitHub integration.
Do not claim that ChatGPT can automatically execute, monitor or receive tasks unless that functionality has actually been configured and tested.
Perform an end-to-end, non-destructive test demonstrating: Task creation. Task retrieval. Implementation. Independent review. Result publication. Result retrieval.
Document any remaining manual steps honestly.
Never expose authentication tokens, API keys, credentials or secrets in repository files, logs, issues or reports.

## 12. Central project status and reporting
Create or update a central project status document that ChatGPT and Claude can both reference through GitHub. It should contain: Current production version. Research branches and commits. Open and completed tasks. Independent review status. Test results. Data coverage. Research acceptance decisions. Failed experiments. Remaining blockers. Financial restrictions. Agent workflow status. Next authorized tasks. Keep this document current as work progresses. Publish concise summaries rather than requiring me to manually transfer entire development transcripts.

## 11 (excerpt). Add tests for every substantive implementation change, including agent workflow tests, financial restriction checks, production isolation tests and failure recovery tests. Never fabricate test results.
