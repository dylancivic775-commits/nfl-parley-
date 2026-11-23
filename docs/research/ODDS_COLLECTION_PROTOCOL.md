# Odds-collection protocol (design only: NOT executed, NOT scheduled)

**Purpose.** Collect exactly the data a fair prospective test needs, at the lowest credit cost.

Constraints:
- Every pull is triggered **manually by you**. Your rule: no scheduled jobs; workflows are manual-only.
- Nothing here has been run.

## What a fair prospective test needs

| Information | Why | Source |
|---|---|---|
| The **frozen** model version and a pre-registration dated before the period | Otherwise it is not a test | `frozen_versions.json`, `research/preregistrations/` |
| The **universe** of lines evaluated (every line, not just bets) | Avoids selection bias; accuracy is scored on all lines | Prediction log (already logs every evaluated prop line) |
| Decision timestamp; price **at the books you can actually use**; the provider's poll time for that price | EV and CLV of a bet are only meaningful at a price you could have taken, when you could have taken it | Live odds/props pull at decision time |
| Consensus no-vig at decision time | Market baseline at the moment of decision | Same pull (other books) or history snapshot |
| Line identity: market, player id, point, main/alternate, side | Identical line/side matching for CLV and grading | Both pulls |
| **Close**: last pre-kickoff consensus snapshot (the provider documents a 20-min cadence in the last 3 h; not verified here), from a history pull made **after kickoff** | A history pulled before kickoff ends early; its last snapshot is not a close (this is why the 5 prospective games have no observed close) | `GET /v1/events/{id}/odds-history` |
| Lineup and injury information as of the decision, with timestamps | Point-in-time features; the lineup gate | Injury reports (+ passing lines for the starting QB) |
| Results and participation | Grading; voids for players who did not play | nflverse stats + snap counts (free) |
| Raw payloads kept append-only, with hashes | Reproducibility and audit | `odds-history` branch pattern |

## Credit costs (from `nflbet/data/moneyline.py`)

| Call | Credits |
|---|---|
| `/events` (schedule) | 1 |
| event odds | 3 per game |
| event props | 4 per game |
| team injury report | 1 per team (2 per game) |
| **odds-history** | **1 per game** |
| bulk `/odds` | 6 per slate |
| bulk `/player-props` | 8 per market per slate |

## Options per week (≈ 16 games; last observed balance 694, reserve 150 → about 544 usable; check the balance before planning)

| Plan | Per week | Credits/week | Weeks on 544 | Enables |
|---|---|---|---|---|
| **A. Closes only** | One history pull per game after kickoff (Sun/Mon night or Tue; TNF by Sat; MNF by Wed). Per the provider's documentation, history is deleted 48–72 h after kickoff; not verified here, and `history.events_due` uses a 3–60 h window | **≈ 16** | ≈ 34 | A **closing-line accuracy test**: model probabilities are reconstructed offline at the close (as for the week-10 dataset), so nothing is logged at a decision time. Covers about 2–3k lines/week. Also gives market-gap CLV at history snapshot times (consensus and best book only, as in the week-10 audit). No price at *your* books, and no logged decisions |
| **B. Closes + one bulk decision snapshot** | A + one bulk pull on Sunday morning: `/odds` 6 + `/player-props` × the **3 configured markets** (24). Thursday games have already started by then and Monday prices are about 36 h before kickoff, so covering TNF/MNF at decision time needs extra snapshots (+30 each) | **≈ 46** (Sunday games only); ≈ 106 with TNF and MNF snapshots | ≈ 12 (≈ 5) | A, plus FD/DK prices for the 3 configured prop markets at a fixed decision time: EV and **bet-level CLV at your books** for pre-registered rules |
| C. Closes + per-game rundown pulls | A + the existing rundown (10/game) for chosen games only, e.g. 3 prime-time games (30) | ≈ 46 | ≈ 12 | A, plus decision-time data with injury reports for those games only |
| D. Full per-game decision data | 10 + 1 per game for every game | ≈ 176 | ≈ 3 | Everything, but exhausts credits in about 3 weeks. **Not recommended** |

**Recommendation.** Plan **A** now: the cheapest, and it answers the accuracy questions. Add **B** only when a
pre-registered bet-selection rule (e.g. the market-gap CLV test) is ready to be tested at your books. Every pull
still needs your explicit approval and a stated cost first (CLAUDE.md spending rule).

## Procedure (when approved; manual)

1. **Before the period.** Commit the pre-registration and the frozen version.
2. **Decision time (plan B only).** Run the bulk pull once (≈ 30 credits) and log every evaluated line with poll
   times. Under plan A there is no decision-time log; the test is on closing lines only.
3. **After the games** (within 48 h). Run `pull-history` for every game that kicked off (1 credit each). History is
   stored raw (append-only) and closes go to `closing_lines`.
4. **Grade** from nflverse once stats and snap counts are posted (free).
5. **Evaluate** with `python -m nflbet.research evaluate --prereg …` at the end of the period, once.

## Sample-size expectations

- **Accuracy vs market.** Pre-registrations require ≥ 300 lines and ≥ 50 games. With plan A that is about 4
  weeks for the main prop markets.
- **CLV.** With a per-bet SD of about 3–5 pts, a +1 pt mean needs roughly 60–100 bets spread over ≥ 50 games.
- **ROI.** Detecting +3% needs roughly 4,300 bets: confirmation only, over seasons.

## Phase 2.1 implementation

The manual archive, exact-book replay, approval command and research inputs are documented in
[Prospective market data and receiving-prop development](PROSPECTIVE_RESEARCH.md).
