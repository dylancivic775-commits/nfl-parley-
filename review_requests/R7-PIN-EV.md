User request (verbatim):
"Make only these two targeted corrections:
1. Pin the original frozen training data or fitted parameters so the existing champion model retains its validated fingerprint and resumes forward prediction logging. Verify reproducibility before proceeding.
2. Improve the rundown report to explicitly display raw-model EV, blended EV, market EV, and the production qualification verdict separately. Remove misleading blanket EV warnings.
Do not change model weights, qualification thresholds, calibration, betting safeguards, or parlay restrictions.
Use the existing implementation and independent review agent. Run the relevant tests.
Do not consume additional MoneyLine credits during development or testing.
Once complete, stop development and resume normal production analysis. Do not place wagers."

User decision on the versioning conflict (rundown.py is fingerprinted, so #2 cannot keep c09953e4ac79a887):
"Pin + new frozen r7: Pin the Nov-23 fitted prop parameters (byte-identical model numbers, verified against c09953e), apply the report change, and freeze a new version props-v1-raw-r7 / temp-r7. Same model, same thresholds; logging resumes under r7, and r6 is retired with a note. Forward evidence restarts at r7's freeze time."
