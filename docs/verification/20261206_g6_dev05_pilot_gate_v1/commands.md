# Read-only gate review

Working directory: repository root. Freeze the then-current DEV-05 receipt as `before/DEV-05.json.txt` before updating the registry. The decision is an as-of review, not a new account check or release. The fixture matrix is reconstructed from sealed bytes (no native reruns). Public catalog lookup uses the draw's fingerprints only, not the private owner package.

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_pilot_gate_v1/review.py > docs/verification/20261206_g6_dev05_pilot_gate_v1/decision.json
shasum -a 256 -c docs/verification/20261206_g6_dev05_isolated_controls_v1/SHA256SUMS
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B scripts/report_g6_dev05_isolated_controls.py | diff - docs/verification/20261206_g6_dev05_isolated_controls_v1/matrix.json
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_prospective_admission_v1/review.py | diff - docs/verification/20261206_g6_dev05_prospective_admission_v1/decision.json
env PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -q -p no:cacheprovider tests/test_g6_dev05_launcher_handoff.py::test_ordinary_launcher_still_denies_registered_slot_before_files tests/test_g6_dev05_isolated_loop.py::test_verify_only_receipt_for_real_draw_cannot_release_loop tests/test_g6_dev05_isolated_comparison.py::test_reused_full_cannot_fill_another_slot
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_pilot_gate_v1/review.py | diff - docs/verification/20261206_g6_dev05_pilot_gate_v1/decision.json
shasum -a 256 -c docs/verification/20261206_g6_dev05_pilot_gate_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

Observed: full archived hash check PASS; both prior snapshots reproduced byte-for-byte. Ten native entry refusals before any config lookup, ten substitute-channel refusals for public research commitments. The disjoint plan key sets are a static assertion over the actual verifier functions, not a successful SDK probe. Six bounded regression cases passed, including foreign arm, run, missing terminal and wrong sealed digest. No credentials, accounts, private target bytes or live gateway examined. G6 dependency check passes; before G7 exits 2 because G6 is not PASS. Once sealed, compare stdout to decision.json; do not overwrite the snapshot.
