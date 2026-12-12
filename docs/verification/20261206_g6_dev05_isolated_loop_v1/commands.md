# Commands (from repository root)

Test coordinator blocks network and access to prospective target files. The two children enforce the local execution policy independently. The successful run and negative journals are from the following test invocation (55 passed, 32.70 s). A subsequent access-probe test was appended, then run separately (1 passed, 1.42 s); 56 distinct tests passed across both invocations. An earlier five-test integration pass was exploratory and is not added to the count.

```sh
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -q -p no:cacheprovider --tb=short --basetemp=/private/tmp/g6-frame-final.ybPUu15r/pytest tests/test_g6_dev05_isolated_loop.py tests/test_g6_dev05_research_evaluator.py tests/test_g6_dev05_matched_entry.py tests/test_g6_staged.py::FreezeBoundaryTests
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -q -p no:cacheprovider --tb=short tests/test_g6_dev05_isolated_loop.py::test_private_files_are_not_learner_inputs
```

The temporary test directory in the first command is provenance. For a fresh run use a new empty temporary directory. To audit the archived data without executing the native loop:

```sh
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_isolated_loop_v1/replay.py
shasum -a 256 -c docs/verification/20261206_g6_dev05_isolated_loop_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
python3 scripts/check_route_acceptance.py --before G7
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_research_evaluator_v1/replay.py
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B docs/verification/20261206_g6_dev05_prospective_admission_v1/review.py | diff - docs/verification/20261206_g6_dev05_prospective_admission_v1/decision.json
```

Expected: read-only replay PASS; legacy replay verifies ten substitute receipts; prospective review unchanged; route and G6 dependency checks PASS, before G7 deliberately exits 2. No research unit, public release, paid dispatch or G7 is implied.

Selected raw artifacts copied exclusively from test-generated output (no grants, model credentials or authorization files):

```sh
mkdir -p docs/verification/20261206_g6_dev05_isolated_loop_v1/before docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/full docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/evaluator docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/lost docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/deadline docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/wrong_run
cp docs/plans/20261028_execution/evidence/DEV-05.json docs/verification/20261206_g6_dev05_isolated_loop_v1/before/DEV-05.json.txt
cp /private/tmp/g6-frame-final.ybPUu15r/pytest/test_native_full_loop0/runs/dev05-offline-20261206-01__full/{summary.json,frame-endorsement.json,frame-workers.json,freeze-capsule.json,trajectory.jsonl.gz,research-evaluator-verified.json,study.json,preferences.sqlite} docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/full
cp /private/tmp/g6-frame-final.ybPUu15r/pytest/test_native_full_loop0/isolated-status.json docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/full
cp /private/tmp/g6-frame-final.ybPUu15r/pytest/test_native_full_loop0/evaluator-private/0e7bec3c6d38488fbc7e0fcd893ffe96/{frozen.json,scores.sqlite} docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/evaluator
cp /private/tmp/g6-frame-final.ybPUu15r/pytest/test_first_stop_preserves_pref0/isolated-status.json /private/tmp/g6-frame-final.ybPUu15r/pytest/test_first_stop_preserves_pref0/runs/*/frame-workers.json docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/lost
gzip -c /private/tmp/g6-frame-final.ybPUu15r/pytest/test_first_stop_preserves_pref0/runs/*/execution.sqlite > docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/lost/execution.sqlite.gz
cp /private/tmp/g6-frame-final.ybPUu15r/pytest/test_first_stop_preserves_pref0/runs/*/loop-error.json docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/lost
cp /private/tmp/g6-frame-final.ybPUu15r/pytest/test_first_stop_preserves_pref1/isolated-status.json /private/tmp/g6-frame-final.ybPUu15r/pytest/test_first_stop_preserves_pref1/runs/*/frame-workers.json docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/deadline
gzip -c /private/tmp/g6-frame-final.ybPUu15r/pytest/test_first_stop_preserves_pref1/runs/*/execution.sqlite > docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/deadline/execution.sqlite.gz
cp /private/tmp/g6-frame-final.ybPUu15r/pytest/test_first_stop_preserves_pref2/isolated-status.json /private/tmp/g6-frame-final.ybPUu15r/pytest/test_first_stop_preserves_pref2/runs/*/frame-workers.json docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/wrong_run
gzip -c /private/tmp/g6-frame-final.ybPUu15r/pytest/test_first_stop_preserves_pref2/runs/*/execution.sqlite > docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/wrong_run/execution.sqlite.gz
cp /private/tmp/g6-frame-final.ybPUu15r/pytest/test_first_stop_preserves_pref2/runs/*/loop-error.json docs/verification/20261206_g6_dev05_isolated_loop_v1/raw/wrong_run
```
