MASTER AUTHORIZATION (user request, verbatim excerpt; this task = section 2 integration of stages 1-2)

## 2. Repository and integration authorization
Audit the current state of both NFL repositories, their branches, existing pull requests, dependencies and repository instructions.
Review the completed research branches: research/stage1-log-integrity — 914f7b9; research/stage2-data-infra — 5fa815c; research/stage3-stat-foundations — 17cae41; research/stage4-td-model — e7ed9a1; research/stage5-sim-lab — 11cc149. These are reported commit references. Verify them against the actual repositories.
You are authorized to: Create and update branches. Create GitHub issues and pull requests. Resolve integration conflicts. Implement necessary corrections. Run automated tests and independent reviews. Merge validated log integrity and data infrastructure improvements following successful integration review. Integrate research-only components into an appropriate isolated research environment. Merge validated agent workflow infrastructure that satisfies the financial and security restrictions.
Because the research branches are cumulative, inspect their ancestry before integration. Do not blindly merge all five branches individually.
Do not merge failed or unvalidated research methods into active production execution paths.
Preserve research findings, including negative results.

Coordinator verification: all five refs match origin. Ancestry is linear: main 547c490 -> research/manual-parlay-2026-11-26 -> research/sgp-track -> research/postgame-1126 -> stage1 914f7b9 -> stage2 5fa815c -> stage3 -> stage4 -> stage5. This integration branch = origin/research/stage2-data-infra (fast-forward over main; no conflicts). It therefore also contains the already-reviewed manual-parlay case study, sgp_track research package and POSTGAME-1126 study (all research-only, each independently reviewed PASS). Stages 3-5 are NOT included (they remain on research/stage5-sim-lab as the isolated research line). Diff vs main: 42 files, +3822, additions only, all under docs/, tests/, review_requests/, research/, .claude/review/, nflbet/sgp_track/, nflbet/research_data/. Full suite here: 442 passed.
