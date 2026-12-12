# Reproduce admission without inference

Run from the repository root. The plan is single-use and bound to its absolute path. The production directory has no authorization. Do not repeat prepare or redirect output into archived evidence.

```sh
P=docs/plans/20261129_g6_presend_real_pair_v1/development-plan.json
V=docs/verification/20261129_g6_presend_real_pair_v1
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
# Original create-only materialization, not necessary to audit:
# /opt/anaconda3/bin/python -B scripts/run_g6_cloud_development.py prepare-presend-real-pair
/opt/anaconda3/bin/python -B scripts/run_g6_cloud_development.py check --plan "$P"
/opt/anaconda3/bin/python -B "$V/audit.py"
env PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -B -m unittest -v tests.test_g6_presend_pair tests.test_g6_presend_plan tests.test_g6_presend_transport tests.test_g6_transport_observer tests.test_g6_r4_unstarted tests.test_g6_r4_dispatch_budget tests.test_g6_r4_unit2_admission tests.test_g6_window_candidate tests.test_g6_r4_unit_budget tests.test_g6_mainline_calibration tests.test_g6_development_v2 tests.test_g6_staged tests.test_risk_input_integrity tests.test_g6_cloud_development.BatchTests tests.test_g6_cloud_development.RuntimeTests.test_sdk_disables_redirect_and_environment_proxy
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

The two CLI check outputs are native-check.json and admission-review.json. The final joint regression ran the same 83 cases as regression.log. The first run had one test-instrumentation failure; regression-final.log is the passing run. The new tests use a scratch plan root, synthetic-only keys, disabled DNS/connect, and copies of archived ledger and connection traces. The temporary test receipt never authorizes the real plan. The final G7 prerequisite check must exit 2 until G6 actually passes. Check/prepare are not live service readiness checks.
