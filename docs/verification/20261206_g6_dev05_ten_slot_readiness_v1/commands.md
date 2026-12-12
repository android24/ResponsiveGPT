# Offline review commands (repository root)

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B scripts/check_g6_dev05_ten_slot_readiness.py
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m pytest -q -s -p no:cacheprovider tests/test_g6_dev05_ten_slot_readiness.py tests/test_g6_dev05_pilot_design.py tests/test_g6_dev05_first_draw.py tests/test_g6_dev05_feasibility.py
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
shasum -a 256 -c docs/verification/20261206_g6_dev05_ten_slot_readiness_v1/SHA256SUMS
```

The checker stdout is bindings.json. The 58-test stdout is probe-output.txt (22 new cases); its launch times, terminal statuses and returns are observed native supervisor decisions on synthetic ledgers, NOT research runs. The two counterexamples are characterization tests of the recorded source revision. Reverse their expectations in a new receipt when the implementation is fixed; do not edit the archived observation.

Read g6_cloud_contract.validate_plan for method/scope, per-slot and additive caps; RequestGuard for per-request deadlines and unknown usage; g6_cloud_development.execute_batch, execute_ready_batch, wait_for_slot and ledger_cost for preflight order, clock, completion and accounting. The mocked inner supervisor does not exercise these scopes' actual authorization, live model billing, host watchdog or worker qualification. The G6 dependency gate permits review; the G7 gate must reject entry.
