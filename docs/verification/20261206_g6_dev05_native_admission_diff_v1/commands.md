# Reproduction (from repository root)

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -m scripts.check_g6_dev05_native_admission
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -m scripts.check_g6_dev05_native_admission --execute
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from tests.g6_dev05_native_factory_fixture import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -q tests/test_g6_dev05_native_admission.py tests/test_g6_dev05_native_factory_fixture.py tests/test_g6_dev05_offline_binding.py::test_public_constructor_path_never_opens_hidden_targets
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys; from scripts.check_g6_dev05_native_admission import guard,native; sys.addaudithook(guard)
try: native.validate_plan(sys.argv[1])
except PermissionError as e:
    if str(e) != "A versioned development-only draft is required": raise
    print("PASS: diagnostic is not a native plan:", e)
else: raise SystemExit("FAIL: diagnostic was accepted")' docs/verification/20261206_g6_dev05_native_admission_diff_v1/admission-diff.json
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -m scripts.check_g6_dev05_native_admission | diff -u docs/verification/20261206_g6_dev05_native_admission_diff_v1/admission-diff.json -
shasum -a 256 -c docs/verification/20261206_g6_dev05_native_admission_diff_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

The diagnostic exits 2 and prints HOLD. The unsupported argument exits 1 and prints no report. Compare stdout with the retained JSON; diff should return 0. Final route integrity passes, but --before G7 must exit 2. Tests exercise only offline branch selection, public metadata and disclosed fixtures, not a native prospective run.
