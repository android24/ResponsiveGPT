# Commands and outcomes (repository root)

## Read-only checks

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m scripts.audit_g6_development_exposure check
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m pytest -q -p no:cacheprovider tests/test_g6_dev05_first_draw.py tests/test_g6_dev05_pilot_design.py tests/test_g6_dev05_feasibility.py tests/test_g6_development_exposure_audit.py
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m scripts.prepare_g6_dev05_first_draw verify f1dd073389519407eb2e60c3fc41e00c10c3d92063822f1b637960a27c70f6a8
shasum -a 256 -c docs/verification/20261206_g6_dev05_first_draw_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

The legacy exposure check verifies its sealed baseline, **not** the cumulative set after preparation. Use this release's exposure-after.json for the two newly disclosed targets. Replaying the draw uses only local evaluator-owned material. Do not copy it to an agent or external service. G7 precheck is expected to return 2 because G6 is in progress.

## One-time actions already consumed (historical record only)

```text
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m scripts.prepare_g6_dev05_first_draw commit
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B -m scripts.prepare_g6_dev05_first_draw materialize f1dd073389519407eb2e60c3fc41e00c10c3d92063822f1b637960a27c70f6a8
```

Commit returned the hash above and draws=0. Materialization returned PREPARED_OFFLINE_ONLY. Both claim paths use exclusive creation. Never delete a marker, issue a new seed or rerun a mutation in order to reproduce this preparation. The native validate_plan call (validation only) rejected public-inputs.json and receipt.json with PermissionError: A versioned development-only draft is required.
