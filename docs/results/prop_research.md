# Prop model research (saved data, 0 credits)

Real lines: 2850 priced week-10 closing lines (12 games). Pseudo-lines: 11189 model-only predictions, 2025 + 2026 weeks 1-10, with 1877 played-but-no-stat games graded as 0. Corrections are fit on pseudo 2025 + 2026 wk 1-6 and tested on pseudo 2026 wk 7-10 and real week 10. Log loss: lower is better. CIs are 95% game-clustered bootstraps.

**No change beats the market.** Every variant's log loss on real week-10 lines is above the market's.

## 1. Calibration (model's favoured side)

`gap` = predicted - actual; **over** = overconfident by more than 2 SE.

### real wk10

| market | side | predicted % | n | predicted | actual | gap | overconfident |
|---|---|---|---|---|---|---|---|
| player_pass_yds | over | 50-55 | 69 | 0.524 | 0.304 | +0.220 | True |
| player_pass_yds | over | 55-60 | 45 | 0.574 | 0.578 | -0.004 | False |
| player_pass_yds | over | 60-65 | 25 | 0.625 | 0.520 | +0.105 | False |
| player_pass_yds | under | 50-55 | 107 | 0.525 | 0.551 | -0.027 | False |
| player_pass_yds | under | 55-60 | 107 | 0.573 | 0.542 | +0.031 | False |
| player_pass_yds | under | 60-65 | 88 | 0.621 | 0.330 | +0.291 | True |
| player_pass_yds | under | 65-70 | 39 | 0.672 | 0.385 | +0.287 | True |
| player_pass_yds | under | 70-75 | 17 | 0.719 | 0.176 | +0.543 | True |
| player_reception_yds | over | 50-55 | 181 | 0.524 | 0.442 | +0.082 | True |
| player_reception_yds | over | 55-60 | 113 | 0.574 | 0.451 | +0.123 | True |
| player_reception_yds | over | 60-65 | 70 | 0.621 | 0.571 | +0.050 | False |
| player_reception_yds | over | 65-70 | 49 | 0.675 | 0.449 | +0.226 | True |
| player_reception_yds | over | 70-75 | 29 | 0.722 | 0.276 | +0.447 | True |
| player_reception_yds | over | 75-80 | 15 | 0.772 | 0.267 | +0.506 | True |
| player_reception_yds | over | 80+ | 18 | 0.828 | 0.167 | +0.661 | True |
| player_reception_yds | under | 50-55 | 212 | 0.527 | 0.538 | -0.011 | False |
| player_reception_yds | under | 55-60 | 228 | 0.574 | 0.575 | -0.001 | False |
| player_reception_yds | under | 60-65 | 169 | 0.624 | 0.556 | +0.068 | False |
| player_reception_yds | under | 65-70 | 114 | 0.671 | 0.465 | +0.206 | True |
| player_reception_yds | under | 70-75 | 50 | 0.719 | 0.440 | +0.279 | True |
| player_reception_yds | under | 75-80 | 22 | 0.775 | 0.545 | +0.230 | True |
| player_reception_yds | under | 80+ | 18 | 0.857 | 1.000 | -0.143 | False |
| player_receptions | over | 50-55 | 39 | 0.526 | 0.308 | +0.218 | True |
| player_receptions | over | 55-60 | 23 | 0.570 | 0.435 | +0.135 | False |
| player_receptions | over | 60-65 | 25 | 0.622 | 0.320 | +0.302 | True |
| player_receptions | over | 65-70 | 18 | 0.680 | 0.333 | +0.347 | True |
| player_receptions | over | 70-75 | 17 | 0.717 | 0.235 | +0.482 | True |
| player_receptions | over | 80+ | 16 | 0.860 | 0.500 | +0.360 | True |
| player_receptions | under | 50-55 | 37 | 0.519 | 0.676 | -0.157 | False |
| player_receptions | under | 55-60 | 51 | 0.574 | 0.549 | +0.025 | False |
| player_receptions | under | 60-65 | 52 | 0.628 | 0.808 | -0.180 | False |
| player_receptions | under | 65-70 | 32 | 0.678 | 0.500 | +0.178 | True |
| player_rush_yds | over | 50-55 | 82 | 0.524 | 0.427 | +0.097 | False |
| player_rush_yds | over | 55-60 | 76 | 0.574 | 0.461 | +0.114 | False |
| player_rush_yds | over | 60-65 | 71 | 0.625 | 0.380 | +0.245 | True |
| player_rush_yds | over | 65-70 | 67 | 0.672 | 0.537 | +0.135 | True |
| player_rush_yds | over | 70-75 | 35 | 0.726 | 0.629 | +0.097 | False |
| player_rush_yds | over | 75-80 | 29 | 0.773 | 0.586 | +0.186 | True |
| player_rush_yds | under | 50-55 | 64 | 0.525 | 0.641 | -0.116 | False |
| player_rush_yds | under | 55-60 | 57 | 0.574 | 0.579 | -0.005 | False |
| player_rush_yds | under | 60-65 | 52 | 0.625 | 0.462 | +0.163 | True |
| player_rush_yds | under | 65-70 | 44 | 0.674 | 0.341 | +0.333 | True |
| player_rush_yds | under | 70-75 | 31 | 0.720 | 0.290 | +0.430 | True |
| player_rush_yds | under | 75-80 | 19 | 0.768 | 0.368 | +0.400 | True |
| player_rush_yds | under | 80+ | 34 | 0.922 | 0.324 | +0.598 | True |

