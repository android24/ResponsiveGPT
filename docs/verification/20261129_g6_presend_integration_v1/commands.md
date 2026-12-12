# G6 pre-send native integration commands

From the project root. Python is the same 3.12 interpreter as the original transport qualification.

```sh
V=docs/verification/20261129_g6_presend_integration_v1
P=docs/plans/20261129_g6_presend_integration_v1/development-plan.json
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
/opt/anaconda3/bin/python -B scripts/run_g6_cloud_development.py prepare-presend --output-dir docs/plans/20261129_g6_presend_integration_v1
/opt/anaconda3/bin/python -B scripts/run_g6_cloud_development.py check --plan "$P"
/opt/anaconda3/bin/python -B scripts/qualify_g6_presend.py --plan "$P"
env PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -B -m unittest -v tests.test_g6_presend_plan tests.test_g6_presend_transport tests.test_g6_transport_observer tests.test_g6_r4_unstarted tests.test_g6_r4_dispatch_budget tests.test_g6_r4_unit2_admission tests.test_g6_window_candidate tests.test_g6_r4_unit_budget tests.test_g6_mainline_calibration tests.test_g6_development_v2 tests.test_g6_staged tests.test_risk_input_integrity tests.test_g6_cloud_development.BatchTests tests.test_g6_cloud_development.RuntimeTests.test_sdk_disables_redirect_and_environment_proxy > "$V/regression.log" 2>&1
env PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -B -m unittest -v tests.test_g6_cloud_development.AuthorizationTests > "$V/legacy-authorization.log" 2>&1
/opt/anaconda3/bin/python -B "$V/check_legacy.py" "/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT" > "$V/legacy-overlay.log" 2>&1
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

The preparation and fixture execution are create-only. Use a new directory for a new mechanical run; do not overwrite evidence. The host permission on the fixture command was for real supervisor PID checks. Both the parent and spawned worker install a socket audit hook before initializing clients. No private credentials, real embedding service, remote model, HTTP preflight, or paid authorization are used. An offline receipt is not a cloud authorization. The negative G7 dependency check should exit 2. The legacy suite run had 9 passes and 2 missing-archive errors; both affected cases passed against hash-verified raw files via a read-only overlay.
