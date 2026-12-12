# Offline commands

From repository root. No live runner. Python tests block network, subprocesses, protected pool and prospective private targets.

```sh
python3 scripts/check_route_acceptance.py --before G6
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from scripts.audit_g6_dev05_evaluator_handoff import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -q tests/test_g6_native_spend_path.py tests/test_g6_dev05_spend_fixture.py tests/test_g6_dev05_evaluator_handoff.py tests/test_g6_dev05_native_routing_v2.py tests/test_g6_development_v2.py::MatchedTimingTests tests/test_g6_development_v2.py::PatternBaselineTests
env -u RESPONSIVEGPT_TEST_EVIDENCE PYTHONPATH=.:src PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest; from scripts.audit_g6_dev05_evaluator_handoff import guard; sys.addaudithook(guard); sys.exit(pytest.main(sys.argv[1:]))' -p no:cacheprovider -q tests/test_g6_native_spend_path.py -k racing_native_roles_share_all_caps
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import json,sys,runpy; from scripts.audit_g6_dev05_evaluator_handoff import guard; sys.addaudithook(guard); from scripts import audit_g6_dev05_arm_bindings as r; exp=r.load(r.FOLDER+"review.json","13060409f1502ab4115028cf610cbb10bf04c803187a789bdaef899f8fb73394")["raw_inventory"]; raw=runpy.run_path(str(r.ROOT/r.FOLDER/"review.py"))["inventory"](r.FIXTURE); assert raw==exp; print(json.dumps(raw,sort_keys=True))'
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import sys,json; from scripts import audit_g6_dev05_arm_bindings as r; from scripts.audit_g6_dev05_evaluator_handoff import guard, sealed; sys.addaudithook(guard); src=r.native.source_hashes(); now=r.prepared.identity(src); before="6dba4c758900cb18bf1a1f400028499612b32d6b09c5dcf566883df3f9c210da"; sealed("docs/verification/20261206_g6_dev05_native_spend_path_v1/before-cloud-runtime.py.txt",before); src.pop("src/responsivegpt/application/g6_native_spend.py"); src["src/responsivegpt/application/g6_cloud_runtime.py"]=before; ref=json.loads((r.ROOT/"docs/verification/20261206_g6_dev05_native_routing_v2/carry-forward.json").read_bytes()); assert r.prepared.identity(src)==ref["current_source"]; print(json.dumps(dict(archived=ref["current_source"],current=now,changed_native_files=1,added_native_files=1)));'
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
shasum -a 256 -c docs/verification/20261206_g6_dev05_native_spend_path_v1/SHA256SUMS
```

The race command ran six additional times. G7 must refuse. The general check before requalification failed exactly the DEV-01 live runtime pin (gate-before-review.json); local regressions and the raw inventory support only its original historical engineering scope. No full-suite claim.