### pseudo 2026 wk1-10

| market | side | predicted % | n | predicted | actual | gap | overconfident |
|---|---|---|---|---|---|---|---|
| player_reception_yds | over | 50-55 | 278 | 0.524 | 0.464 | +0.060 | True |
| player_reception_yds | over | 55-60 | 212 | 0.574 | 0.476 | +0.098 | True |
| player_reception_yds | over | 60-65 | 151 | 0.622 | 0.490 | +0.132 | True |
| player_reception_yds | over | 65-70 | 112 | 0.675 | 0.562 | +0.112 | True |
| player_reception_yds | over | 70-75 | 61 | 0.721 | 0.623 | +0.098 | False |
| player_reception_yds | over | 75-80 | 34 | 0.774 | 0.529 | +0.245 | True |
| player_reception_yds | over | 80+ | 48 | 0.854 | 0.542 | +0.312 | True |
| player_reception_yds | under | 50-55 | 281 | 0.524 | 0.548 | -0.024 | False |
| player_reception_yds | under | 55-60 | 224 | 0.572 | 0.589 | -0.017 | False |
| player_reception_yds | under | 60-65 | 189 | 0.624 | 0.640 | -0.016 | False |
| player_reception_yds | under | 65-70 | 96 | 0.674 | 0.646 | +0.028 | False |
| player_reception_yds | under | 70-75 | 46 | 0.722 | 0.717 | +0.004 | False |
| player_reception_yds | under | 75-80 | 20 | 0.768 | 0.750 | +0.018 | False |
| player_receptions | over | 50-55 | 221 | 0.525 | 0.439 | +0.086 | True |
| player_receptions | over | 55-60 | 192 | 0.573 | 0.453 | +0.120 | True |
| player_receptions | over | 60-65 | 120 | 0.625 | 0.550 | +0.075 | False |
| player_receptions | over | 65-70 | 58 | 0.669 | 0.621 | +0.048 | False |
| player_receptions | over | 70-75 | 25 | 0.717 | 0.600 | +0.117 | False |
| player_receptions | over | 75-80 | 22 | 0.777 | 0.636 | +0.140 | False |
| player_receptions | over | 80+ | 34 | 0.834 | 0.706 | +0.128 | False |
| player_receptions | under | 50-55 | 220 | 0.525 | 0.541 | -0.016 | False |
| player_receptions | under | 55-60 | 261 | 0.574 | 0.678 | -0.104 | False |
| player_receptions | under | 60-65 | 236 | 0.626 | 0.648 | -0.023 | False |
| player_receptions | under | 65-70 | 189 | 0.673 | 0.667 | +0.006 | False |
| player_receptions | under | 70-75 | 108 | 0.723 | 0.685 | +0.038 | False |
| player_receptions | under | 75-80 | 52 | 0.768 | 0.731 | +0.038 | False |
| player_receptions | under | 80+ | 15 | 0.821 | 0.867 | -0.046 | False |
| player_rush_yds | over | 50-55 | 52 | 0.522 | 0.404 | +0.119 | False |
| player_rush_yds | over | 55-60 | 52 | 0.577 | 0.423 | +0.154 | True |
| player_rush_yds | over | 60-65 | 40 | 0.625 | 0.525 | +0.100 | False |
| player_rush_yds | over | 65-70 | 48 | 0.673 | 0.521 | +0.153 | True |
| player_rush_yds | over | 70-75 | 29 | 0.725 | 0.690 | +0.035 | False |
| player_rush_yds | over | 75-80 | 16 | 0.774 | 0.812 | -0.038 | False |
| player_rush_yds | over | 80+ | 24 | 0.856 | 0.583 | +0.272 | True |
| player_rush_yds | under | 50-55 | 53 | 0.522 | 0.547 | -0.025 | False |
| player_rush_yds | under | 55-60 | 57 | 0.577 | 0.632 | -0.055 | False |
| player_rush_yds | under | 60-65 | 48 | 0.621 | 0.667 | -0.046 | False |
| player_rush_yds | under | 65-70 | 37 | 0.671 | 0.838 | -0.167 | False |

