POSTGAME FAILURE ANALYSIS AND MODEL IMPROVEMENT (user request, verbatim)

I have attached screenshots of my settled FanDuel wagers from November 26, 2026.

These were primarily manually selected wagers. Do not automatically attribute them to the production model or its recommendations. Treat them as an independent research dataset containing both successful and unsuccessful selections.

Your objective is to identify structural weaknesses in our predictive capabilities and implement statistically defensible improvements.

Phase 1 — Record and reconstruct
Extract every readable wager from the screenshots, including: Player, team, opponent and market. Exact betting threshold and odds where available. Stake, payout and settlement. Pregame placement timestamp. Individual leg outcomes. Whether the selection was manually chosen, model-recommended, blocked or never evaluated.
Deduplicate overlapping screenshots. Mark missing information as unknown rather than inventing it.
Retrieve the archived pregame r7 predictions, research estimates, market snapshots and injury information. Preserve the information that was genuinely available before kickoff.
Do not use postgame information to reconstruct pregame predictions.

Phase 2 — Investigate prediction failures
Conduct a detailed investigation of the following outcomes:
Chiefs–Bills (13–10): Patrick Mahomes failed to reach 175 passing yards. Josh Allen failed to reach 175 passing yards. Neither quarterback recorded a passing touchdown. D.J. Moore failed to reach 20 receiving yards. Khalil Shakir failed to exceed 36.5 receiving yards. Travis Kelce under 4.5 receptions succeeded. Travis Kelce 20+ receiving yards succeeded. Josh Allen 20+ rushing yards succeeded. James Cook over 87.5 rushing yards succeeded. Emmett Johnson 50+ rushing yards and anytime touchdown succeeded, but over 80.5 rushing yards failed.
Eagles–Cowboys (39–38): Joe Milton 150+ passing yards succeeded. Dak Prescott 225+ passing yards succeeded. CeeDee Lamb 70+ receiving yards succeeded. Dallas Goedert 25+ receiving yards failed. Saquon Barkley 40+ rushing yards failed. Saquon Barkley under 62.5 rushing yards succeeded. Javonte Williams anytime touchdown succeeded. Ryan Flournoy 20+ receiving yards failed. Brevyn Spann-Ford 15+ receiving yards succeeded.
Retrieve actual box scores and available play-by-play data to investigate why these outcomes occurred.
Distinguish between predictable pregame factors, unpredictable in-game events, ordinary statistical variance and genuine model deficiencies.

Phase 3 — Research and implement missing capabilities
First audit the existing repository to determine which capabilities already exist. Do not duplicate functioning systems.
Investigate and implement the following where supported by sufficient data.
A. Weather-conditioned projections: Sustained wind and gusts. Precipitation intensity. Temperature. Stadium roof and exposure. Weather forecast uncertainty. Historical effects on passing efficiency, completion rates, passing touchdowns, rushing volume and receiving production. Estimate these effects from historical data rather than manually assigning arbitrary percentage reductions.
B. Dynamic workload modeling: Injuries and depth-chart changes. Snap percentages. Routes run. Carries and targets. Red-zone opportunities. Goal-line usage. Offensive personnel changes. Recent starts versus historical backup appearances. Use uncertainty-aware estimates for players undergoing role changes. Do not assume that becoming a starter guarantees a specific workload.
C. Opponent-adjusted player projections: Opponent defensive efficiency. Pressure rates and offensive line performance. Run defense. Coverage tendencies. Positional matchup efficiency. Pace and expected possession volume. Opponent-adjusted historical performance. Control for sample size and opponent quality.
D. Game-script simulation: Develop or extend a possession-level or play-level simulation framework that accounts for: Score differential. Expected offensive plays. Run/pass tendencies. Clock management. Red-zone opportunities. Weather. Player usage. Leading and trailing scenarios. Uncertainty in game outcomes. Player projections should respond coherently to simulated game conditions.
E. Alternate-line probability calibration: Estimate full player outcome distributions rather than relying exclusively on recent averages. Evaluate calibration across multiple thresholds, including low alternate lines. Investigate zero-inflated outcomes, skewed distributions, workload uncertainty and extreme downside scenarios. Do not classify low alternate lines as safe solely because they have historically high hit rates.
F. Touchdown probability modeling: Investigate whether existing data supports reliable touchdown probability estimates using team scoring expectations, player opportunity shares, goal-line usage, opponent tendencies and uncertainty. Keep this research-only until validated.
G. Joint probability and parlay risk: Develop a research framework that evaluates: Shared game-script dependencies. Weather-related correlated failures. Quarterback and receiver dependencies. Competing player workloads. Cross-team dependencies. Joint downside scenarios. Differences between independent and simulated joint probabilities. Do not assume historical pairwise correlations are sufficient to price a multi-leg parlay. Keep same-game parlays disabled in production until the joint probability model passes independent validation.

Phase 4 — Historical validation
Do not optimize parameters around these two games. Use a sufficiently large historical dataset with chronological walk-forward testing and untouched holdout periods.
Compare the proposed improvements against: 1. The frozen r7 production baseline. 2. The existing last-six-games estimator. 3. Market-implied probabilities with vig removed where possible. 4. Appropriate simple statistical baselines.
Evaluate: Brier score. Log loss. Calibration curves. Calibration by market and threshold. Performance under adverse weather. Performance during player role changes. Predictive interval coverage. Sample sizes and uncertainty intervals. Performance stability across seasons.
Prevent data leakage, survivorship bias, hindsight bias and overfitting. Reject features that do not demonstrate meaningful out-of-sample improvement.

Phase 5 — Development safeguards
Follow the existing repository instructions and established implementer/reviewer workflow. Create a separate research branch. Preserve the frozen production model. Do not weaken existing qualification or blocking rules. Do not allow subjective analyst overrides. Keep paper trading enabled. Keep production SGP functionality disabled. Preserve Streamlit compatibility. Add automated tests for new functionality. Obtain independent review. Resolve all blocking review findings. Do not merge without my explicit authorization. Do not spend additional paid API credits without authorization. Do not fabricate data, test results or predictive improvements.
If necessary data is unavailable, identify the blocker and implement only the components that can be properly supported.

Phase 6 — Final deliverables
1. A complete postgame case study. 2. A comparison of manual wagers against archived model recommendations. 3. A root-cause analysis distinguishing variance from structural deficiencies. 4. A prioritized inventory of missing capabilities. 5. Implemented research improvements. 6. Historical validation results. 7. Automated test results. 8. Independent reviewer findings. 9. Remaining limitations and data requirements. 10. Branch, commit and pull request information.

The objective is not to force the model to generate more bets. The objective is to improve its ability to estimate probabilities accurately, recognize uncertainty and distinguish genuine predictive information from noise.
Do not stop after producing a development plan. Proceed with implementation wherever the necessary data and validation infrastructure are available, subject to the safeguards above.
