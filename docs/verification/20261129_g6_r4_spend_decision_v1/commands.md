# Reproduction

No credentials or provider inference endpoints used. Only the public model detail and pricing pages were consulted. rates.json records the two public views and the reviewed numeric observations. Recheck the account-specific rates before any dispatch. This artifact does not grant authorization.

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONDONTWRITEBYTECODE=1 python3 docs/verification/20261129_g6_r4_spend_decision_v1/price.py '/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/plans/20261127_g6_r4_cloud_development_v2/development-plan.json' docs/verification/20261129_g6_r4_spend_decision_v1/estimate.json
env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -v -s docs/verification/20261129_g6_r4_spend_decision_v1 -p test_price.py
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

The estimate file is create-only; select a fresh filename for replay. Three focused tests passed, including an independent calculation of the bound as base input price plus the output premium. The immutable input digests are in estimate.json. No engineering or scientific gate promotion.
