"""Sample-size arithmetic for the pre-registered plan (normal approximation, game-clustered paired differences)."""
from __future__ import annotations

import math
from statistics import NormalDist

N = NormalDist()
# Historical per-season SEs of the paired mean Brier difference, clustered by game (stage-3 e vs M1; stage-4 cand vs B3),
# from docs/research/stage3_results/{validate,exposed,tune}.json and stage4_results/validate_result.json.
HIST = {"e_vs_M1": [(0.00039843797361778966, 272), (0.0003312748018528229, 435), (0.00023343183766480979, 799)],
        "td_vs_B3": [(0.0007753190137666335, 272)]}
INFLATION = 1.5      # pre-declared safety factor: ladder/line structure and one-off prospective rows differ from history


def per_game_sd(key: str) -> float:
    """Largest per-game-cluster SD of the per-game summed-then-averaged difference: se * sqrt(clusters)."""
    return max(se * math.sqrt(g) for se, g in HIST[key])


def games_needed(sd: float, delta: float, alpha: float, power: float = 0.8, inflation: float = INFLATION) -> int:
    za = N.inv_cdf(1 - alpha / 2); zb = N.inv_cdf(power)
    return math.ceil(((za + zb) * sd * inflation / delta) ** 2)


def table(delta: float = 0.002, looks: int = 4, alpha: float = 0.05) -> dict:
    out = {}
    for k in HIST:
        sd = per_game_sd(k)
        out[k] = {"per_game_sd": sd, "games_fixed_single_look": games_needed(sd, delta, alpha),
                  "games_final_look_bonferroni": games_needed(sd, delta, alpha / looks),
                  "alpha_per_look": alpha / looks}
    return out


if __name__ == "__main__":
    import json
    print(json.dumps(table(), indent=1))
    print(json.dumps({"delta_0.0025": table(0.0025)}, indent=1))
