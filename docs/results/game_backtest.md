# Game-market walk-forward evaluation

**Price basis:** nflverse closing consensus lines (no timestamps, no book): bets simulated at the close. **CLV:** not measurable: all simulated bets are at the closing price.

Hyperparameters (tuned on tune seasons only): half-life 150 days, ridge lambda 6. No-vig method chosen on validation: **additive**.

**Verdict: no threshold survived validation.** Live game-market recommendations stay disabled (every candidate is marked UNVALIDATED). The test section below is scored at the best validation threshold (0%) purely as evidence.

## Threshold selection (validation seasons)

| conservative EV >= | bets | units | ROI | 95% CI (week-clustered) | P(ROI<=0) | max DD / losing streak |
|---|---|---|---|---|---|---|
| 0% | 800 | -0.2 | -0.0% | [-6.7%, +6.2%] | 0.51 | 21.3 / 10 |
| 1% | 508 | -4.9 | -1.0% | [-9.6%, +7.6%] | 0.59 | 22.2 / 8 |
| 2% | 298 | -13.3 | -4.5% | [-15.9%, +7.6%] | 0.78 | 26.1 / 7 |
| 3% | 169 | -20.6 | -12.2% | [-25.7%, +2.8%] | 0.95 | 26.4 / 7 |
| 5% | 62 | -1.5 | -2.4% | [-25.9%, +20.7%] | 0.60 | 8.5 / 5 |
| 8% | 11 | -0.3 | -2.9% | [-64.5%, +70.8%] | 0.55 | 3.7 / 3 |

## Validation seasons [2016, 2017, 2018, 2019, 2020, 2021] (1621 games)

### Probability quality (lower is better; push results excluded)

| market | n | market log loss | model log loss | stack log loss | stack - market [95% CI] | market Brier | stack Brier |
|---|---|---|---|---|---|---|---|
| moneyline | 1613 | 0.6097 | 0.6362 | 0.6100 | +0.0003 [-0.0013, +0.0017] | 0.2111 | 0.2111 |
| spread | 1585 | 0.6928 | 0.7167 | 0.6932 | +0.0004 [-0.0019, +0.0025] | 0.2498 | 0.2500 |
| total | 1608 | 0.6929 | 0.7128 | 0.6941 | +0.0013 [-0.0003, +0.0027] | 0.2499 | 0.2505 |

### Betting at the close (flat 1 unit, threshold 0%)

| strategy | bets | units | ROI | 95% CI | P(ROI<=0) | max DD / losing streak |
|---|---|---|---|---|---|---|
| stack (market+model, conservative) | 800 | -0.2 | -0.0% | [-6.7%, +6.2%] | 0.51 | 21.3 / 10 |
| raw model, no guards | 4357 | -157.7 | -3.6% | [-7.8%, +0.2%] | 0.97 | 187.2 / 15 |
| market no-vig only | 0 | - | - | - | - | - |

By season: 2016: 105 bets -2.7%; 2017: 119 bets -5.3%; 2018: 120 bets +11.3%; 2019: 147 bets +5.0%; 2020: 126 bets -8.8%; 2021: 183 bets -0.5%

By market: moneyline: 31 bets +15.7%; spread: 554 bets +0.3%; total: 215 bets -3.1%

By odds bucket: +121..+200: 13 bets +28.2%; -120..+120: 770 bets -0.5%; -200..-121: 10 bets +13.8%; <= -200: 2 bets +37.3%; > +200: 5 bets -38.6%

By edge bucket: 0%-2%: 65 bets +8.3%; 2%-4%: 358 bets -1.5%; 4%-7%: 283 bets -1.6%; 7%-100%: 94 bets +4.4%

All thresholds (shown for transparency; choosing among them on this period would be cherry-picking): 0%: 800 bets -0.0%; 1%: 508 bets -1.0%; 2%: 298 bets -4.5%; 3%: 169 bets -12.2%; 5%: 62 bets -2.4%; 8%: 11 bets -2.9%

## Test seasons [2022, 2023, 2024, 2025] (1139 games)

