---
name: predict
description: Produce a pregame NFL research report using the reviewed MoneyLine gateway and existing prediction models.
---

Resolve the requested game with `sh scripts/run_py.sh research/v2/predict.py resolve <game>`. Confirm its exact game ID, teams and kickoff. A paid pull uses a team selector, so dispatch only when the resolved fixture is that team's next scheduled game within seven days and kickoff is still ahead.

Use the owner-enabled pathway documented in [the gateway activation guide](../../../docs/MONEYLINE_GATEWAY_OWNER_CHANGES.md). If activation was verified and standing authorization is in effect, use this shell command for the relevant team:

```sh
sh scripts/run_py.sh scripts/moneyline_gateway.py request --game KC
```

Use the default request first. The gateway reuses fresh results, verifies permissions, enforces the shared ledger and can approve an allowlisted expansion reason after a material change. The authoritative credit count is the gateway ledger. A cached fallback or a zero exit code alone does not establish that a pull ran. If credentials, permissions, verification or fresh prices are missing, use free sources and clearly identify the data used.

Export the fresh FanDuel props imported into the existing rundown scratch database, then pass the resulting CSV to the pregame runner:

```sh
sh scripts/run_py.sh research/v2/gateway_lines.py --game 2026_13_KC_LA --out /tmp/kc-la-fanduel.csv
sh scripts/run_py.sh research/v2/predict.py run --game 2026_13_KC_LA --lines /tmp/kc-la-fanduel.csv
```

Use a file unique to the game and proceed with it only when the export reports success. The export uses supported main props for the exact game. Price game markets from the gateway rundown and use public or owner-provided quotes for alternate markets absent from the import. Report sources, freshness, limitations and gateway ledger credits separately from model estimates. Preserve the existing lineup and role gates and the same-game parlay restriction. This is paper research. The same workflow can be followed in Codex using its own configured session environment.
