# Verification commands

From repository root (offline). The two process tests create new ephemeral keys and run IDs. Use a **fresh** basetemp for a rerun, not the original path.

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -q -p no:cacheprovider --tb=short --basetemp=/private/tmp/g6-prepare-id.vHxNA0HY/pytest tests/test_g6_dev05_identity_supervisor.py tests/test_g6_dev05_shared_identity.py tests/test_g6_dev05_launcher_handoff.py::test_ordinary_launcher_still_denies_registered_slot_before_files tests/test_g6_dev05_isolated_loop.py::test_verify_only_receipt_for_real_draw_cannot_release_loop
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_shared_identity_v1/replay.py
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_pilot_gate_v1/review.py | diff - docs/verification/20261206_g6_dev05_pilot_gate_v1/decision.json
shasum -a 256 -c docs/verification/20261206_g6_dev05_shared_identity_v1/SHA256SUMS
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_identity_supervisor_v1/replay.py
shasum -a 256 -c docs/verification/20261206_g6_dev05_identity_supervisor_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

```text
......................................................                   [100%]
54 passed in 13.35s
```

Only two of those 54 are new. Each was run with separate native supervisor, evaluator signer and enrollment operator processes; no SQLite, network, real target opening or role admission was needed. The allowlisted raw files in this package are from `/private/tmp/g6-prepare-id.vHxNA0HY/pytest/test_native_staging_{matched,wrong_run}_0`. Replay checks the historical evaluator signatures and marker bytes; it cannot re-issue the original detached credentials. Before-G7 denial (exit 2) is expected. Not a full test suite or a trial of the scientific hypothesis.
