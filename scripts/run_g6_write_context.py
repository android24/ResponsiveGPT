"""One-shot supervised write-context batch. Check/fixture/seal never admit registered work."""
import argparse
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import time

from scripts import prepare_g6_write_context as plan, review_g6_write_context_launch as review
from scripts import run_g6_commit_permission as old
from scripts.g6_write_context_evidence import VisibleWriteStudy

ROOT=plan.ROOT
DESIGN="8149f355d5b1b3c2e07c316d4f8e93e9696047b4813477f98fac6b4a31918f04"
PROBE=ROOT/"artifacts/launcher-qa/write-context-v1"
REGISTERED=ROOT/plan.BATCH
PACKAGE=ROOT/"docs/plans/20261205_g6_write_context_launch_v1"
EVIDENCE=ROOT/"docs/verification/20261205_g6_write_context_launch_v1"
RELEASE=PACKAGE/"release.json"
SCRIPT=Path(__file__).resolve()
read,require,sha=old.read,old.require,old.sha
spec=importlib.util.spec_from_file_location("context_contract",ROOT/plan.DESIGN/"design_check.py")
contract=importlib.util.module_from_spec(spec)
spec.loader.exec_module(contract)


def manifest():
    plan.audit.check_member(plan.FROZEN,"manifest.json",DESIGN)
    m=read(plan.FROZEN/"manifest.json")
    for base, hashes in ((ROOT,m["source_sha256"]),(plan.FROZEN,m["input_file_sha256"])):
        for name,h in hashes.items():
            plan.audit.check_member(base,name,h)
    require(plan.audit.identity(plan.p.source_identity())==m["source_tree_sha256"],"source drift")
    return m


def preflight():
    subprocess.run([sys.executable,"-B","scripts/prepare_g6_write_context.py","check-live","--sha256",DESIGN],
                   cwd=ROOT,check=True)
    return manifest()


def code():
    return {str(p.relative_to(ROOT)):sha(p) for p in (SCRIPT,Path(review.__file__).resolve(),
            ROOT/"scripts/run_g6_commit_permission.py")}


def root_for(scope):
    require(scope in ("registered","fixture"),"unknown scope")
    return REGISTERED if scope=="registered" else PROBE


def approval(h,statement):
    require(statement==f"批准按清单 {DESIGN[:8]} 和运行包 {h[:8]} 顺序执行 8 个 G6 离线开发槽位",
            "explicit release-specific authorization required")


def inputs(scope,e):
    if scope=="registered":
        cfg,initial,goal=(read(plan.FROZEN/e[k]) for k in ("config_file","evaluation_initial_file","evaluator_file"))
        uid,=cfg["users"]
        require(plan.p.target_fingerprint(goal[uid])==e["target_fingerprint"] and
                plan.p.environment_fingerprint("pulse",initial)==e["evaluation_context"],"wrong slot inputs")
    else:
        require(scope=="fixture","unknown scope")
        case={"low":"write","high":"neutral"}[e["evaluator_cell"]]
        rel=Path("runs/g6_fixture_write_context_v2")/("-".join((case,e["permission"],e["regime"])))
        pinned=read(plan.FROZEN/"exposure.json")["snapshot"]["write_context_fixtures"][str(rel)]
        require(plan.physical_inputs(ROOT,rel,pinned["input_sha256"])==pinned,"unexposed fixture inputs")
        cfg=read(ROOT/rel/"config.json")
        initial=read(ROOT/rel/"study.json")["evaluation_initial"]
        goal=read(ROOT/rel/"evaluation/targets.json")["targets"]
    require(cfg["inference_mode"]=="offline_contract" and cfg["fixture_bias"]==0 and "cloud_binding" not in cfg,
            "offline contract only")
    return cfg,initial,goal


def tags(start,e):
    return {**{k:start[k] for k in ("scope","design","release")},**{k:e[k] for k in
            ("slot","evaluator_cell","permission","regime")}}


def bound_prior(root,state,start,e):
    s=e["slot"]
    record=state["slots"][s]
    require(record["status"]=="VERIFIED","counterpart not verified")
    plan.audit.check_member(root,s+"-review.json",record["review_sha256"])
    r=read(root/(s+"-review.json"))
    require(all(r[k]==v for k,v in tags(start,e).items()) and record["run_id"]==r["report"]["run_id"] and
            r["raw"]==old.inventory(root/s),"previous slot drift")
    return r


