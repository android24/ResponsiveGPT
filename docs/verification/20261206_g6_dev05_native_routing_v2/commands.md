# Actual reproduction commands

From the repository root, on the recorded Python runtime. Do not prepare or authorize a study.

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -m scripts.check_g6_dev05_native_routing_v2
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from tests.g6_dev05_native_factory_fixture import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -q tests/test_g6_dev05_native_routing_v2.py tests/test_g6_dev05_arm_bindings.py::test_real_constructor_selection_before_client_creation tests/test_g6_dev05_arm_bindings.py::test_only_full_selects_window_writer_after_parent_construction tests/test_g6_dev05_arm_bindings.py::test_native_technical_pass_alone_cannot_prove_two_preference_points tests/test_g6_qualified_report.py tests/test_g6_development_v2.py::MatchedTimingTests tests/test_g6_development_v2.py::PatternBaselineTests tests/test_g6_r4_dispatch_budget.py --deselect=tests/test_g6_r4_dispatch_budget.py::BudgetTests::test_only_versioned_new_path_is_released
python3 -B scripts/audit_g6_development_exposure.py check
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_native_routing_v2/recheck.py
shasum -a 256 -c docs/verification/20261206_g6_dev05_native_routing_v2/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

Before editing, the frozen v1 native admission diagnostic exited 2 with ten common gaps and two Full writer gaps. After editing, the previous registry failed six live code pins (gate-before-review.json). The first wider test run used the same pytest command without --deselect; its protected-path failure is retained. Rechecks cover archived public evidence; no plan is admitted by any of these outputs. --before G7 must continue to exit 2.