## 2. Zero-catch games

| set | market | n | actual zero rate | model P(0) now | model P(0) zero-fill | under hits | under hits at 0 |
|---|---|---|---|---|---|---|---|
| pseudo 2026 wk1-10 | player_receptions | 1753 | 0.166 | 0.085 | 0.092 | 1033 | 28% |
| pseudo 2026 wk1-10 | player_reception_yds | 1753 | 0.177 | 0.078 | 0.084 | 965 | 32% |
| real wk10 | player_receptions | 326 | 0.141 | 0.093 | 0.098 | 204 | 23% |
| real wk10 | player_reception_yds | 1288 | 0.125 | 0.058 | 0.061 | 711 | 23% |

Zero-inflation mass fitted on the fit weeks: {'player_receptions': 0.18, 'player_reception_yds': 0.16}.

## 3. Over-bias

| set | market | n | mean model P(over) | market P(over) | actual over rate | over-bias (pts) |
|---|---|---|---|---|---|---|
| pseudo fit (2025 + 2026 wk1-6) | player_reception_yds | 4262 | 0.506 |  | 0.431 | +7.5 |
| pseudo fit (2025 + 2026 wk1-6) | player_receptions | 4262 | 0.461 |  | 0.383 | +7.8 |
| pseudo fit (2025 + 2026 wk1-6) | player_rush_yds | 1133 | 0.531 |  | 0.452 | +7.9 |
| pseudo test (2026 wk7-10) | player_reception_yds | 674 | 0.513 |  | 0.450 | +6.4 |
| pseudo test (2026 wk7-10) | player_receptions | 674 | 0.466 |  | 0.408 | +5.8 |
| pseudo test (2026 wk7-10) | player_rush_yds | 184 | 0.542 |  | 0.522 | +2.1 |
| real wk10 | player_reception_yds | 1288 | 0.469 | 0.502 | 0.448 | +2.1 |
| real wk10 | player_receptions | 326 | 0.495 | 0.488 | 0.374 | +12.1 |
| real wk10 | player_rush_yds | 671 | 0.502 | 0.503 | 0.511 | -1.0 |

Logit shift fitted on the fit weeks: {'player_receptions': -0.34, 'player_reception_yds': -0.32, 'player_rush_yds': -0.34} (with zero-fill: {'player_receptions': -0.28, 'player_reception_yds': -0.28, 'player_rush_yds': -0.34}).

## Proposals on held-out data

`vs current` = variant - current model; `vs market` = variant - market (real lines only).

