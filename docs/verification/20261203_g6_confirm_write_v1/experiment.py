"""Prepare code identity, then run eight one-shot development fixtures, offline only."""
import argparse
import hashlib
import json
from pathlib import Path
import socket
import sys
import traceback

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/"src"))
from responsivegpt.application import g6_window_candidate as r4
from responsivegpt.application.g6_staged import StagedDevelopmentRunner
from responsivegpt.domain.preference_state import PARAMETERS
from responsivegpt.infrastructure.atomic_io import atomic_json
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator
from write_gate import Confirmation, bind

PLAN=ROOT/"docs/plans/20261203_g6_confirm_write_v1/protocol.json"
PIN="8ca970d8b3cdc518bba9ca6a452f1091278dce82dd52e47cfa0be5248c6fdb79"
IDENTITY=PLAN.with_name("experiment-identity.json")
RAW=ROOT/"runs/g6_diag_20261203_confirm_write_v1"


def need(ok,msg):
    if not ok: raise ValueError(msg)


def read(p): return json.loads(p.read_bytes())


def sha(p):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()


def create(p,value):
    with p.open("x") as f: print(json.dumps(value,indent=2,allow_nan=False),file=f)


def identity():
    need(sha(PLAN)==PIN,"diagnostic protocol changed")
    p=read(PLAN);parent=HERE.parent/"20261202_g6_p1_contrasts_v1/manifest.json"
    need(sha(parent)==p["parent"] and r4.method_contract()["method_hash"]==p["method"],"parent/method changed")
    old=ROOT/"docs/plans/20261201_g6_presend_real_pair_0002/development-plan.json"
    need(sha(old)=="c4d9e947a8d5683b1cee8f420c3fd54e88517c3e592db4e9cb0288221129f705","source identity")
    for rel,h in read(old)["source_sha256"].items(): need(sha(ROOT/rel)==h,"execution source drift: "+rel)
    return dict(protocol_sha256=PIN,parent_sha256=p["parent"],r4=p["method"],source_reference=sha(old),
                files={n:sha(HERE/n) for n in ("write_gate.py","experiment.py")})


def inputs(p,cell):
    s=p["common"];u=s["user"]
    prof={k:s[k] for k in PARAMETERS}
    initial={k:s[k] for k in ("ego_speed_mps","gap_m","previous_accel_mps2")}
    cfg=dict(inference_mode="offline_contract",max_frames=900,users=[u],programs=p["programs"],
             initial=dict(initial,lead_speed_mps=cell["lead"]),initial_preferences={u:prof},fixture_bias=0.,
             feedback_program="P1",reasoning_mode="structured",update_rule="risk_conditioned",
             run_limits=dict(max_attempts=p["max_attempts"],max_tokens=p["max_tokens"],stop_on_unresolved=True))
    return cfg,{u:dict(prof,progress_speed_mps=cell["target"])},dict(initial,lead_speed_mps=s["eval_lead_speed_mps"])


def wire_responder(run,gate,respond):
    ordinary=run.evaluator.feedback
    def feedback(**kw):
        start=int(kw["decision_id"].rsplit(":",1)[1]);snapshot=kw["source_snapshot"]
        if not gate.due(start,snapshot): return ordinary(**kw)
        kw["query_index"]=sorted(PARAMETERS).index(gate.request["dimension"])
        event=respond(**kw)
        gate.attest(start,snapshot,event)
        return event
    run.evaluator.feedback=feedback


def execute():
    need(identity()==read(IDENTITY),"unfrozen candidate code")
    p=read(PLAN)
    def deny(*args,**kwargs): raise RuntimeError("network disabled")
    socket.socket.connect=socket.socket.connect_ex=socket.create_connection=deny
    RAW.mkdir(parents=True,exist_ok=False)
    state=RAW/"batch.json"
    jobs=[(c,a,c["name"]+"__"+a) for c in p["cases"] for a in p["arms"]]
    batch=dict(identity_sha256=sha(IDENTITY),status="RUNNING",jobs={k:"NOT_STARTED" for _,_,k in jobs})
    atomic_json(state,batch)
    for c,arm,key in jobs:
        batch["jobs"][key]="STARTED";atomic_json(state,batch)
        try:
            cfg,targets,initial=inputs(p,c)
            folder=RAW/key
            run=StagedDevelopmentRunner(folder,cfg,targets,arm="full",evaluation_initial=initial)
            try:
                r4.install(run)
                gate=Confirmation(run.owned.run_id)
                if arm=="cw1":
                    bind(run.session.committer,gate)
                    wire_responder(run,gate,ControlledEvaluator(targets,program="P2").feedback)
                    run.session.reactive.cache_namespace["clarification_study"]=sha(IDENTITY)
                result=run.run()
                r4.save_receipts(run)
                create(folder/"write-policy.json",dict(arm=arm,run_id=run.owned.run_id,identity_sha256=sha(IDENTITY),
                                                       request=gate.request,answer=gate.answer))
                need(result["technical_complete"] and result["source_frames"]==900 and result["frozen_state_checks"]==300
                     and result["frozen_store_unchanged"] and len(run.freeze_capsule["feedback_ids"])==8
                     and not result["cost"]["unresolved_requests"],"engineering gate")
            finally:
                run.close()
        except BaseException:
            batch.update(status="STOPPED",failure=traceback.format_exc());batch["jobs"][key]="FAILED"
            atomic_json(state,batch);raise
        batch["jobs"][key]="COMPLETED";atomic_json(state,batch);print(key,"completed",flush=True)
    batch["status"]="COMPLETED";atomic_json(state,batch)


if __name__=="__main__":
    cli=argparse.ArgumentParser();cli.add_argument("action",choices=("prepare","execute"))
    if cli.parse_args().action=="prepare":
        need(not RAW.exists(),"cannot freeze code after launch");create(IDENTITY,identity())
        print(sha(IDENTITY))
    else: execute()
