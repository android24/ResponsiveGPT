"""Bind the native plan, original terminal evidence and offline raw results."""
import hashlib
import json
from pathlib import Path
import subprocess

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
PLAN=ROOT/"docs/plans/20261129_g6_presend_integration_v1"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def members(folder,relative):
    return {str(p.relative_to(relative)):digest(p) for p in sorted(folder.rglob("*"))
            if p.is_file() and p.name not in (".DS_Store","manifest.json") and "__pycache__" not in p.parts
            and not p.name.endswith("-shm") and not (p.name.endswith("-wal") and p.stat().st_size==0)}


state=json.loads((PLAN/"offline-status.json").read_bytes())
plan=json.loads((PLAN/"development-plan.json").read_bytes())
assert not (PLAN/"authorization.json").exists()
assert state["status"]=="OFFLINE_QUALIFIED" and state["cloud_inference_calls"]==0 and len(state["results"])==5
assert all(digest(ROOT/k)==v for k,v in plan["source_sha256"].items())
assert state["plan_sha256"]==digest(PLAN/"development-plan.json")
for slot,row in zip(plan["slots"],state["results"],strict=True):
    assert row["arm"]==slot["arm"] and row["matched_frames"]==900 and row["frozen_checks"]==300
    for role in ("fast","slow"):
        proof=json.loads((PLAN/"runs"/slot["slot_id"]/("transport-"+role+".json")).read_bytes())
        assert proof["presend"]==plan["presend"] and proof["plan"]==state["plan_sha256"]
        assert proof["model_class"]=="PreSendCandidateModel" and proof["spend_guard"] and proof["sdk_retries"]==0
assert (HERE/"regression.log").read_text().strip().endswith("OK") and (HERE/"legacy-overlay.log").read_text().strip().endswith("OK")
inputs=["scripts/g6_presend_transport.py","scripts/qualify_g6_presend.py","tests/g6_presend_wire.py",
        "tests/test_g6_cloud_development.py","tests/test_g6_presend_plan.py","tests/test_g6_r4_unstarted.py",
        "docs/verification/20261129_g6_presend_v1/manifest.json","docs/plans/20261129_g6_presend_v1/transport-policy.json",
        "docs/plans/20261129_g6_r4_unit2_unstarted_v1/batch-status.json","docs/plans/20261129_g6_r4_unit2_dispatch_v1/batch-status.json",
        "docs/verification/20261129_g6_r4_unit2_reconcile_v1/manifest.json","docs/plans/20261028_execution/protocol-freeze.json"]
body=dict(scope="Native G6 pre-send offline integration only; zero independent research samples or paid calls.",
          base_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
          files=members(HERE,HERE),raw=members(PLAN,ROOT),inputs={k:digest(ROOT/k) for k in inputs},
          plan_sha256=state["plan_sha256"],result=state["status"],scientific_support="NOT_EVALUATED")
path=HERE/"manifest.json"
with path.open("x") as out:
    print(json.dumps(body,indent=2),file=out)
print(digest(path),len(body["files"]),len(body["raw"]))