| held-out set | market | variant | n | games | LL | LL current | vs current | lo | hi | LL market | vs market | lo  | hi  |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| pseudo test (2026 wk7-10) | player_receptions | current | 674 | 56 | 0.6595 | 0.6595 | +0.0000 | +0.0000 | +0.0000 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_receptions | zero-fill history | 674 | 56 | 0.6491 | 0.6595 | -0.0104 | -0.0150 | -0.0058 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_receptions | zero inflation | 674 | 56 | 0.6531 | 0.6595 | -0.0064 | -0.0220 | +0.0091 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_receptions | over-bias shift | 674 | 56 | 0.6530 | 0.6595 | -0.0065 | -0.0211 | +0.0077 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_receptions | zero-fill + shift | 674 | 56 | 0.6455 | 0.6595 | -0.0140 | -0.0280 | -0.0004 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_reception_yds | current | 674 | 56 | 0.6967 | 0.6967 | +0.0000 | +0.0000 | +0.0000 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_reception_yds | zero-fill history | 674 | 56 | 0.6863 | 0.6967 | -0.0104 | -0.0152 | -0.0058 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_reception_yds | zero inflation | 674 | 56 | 0.6826 | 0.6967 | -0.0141 | -0.0289 | -0.0003 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_reception_yds | over-bias shift | 674 | 56 | 0.6881 | 0.6967 | -0.0086 | -0.0207 | +0.0029 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_reception_yds | zero-fill + shift | 674 | 56 | 0.6806 | 0.6967 | -0.0161 | -0.0283 | -0.0040 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_rush_yds | current | 184 | 56 | 0.6638 | 0.6638 | +0.0000 | +0.0000 | +0.0000 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_rush_yds | zero-fill history | 184 | 56 | 0.6655 | 0.6638 | +0.0017 | -0.0025 | +0.0062 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_rush_yds | zero inflation | 184 | 56 | 0.6638 | 0.6638 | +0.0000 | +0.0000 | +0.0000 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_rush_yds | over-bias shift | 184 | 56 | 0.6699 | 0.6638 | +0.0061 | -0.0153 | +0.0277 |  |  |  |  |
| pseudo test (2026 wk7-10) | player_rush_yds | zero-fill + shift | 184 | 56 | 0.6724 | 0.6638 | +0.0086 | -0.0137 | +0.0313 |  |  |  |  |
| pseudo test (2026 wk7-10) | all 3 markets | current | 1532 | 56 | 0.6764 | 0.6764 | +0.0000 | +0.0000 | +0.0000 |  |  |  |  |
| pseudo test (2026 wk7-10) | all 3 markets | zero-fill history | 1532 | 56 | 0.6674 | 0.6764 | -0.0089 | -0.0130 | -0.0052 |  |  |  |  |
| pseudo test (2026 wk7-10) | all 3 markets | zero inflation | 1532 | 56 | 0.6674 | 0.6764 | -0.0090 | -0.0214 | +0.0031 |  |  |  |  |
| pseudo test (2026 wk7-10) | all 3 markets | over-bias shift | 1532 | 56 | 0.6705 | 0.6764 | -0.0059 | -0.0171 | +0.0046 |  |  |  |  |
| pseudo test (2026 wk7-10) | all 3 markets | zero-fill + shift | 1532 | 56 | 0.6642 | 0.6764 | -0.0122 | -0.0230 | -0.0013 |  |  |  |  |
| real wk10 | player_receptions | current | 326 | 12 | 0.7687 | 0.7687 | +0.0000 | +0.0000 | +0.0000 | 0.6891 | +0.0796 | +0.0236 | +0.1367 |
| real wk10 | player_receptions | zero-fill history | 326 | 12 | 0.7649 | 0.7687 | -0.0038 | -0.0116 | +0.0034 | 0.6891 | +0.0758 | +0.0226 | +0.1321 |
| real wk10 | player_receptions | zero inflation | 326 | 12 | 0.7179 | 0.7687 | -0.0508 | -0.0880 | -0.0139 | 0.6891 | +0.0288 | -0.0129 | +0.0770 |
| real wk10 | player_receptions | over-bias shift | 326 | 12 | 0.7405 | 0.7687 | -0.0282 | -0.0525 | -0.0031 | 0.6891 | +0.0514 | +0.0011 | +0.1065 |
| real wk10 | player_receptions | zero-fill + shift | 326 | 12 | 0.7423 | 0.7687 | -0.0264 | -0.0499 | -0.0025 | 0.6891 | +0.0532 | +0.0045 | +0.1057 |
| real wk10 | player_reception_yds | current | 1288 | 12 | 0.7313 | 0.7313 | +0.0000 | +0.0000 | +0.0000 | 0.6917 | +0.0396 | -0.0033 | +0.0833 |
| real wk10 | player_reception_yds | zero-fill history | 1288 | 12 | 0.7300 | 0.7313 | -0.0012 | -0.0102 | +0.0083 | 0.6917 | +0.0383 | -0.0026 | +0.0811 |
| real wk10 | player_reception_yds | zero inflation | 1288 | 12 | 0.7244 | 0.7313 | -0.0069 | -0.0371 | +0.0218 | 0.6917 | +0.0327 | -0.0236 | +0.0908 |
| real wk10 | player_reception_yds | over-bias shift | 1288 | 12 | 0.7364 | 0.7313 | +0.0052 | -0.0236 | +0.0342 | 0.6917 | +0.0447 | -0.0153 | +0.1068 |
| real wk10 | player_reception_yds | zero-fill + shift | 1288 | 12 | 0.7351 | 0.7313 | +0.0039 | -0.0224 | +0.0334 | 0.6917 | +0.0434 | -0.0121 | +0.1029 |
| real wk10 | player_rush_yds | current | 671 | 12 | 0.8326 | 0.8326 | +0.0000 | +0.0000 | +0.0000 | 0.6708 | +0.1618 | +0.0310 | +0.3755 |
| real wk10 | player_rush_yds | zero-fill history | 671 | 12 | 0.8329 | 0.8326 | +0.0002 | -0.0002 | +0.0009 | 0.6708 | +0.1620 | +0.0310 | +0.3761 |
| real wk10 | player_rush_yds | zero inflation | 671 | 12 | 0.8326 | 0.8326 | +0.0000 | +0.0000 | +0.0000 | 0.6708 | +0.1618 | +0.0310 | +0.3755 |
| real wk10 | player_rush_yds | over-bias shift | 671 | 12 | 0.8486 | 0.8326 | +0.0159 | -0.0245 | +0.0614 | 0.6708 | +0.1778 | +0.0306 | +0.4212 |
| real wk10 | player_rush_yds | zero-fill + shift | 671 | 12 | 0.8488 | 0.8326 | +0.0162 | -0.0246 | +0.0619 | 0.6708 | +0.1780 | +0.0306 | +0.4215 |
| real wk10 | all 3 markets | current | 2285 | 12 | 0.7664 | 0.7664 | +0.0000 | +0.0000 | +0.0000 | 0.6852 | +0.0812 | +0.0305 | +0.1591 |
| real wk10 | all 3 markets | zero-fill history | 2285 | 12 | 0.7652 | 0.7664 | -0.0012 | -0.0066 | +0.0041 | 0.6852 | +0.0800 | +0.0298 | +0.1602 |
| real wk10 | all 3 markets | zero inflation | 2285 | 12 | 0.7552 | 0.7664 | -0.0111 | -0.0324 | +0.0094 | 0.6852 | +0.0700 | +0.0165 | +0.1538 |
| real wk10 | all 3 markets | over-bias shift | 2285 | 12 | 0.7699 | 0.7664 | +0.0036 | -0.0222 | +0.0320 | 0.6852 | +0.0847 | +0.0231 | +0.1789 |
| real wk10 | all 3 markets | zero-fill + shift | 2285 | 12 | 0.7695 | 0.7664 | +0.0032 | -0.0205 | +0.0315 | 0.6852 | +0.0844 | +0.0251 | +0.1789 |

