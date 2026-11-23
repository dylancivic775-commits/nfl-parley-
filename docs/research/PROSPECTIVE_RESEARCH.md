# Prospective market data and receiving-prop development

The work starts from Phase 2.0 commit `f0316dded9b1ec623607b06179b083ec125ed7a1`. PR #21 targets the
Phase 1 branch. The development runs verified the frozen production fingerprint `c09953e4ac79a887`.

## Manual market capture

1. Prepare a JSON object that maps known MoneyLine event IDs to timezone-aware kickoff timestamps.
   Obtain those IDs from an existing schedule response or approved operator input. Planning performs zero
   network requests.
2. Review the plan, then obtain explicit approval for its scope and stated cost before an operator runs
   the collection. Supply a current verified MoneyLine balance. Use one archive for the account and avoid
   other spending between verifying the balance and running the capture.

   ```sh
   python -m nflbet.research.collection plan --capture sun-early-decision --stage decision \
     --events events.json --balance 200 --budget 12
   # After approval, repeat the same inputs and supply the reviewed plan digest.
   python -m nflbet.research.collection collect --capture sun-early-decision --stage decision \
     --events events.json --balance 200 --budget 12 --approve APPROVED_SHA256 \
     --archive data/prospective.sqlite
   ```

   The example budget covers three prop-only events. Per event estimates are 4 credits for props,
   3 for game lines, and 1 for consensus history. The default scope is receiving yards and receptions
   at FanDuel and DraftKings. Set `--markets` and `--books` for other scopes. Collection checks the
   60-credit cap and at least 150 credits left after the estimated cost. It stops on HTTP failure,
   missing credit accounting or an unexpected charge. Provider cost is authoritative and can only
   be checked after a response. The supplied starting balance must be current.
3. Use `--stage close` and a new capture ID for a sportsbook snapshot inside the configured close window.
   A 4-credit decision and 4-credit close cost 8 per event in the default scope. For a separate consensus
   benchmark, use `--stage history` between 3 and 48 hours after kickoff. History names the best book per
   side and supplies consensus prices. It has no full sportsbook quote grid.
4. Replay from the raw archive at zero credits.

   ```sh
   python -m nflbet.research.collection replay data/prospective.sqlite --out reports/market-replay.json
   ```

   Replay verifies raw SHA-256 hashes, reports missing requested books and markets, and rejects stale
   polls, identity gaps and conflicting duplicates. Matching requires the same event, kickoff, book,
   market, player ID, side, exact decimal point and main or alternate designation. The closing poll
   and receipt must both follow the decision. A line removed in the final eligible closing response
   has a missing close. Exact matches are available in the replay output. Consensus closes are
   available separately through `research evaluate --datasets real_close --market-archive ... --event-map ...`,
   where the event map pairs MoneyLine event IDs with nflverse game IDs.

The archive claims an attempt before opening the request and stores raw response bytes even on HTTP failure.
An interrupted request with an unknown charge requires manual reconciliation against the provider. Keep the
original archive. If a retry is approved after reconciliation, supply the verified balance and use a new archive. The original prediction
log continues to supply frozen decision probabilities. Its legacy rows lack the stable provider player ID and
line type required by the exact sportsbook join. Sportsbook-specific matches are currently a replay output.
No MoneyLine requests were executed in development.

## Receiving-prop experiments

Each variant was logged in `research/variants.jsonl` and compared with the raw model and naive history.
The real-line comparisons also included the production blend and the market no-vig baseline. Negative
differences mean lower log loss. Intervals are descriptive 95% game-clustered bootstrap intervals from 4,000
draws. The two markets and two new variants create multiple comparisons. None of these intervals is used to
declare success. Pre-register a single primary comparison on future data, or state a familywise correction
before scoring multiple comparisons.

| Variant | Pseudo-lines Δ vs raw | Week 10 Δ vs raw | Week 10 Δ vs production blend | Week 10 Δ vs market |
|---|---:|---:|---:|---:|
| Parameter uncertainty | −0.0021 [−0.0036, −0.0006] | −0.0047 [−0.0078, −0.0017] | +0.0290 [+0.0085, +0.0503] | +0.0430 [+0.0029, +0.0850] |
| Zero-target hurdle | −0.0115 [−0.0202, −0.0029] | −0.0007 [−0.0146, +0.0134] | +0.0330 [+0.0133, +0.0538] | +0.0469 [+0.0102, +0.0864] |

Pseudo-lines cover 1,284 compared lines in 56 games in the designated Week 7–10 development window.
Week 10 closes cover 1,614 lines in 12 games and were previously inspected. The uncertainty variant
integrates a Gamma approximation for the opportunity mean, with a beta-binomial for receptions and
added rate-estimation variance for yardage. It is a sensitivity check because the fitted production
dispersion may already absorb part of the estimation noise. The hurdle keeps the positive-target distribution
and shrinks the empirical zero-target rate from prior snap-backed games toward the original zero mass using an
eight-game prior. Its Week 7–10 result is exploratory because the zero-rate diagnostic used this period.
Both challengers trailed the production blend and market on Week 10. No future holdout was scored.

The snap-backed diagnostic included 637 player-games in 56 games, conditional on taking offensive snaps.
The observed and model-predicted zero rates were 8.8% and 3.4% for targets, 15.7% and 8.3% for receptions,
and 16.5% and 5.4% for receiving yards. Zero receiving yards uses an integer rounding interval so the
zero-target mass is counted. Historical snap availability follows the repo's game-result lag assumption.
The diagnostic does not measure DNP or reduced participation probability. That study needs a dated pregame
eligible-player denominator, including players who ultimately took no snaps, and explicit settlement rules.

Reproduce using the nflverse cache and archived Week 10 Git ref.

```sh
python -m nflbet.research evaluate --datasets pseudo,real_close --seasons 2026 \
  --week10-ref origin/odds-history --receiving-uncertainty --reps 4000
python -m nflbet.research evaluate --datasets pseudo,real_close --seasons 2026 \
  --week10-ref origin/odds-history --receiving-hurdle --reps 4000
python -m nflbet.research zero-opportunity --reps 4000
```

## Pregame context experiments

`nflbet.research.pregame.available` filters individual facts by event, source, publication and observation
time. It excludes conflicts at the same publication time. The following experiments require timestamped
feature data before fitting or scoring. They use independent ablations, one change at a time.

| Candidate | Information known at prediction | Forecast change and comparator |
|---|---|---|
| Teammate absence | A published absence for an identified teammate, weighted by targets or carries in already completed games | Test a single shrunk opportunity adjustment against the unadjusted target or carry forecast |
| Starting QB change | An identified, confirmed starter and timestamped confirmation, plus the player's prior QB-specific sample | Test a shrunk receiving-efficiency adjustment against pooled efficiency |
| Prior participation | Published snap or route usage for prior games, with separate game IDs | Test whether trailing snap or route share improves expected targets versus targets-only history |

The checked historical inputs lack a verified publication and observation trail for these three ablations.
Use archived source records or prospective evidence with dated observations. The standalone Phase 2.4 diagnostic
uses realized snaps only to define and label its retrospective sample.
