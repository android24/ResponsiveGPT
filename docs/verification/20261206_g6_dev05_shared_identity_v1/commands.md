# Reproduction

From the repository root. Each input uses public commitments only; never hash, open or mount the private target package for this check. The synthetic batch plan and keys are temporary; the files below contain evaluator signatures only.

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -q -p no:cacheprovider --tb=short --basetemp=/private/tmp/g6-id-sealed.LkaGwjTf/pytest tests/test_g6_dev05_shared_identity.py tests/test_g6_dev05_launcher_handoff.py::test_ordinary_launcher_still_denies_registered_slot_before_files tests/test_g6_dev05_isolated_loop.py::test_verify_only_receipt_for_real_draw_cannot_release_loop tests/test_g6_dev05_isolated_comparison.py::test_reused_full_cannot_fill_another_slot tests/test_g6_dev05_matched_entry.py
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_shared_identity_v1/replay.py
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_pilot_gate_v1/review.py | diff - docs/verification/20261206_g6_dev05_pilot_gate_v1/decision.json
shasum -a 256 -c docs/verification/20261206_g6_dev05_pilot_gate_v1/SHA256SUMS
shasum -a 256 -c docs/verification/20261206_g6_dev05_shared_identity_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

Final test output:
```text
........................................................................ [ 94%]
....                                                                     [100%]
76 passed in 8.43s
```

For a separate rerun use a fresh empty pytest basetemp. Early intermediate passes are not additional tests. Signatures, process IDs and run IDs change on a fresh run. The saved public witnesses came from `/private/tmp/g6-id-sealed.LkaGwjTf/pytest/test_ten_native_identities_no_0/identity-witnesses.json`. The SHA-pinned replay verifies these historical evaluator signatures; the SDK references are verified in the test and not retained as executable credentials. Before-G7 is intentionally denied (exit 2); ordinary ten-slot refusal and the previous decision reproduce unchanged. No full suite, cloud integration or scientific evaluation was run.
