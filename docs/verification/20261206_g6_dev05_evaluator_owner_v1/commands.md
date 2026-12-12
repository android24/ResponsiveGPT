# Commands (repository root)

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -s -q -p no:logging -p no:faulthandler -p no:cacheprovider tests/test_g6_dev05_evaluator_owner.py tests/test_g6_dev05_matched_entry.py tests/test_g6_dev05_native_routing_v2.py tests/test_g6_development_v2.py::MatchedTimingTests tests/test_g6_development_v2.py::PatternBaselineTests tests/test_g6_dev05_evaluator_handoff.py tests/test_g6_qualified_report.py tests/test_g6_staged.py::PhaseMetricTests --tb=short
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import json,sys,runpy; from scripts.audit_g6_dev05_evaluator_handoff import guard; sys.addaudithook(guard); from scripts import audit_g6_dev05_arm_bindings as r; from responsivegpt.application.g6_cloud_runner import public_study; raw=runpy.run_path(str(r.ROOT/r.FOLDER/"review.py"))["inventory"](r.FIXTURE); assert raw==r.load(r.FOLDER+"review.json","13060409f1502ab4115028cf610cbb10bf04c803187a789bdaef899f8fb73394")["raw_inventory"]; plan=r.load(r.FIXTURE/"development-plan.json","16f990abbfb5917c49aff85ae7fc6ad097a629e245597d01fa6d3a2d492a6f68"); slots=plan["slots"]; assert len(slots)==5 and all(public_study(json.loads((r.FIXTURE/"runs"/s["slot_id"]/"config.json").read_bytes()),s)==json.loads((r.FIXTURE/"runs"/s["slot_id"]/"study.json").read_bytes()) for s in slots); print(json.dumps(dict(inventory=raw,identical_studies=len(slots))))'
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import json,sys;from pathlib import Path;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);from scripts.g6_dev05_evaluator_owner import message,owner; a=json.loads(Path("docs/verification/20261206_g6_dev05_evaluator_owner_v1/receipts.json").read_bytes()); rows=a["rows"]; assert len(rows)==10==len({r["run"] for r in rows}); h=bytes.fromhex; [(owner.check_signature(h(a["authority_key"]),h(a["delegation_message"]),h(e["delegation_signature"])),owner.check_signature(h(e["evaluator_key"]),message(e["body"]),h(e["signature"]))) for e in (r["receipt"] for r in rows)];print("10 stored evaluator signatures and delegations verified")'
shasum -a 256 -c docs/verification/20261206_g6_dev05_evaluator_owner_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

G7 is expected to refuse. Interrupted scope expansion (two protected-pool setup errors):

```sh
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 /opt/anaconda3/bin/python -B -c 'import sys,pytest;from scripts.audit_g6_dev05_evaluator_handoff import guard;sys.addaudithook(guard);sys.exit(pytest.main(sys.argv[1:]))' -s -q -p no:logging -p no:faulthandler -p no:cacheprovider tests/test_g6_dev05_evaluator_owner.py tests/test_g6_dev05_matched_entry.py tests/test_g6_dev05_native_routing_v2.py tests/test_g6_development_v2.py::MatchedTimingTests tests/test_g6_development_v2.py::PatternBaselineTests tests/test_g6_dev05_evaluator_handoff.py tests/test_g6_window_candidate.py tests/test_g6_qualified_report.py tests/test_g6_staged.py::PhaseMetricTests --tb=short
```
