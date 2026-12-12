# Reproduce from repository root

```sh
python3 scripts/check_route_acceptance.py --before G6
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from scripts.audit_g6_dev05_evaluator_handoff import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -q tests/test_g6_dev05_owner_setup.py tests/test_g6_detached_spend_receipt.py tests/test_g6_native_spend_path.py tests/test_g6_dev05_spend_fixture.py tests/test_g6_dev05_evaluator_handoff.py tests/test_g6_dev05_native_routing_v2.py tests/test_g6_development_v2.py::MatchedTimingTests tests/test_g6_development_v2.py::PatternBaselineTests
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m scripts.provision_g6_dev05_money --help
shasum -a 256 -c docs/verification/20261206_g6_dev05_owner_setup_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

The pytest audit hook prohibits network, subprocess use and prospective hidden-target access. Only pytest temporary directories contain test grants and books. The G7 check is expected to refuse.
