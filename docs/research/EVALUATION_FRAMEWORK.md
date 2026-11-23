# Research evaluation framework (Phase 2.0)

An offline system that decides whether a model change genuinely improves predictions, and whether anything
identifies positive expected value beyond the sportsbook market, **on data the change has never seen**.

The framework is research only:
- Production never imports `nflbet/research/`; a test enforces this.
- No research file is part of any model fingerprint.
- It changes no model, weight, threshold or Discord behaviour.
- SQLite files are opened read-only; a write raises.
- It makes no network or API calls. nflverse is read from the local cache, and the odds history comes from the
  `odds-history` git branch.

## Running it (0 credits)

```bash
python -m nflbet.research evaluate              # all datasets -> reports/research/<run_id>/{report.md,results.json,manifest.json}
python -m nflbet.research evaluate --datasets real_close --reps 4000
python -m nflbet.research clv-audit             # week-10 price-gap CLV audit -> reports/research/clv_audit/
python -m nflbet.research prereg-template > research/preregistrations/PR-2026-001.json
python -m nflbet.research prereg-check research/preregistrations/PR-2026-001.json
python -m nflbet.research registry-verify
python -m nflbet.research evaluate --holdout --prereg research/preregistrations/PR-2026-001.json
```

`reports/` is git-ignored. Durable conclusions are copied into `docs/research/`. Unknown dataset names are
rejected before anything runs.

**Holdout procedure.**
1. Commit the pre-registration before its evaluation period starts.
2. Collect data.
3. At the end, run `evaluate --holdout --prereg <file>`. This scores only real-line games kicking off inside the
   registered period, labelled `holdout`.

**Holdout protection.** Every ordinary (development) run withholds games kicking off at or after the earliest
evaluation-period start of any valid pre-registration in `research/preregistrations/`. Registered holdout data
cannot be peeked at by a development run.

## Architecture

```mermaid
flowchart LR
  subgraph Inputs["Read-only inputs"]
    NV[nflverse cache<br/>schedules, stats, snaps]
    CL[(nflbet.sqlite<br/>closing_lines)]
    PL[picks/predictions.csv<br/>frozen prediction log]
    RH[(rundown.sqlite<br/>rundown_history)]
    OH[odds-history branch<br/>raw MoneyLine history]
  end
  subgraph Datasets["datasets.py: EvalDataset + provenance"]
    PS[pseudo<br/>model vs naive only]
    RC[real_close<br/>wk-10 closes, development]
    PR[prospective<br/>logged decisions]
    HO[holdout<br/>future: post-freeze real lines]
  end
  subgraph Core
    P[predictors.py<br/>naive, market, model,<br/>production blend, challengers]
    M[metrics.py<br/>LL, Brier, ECE, reliability,<br/>calibration fit, EV, ROI, CLV,<br/>game-clustered CIs]
    G[prereg.py<br/>schema + holdout guard]
    R[registry.py<br/>append-only hash-chained<br/>variant log]
  end
  E[evaluate.py<br/>run, manifest, report]
  A[clv_audit.py<br/>price-gap CLV reconstruction]
  NV --> PS & RC & PR
  CL --> RC
  PL --> PR
  RH --> PR
  OH --> A
  NV --> A
  PS & RC & PR & HO --> E
  P & M --> E
  G -->|refuses unregistered holdout| E
  E -->|every predictor| R
  E --> OUT[reports/research/run_id:<br/>report.md, results.json, manifest.json]
```

### Datasets (`datasets.py`)

All datasets share one line-level schema framed on the over side:
- `game_id`, `kickoff`, `market`, `player`, `point`, `alternate`;
- `y`: over won. Pushes and voids are excluded.
- `p_model`, `p_naive`, `p_market`;
- `price_over`, `price_under`;
- `close_over`.

| Dataset | What | Market? | Prices? | Close? | Role |
|---|---|---|---|---|---|
| `pseudo` | Pseudo-lines (trailing 8-game median → x.5), 2024 onward; parameters fitted on seasons < S | No | No | No | development: model vs naive only, **never** evidence vs sportsbooks |
| `real_close` | Week-10 2026 consensus closing lines (MoneyLine history), 12 games | Yes | Closing average price | Not defined (the decision *is* the close) | development: **contaminated**, E-001..E-005 were scored on it |
| `prospective` | Frozen prediction log, clean rows, decision of record per line | Yes | Best FD/DK price at decision | Only if the stored history was pulled after kickoff | development: already viewed |
| holdout (future) | Real lines for games after a pre-registration's `frozen_at` | Yes | Yes | Yes | holdout: scored only under a valid pre-registration |

Each dataset records its provenance:
- sources, with content hashes;
- an order-independent SHA-256 of its rows;
- evaluation start and end;
- the training cutoff;
- leakage notes;
- caveats.

