"""One-shot, network-disabled diagnostic. The command cannot resume or overwrite a cell."""
import hashlib
import json
from pathlib import Path
import socket
import sys
import traceback

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT/"src"))
from responsivegpt.application import g6_window_candidate as candidate
from responsivegpt.application.g6_staged import StagedDevelopmentRunner
from responsivegpt.infrastructure.atomic_io import atomic_json

P = ROOT/"docs/plans/20261202_g6_p1_contrasts_v1/protocol.json"
PIN = "37af66790d0a6790533794e58851647b6d2502f777db6d191a397f59dc8cb8e6"
RAW = ROOT/"runs/g6_diag_20261202_p1_contrasts_v1"


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def need(value,why):
    if not value:
        raise ValueError(why)


def protocol():
    need(sha(P)==PIN,"changed diagnostic protocol")
    p=read(P)
    parent=HERE.parent/"20261202_g6_pair_0002_feedback_audit_v1/manifest.json"
    need(sha(parent)==p["predecessor_seal"],"prior evidence")
    ref=ROOT/"docs/plans/20261201_g6_presend_real_pair_0002/development-plan.json"
    need(sha(ref)==p["source_reference_plan_sha256"],"method entry reference")
    for rel,h in read(ref)["source_sha256"].items():
        need(sha(ROOT/rel)==h,"source drift: "+rel)
    need(candidate.method_contract()["method_hash"]==p["method_hash"],"R4 identity")
    return p


def inputs(p,cell):
    user=p["user"]
    cfg=dict(inference_mode="offline_contract",max_frames=900,users=[user],programs=p["programs"],
             initial={**p["initial"],"lead_speed_mps":float(cell["adapt_lead_mps"])},
             initial_preferences={user:p["profile"]},fixture_bias=0.,feedback_program="P1",
             reasoning_mode="structured",update_rule="risk_conditioned",run_limits=p["budget_per_cell"])
    return cfg,{user:{**p["profile"],"progress_speed_mps":float(cell["target_speed_mps"])}}


def deny(*args,**kwargs):
    raise RuntimeError("external connection prohibited in offline diagnostic")


def execute():
    p=protocol()
    socket.socket.connect=socket.socket.connect_ex=socket.create_connection=deny
    RAW.mkdir(parents=True,exist_ok=False)
    batch=dict(protocol_sha256=PIN,status="RUNNING",cells={c["id"]:"NOT_STARTED" for c in p["cells"]})
    state=RAW/"batch.json"
    atomic_json(state,batch)
    for c in p["cells"]:
        key=c["id"]; folder=RAW/key
        batch["cells"][key]="STARTED";atomic_json(state,batch)
        cfg,target=inputs(p,c)
        run=None
        try:
            run=StagedDevelopmentRunner(folder,cfg,target,arm="full",evaluation_initial=p["evaluation_initial"])
            try:
                candidate.install(run)
                result=run.run()
                candidate.save_receipts(run)
                need(result["technical_complete"] and result["source_frames"]==900 and result["frozen_state_checks"]==300
                     and result["frozen_store_unchanged"] and not result["cost"]["unresolved_requests"]
                     and len(run.freeze_capsule["feedback_ids"])==8,"incomplete engineering evidence")
            finally:
                run.close()
        except BaseException:
            batch.update(status="STOPPED",failure=traceback.format_exc())
            batch["cells"][key]="FAILED";atomic_json(state,batch)
            raise
        batch["cells"][key]="COMPLETED";atomic_json(state,batch)
        print(key,result["source_frames"],"frames complete",flush=True)
    batch["status"]="COMPLETED";atomic_json(state,batch)


if __name__=="__main__":
    execute()