def worker(scope,slot,h):
    root=root_for(scope)
    m=manifest()
    start=read(plan.audit.member(root,"start.json"))
    require(start["scope"]==scope and start["release"]==h and start["design"]==DESIGN and
            start["supervisor_pid"]==os.getppid() and start["code"]==code(),"unbound worker")
    if scope=="registered":
        release_check(h)
        approval(h,start["statement"])
    else:
        require(h=="FIXTURE" and start["statement"] is None,"invalid fixture claim")
    entries=m["slots"]
    i=[e["slot"] for e in entries].index(slot)
    state=read(plan.audit.member(root,"batch.json"))
    require(state["status"]=="RUNNING" and all(state["slots"][e["slot"]]["status"]==
            ("VERIFIED" if j<i else "EXECUTING" if j==i else "NOT_STARTED") for j,e in enumerate(entries)),
            "stopped or out-of-order slot")
    e,path=entries[i],root/slot
    cfg,initial,goal=inputs(scope,e)
    old.fresh(path)
    with old.offline():
        study=VisibleWriteStudy(path,cfg,goal,permission=e["permission"],evaluation_initial=initial)
        try:
            previous=study.session.committer
            result=study.run()
            require(result["technical_complete"] and result["source_frames"]==900,"incomplete: "+result["status"])
            for writer in (previous,study.session.committer):
                try:
                    writer.commit(cfg["users"][0],{},now_s=180)
                except PermissionError:
                    continue
                raise ValueError("retained frozen writer")
            old.r4.save_receipts(study)
            old.exclusive_json(path/"cw1.json",dict(request=study.confirmation.request,
                               answer=study.confirmation.answer,frozen_denials=2))
        finally:
            study.close()
    r=review.review(path,e,cfg,initial,goal,m["source_tree_sha256"])
    r.update(tags(start,e),raw=old.inventory(path),comparisons={})
    for kind,p in review.partners(e,entries[:i]).items():
        prev=bound_prior(root,state,start,p)
        sign={"low":-1,"high":1}[e["evaluator_cell"]]
        r["comparisons"][kind]=review.comparison(kind,root,prev,r,sign)
    old.exclusive_json(root/(slot+"-review.json"),r)


def serial(root,entries,start,invoke,*,slot_seconds,batch_seconds):
    stop=time.monotonic()+batch_seconds
    old.fresh(root)
    root.mkdir(parents=True,exist_ok=False)
    old.exclusive_json(root/"start.json",start)
    state=dict(status="RUNNING",slots={e["slot"]:dict(status="NOT_STARTED") for e in entries})
    cells={key:None for key in contract.CELLS}
    def persist():
        state["cells"]={":".join(k):v for k,v in cells.items()}
        state["summary"]=contract.describe(cells)
        old.atomic_json(root/"batch.json",state)
    persist()
    current=None
    try:
        seen=set()
        for i,e in enumerate(entries):
            s=e["slot"]; current=state["slots"][s]
            deadline=min(stop,time.monotonic()+slot_seconds)
            require(time.monotonic()<deadline,"batch time exhausted")
            current.update(status="EXECUTING");persist()
            invoke(s,deadline)
            p=plan.audit.member(root,s+"-review.json")
            r=read(p)
            rid=r["report"]["run_id"]
            expected=review.partners(e,entries[:i])
            require(all(r[k]==v for k,v in tags(start,e).items()) and rid not in seen and
                    r["report"]["slot"]==s and r["report"]["permission"]==e["permission"] and
                    r["raw"]==old.inventory(root/s) and
                    {k:v["partner"] for k,v in r["comparisons"].items()}=={k:v["slot"] for k,v in expected.items()},
                    "foreign evidence or missing comparison")
            require(time.monotonic()<deadline,"slot review exceeded wall budget")
            if "permission" in expected:
                cells[e["evaluator_cell"],e["regime"]]=r["comparisons"]["permission"]["pair"]
            current.update(status="VERIFIED",run_id=rid,review_sha256=sha(p))
            seen.add(rid);persist()
        require(all(v is not None for v in cells.values()) and time.monotonic()<stop,"incomplete or late batch")
        state["status"]="COMPLETED";persist()
        return state
    except BaseException as exc:
        if current is not None and current["status"]!="VERIFIED":
            current.update(status="FAILED",partial=old.reviewer.partial(root/s))
        state.update(status="STOPPED",error=f"{type(exc).__name__}: {exc}")
        persist()
        raise


