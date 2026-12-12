# Reproduction from repository root

Only historical public snapshots and local source are used. No formal pool, credentials, remote tariff lookup or model calls.

```sh
python3 scripts/check_route_acceptance.py --before G6
python3 -IB docs/verification/20261206_g6_dev05_pilot_decision_v1/audit.py
python3 -IB docs/verification/20261206_g6_dev05_pilot_decision_v1/audit.py | diff -u docs/verification/20261206_g6_dev05_pilot_decision_v1/decision.json -
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys; from tests.g6_dev05_native_factory_fixture import guard; sys.addaudithook(guard); from responsivegpt.application.g6_cloud_contract import validate_plan
try: validate_plan(sys.argv[1])
except PermissionError as e:
    if str(e) != "A versioned development-only draft is required": raise
    print("PASS: decision refused by native validator:", e)
else: raise SystemExit("FAIL: decision was admitted")' docs/verification/20261206_g6_dev05_pilot_decision_v1/decision.json
shasum -a 256 -c docs/verification/20261206_g6_dev05_pilot_decision_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

Expected: the deterministic report matches, the native validator refuses it before any execution, file hashes and the registry pass, and the last gate refuses entry (exit 2). No factory reruns or new research scores.
