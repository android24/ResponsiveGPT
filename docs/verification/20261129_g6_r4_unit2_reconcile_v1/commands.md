# Evidence commands (from repository root)

`V=docs/verification/20261129_g6_r4_unit2_reconcile_v1`. New artifacts are create-only. Use `audit.py offline` without `--save` to recompute the historical audit. A fresh HEAD would measure a different time; it is not necessary for offline verification.

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
python3 "$V/audit.py" offline --save
python3 "$V/audit.py" head --save
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -m unittest -v tests.test_g6_r4_dispatch_budget tests.test_g6_r4_unit2_admission tests.test_g6_window_candidate tests.test_g6_r4_unit_budget tests.test_g6_mainline_calibration tests.test_g6_development_v2 tests.test_g6_staged tests.test_risk_input_integrity > "$V/regression.log" 2>&1
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src /opt/anaconda3/bin/python docs/verification/20261128_g6_r4_transport_v1/bridge.py runs/g6_r4_unit2_reconcile_v1/legacy-bridge
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src /opt/anaconda3/bin/python docs/verification/20261128_g6_r4_transport_v1/bridge.py runs/g6_r4_unit2_reconcile_v1/legacy-bridge-b
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src /opt/anaconda3/bin/python "$V/requalify.py"
python3 -B "$V/register.py"
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

First mechanical bridge (not the real unit): sandbox denied the supervisor PID liveness check. The second isolated fixture executed with that OS check permitted, sockets disabled in the fixture, synthetic clients/credentials, and a new directory. Raw records of both are included. A G7 dependency refusal is the expected result.
