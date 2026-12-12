# Reproduction (from repository root)

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B scripts/audit_g6_dev05_arm_bindings.py
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from scripts.audit_g6_development_exposure import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -q -s tests/test_g6_dev05_arm_bindings.py::test_native_technical_pass_alone_cannot_prove_two_preference_points
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from scripts.audit_g6_development_exposure import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -q tests/test_g6_dev05_arm_bindings.py tests/test_g6_dev05_ten_slot_readiness.py tests/test_g6_qualified_report.py tests/test_g6_development_v2.py::MatchedTimingTests tests/test_g6_development_v2.py::PatternBaselineTests tests/test_g6_dev05_pilot_design.py
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
shasum -a 256 -c docs/verification/20261206_g6_dev05_arm_bindings_v1/SHA256SUMS
```

The CLI emits bindings-review.json; it accepts no input paths, arbitrary scope or execution mode. The technical counterexample reuses pinned historical files in a temporary directory, never opens an original SQLite database for writing, and emits missing-windows.log. The qualified point helper is a review of source-verified records, not a production reader for untrusted receipts. Historical monetary guards are checked only as historical evidence; no amount or authorization is transferred.

Code inspected: g6_cloud_contract.normalize_config / validate_plan; g6_cloud_development.execute_slot; WindowCloudDevelopmentRunner; CloudDevelopmentRunner; g6_matched_controls.install_control, g6_matched_controls_v2, pattern_preference_baseline; g6_cloud_runtime.model_components, build_session, slow_worker; g6_presend_pair.slot_acceptance; report_g6_frozen_preference.slot_report / contrast. Transport selection tests stop at the model constructor using inert doubles; they are not proof of actual wire sends for new inputs. The guard denies sockets, subprocesses, environment files and the formal pool during the tests and CLI. G7 gate rejection (exit 2) is expected.
