# Offline verification

```sh
python3 scripts/check_route_acceptance.py --before G6
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from scripts.audit_g6_dev05_evaluator_handoff import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -q --basetemp=/private/tmp/dev05-handoff.Q9aOrq6H/pytest tests/test_g6_dev05_launcher_handoff.py tests/test_g6_dev05_owner_setup.py tests/test_g6_detached_spend_receipt.py tests/test_g6_native_spend_path.py tests/test_g6_dev05_spend_fixture.py tests/test_g6_dev05_evaluator_handoff.py tests/test_g6_dev05_native_routing_v2.py tests/test_g6_development_v2.py::MatchedTimingTests tests/test_g6_development_v2.py::PatternBaselineTests
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import json,sys,runpy; from scripts.audit_g6_dev05_evaluator_handoff import guard; sys.addaudithook(guard); from scripts import audit_g6_dev05_arm_bindings as r; from responsivegpt.application.g6_cloud_runner import public_study; raw=runpy.run_path(str(r.ROOT/r.FOLDER/"review.py"))["inventory"](r.FIXTURE); assert raw==r.load(r.FOLDER+"review.json","13060409f1502ab4115028cf610cbb10bf04c803187a789bdaef899f8fb73394")["raw_inventory"]; plan=r.load(r.FIXTURE/"development-plan.json","16f990abbfb5917c49aff85ae7fc6ad097a629e245597d01fa6d3a2d492a6f68"); slots=plan["slots"]; assert len(slots)==5 and all(public_study(json.loads((r.FIXTURE/"runs"/s["slot_id"]/"config.json").read_bytes()),s)==json.loads((r.FIXTURE/"runs"/s["slot_id"]/"study.json").read_bytes()) for s in slots); print(json.dumps(dict(inventory=raw,identical_studies=len(slots))))'
env PYTHONPATH=.:src /opt/anaconda3/bin/python -B scripts/run_g6_cloud_development.py check-dev05-handoff --help
shasum -a 256 -c docs/verification/20261206_g6_dev05_launcher_handoff_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

Final test command shown as executed. On reproduction use a fresh pytest base directory. Raw status snapshots are copied unchanged from that invocation; they contain no signing keys. Gate before G7 is expected to exit 2.
