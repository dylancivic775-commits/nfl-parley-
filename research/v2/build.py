"""Single reproducible entry point:  sh scripts/run_py.sh research/v2/build.py [--skip-baselines]
Builds data/research/v2/player_games.parquet, runs quality checks (exit 1 on failure), runs baselines."""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from v2 import paths as P, dataset, quality


def main(argv):
    if not P.data_present():
        print("data/ not found; nothing to build"); return 2
    A, metas = dataset.build_all()
    path = dataset.write(A)
    print("wrote", path, len(A))
    os.makedirs(P.RESULTS, exist_ok=True)
    res = quality.run_all(A)
    summary = {"checks": res, "status_counts": {int(k): v for k, v in quality.status_counts(A).to_dict("index").items()},
               "target_mismatch": quality.target_mismatch(A), "diagnostics": {k: {int(a): int(b) for a, b in v.items()} for k, v in quality.contradiction_diagnostics(A).items()},
               "build_meta": metas}
    with open(os.path.join(P.RESULTS, "quality.json"), "w") as f:
        json.dump(summary, f, indent=1, default=str)
    for r in res:
        print("PASS" if r["passed"] else "FAIL", r["name"], "-", r["detail"][:160])
    if not all(r["passed"] for r in res):
        return 1
    if "--skip-baselines" not in argv:
        from v2 import baselines
        out, _ = baselines.run(A)
        print("baselines written:", os.path.join(P.RESULTS, "baselines.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
