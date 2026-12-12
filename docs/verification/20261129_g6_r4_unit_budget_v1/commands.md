# Offline cost review, 2026-11-29

Base commit: `0c590227c9194e7ee9d617b16a1ff56c10349e6e`. Code identities in manifest.json, inputs in budget.json and cross-check.json. No external calls, no holdout members, no dispatch authorization, no changes to the runner or freeze. Only development plan, resource evidence and historical development trajectory were used. Archive reads verified by SHA-256.

Commands run at the project root (choose fresh output names for another replay):

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python scripts/audit_g6_r4_unit_budget.py --archive '/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT' --output docs/verification/20261129_g6_r4_unit_budget_v1/budget.json
env PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python docs/verification/20261129_g6_r4_unit_budget_v1/verify.py --archive '/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT' --report docs/verification/20261129_g6_r4_unit_budget_v1/budget.json --output docs/verification/20261129_g6_r4_unit_budget_v1/cross-check.json
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -m unittest -v test_g6_r4_unit_budget test_g6_mainline_calibration
env PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python scripts/audit_g6_r4_unit_budget.py --archive '/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT' --output /private/tmp/responsivegpt-r4-budget-v1-reproduction-20261129.json
cmp docs/verification/20261129_g6_r4_unit_budget_v1/budget.json /private/tmp/responsivegpt-r4-budget-v1-reproduction-20261129.json
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

Review: Seven directed tests passed. Primary budget replay byte-identical. Cross-check read the sealed run-manifest CSV, actual post-step timestamps from a 900-frame development trajectory, and R4 channel subtotals. A provisional analysis used right-endpoint frame counts 660/885; checking the half-open scorer against the real step clock corrected these to 659/884 before sealing. No underlying observations, timing rule or scores changed. Expected gate outcome: registry PASS, G6 IN_PROGRESS, G7 refused. The report supports resource planning only; this is not an executable plan or a provider invoice.
