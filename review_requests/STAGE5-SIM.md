NEXT DEVELOPMENT PHASE (user request, verbatim excerpt; this task = item 5, under items 7 and 8)

5. Develop the Synthetic Football Simulation Lab
Audit previous work before creating new components.
Develop a research-only simulation environment capable of representing:
* Possession-level game progression.
* Offensive play volume.
* Score differential.
* Run/pass decisions.
* Player opportunity allocation.
* Scoring events.
* Clock management.
* Weather and personnel uncertainty.
* Correlated player outcomes.
Validate simulated distributions against historical games.
The simulator must reproduce realistic football outcomes before being considered for probability estimation.
Do not enable production same-game parlays.

7. Validation requirements: Use chronological walk-forward evaluation, appropriate baselines, uncertainty intervals and untouched holdout datasets. Report sample sizes and statistical power before interpreting results. Avoid repeatedly tuning against the previously evaluated 2025–26 holdout. Document prior exposure and establish new evaluation procedures. Report negative findings as carefully as positive findings.
8. Development workflow: separate research branches; independently reviewable stages; preserve frozen production versions; maintain all production gates; preserve Streamlit compatibility; keep paper trading enabled; keep production SGPs disabled; no subjective analyst overrides; no merge without explicit authorization; no paid API credits; do not fabricate results.
(User follow-up: "continue with stages 3 through 5 after review")
