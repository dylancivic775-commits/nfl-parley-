# Case study: user-built 7-leg same-game parlay, Bears @ Lions, 2026-11-26

**Status:** research record only. This is one result, not evidence of an edge. It is not a model prediction and is not in
`picks/predictions.csv`. Same-game parlays stay disabled in production. No model, gate or config changed.

Record: `research/manual_parlays/manual_parlays.csv` (one row per leg, `source = manual`).

| Item | Value |
|---|---|
| Stake / payout | $5.00 / $35.61. Decimal 7.12 (about +612), so the book's implied probability is about 14.0%, including its margin. |
| Legs | Gibbs anytime TD; Williams 250+ passing yards; Goff 250+ passing yards; Burden 40+ receiving yards; LaPorta 20+ receiving yards; Gibbs 90+ rushing yards; Swift 40+ rushing yards |
| Result | All 7 hit (Gibbs: 3 TDs, 205 rushing yards). Margins: Burden by 4 yards, Goff by 37. |
| Unknown | Each leg's alt price, the time the slip was built, and the books' main lines for QB passing yards and LaPorta. They weren't captured, so the leg probabilities below are estimates. |

## 1. Pregame information (as of the 11:14 AM ET production run, before kickoff)
From the r6 production card (MoneyLine, pulled 16:14 UTC; it logged nothing because of the fingerprint mismatch):
- **Market:** DET +1.5 (opened +2.5). Total 56.5, up from 54.5. DET moneyline +106 (44% → 48%). A near pick'em
  with a rising total in a dome, so implied team totals were about 28–29 each.
- **Injuries (unofficial):**
  - CHI: S Hicks out; CB Gordon and RB Roschon Johnson questionable (both ruled out per Bears reports).
  - DET: DT Gill-Howard out; CB Rakestraw and S Clark questionable.
  - Both secondaries were short, which favours passing yards.
- **Main lines on the card:**
  - Gibbs rushing yards 94.5;
  - Swift rushing yards 46.5;
  - Burden receiving yards 61.5 and receptions 4.5.
  - QB passing-yard and LaPorta lines weren't printed.

## 2. Game script, alt lines, usage and correlation (pregame reasoning only)
- **Shared script:** this is a "both offences produce in a dome shootout" parlay. Both QB 250s, LaPorta and Burden all
  need passing volume. Gibbs and Swift need run volume. A high total supports both, but they compete for the same plays.
- **Alt-line choice:** most legs sit **below** the main line:
  - Burden 40 vs 61.5; Swift 40 vs 46.5; Gibbs 90 vs 94.5; LaPorta 20 is probably well under his main line.
  - Each leg is then likelier than its main line, but alt prices usually carry more margin per leg.
  - The QB 250s are probably near the main line in a 56.5-total game, so they are close to coin flips.
- **Rough leg estimates (not data, each ±10 pts):**
  - Gibbs TD about 63%;
  - each QB 250+ about 55%;
  - Burden 40+ about 70%;
  - LaPorta 20+ about 80%;
  - Gibbs 90+ about 53%;
  - Swift 40+ about 58%.

  Multiplied as if independent, that's about 3.3%.
- **Correlations:**
  - **Positive:** Gibbs TD with Gibbs 90+ (strong); Goff 250 with LaPorta 20 (strong); Williams 250 with Burden 40
    (strong); the two QB 250s (moderate, through the shootout); Swift with the Bears' scoring.
  - **Negative:** Gibbs 90+ against Goff 250 (run and pass share the same play budget, and a big Lions lead turns into
    running). Swift's rushing against Williams' passing is mildly negative.
- **The price gap shows the correlation the book assumed:** the book's 14% implied is about 4× the 3.3% independent
  product. Book SGP pricing builds in correlation plus its margin, and we can't tell how much of each without the
  per-leg alt prices and a joint model. **No EV claim is possible from this slip.**

## 3. Compared with the production model's pregame view
| Leg | Model view (11:14 AM ET card) |
|---|---|
| Gibbs 90+ rushing | Leaned **Under 94.5** (weak support). Roughly the opposite direction, at a nearby line. |
| Burden 40+ receiving | Leaned **Under 61.5** receiving yards (weak) and **Under 4.5 receptions** (moderate, #1 on the card). Not directly opposite: 40+ can still hit when the under hits, which is what happened (44). |
| Swift 40+ rushing | **Blocked** by the engine on Over 46.5: teammate Roschon Johnson was out, so Swift's role was uncertain. That is the gate working as designed. The outcome doesn't show the gate was wrong. |
| Gibbs TD, both QB 250s, LaPorta 20+ | Not evaluated: no TD market, and no lean printed for those lines. |

## 4. Did the model miss information, or lack the capability?
Mostly the model **lacked the capability**, not the information:
- it prices only the main line of each player market;
- it has no TD model and no alt-line ladder;
- it has no joint (correlated) distribution;
- SGPs are disabled by policy.

One informational point is worth noting without changing anything. The role blocker treats "teammate out" as
uncertainty rather than as an increase in role. That is deliberately conservative. Deciding whether it costs value
would need a historical test, not one game.

## 5. Is this approach worth testing historically?
It's worth a **paper** test, but only with these safeguards:
- The construction rules must be written down **before** the test: which games, which leg types, and how far below the
  main line. Otherwise it's cherry-picking.
- Score every game that met those rules, **including the losers**. A 7-leg slip at about 14% wins about 1 time in 7,
  so one win says almost nothing. Several hundred slips would be needed even to tell +10% EV from −20% EV.
- Measure a joint-probability model against the books' SGP prices. Hit rate alone isn't enough.
- Use walk-forward splits only. Don't tune the rules on the games used to evaluate them.

## 6. Data needed for a reliable joint probability and EV
1. **Timestamped pregame prices:** main and alt-line ladders per leg, plus the quoted SGP price for the exact
   combination. This is the main missing piece. Historical alt and SGP prices are mostly paid data, so they're out of
   scope without approval. Going forward they can be logged by hand when a slip is built.
2. **Player-game joint outcomes**, to estimate correlations between legs: nflverse play-by-play and player stats
   (free).
3. **Game-script variables:** pregame spread, total, pace, and pass and run rates. Use the free market data already
   ingested.
4. **Inactives and role changes with timestamps,** to model teammate-out effects.
5. **The slip-construction time and the rule used,** so selection bias can be measured.
