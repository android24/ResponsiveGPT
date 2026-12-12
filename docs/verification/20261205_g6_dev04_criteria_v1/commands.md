# Reproduction (repository root, local development inputs only)

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m scripts.audit_g6_dev04_criteria
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m pytest -q -p no:cacheprovider tests/test_g6_dev04_criteria.py tests/test_g6_qualified_report.py tests/test_g6_development_exposure_audit.py
node /Users/gongfujun/.codex/skills/answer-me-with-html/scripts/am.mjs render docs/verification/20261205_g6_dev04_criteria_v1/README.md --out docs/verification/20261205_g6_dev04_criteria_v1/overview.html --no-open
shasum -a 256 -c docs/verification/20261205_g6_dev04_criteria_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

The audit prints deterministic JSON to stdout; compare with review.json. It verifies the five input pins and each of 15 trajectory/config pairs before reading rows. No simulation, sampling, model, training, or holdout access. Test result: 29 passed and 7 subtests passed. The G7 check must exit 2 because G6 is not PASS. The route checker is not a substantive scientific review.
