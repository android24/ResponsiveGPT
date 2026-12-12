# Local replay (repository root)

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m scripts.check_g6_dev04_policy
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m pytest -q -p no:cacheprovider tests/test_g6_dev04_policy.py tests/test_g6_dev04_criteria.py tests/test_g6_qualified_report.py tests/test_g6_development_exposure_audit.py
shasum -a 256 -c docs/verification/20261205_g6_dev04_policy_lock_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

The design-only CLI takes no outcome/run input, verifies the annex and its development pins, and prints design-check.json. Expected: 38 tests and 7 subtests pass; the G7 check returns 2 (only G6 prerequisite). Archived prior-assessment.json preserves the original active receipt bytes; prior-registry-record.json preserves the previous record with its historical path references. No old or new run is authorized by this calculation.
