# Offline reproduction

From repository root. The final test command used a **fresh** temp directory; replace the basetemp on a rerun. No live credentials, network or private draw inputs.

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -q -p no:cacheprovider --tb=short --basetemp=/private/tmp/g6-joint-ports.qtfCr7RS/pytest tests/test_g6_dev05_disconnected_ports.py tests/test_g6_dev05_identity_supervisor.py tests/test_g6_dev05_shared_identity.py tests/test_g6_dev05_launcher_handoff.py::test_ordinary_launcher_still_denies_registered_slot_before_files tests/test_g6_dev05_isolated_loop.py::test_verify_only_receipt_for_real_draw_cannot_release_loop
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_identity_supervisor_v1/replay.py
shasum -a 256 -c docs/verification/20261206_g6_dev05_identity_supervisor_v1/SHA256SUMS
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_pilot_gate_v1/review.py | diff - docs/verification/20261206_g6_dev05_pilot_gate_v1/decision.json
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_disconnected_ports_v1/replay.py
shasum -a 256 -c docs/verification/20261206_g6_dev05_disconnected_ports_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

Final: `70 passed in 21.63s`. Earlier intermediate validation, before the live-lock probe and returned-value checks, passed 67; not additional coverage. G7 refusal (exit 2) is expected. No full suite was run.

Allowlisted records: native marker and detached **identity-only** public evaluator witness from `test_three_ports_one_real_lock0`; its final port result; seven permission stops and two partial-path stops from the final pytest basetemp. The four native precondition refusals intentionally create no port result. No authority key material for signing, role permits or reusable paid authorization retained. Replay checks the public witness and the observed results, not a fresh issuance of the test permits.