### Predictors (`predictors.py`)

| Name | Role | Definition |
|---|---|---|
| `naive` | baseline | Player's smoothed hit rate over his last 8 games at this line: (k + 0.5)/(n + 1) |
| `market` | baseline | Consensus no-vig P(over) |
| `model` | production-model | Production prop model, raw (`nflbet/models/props.py`) |
| `blend_w0.50` | production-blend | (1 − w)·market + w·model with w = `decision.prop_model_weight` (0.5) |
| `blend_w0.10`, `blend_w0.25`, `blend_w0.75` | research-challenger | Same blend at other weights. **Research only**; never wired into production |

### Metrics (`metrics.py`)

Metrics are computed per market and for all markets combined, on the **same rows** for every predictor (lines
missing any predictor are dropped and counted).

| Metric | Definition |
|---|---|
| Log loss | Primary accuracy metric |
| Brier | |
| ECE | Equal-width bins |
| Reliability table | |
| MAE | \|p − y\| |
| Calibration fit | Logistic recalibration y ~ a + b·logit(p): b < 1 means over-confident |
| Δ log loss | vs market, vs production blend and vs naive, each with a 95% **game-clustered** bootstrap CI |
| Bets | Per predictor: the one side per line with EV ≥ `decision.min_ev` at the available price |
| Bet outcomes | Mean predicted EV; realised ROI (1 unit, game-clustered CI); CLV in probability points (game-clustered CI), only where a valid close exists |
| Sufficient sample | ≥ 300 lines **and** ≥ 50 games; otherwise the report labels the group "descriptive only" |

## Leakage and overfitting controls

| Control | How it is enforced |
|---|---|
| Chronological train/test | Pseudo: parameters fitted on seasons < S. Real/prospective: production parameters (seasons < current). Player history goes through `props.history` (only games public before the decision; raises `LeakageError` otherwise). Test `test_pseudo_builder_uses_only_prior_information` alters future stats and requires identical earlier predictions |
| Information at prediction time | Naive baseline uses the same pre-game history. A close counts only if the stored history was pulled after kickoff **and** the close snapshot is after the decision (a pre-kickoff rundown history is never treated as a close) |
| Every variant tracked | `research/variants.jsonl`: append-only and hash-chained. Each predictor is registered the first time it is scored; model-based specs include the champion's live fingerprint, so a model change creates new variants. Editing or deleting an entry breaks the chain and blocks further runs. Truncating the tail is caught by comparing `registry_head` (entry count + head hash) with any earlier manifest. The 8 pre-registry variants (E-001..E-005) are added to the count |
| Untouched prospective evidence | Datasets carry a `role`. A `holdout` dataset is refused, before anything is registered or written, unless all of these hold:<br>• a valid pre-registration exists;<br>• its `frozen_at` **and** its first git commit both precede the data's first game;<br>• the file is unchanged since that commit;<br>• every registered variant has an implementation;<br>• the production champion's live fingerprint is verified.<br>Holdout runs score the reference predictors plus exactly the registered variants. Development runs withhold registered holdout periods (above) |
| No ROI selection | ROI and CLV are descriptive; nothing ranks or selects a strategy. Pre-registrations may not use ROI as the primary metric |
| Multiplicity | Variant count in every manifest; pre-registrations must state the correction |

## Version tracking (`manifest.json`, every run)

| Field | Contents |
|---|---|
| `run_id`, `created_at` | |
| `git` | Commit, branch, tracked files that differ from the commit, and **untracked code files** under `nflbet/`, `tests/`, `config/`, `research/` |
| `research_source_sha256` | SHA-256 of every `nflbet/research/*.py` and `config/default.toml`: the exact code of the run, committed or not |
| `model` | Active and retired frozen versions with fingerprints, and the SHA-256 of `frozen_versions.json`. The **live** fingerprint of the production champion is recomputed from the code, config, artifacts and fitted parameters and compared to the frozen one (`champion_verified`). Also records the seasons the parameters were fitted on |
| `feature_config` | Production prop-model constants (`SPEC`, half-life, pooling, history window, minimum opportunity) plus the config sections `decision`, `props`, `odds`, `data`, `model`, and a hash |
| `predictors` | Each with role and `variant_id`; `variants_registered_total`; `registry_sha256`; `registry_head` |
| `datasets` | Full provenance (above) |
| `champion_vs_challengers` | Production predictor name vs research challengers, kept separate |
| `prereg` | Id, first-add commit, its time and blob, and whether the file is unchanged (holdout runs) |

## What this framework does **not** do

- It does not change production.
- It does not decide that something is profitable. Promotion still needs a pre-registered holdout result and your
  sign-off.
- It cannot evaluate bet-level CLV on the prospective log yet: none of those games has an observed close (see
  `ODDS_COLLECTION_PROTOCOL.md`).
