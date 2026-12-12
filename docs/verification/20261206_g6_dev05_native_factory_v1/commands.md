# Reproduction (from repository root)

No production credentials, network, owner target or research run is required. The probe takes no CLI arguments. Use the recorded interpreter or its project-compatible equivalent.

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -m tests.g6_dev05_native_factory_fixture
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from tests.g6_dev05_native_factory_fixture import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -q tests/test_g6_dev05_native_factory_fixture.py tests/test_g6_dev05_offline_binding.py::test_catalog_is_exact_stable_and_public tests/test_g6_dev05_offline_binding.py::test_public_constructor_path_never_opens_hidden_targets tests/test_g6_dev05_offline_binding.py::test_selected_r4_entry_only_installs_writer_for_full tests/test_g6_dev05_offline_binding.py::test_probe_report_remains_non_executable tests/test_g6_dev05_arm_bindings.py::test_real_constructor_selection_before_client_creation tests/test_g6_qualified_report.py tests/test_g6_development_v2.py::MatchedTimingTests tests/test_g6_development_v2.py::PatternBaselineTests
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -m tests.g6_dev05_native_factory_fixture | diff -q - docs/verification/20261206_g6_dev05_native_factory_v1/factory-observations.json
shasum -a 256 -c docs/verification/20261206_g6_dev05_native_factory_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

The last command must refuse G7 while G6 is in progress. Test durations can vary. The observation JSON has no timestamps, temporary paths or worker process IDs.
