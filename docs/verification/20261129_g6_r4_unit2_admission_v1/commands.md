# Offline evidence, 2026-11-29

Commands from the worktree root. Historical NAS/archive read-only. New plan is bound to its canonical absolute path and is create-only. test fixtures use only synthetic temporary authorizations. The legacy bridge explicitly disables sockets; the current second unit was never executed.

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
python3 docs/verification/20261129_g6_r4_unit2_admission_v1/invalidate.py
env PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python scripts/run_g6_cloud_development.py prepare-r4-unit2 --archive '/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT'
env PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python scripts/run_g6_cloud_development.py check --plan docs/plans/20261129_g6_r4_unit2_admission_v1/development-plan.json
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src /opt/anaconda3/bin/python -m unittest -v tests.test_g6_r4_unit2_admission tests.test_g6_window_candidate tests.test_g6_r4_unit_budget tests.test_g6_mainline_calibration
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -m unittest -v tests.test_g6_r4_unit2_admission tests.test_g6_window_candidate tests.test_g6_r4_unit_budget tests.test_g6_mainline_calibration tests.test_g6_development_v2 tests.test_g6_staged tests.test_risk_input_integrity > docs/verification/20261129_g6_r4_unit2_admission_v1/regression-final.log 2>&1
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src /opt/anaconda3/bin/python docs/verification/20261128_g6_r4_transport_v1/bridge.py runs/g6_r4_unit2_admission_v1/legacy-bridge-b
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src /opt/anaconda3/bin/python docs/verification/20261129_g6_r4_unit2_admission_v1/verify.py --archive '/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT' --output docs/verification/20261129_g6_r4_unit2_admission_v1/verification.json
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

The archived previous PASS records were exported from the pre-edit G6 registry before invalidation. Focused tests: initial temporary macOS path alias caused 3 failures and 1 error; canonicalizing the temporary test root yielded 15/15. Wider tests: first invocation omitted tests from PYTHONPATH (regression.log); corrected invocation passed 46/46. The original in-sandbox bridge stopped at the supervisor liveness check (EPERM), retained under runs/g6_r4_unit2_admission_v1/legacy-bridge. The approved offline repeat wrote a separate legacy-bridge-b directory. It did not resume that fixture or the historical paid request. The review compared native records with the digest-checked old bridge, frozen scores, SQLite attempt IDs, current split, and original R4 failure. No scientific claims promoted.
