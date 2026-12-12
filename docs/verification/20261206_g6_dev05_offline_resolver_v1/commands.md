# Commands (repository root)

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B scripts/g6_dev05_offline_binding.py
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from scripts.audit_g6_development_exposure import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -v tests/test_g6_dev05_offline_binding.py tests/test_g6_dev05_arm_bindings.py tests/test_g6_dev05_ten_slot_readiness.py tests/test_g6_qualified_report.py tests/test_g6_development_v2.py::MatchedTimingTests tests/test_g6_development_v2.py::PatternBaselineTests
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B scripts/g6_dev05_offline_binding.py | diff -q - docs/verification/20261206_g6_dev05_offline_resolver_v1/constructor-probes.json
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
shasum -a 256 -c docs/verification/20261206_g6_dev05_offline_resolver_v1/SHA256SUMS
```

constructor-probes.json is stdout of the fixed, no-argument CLI. It contains no plan, execution credential, evaluator goal or new score. regression.log is verbose observed pytest output; the G7 check must exit 2 for the unmet G6 prerequisite. prior-dev05.json is the exact previous active assessment.

The new resolver is a scripts-only module; neither native dispatch nor the original CLI imports it. It pins the previous review, the native source inventory, the draw and the protocol. In-memory constructor and scoring receipts are synthetic compatibility checks, not evidence of runtime behavior with a real worker, new preference measurements, or a replacement for verified raw ledgers. The new registry entry is limited to engineering verification.