def run(scope,h,statement=None):
    root=root_for(scope)
    if scope=="registered":
        release_check(h)
        approval(h,statement)
    else:
        require(h=="FIXTURE" and statement is None,"invalid fixture request")
    m=preflight()
    start=dict(scope=scope,release=h,design=DESIGN,statement=statement,supervisor_pid=os.getpid(),code=code())
    def invoke(s,deadline):
        old.supervised([sys.executable,"-B",str(SCRIPT),"_worker",scope,s,h],deadline,root/(s+".log"))
    return serial(root,m["slots"],start,invoke,slot_seconds=m["budget"]["per_slot"]["wall_seconds"],
                  batch_seconds=m["budget"]["batch"]["wall_seconds"])


def qualification(m):
    start,batch=(read(plan.audit.member(PROBE,k)) for k in ("start.json","batch.json"))
    require(start["scope"]=="fixture" and start["release"]=="FIXTURE" and start["statement"] is None and
            start["design"]==DESIGN and start["code"]==code() and batch["status"]=="COMPLETED","unqualified fixture")
    paths=[PROBE/"start.json",PROBE/"batch.json",EVIDENCE/"checks.json",ROOT/"tests/test_g6_write_context_launch.py"]
    for e in m["slots"]:
        bound_prior(PROBE,batch,start,e)
        paths.append(PROBE/(e["slot"]+"-review.json"))
    require(all(batch["cells"]["high:"+c]["exercise"]=="NO_WRITE" and
                batch["cells"]["low:"+c]["exercise"]=="EXPECTED_SPEED_DIRECTION" for c in ("limited","room"))
            and batch["summary"]["observed"]==4,"fixture coverage incomplete")
    require(read(EVIDENCE/"checks.json")["passed"] is True,"checks missing")
    return {str(p.relative_to(ROOT)):sha(p) for p in paths}


def seal():
    m=preflight()
    refs=qualification(m)
    PACKAGE.mkdir(exist_ok=True)
    old.exclusive_json(RELEASE,dict(status="ADMITTED_NOT_AUTHORIZED",design=DESIGN,root=str(REGISTERED),
                       members=code(),budget=m["budget"],qualification=refs))
    RELEASE.chmod(0o444)
    print("ADMITTED_NOT_AUTHORIZED",sha(RELEASE))


def release_check(h):
    plan.audit.check_member(ROOT,RELEASE.relative_to(ROOT),h)
    r=read(RELEASE)
    require(r["status"]=="ADMITTED_NOT_AUTHORIZED" and r["design"]==DESIGN and r["root"]==str(REGISTERED)
            and r["members"]==code() and r["budget"]==manifest()["budget"],"release scope drift")
    for name,digest in r["qualification"].items():
        plan.audit.check_member(ROOT,name,digest)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="cmd",required=True)
    for mode in ("fixture","seal"):
        sub.add_parser(mode)
    for mode in ("check","run"):
        cmd=sub.add_parser(mode)
        cmd.add_argument("--release-sha256",required=True)
        if mode=="run":
            cmd.add_argument("--user-statement",required=True)
    w=sub.add_parser("_worker")
    for arg in ("scope","slot","release"):
        w.add_argument(arg)
    a=parser.parse_args()
    require(Path.cwd()==ROOT and sys.dont_write_bytecode and os.environ.get("OPENBLAS_NUM_THREADS")=="1","use pinned runtime")
    if a.cmd=="fixture":
        print(run("fixture","FIXTURE")["status"])
    elif a.cmd=="seal":
        seal()
    elif a.cmd=="check":
        release_check(a.release_sha256);preflight();print("Release verified; no dispatch")
    elif a.cmd=="_worker":
        worker(a.scope,a.slot,a.release)
    else:
        print(run("registered",a.release_sha256,a.user_statement)["status"])
