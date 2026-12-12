# Offline reproduction

From repository root, using the existing local Python environment:

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -m scripts.audit_g6_dev05_evaluator_handoff
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from scripts.audit_g6_dev05_evaluator_handoff import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -q tests/test_g6_dev05_evaluator_handoff.py tests/test_g6_dev05_native_routing_v2.py tests/test_g6_dev05_spend_fixture.py
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
shasum -a 256 -c docs/verification/20261206_g6_dev05_evaluator_handoff_v1/SHA256SUMS
```

The fixed CLI was run twice in separate processes; stdout was byte-identical. Expected G7 exit: 2 (DEV-05 HOLD). No runner, preflight, provider, authorization validation or prospective scoring. See handoff.json for raw manifest digests, exact windows and per-arm ownership.

Early cross-version regression (before three additional source-corruption cases): `env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from scripts.audit_g6_dev05_evaluator_handoff import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -q tests/test_g6_dev05_evaluator_handoff.py tests/test_g6_dev05_native_factory_fixture.py tests/test_g6_dev05_spend_fixture.py`. Exit 1; 60 passed, 17 v1 setup errors, all at the pre-v2 g6_cloud_contract.py seal. The v2 run above does not substitute for running v1 on its original sources.
