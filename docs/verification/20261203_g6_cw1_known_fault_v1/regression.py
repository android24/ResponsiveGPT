"""One new CW1 job with sealed historical inputs. No mode can launch R4 or resume."""
import argparse
from pathlib import Path
import socket
import sys
import traceback

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / "20261202_g6_p1_contrasts_v1"
CW = HERE.parent / "20261203_g6_confirm_write_v1"
OLD = ROOT / "runs/g6_diag_20261202_p1_contrasts_v1/env_slow_lead"
RAW = ROOT / "runs/g6_diag_20261203_cw1_known_fault_v1"
NEW = RAW / "env_slow_lead__cw1"
PLAN = ROOT / "docs/plans/20261203_g6_cw1_known_fault_v1/protocol.json"
PIN = "3f7279381ba8bdd511a479b6cda753a0ea5628edec8bdc09ce660f0458984d47"
ID = PLAN.with_name("regression-identity.json")
sys.path.insert(0, str(CW))
import experiment as cw
from experiment import atomic_json, create, need, read, sha


def validate_sources():
    need(sha(PLAN)==PIN, "regression protocol changed")
    plan=read(PLAN)
    for folder,key in ((BASE,"historical_bundle"), (CW,"candidate_bundle")):
        path=folder/"manifest.json"
        need(sha(path)==plan[key], "upstream seal changed")
        m=read(path)
        for base,entries in ((folder,m["files"]), (ROOT,m["raw"]), (ROOT,m.get("inputs",{}))):
            for rel,digest in entries.items():
                need(sha(base/rel)==digest, "upstream file changed: "+rel)
    need(sha(cw.IDENTITY)==plan["candidate_identity"] and cw.identity()==read(cw.IDENTITY),
         "sealed candidate mismatch")
    base=read(BASE/"contrast-review.json")["cells"][plan["historical_cell"]]
    need(read(OLD/"summary.json")["run_id"]==base["run_id"]==plan["historical_run_id"] and
         base["final"]["following_margin_s"]==2.1, "wrong historical fault")
    return dict(protocol_sha256=PIN,launcher_sha256=sha(Path(__file__)),candidate=plan["candidate_identity"],
                baseline=base["run_id"],input_sha256={name:sha(OLD/name) for name in
                    ("config.json","study.json","evaluation/targets.json")})


def historical_inputs():
    return (read(OLD/"config.json"),read(OLD/"evaluation/targets.json")["targets"],
            read(OLD/"study.json")["evaluation_initial"])


def matched_inputs():
    cfg,targets,initial=historical_inputs()
    user,=cfg["users"]
    p=dict(common=dict(cfg["initial_preferences"][user],user=user,**cfg["initial"],
                       eval_lead_speed_mps=initial["lead_speed_mps"]),programs=cfg["programs"],
           max_tokens=cfg["run_limits"]["max_tokens"],max_attempts=cfg["run_limits"]["max_attempts"],
           method=read(cw.PLAN)["method"])
    cell=dict(name="env_slow_lead",lead=cfg["initial"]["lead_speed_mps"],target=targets[user]["progress_speed_mps"])
    config,goal,evaluation=cw.inputs(p,cell)
    from responsivegpt.application.execution_config import execution_config
    need(execution_config(**config)==cfg and goal==targets and evaluation==initial, "input mismatch")
    return p,cell,config,goal,evaluation


def execute():
    need(validate_sources()==read(ID),"regression identity")
    _,_,cfg,targets,initial=matched_inputs()
    def deny(*a,**kw): raise RuntimeError("no external connections permitted")
    socket.socket.connect=socket.socket.connect_ex=socket.create_connection=deny
    RAW.mkdir(parents=True,exist_ok=False)
    state=dict(status="STARTED",identity_sha256=sha(ID),only_job=NEW.name)
    atomic_json(RAW/"batch.json",state)
    try:
        run=cw.StagedDevelopmentRunner(NEW,cfg,targets,arm="full",evaluation_initial=initial)
        try:
            cw.r4.install(run)
            gate=cw.Confirmation(run.owned.run_id)
            cw.bind(run.session.committer,gate)
            cw.wire_responder(run,gate,cw.ControlledEvaluator(targets,program="P2").feedback)
            run.session.reactive.cache_namespace["clarification_study"]=sha(cw.IDENTITY)
            result=run.run()
            cw.r4.save_receipts(run)
            create(NEW/"write-policy.json",dict(arm="cw1",run_id=run.owned.run_id,identity_sha256=sha(cw.IDENTITY),
                                                 request=gate.request,answer=gate.answer))
            need(result["technical_complete"] and result["source_frames"]==900 and result["frozen_state_checks"]==300
                 and result["frozen_store_unchanged"] and not result["cost"]["unresolved_requests"],"incomplete job")
        finally:
            run.close()
    except BaseException:
        atomic_json(RAW/"batch.json",dict(state,status="STOPPED",failure=traceback.format_exc()))
        raise
    atomic_json(RAW/"batch.json",dict(state,status="COMPLETED"))
    print(NEW.name,result["source_frames"],"frames complete")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=("prepare","execute"))
    if parser.parse_args().action=="prepare":
        need(not RAW.exists(),"already launched")
        matched_inputs();create(ID,validate_sources())
        print(sha(ID))
    else: execute()