## 4. Blend weight (real week 10 only: no market lines exist for weeks 1-8)

final = (1 - w) x market + w x model. `p_best` = zero-fill + over-bias shift.

| model | split | weight | n test | games | LL test |
|---|---|---|---|---|---|
| p_cur | fit early Sunday, test late Sunday + SNF | market only | 763 | 4 | 0.6801 |
| p_cur | fit early Sunday, test late Sunday + SNF | current 50/50 | 763 | 4 | 0.6958 |
| p_cur | fit early Sunday, test late Sunday + SNF | fitted on early games (w=0.00) | 763 | 4 | 0.6801 |
| p_cur | fit early Sunday, test late Sunday + SNF | model only | 763 | 4 | 0.7279 |
| p_cur | leave-one-game-out (12 folds) | refit per fold (mean w=0.00) | 2285 | 12 | 0.6852 |
| p_cur | leave-one-game-out (12 folds) | market only | 2285 | 12 | 0.6852 |
| p_cur | leave-one-game-out (12 folds) | current 50/50 | 2285 | 12 | 0.7076 |
| p_best | fit early Sunday, test late Sunday + SNF | market only | 763 | 4 | 0.6801 |
| p_best | fit early Sunday, test late Sunday + SNF | current 50/50 | 763 | 4 | 0.6893 |
| p_best | fit early Sunday, test late Sunday + SNF | fitted on early games (w=0.00) | 763 | 4 | 0.6801 |
| p_best | fit early Sunday, test late Sunday + SNF | model only | 763 | 4 | 0.7223 |
| p_best | leave-one-game-out (12 folds) | refit per fold (mean w=0.00) | 2285 | 12 | 0.6860 |
| p_best | leave-one-game-out (12 folds) | market only | 2285 | 12 | 0.6852 |
| p_best | leave-one-game-out (12 folds) | current 50/50 | 2285 | 12 | 0.7040 |

