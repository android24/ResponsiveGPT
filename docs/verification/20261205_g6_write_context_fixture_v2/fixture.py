"""Serial engineering controls on exposed fixtures only. No registration, retry or cloud path."""
import json
from pathlib import Path
import sys
import time

from scripts import run_g6_commit_permission as old, review_g6_write_context as wire
from scripts.g6_write_context_evidence import VERSION, VisibleWriteStudy, verify_link
from scripts.run_g6_sc1_registered_v2 import route, verify_inventory
from responsivegpt.domain.preference_state import content_hash

HERE=Path(__file__).resolve().parent
RAW=old.ROOT/"runs/g6_fixture_write_context_v2"
PARENT=HERE.parent/"20261205_g6_write_context_fixture_v1/SHA256SUMS"
PIN="2b6719b592ce85e979ddf7e58c23658e44f0aecbb56058f67b9aa8ce163fc0f7"
ORDER=[(c,a,r) for c in ("write","neutral") for a in ("allow","block") for r in ("limited","room")]
get, require=old.read,old.require


def inputs(case,regime):
    cfg, initial, target, sign=old.inputs("fixture",{"evaluator_cell":{"write":"c01","neutral":"c02"}[case]})
    uid,=cfg["users"]
    speed=cfg["initial_preferences"][uid][old.plan.SPEED]
    initial={**initial,"lead_speed_mps":speed+{"limited":-2,"room":2}[regime]}
    exp=get(old.plan.FROZEN/"exposure.json")
    require(old.plan.target_fingerprint(target[uid]) not in exp["reserved_targets"] and
            old.plan.environment_fingerprint("pulse",initial) not in exp["reserved_contexts"],"reserved fixture")
    return cfg,initial,target,sign


def execute(key):
    case,perm,regime=key
    path=RAW/"-".join(key)
    old.fresh(path)
    cfg,initial,goal,_=inputs(case,regime)
    with old.offline():
        study=VisibleWriteStudy(path,cfg,goal,permission=perm,evaluation_initial=initial)
        try:
            previous=study.session.committer
            result=study.run()
            require(result["technical_complete"] and result["source_frames"]==900,"incomplete execution")
            for writer in (previous,study.session.committer):
                try:
                    writer.commit(cfg["users"][0],{},now_s=180)
                except PermissionError:
                    continue
                raise RuntimeError("retained frozen writer")
            old.r4.save_receipts(study)
            old.exclusive_json(path/"cw1.json",dict(request=study.confirmation.request,
                               answer=study.confirmation.answer,frozen_denials=2))
        finally:
            study.close()


def review(key):
    case,perm,regime=key
    slot="-".join(key)
    path=RAW/slot
    cfg,initial,goal,_=inputs(case,regime)
    source=old.plan.audit.identity(old.plan.source_identity())
    report=old.reviewer.review(path,dict(slot=slot,permission=perm),cfg,initial,goal,source)
    owner=(report["run_id"],get(path/"run_identity.json")["identity_hash"])
    binding=get(path/"write-context-adapter.json")
    require(binding==dict(schema=VERSION,source_sha256=old.sha(old.ROOT/"scripts/g6_write_context_evidence.py"),
                          run_id=owner[0],identity_hash=owner[1],r4_method=old.r4.METHOD),"adapter binding")
    r4=get(path/"candidate-windows.json")
    sequence=wire.requests(path)
    tasks={}
    for row in wire.rows(path/"slow.sqlite","SELECT * FROM tasks WHERE kind='preference'"):
        task=wire.old.body(row)["payload"]
        tid=task["task_id"]
        verify_link(task,get(path/"private-window-links"/(tid+".json")),r4["inputs"],r4["qualifications"],owner)
        tasks[tid]=task
    require({p.stem for p in (path/"private-window-links").iterdir()}==set(tasks),"extra private links")
    sent=[]
    for ctx,_,request in sequence:
        if ctx=="preference":
            envelope=json.loads(request["messages"][1]["content"])
            task=tasks[envelope["task"]["task_id"]]
            require(envelope=={"input_sha256":content_hash(task),"task":task},"wire task was not the validated task")
            sent.append(task["task_id"])
    require(len(sent)==len(set(sent)) and set(sent)==set(tasks),"unaccounted fixture slow task")
    cap=get(path/"freeze-capsule.json")
    return dict(report=report,wire_count=len(sequence),wire_sha256=content_hash(sequence),private_links=len(tasks),
                capsule_sha256=content_hash([cap[k] for k in ("state","complete_feedback_history","production_private_memory","feedback_ids")]),
                history_sha256=content_hash(wire.observations(path,initial)),raw=old.inventory(path))


def confirm(key,here,previous):
    case,perm,regime=key
    other=(case,perm,"limited")
    if regime=="room":
        first=previous[other]
        a,b=(wire.requests(RAW/"-".join(k)) for k in (other,key))
        comparison=wire.compare_requests(a,b)
        require(comparison["status"]=="MATCH" and all(first[n]==here[n] for n in
                ("history_sha256","capsule_sha256","wire_sha256","wire_count")), "adaptation history or request mismatch")
        here["cross_context"]=comparison
    if perm=="block":
        allow=previous[case,"allow",regime]["report"]
        both={"allow":allow,"block":here["report"]}
        _,_,_,sign=inputs(case,regime)
        pair=old.reviewer.pair(both,sign)
        require(pair["exercise"]==("EXPECTED_SPEED_DIRECTION" if case=="write" else "NO_WRITE"), "fixture branch absent")
        here["permission_pair"]=pair


def main():
    route()
    require(old.sha(PARENT)==PIN,"parent seal changed")
    verify_inventory(PARENT)
    old.fresh(RAW)
    RAW.mkdir()
    states={"-".join(k):"NOT_STARTED" for k in ORDER}
    completed={}
    def save(status,**kw):
        old.atomic_json(RAW/"batch.json",dict(scope="NONREGISTERED_ENGINEERING_ONLY",status=status,
                        registered_dispatch=False,slots=states,**kw))
    for key in ORDER:
        name="-".join(key)
        states[name]="RUNNING"
        save("RUNNING")
        try:
            old.supervised([sys.executable,"-B",str(Path(__file__).resolve()),name],time.monotonic()+900,RAW/(name+".log"))
            report=review(key)
            confirm(key,report,completed)
            old.exclusive_json(RAW/(name+"-review.json"),report)
            completed[key]=report
        except BaseException as exc:
            states[name]="FAILED"
            save("STOPPED",error=str(exc))
            raise
        states[name]="VERIFIED"
        save("RUNNING")
        print(name,"verified",flush=True)
    save("ENGINEERING_VERIFIED")


if __name__=="__main__":
    if len(sys.argv)==1:
        main()
    else:
        slot,=sys.argv[1:]
        key=tuple(slot.split("-"))
        require(key in ORDER and get(RAW/"batch.json")["slots"][slot]=="RUNNING","unclaimed engineering slot")
        execute(key)
