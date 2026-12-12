# Offline preparation only

From the bound worktree root, using the existing environment. No credentials, preflight, real authorization or dispatch were used for the production draft. Source byte snapshots were made after verifying all 229 old source hashes and before modifying the three entry files.

```sh
P=docs/plans/20261201_g6_presend_real_pair_0002/development-plan.json
V=docs/verification/20261201_g6_fresh_pair_prepare_v1
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
# Create-only; executed once. Do not run this again to verify an existing plan:
# /opt/anaconda3/bin/python -B scripts/run_g6_cloud_development.py prepare-presend-real-pair --after-awake-window
/opt/anaconda3/bin/python -B scripts/run_g6_cloud_development.py check --plan "$P"
/opt/anaconda3/bin/python -B "$V/audit.py"
env PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -B -m unittest -v tests.test_g6_presend_pair tests.test_g6_power_continuation.PowerProtectionTests
env PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -B -m unittest -v tests.test_g6_presend_pair tests.test_g6_presend_plan tests.test_g6_presend_transport tests.test_g6_transport_observer tests.test_g6_r4_unstarted tests.test_g6_r4_dispatch_budget tests.test_g6_r4_unit2_admission tests.test_g6_window_candidate tests.test_g6_r4_unit_budget tests.test_g6_mainline_calibration tests.test_g6_development_v2 tests.test_g6_staged tests.test_risk_input_integrity tests.test_g6_cloud_development.BatchTests tests.test_g6_cloud_development.RuntimeTests.test_sdk_disables_redirect_and_environment_proxy tests.test_g6_power_continuation.PowerProtectionTests
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

The 13 targeted cases overlap the 92-case combined run. Scratch test receipts and synthetic clients test isolation; they are not live authorization. The admission review is for the unstarted state and must not overwrite historical reports after dispatch. Its predecessor artifact/hash checks do not claim that an old production plan can execute after an entry source change.
