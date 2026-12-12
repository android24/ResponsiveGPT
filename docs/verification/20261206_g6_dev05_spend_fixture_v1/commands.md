# Commands from repository root

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -m scripts.check_g6_dev05_spend_fixture
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from tests.g6_dev05_native_factory_fixture import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -q tests/test_g6_dev05_spend_fixture.py tests/test_g6_dev05_native_routing_v2.py tests/test_g6_r4_dispatch_budget.py::BudgetTests::test_open_and_final_costs_share_cap
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import json,sys; from pathlib import Path; from tests.g6_dev05_native_factory_fixture import guard; sys.addaudithook(guard); from scripts.check_g6_dev05_spend_fixture import check; from responsivegpt.application.g6_cloud_contract import validate_plan
p=Path(sys.argv[1]); expected=json.loads(p.read_bytes())
for i in range(20):
    if check()!=expected: raise SystemExit("fixture mismatch")
print("20/20 independent fixture reports matched; no winner-dependent outcomes")
try: validate_plan(p)
except PermissionError as e:
    if str(e)!="A versioned development-only draft is required": raise
    print("Native plan validator rejected the fixture receipt:",e)
else: raise SystemExit("fixture receipt admitted")' docs/verification/20261206_g6_dev05_spend_fixture_v1/fixture-results.json
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -m scripts.check_g6_dev05_native_routing_v2 | diff -u docs/verification/20261206_g6_dev05_native_routing_v2/routing.json -
shasum -a 256 -c docs/verification/20261206_g6_dev05_spend_fixture_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

Expected: no fixture evidence accepted as a native draft, no changed routing output, registry integrity PASS and G7 refused (exit 2). No production-ledger access, hidden-target reads, cloud preflight, paid model or real provider tariff.
