# DEV-01 offline evidence check, 2026-12-05 (Asia/Shanghai)

From the repository root. The check reads sealed mechanical development inputs, not a formal pool. No launcher, prepare, authorize, preflight, or execution command is used. The snapshot stores the SHA-256 of the exact 42 sealed members read by the verifier, plus observed projections. The listed commands are read-only with respect to the prior receipts.

```sh
python3 scripts/check_route_acceptance.py --before G6
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261205_g6_dev01_five_arm_audit_v1/check.py
env PYTHONPATH=.:src:tests OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import runpy,sys,unittest; g=runpy.run_path("docs/verification/20261205_g6_dev01_five_arm_audit_v1/check.py")["guard"]; sys.addaudithook(g); unittest.main(module=None,verbosity=2)' tests.test_g6_development.G6ControlTests tests.test_g6_development_v2.MatchedTimingTests tests.test_g6_development_v2.PatternBaselineTests tests.test_g6_staged.FreezeBoundaryTests tests.test_g6_staged.PhaseMetricTests
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261205_g6_dev01_five_arm_audit_v1/check.py | diff - docs/verification/20261205_g6_dev01_five_arm_audit_v1/review.json
shasum -a 256 -c docs/verification/20261205_g6_dev01_five_arm_audit_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

The comparison and tests exited 0. G7 is expected to exit 2 because G6 is not PASS. All fixture commands read the disclosed inputs only. No new qualification plan was dispatched.
