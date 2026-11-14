# Player-prop predictive evaluation

**predictive evaluation only (no historical prop odds; not a profit backtest).** Line basis: pseudo-line = trailing 8-game median rounded to x.5.

Supported markets for recommendations: **passing_tds, receiving_yards** (rule: development seasons: log-loss CI vs naive entirely below 0 and ECE <= 0.04).

## Development

| market | n | over rate | mean P(over) | model LL | naive LL | model - naive [95% CI] | model ECE | 50% / 80% coverage | MAE model / naive |
|---|---|---|---|---|---|---|---|---|---|
| passing_tds | 2044 | 0.373 | 0.389 | 0.6304 | 0.6609 | -0.0305 [-0.0434, -0.0164] | 0.023 | 0.53 / 0.85 | 0.90 / 0.91 |
| passing_yards | 2044 | 0.480 | 0.485 | 0.6892 | 0.6937 | -0.0045 [-0.0208, +0.0091] | 0.019 | 0.56 / 0.83 | 66.28 / 67.77 |
| receiving_yards | 12545 | 0.465 | 0.503 | 0.6782 | 0.6958 | -0.0175 [-0.0222, -0.0124] | 0.038 | 0.49 / 0.78 | 22.09 / 21.91 |
| receptions | 12545 | 0.411 | 0.463 | 0.6664 | 0.6823 | -0.0158 [-0.0208, -0.0108] | 0.052 | 0.49 / 0.79 | 1.63 / 1.62 |
| rushing_yards | 3820 | 0.456 | 0.519 | 0.6858 | 0.6955 | -0.0097 [-0.0201, +0.0013] | 0.062 | 0.44 / 0.75 | 25.93 / 26.07 |

## Test

| market | n | over rate | mean P(over) | model LL | naive LL | model - naive [95% CI] | model ECE | 50% / 80% coverage | MAE model / naive |
|---|---|---|---|---|---|---|---|---|---|
| passing_tds | 1071 | 0.387 | 0.381 | 0.6337 | 0.6738 | -0.0401 [-0.0629, -0.0184] | 0.018 | 0.52 / 0.83 | 0.94 / 0.96 |
| passing_yards | 1071 | 0.477 | 0.488 | 0.6616 | 0.6933 | -0.0317 [-0.0457, -0.0182] | 0.024 | 0.54 / 0.83 | 67.18 / 69.30 |
| receiving_yards | 6122 | 0.464 | 0.499 | 0.6793 | 0.6945 | -0.0151 [-0.0221, -0.0060] | 0.036 | 0.49 / 0.78 | 21.66 / 21.68 |
| receptions | 6122 | 0.411 | 0.460 | 0.6681 | 0.6787 | -0.0106 [-0.0168, -0.0034] | 0.049 | 0.49 / 0.79 | 1.60 / 1.60 |
| rushing_yards | 1981 | 0.469 | 0.512 | 0.6955 | 0.6941 | +0.0014 [-0.0107, +0.0146] | 0.067 | 0.47 / 0.76 | 25.23 / 25.07 |

## Forward

| market | n | over rate | mean P(over) | model LL | naive LL | model - naive [95% CI] | model ECE | 50% / 80% coverage | MAE model / naive |
|---|---|---|---|---|---|---|---|---|---|
| passing_tds | 269 | 0.349 | 0.370 | 0.6006 | 0.6172 | -0.0166 [-0.0467, +0.0126] | 0.034 | 0.55 / 0.83 | 0.91 / 0.90 |
| passing_yards | 269 | 0.498 | 0.478 | 0.6753 | 0.6938 | -0.0185 [-0.0422, +0.0131] | 0.048 | 0.56 / 0.83 | 66.44 / 66.19 |
| receiving_yards | 1525 | 0.473 | 0.509 | 0.6856 | 0.6949 | -0.0092 [-0.0200, +0.0002] | 0.036 | 0.48 / 0.76 | 22.18 / 21.95 |
| receptions | 1525 | 0.439 | 0.463 | 0.6652 | 0.6893 | -0.0241 [-0.0393, -0.0097] | 0.038 | 0.50 / 0.78 | 1.60 / 1.59 |
| rushing_yards | 496 | 0.423 | 0.523 | 0.6680 | 0.6881 | -0.0201 [-0.0490, +0.0078] | 0.100 | 0.43 / 0.76 | 25.57 / 26.01 |