### Probability quality (lower is better; push results excluded)

| market | n | market log loss | model log loss | stack log loss | stack - market [95% CI] | market Brier | stack Brier |
|---|---|---|---|---|---|---|---|
| moneyline | 1136 | 0.6065 | 0.6411 | 0.6070 | +0.0005 [-0.0007, +0.0017] | 0.2098 | 0.2100 |
| spread | 1110 | 0.6926 | 0.7178 | 0.6939 | +0.0014 [-0.0010, +0.0038] | 0.2497 | 0.2504 |
| total | 1129 | 0.6932 | 0.7104 | 0.6933 | +0.0001 [-0.0012, +0.0014] | 0.2500 | 0.2501 |

### Betting at the close (flat 1 unit, threshold 0%)

| strategy | bets | units | ROI | 95% CI | P(ROI<=0) | max DD / losing streak |
|---|---|---|---|---|---|---|
| stack (market+model, conservative) | 177 | -13.0 | -7.4% | [-24.3%, +11.1%] | 0.80 | 18.5 / 7 |
| raw model, no guards | 2868 | -206.6 | -7.2% | [-11.5%, -2.7%] | 1.00 | 225.1 / 12 |
| market no-vig only | 0 | - | - | - | - | - |

By season: 2022: 130 bets -9.1%; 2023: 11 bets +26.2%; 2024: 15 bets -20.4%; 2025: 21 bets -4.8%

By market: moneyline: 6 bets +1.3%; spread: 136 bets -7.6%; total: 35 bets -8.0%

By odds bucket: +121..+200: 1 bets -100.0%; -120..+120: 174 bets -5.8%; -200..-121: 2 bets -100.0%

By edge bucket: 0%-2%: 56 bets -17.7%; 2%-4%: 80 bets -4.7%; 4%-7%: 34 bets +13.3%; 7%-100%: 7 bets -55.6%

All thresholds (shown for transparency; choosing among them on this period would be cherry-picking): 0%: 177 bets -7.4%; 1%: 82 bets +2.3%; 2%: 50 bets +3.5%; 3%: 26 bets -1.6%; 5%: 7 bets -55.6%; 8%: 2 bets -100.0%

## Forward seasons [2026] (137 games)

### Probability quality (lower is better; push results excluded)

| market | n | market log loss | model log loss | stack log loss | stack - market [95% CI] | market Brier | stack Brier |
|---|---|---|---|---|---|---|---|
| moneyline | 136 | 0.6234 | 0.6119 | 0.6222 | -0.0012 [-0.0048, +0.0029] | 0.2156 | 0.2151 |
| spread | 131 | 0.6936 | 0.6881 | 0.6890 | -0.0046 [-0.0109, +0.0013] | 0.2502 | 0.2479 |
| total | 137 | 0.6939 | 0.7362 | 0.6936 | -0.0003 [-0.0031, +0.0025] | 0.2504 | 0.2502 |

### Betting at the close (flat 1 unit, threshold 0%)

| strategy | bets | units | ROI | 95% CI | P(ROI<=0) | max DD / losing streak |
|---|---|---|---|---|---|---|
| stack (market+model, conservative) | 16 | +4.0 | +25.2% | [-0.7%, +65.0%] | 0.05 | 2.0 / 2 |
| raw model, no guards | 325 | +7.9 | +2.4% | [-10.0%, +15.3%] | 0.37 | 19.2 / 13 |
| market no-vig only | 0 | - | - | - | - | - |

By season: 2026: 16 bets +25.2%

By market: spread: 12 bets +50.1%; total: 4 bets -49.5%

By odds bucket: -120..+120: 16 bets +25.2%

By edge bucket: 0%-2%: 11 bets -9.4%; 2%-4%: 5 bets +101.4%

All thresholds (shown for transparency; choosing among them on this period would be cherry-picking): 0%: 16 bets +25.2%; 1%: 4 bets +100.5%; 2%: 0 bets +nan%; 3%: 0 bets +nan%; 5%: 0 bets +nan%; 8%: 0 bets +nan%
