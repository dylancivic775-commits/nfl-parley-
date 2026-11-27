"""Runner: python -m nflbet.sgp_track.postgame_run {weather|tune|validate|final|joint-*|r7}. Prints tables only.

Stages (chronological, decided before looking at results):
  weather  : effects estimated on 2018-2023 only
  tune     : walk-forward test seasons 2021-2023 (pool = strictly earlier seasons)
  validate : test season 2024 (pool = 2018-2023)
  final    : test seasons 2025-2026 (pool = earlier seasons incl. 2024), 2026 week >= 12 excluded (11/26 games);
             run ONCE after the accept/reject decisions from tune+validate are written down.
"""
import sys

import pandas as pd

from . import postgame as P

pd.set_option("display.width", 250); pd.set_option("display.max_columns", 40)
ACCEPT_RULE = "accepted only if pooled dBrier vs M1 has CI upper < 0 in tune (2021-23) AND in validate (2024)"
CANDS = ["M2_weather", "M3_role", "M4_opp"]


def diffs(long, label):
    print(f"-- paired dBrier vs M1 ({label}); negative = better; game-cluster bootstrap 95% CI")
    for c in CANDS:
        for lab, kw in (("all lines", {}), ("low k<=0.8", {"ks": [0.5, 0.8]}), ("mid k=1.0", {"ks": [1.0]}),
                        ("high k>=1.3", {"ks": [1.3, 1.6]}), ("tail<=0.2mu", {"ks": ["tail"]})):
            r = P.paired_brier_diff(long, c, **kw)
            if r["n"]:
                print(f"{c:11s} {lab:12s} n={r['n']:6d} d={r['diff']:+.5f} [{r['lo']:+.5f},{r['hi']:+.5f}]")
        if c == "M2_weather":
            r = P.paired_brier_diff(long, c, mask=lambda d: d.wx.isin(["windy", "cold"]))
            print(f"{c:11s} adverse wx    n={r['n']:6d} d={r['diff']:+.5f} [{r['lo']:+.5f},{r['hi']:+.5f}]")
        if c == "M3_role":
            r = P.paired_brier_diff(long, c, mask=lambda d: d.role_change == 1)
            print(f"{c:11s} role-change   n={r['n']:6d} d={r['diff']:+.5f} [{r['lo']:+.5f},{r['hi']:+.5f}]")


def report(long, label):
    print(f"\n===== {label}; models x market x k =====")
    t = P.score_table(long, ["market", "k"]); print(t.round(4).to_string(index=False))
    print("\n--- by season x model"); print(P.score_table(long, ["season"]).round(4).to_string(index=False))
    print("\n--- by weather bucket x model"); print(P.score_table(long, ["wx"]).round(4).to_string(index=False))
    print("\n--- role change rows x model"); print(P.score_table(long, ["role_change"]).round(4).to_string(index=False))
    print("\n--- 80% interval coverage by market"); print(P.coverage_table(long, ["market"]).round(3).to_string(index=False))
    print("\n--- coverage role_change"); print(P.coverage_table(long, ["role_change"]).round(3).to_string(index=False))
    print("\n--- coverage weather"); print(P.coverage_table(long, ["wx"]).round(3).to_string(index=False))
    diffs(long, label)


def r7(panel, path):
    """Overlap check with the archived pregame r7 champion rows (2026-11-26, created 20:07Z, before kickoff).
    Reference only: the r7 file is read for model_p/side/point; outcomes come from the box score. n is tiny, and
    the 11/26 games are NOT used to fit or select anything. Over-side rows only (the under row is the complement)."""
    import numpy as np
    r = pd.read_csv(path)
    r = r[r.created_at.str.startswith("2026-11-26") & r.version.str.startswith("champion") & (r.side == "over")
          & r.market.isin(["player_reception_yds", "player_rush_yds"])]
    rows = []
    for mk, name in (("player_reception_yds", "WR/TE rec yds"), ("player_rush_yds", "RB rush yds")):
        d = P.market_rows(panel, name)
        train = d[d.season < 2026]
        pool = P.RatioPool(train, None)
        today = d[(d.season == 2026) & (d.week == 12)]
        x = r[r.market == mk].merge(today, left_on="player", right_on="player_display_name")
        x = x[x.game_id_x == x.game_id_y]
        if x.empty:
            continue
        x["p_m1"] = pool.sf(x, (x.point.to_numpy() + 0.5) / x.mu.to_numpy())  # y > point <=> y >= point + 0.5
        x["hit"] = (x.y > x.point).astype(float); x["market"] = mk
        rows.append(x[["player", "market", "point", "mu", "y", "model_p", "p_m1", "hit"]])
    x = pd.concat(rows)
    print(x.round(3).to_string(index=False))
    print(f"\nn={len(x)}  Brier r7={P.brier(x.model_p, x.hit):.4f}  M1={P.brier(x.p_m1, x.hit):.4f}  "
          f"constant 0.5={P.brier(np.full(len(x), .5), x.hit):.4f}  hit rate={x.hit.mean():.3f}")


def main(a):
    stage = a[0]
    panel = P.build()
    if stage == "weather":
        for seasons in ([2018, 2019, 2020, 2021, 2022, 2023], [2024]):
            print(f"\n######## weather effects, seasons {seasons[0]}-{seasons[-1]}")
            for k, v in P.weather_effects(panel, seasons).items():
                print(f"\n{k}"); print(v.round(4).to_string(index=False))
    elif stage == "tune":
        report(P.walk_forward(panel, [2021, 2022, 2023]), "TUNE 2021-2023")
    elif stage == "validate":
        report(P.walk_forward(panel, [2024]), "VALIDATE 2024")
    elif stage == "final":
        report(P.walk_forward(panel, [2025, 2026], final_week_cut=12), "FINAL 2025-2026 (excl. 2026 wk>=12)")
    elif stage == "r7":
        r7(panel, a[1])
    elif stage.startswith("joint"):
        seasons = {"joint-tune": [2021, 2022, 2023], "joint-validate": [2024], "joint-final": [2025, 2026]}[stage]
        j = P.evaluate_joint(panel, seasons, final_week_cut=12 if stage == "joint-final" else None)
        print(P.joint_summary(j).round(4).to_string(index=False))
        print("\nrho used:"); print(j.groupby(["kind", "season"]).rho_used.agg(["min", "max"]).round(3))
        print("\nwindy only:"); print(P.joint_summary(j[j.wx == "windy"]).round(4).to_string(index=False))
        # calibration of joint hit rate by predicted-probability tercile
        j["bin"] = pd.qcut(j.p_joint.rank(method="first"), 4, labels=False)
        print(j.groupby(["bin"]).agg(n=("hit", "size"), p_ind=("p_ind", "mean"), p_joint=("p_joint", "mean"),
                                     hit=("hit", "mean")).round(4))
    else:
        raise SystemExit("unknown stage")


if __name__ == "__main__":
    main(sys.argv[1:])
