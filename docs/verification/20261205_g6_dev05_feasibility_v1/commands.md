# Reproduction (repository root; local, no dispatch)

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m scripts.check_g6_dev05_feasibility
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m pytest -q -p no:cacheprovider tests/test_g6_dev05_feasibility.py tests/test_g6_dev04_policy.py tests/test_g6_dev04_criteria.py tests/test_g6_mainline_calibration.py tests/test_g6_r4_unit_budget.py
shasum -a 256 -c docs/verification/20261205_g6_dev05_feasibility_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

The audit prints feasibility.json, reads only explicit SHA-256-pinned development inputs, and blocks sockets, subprocesses and protected paths. Targeted regression: 37 passed and 11 subtests passed. No scientific claims evaluated. The G7 precheck must exit 2 because G6 is still in progress.
