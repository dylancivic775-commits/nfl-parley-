# Audit: week-10 price-gap CLV (reported +2.27 pts over 59 bets)

Source: raw MoneyLine odds history on branch `odds-history` at commit `82dcf608b2` (13 game files); nflverse results from the local cache. 0 credits. The original script is not in the repository, so the rule was re-implemented from its written description.

> hist_2026-11-13_nfl-odds-74d39e19225caf211ad2c8eb4110179f.json.gz: history empty (no snapshots): game cannot contribute

## Reproduction

| quantity | reported | reproduced |
|---|---|---|
| flagged bets | 59 | 59 (60 flags minus 1 void), in 12 games |
| bets with a matched close | not stated | **43** (16 have no close, including 1 flagged AT the closing snapshot: no move observable, excluded) |
| mean CLV (pts) | +2.27 [+1.41, +3.25] | +2.34 game-clustered [+1.43, +3.41] over 12 games; line-level CI [+1.35, +3.38] |
| beat the close | 82% | 81% (of bets with a close) |
| W–L | 22–37 | 22–37 (all results: {'loss': 37, 'win': 22}) |
| ROI | -17.4% | -17.4% [-48.1%, +16.6%] (graded, game-clustered) |
| main lines | 21 at +3.06 | 21 flags, 18 with close, +3.06 |
| Bally Bet flags | 28 | 28 |
| receptions bets | 42 | 42 |
| market move after flag (pts) | -0.9 | -0.87 [-1.65, -0.26] |

## Checks

- **Units.** CLV is in probability points: 100 × (closing no-vig P(side) − implied P of the flagged price). It is not cents, not a percentage ROI, and not American-odds points.
- **Same line, market and side.** Flag and close are joined on (market, alternate, player, point, outcome) with a one-to-one merge (a duplicate would raise). Every matched close is a pre-kickoff snapshot taken strictly after the flag: True.
- **Identity.** CLV = gap at flag + market move holds to 1.8e-15 pts.
- **Distinct games.** 12 games with flags; 12 with at least one matched close. Flags per game: mean 4.9, max 10. Bets within a game (often the same player at several lines) are dependent, so the honest interval is the game-clustered one, which is wider than the line-level one.
- **Agreement with the report.** Matching exactly: bets, W–L, ROI, main-line count, main-line CLV, Bally Bet count, receptions count. Differing: beat-close rate (0.81 vs reported 0.82), mean CLV (2.34 vs reported 2.27). The original code is not available, so the cause of any difference cannot be established.

## Selection bias

1. **The CLV is mostly the selection threshold.** A bet is only placed when the price is ≥ 2 pts better than fair, so CLV starts at the gap (mean +3.21 pts) and then changes by the market's move (-0.87 pts [-1.65, -0.26]: the consensus moved AWAY from the flagged side). Positive CLV here means the flagged prices were better than the consensus at the close; only the move could show that the market itself was wrong.
2. **Missing closes are not random.** 16 of 59 bets have no matched close (by market {'player_receptions': 11, 'total': 2, 'spread': 1, 'player_rush_yds': 1, 'player_reception_yds': 1}; by flagged book {'ballybet': 5, 'fanduel': 5, 'polymarket': 2, 'prophetx': 1, 'fanatics': 1, 'espnbet': 1, 'betonlineag': 1}; alternate-line share 81%; mean gap at flag +2.68 pts; flagged on average 2889 min before kickoff; results {'win': 8, 'loss': 8}). Mostly alternate lines whose exact line was no longer quoted after the flag. CLV is undefined for them, so the reported CLV describes only the surviving lines. The direction of the resulting bias cannot be measured from this data; it widens the real uncertainty beyond the interval shown.
3. **Who offered the price.** Flags by best book: {'ballybet': 28, 'fanduel': 7, 'prophetx': 6, 'betonlineag': 3, 'betparx': 3, 'polymarket': 3, 'fanatics': 2, 'espnbet': 2, 'kalshi': 2, 'draftkings': 1, 'betopenly': 1, 'betrivers': 1}. History names only the single best book, so a bet assumes that book was available to you, would accept the stake, and would not void the price. None of that can be verified from history.

## Sensitivity: books

| subset | flags | with close | mean CLV (pts) [game-clustered CI] | W–L |
|---|---|---|---|---|
| all books | 60 | 43 | +2.34 [+1.43, +3.41] | 22–37 |
| excluding exchanges / prediction markets | 49 | 35 | +2.22 [+1.18, +3.42] | 15–33 |
| excluding Bally Bet | 32 | 20 | +2.77 [+1.93, +3.85] | 13–18 |
| FanDuel / DraftKings only | 9 | 3 | +1.35 [-1.12, +6.17] | 3–5 |

## Conclusion

Mean CLV is +2.34 pts with a game-clustered CI entirely above 0, computed on 43 of 59 bets (those whose line was still quoted after the flag and before kickoff). It is driven by the 2-pt entry threshold; the market move after the flag was the consensus moved AWAY from the flagged side. Flags come mainly from ballybet, whose prices may not be available to you or honoured. Realised ROI is -17.4% [-48.1%, +16.6%] over 12 games of one week. **This is not evidence of a proven edge.** At most it justifies a pre-registered prospective CLV test on books you can actually use, with closes stored for every flag.

