# Actual commands and evidence

```sh
python3 scripts/check_route_acceptance.py --before G6
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261205_g6_fixture_admission_v1/review.py
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from scripts.audit_g6_development_exposure import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -q -s tests/test_g6_dev05_ten_slot_readiness.py tests/test_g6_dev05_pilot_design.py tests/test_g6_dev05_first_draw.py tests/test_g6_dev05_feasibility.py tests/test_g6_qualified_report.py tests/test_g6_development_exposure_audit.py
python3 -B scripts/audit_g6_development_exposure.py check
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B scripts/report_g6_frozen_preference.py write-context | diff -q - docs/verification/20261205_g6_dev03_qualified_report_v2/eight-slot-report.json
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_deadlines_v1/recheck.py | diff -q - docs/verification/20261206_g6_dev05_deadlines_v1/carry-forward.json
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
shasum -a 256 -c docs/verification/20261206_g6_dev05_deadlines_v1/SHA256SUMS
```

Before edits the DEV-01 stdout SHA-256 matched the original report (13060409f1502ab4115028cf610cbb10bf04c803187a789bdaef899f8fb73394). After edits the original command explicitly rejected changed source. The historical DEV-03 verifier also rejects the changed supervisor digest. Neither validator was relaxed. recheck.py verifies the complete previous readiness manifest using the two archived original files, inspects the entire native source inventory and compares current report output with original observations. exposure-check.json, carry-forward.json and regression.log are observed output, not run authorizations.

After editing the supervisor and before registering the scoped re-review, the route checker rejected three live code pins (DEV-01/02/03). The supplemental review carries forward only the original mechanical fairness, group exposure and evaluator claims; it does not recertify any old run plan. The final G7 check must exit 2 because G6 has not passed. No formal-pool or live-provider integration tests were run.
