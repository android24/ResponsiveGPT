# Local design verification (repository root)

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m scripts.check_g6_dev05_pilot_design
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m pytest -q -p no:cacheprovider tests/test_g6_dev05_pilot_design.py tests/test_g6_dev05_feasibility.py tests/test_g6_dev04_policy.py tests/test_g6_dev04_criteria.py tests/test_g6_development_exposure_audit.py
node /Users/gongfujun/.codex/skills/answer-me-with-html/scripts/am.mjs render docs/verification/20261205_g6_dev05_pilot_design_v1/README.md --out docs/verification/20261205_g6_dev05_pilot_design_v1/overview.html --no-open
shasum -a 256 -c docs/verification/20261205_g6_dev05_pilot_design_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

Design-only CLI: no inputs, draws, run manifest or scheduler. It verifies pinned public/development records, calculates symbolic stop positions, and exercises only the existing native plan validation boundary. Design-check JSON is deterministic. The G7 gate must still exit 2 because G6 is not PASS.
