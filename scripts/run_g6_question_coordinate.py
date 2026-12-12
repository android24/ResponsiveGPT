"""One-shot, supervised question-coordinate development run; fixture and registered roots never overlap."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import time

from scripts import prepare_g6_question_coordinate as plan, review_g6_question_coordinate as reviewer
from scripts.run_g6_commit_permission import inventory, supervised
from scripts.run_g6_sc1_registered_v2 import exclusive_json, fresh, offline
from responsivegpt.infrastructure.atomic_io import atomic_json

ROOT=plan.ROOT
DESIGN="1ae71ff11127a9a37332b36850e4ee394f823188bcdf549442e0ca6a5746a02e"
PROBE=ROOT/"artifacts/g6_question_coordinate_launch_probe_v1_qualified"
REGISTERED=ROOT/plan.BATCH
PACKAGE=ROOT/"docs/plans/20261205_g6_question_coordinate_launch_v1"
EVIDENCE=ROOT/"docs/verification/20261205_g6_question_coordinate_launch_v1"
RELEASE=PACKAGE/"release.json"
SCRIPT=Path(__file__).resolve()
read,sha,require=plan.audit.read,plan.audit.sha,plan.require


def manifest():
    plan.audit.check_member(plan.FROZEN,"manifest.json",DESIGN)
    m=read(plan.FROZEN/"manifest.json")
    for root, hashes in ((ROOT,m["source_sha256"]),(plan.FROZEN,m["input_file_sha256"])):
        for name,h in hashes.items():
            plan.audit.check_member(root,name,h)
    require(plan.audit.identity(plan.parent.source_identity())==m["source_tree_sha256"],"source drift")
    return m


def code():
    return {p:sha(ROOT/p) for p in ("scripts/run_g6_question_coordinate.py","scripts/review_g6_question_coordinate.py",
            "scripts/run_g6_commit_permission.py","scripts/review_g6_commit_permission.py",
            "scripts/run_g6_sc1_registered_v2.py","docs/plans/20261205_g6_commit_permission_speed_v1/score.py")}


def release_check(h):
    plan.audit.check_member(ROOT,RELEASE.relative_to(ROOT),h)
    r=read(RELEASE)
    require(r["design"]==DESIGN and r["members"]==code() and r["root"]==str(REGISTERED) and
            r["caps"]==manifest()["total_caps"],"wrong release scope")
    for name,digest in r["qualification"].items():
        plan.audit.check_member(ROOT,name,digest)


def approval(h,statement):
    require(statement==f"批准按清单 {DESIGN[:8]} 和运行包 {h[:8]} 顺序执行 4 个 G6 离线开发槽位",
            "release-specific authorization required")


def inputs(scope,e):
    if scope=="registered":
        public=read(plan.FROZEN/"public-input.json")
        goal=read(plan.FROZEN/"evaluator-inputs.json")["cells"][e["evaluator_cell"]]
        require(plan.audit.identity(public)==e["public_input_hash"] and
                plan.parent.target_fingerprint(goal[plan.parent.USER])==e["target_fingerprint"],"slot input mismatch")
    else:
        require(scope=="fixture","unknown scope")
        base=(plan.fixture.BASE if e["evaluator_cell"]=="c01" else ROOT/"runs/g6_diag_20261203_confirm_write_v1/reference__cw1")
        public=dict(config=read(base/"config.json"),evaluation_initial=read(base/"study.json")["evaluation_initial"])
        goal=read(base/"evaluation/targets.json")["targets"]
        ht,hc=plan.known_inputs(public,{"fixture":goal})
        snapshot=read(plan.FROZEN/"exposure.json")["snapshot"]
        require(ht<=set(snapshot["historical_targets"]) and hc<=set(snapshot["historical_contexts"]),"fixture not exposed")
    cfg=public["config"]
    require(cfg["inference_mode"]=="offline_contract" and "cloud_binding" not in cfg and cfg["fixture_bias"]==0,
            "offline contract required")
    return cfg,public["evaluation_initial"],goal


def root_for(scope):
    require(scope in ("fixture","registered"),"invalid scope")
    return PROBE if scope=="fixture" else REGISTERED


def worker(scope,slot,h):
    root=root_for(scope)
    m=manifest()
    start=read(plan.audit.member(root,"start.json"))
    require(root.resolve()==root and start["scope"]==scope and start["release"]==h and start["design"]==DESIGN
            and start["supervisor_pid"]==os.getppid() and start["code"]==code(),"unbound worker")
    if scope=="registered":
        release_check(h)
        approval(h,start["statement"])
    else:
        require(h=="FIXTURE","release is not a fixture")
    entries=m["slots"]
    i=[e["slot"] for e in entries].index(slot)
    state=read(root/"batch.json")
    require(state["status"]=="RUNNING" and all(state["slots"][e["slot"]]["status"]==
            ("VERIFIED" if j<i else "EXECUTING" if j==i else "NOT_STARTED") for j,e in enumerate(entries)),
            "out-of-order, stopped or unclaimed slot")
    e=entries[i]; path=root/slot
    cfg,initial,goal=inputs(scope,e)
    fresh(path)
    with offline():
        study=plan.fixture.QuestionStudy(path,cfg,goal,question_arm=e["question_arm"],evaluation_initial=initial)
        try:
            old=study.session.committer
            s=study.run()
            require(s["technical_complete"],"technical stop: "+s["status"])
            for w in (old,study.session.committer):
                try:
                    w.commit(cfg["users"][0],{},now_s=180)
                except PermissionError:
                    continue
                raise ValueError("retained writer after freeze")
            plan.fixture.save_receipts(study)
            exclusive_json(path/"question.json",dict(run_id=study.owned.run_id,arm=e["question_arm"],
                        request=study.confirmation.request,attested=study.confirmation.answer,
                        generated=study.generated,frozen_denials=2))
        finally:
            study.close()
    report=reviewer.review(path,e,cfg,initial,goal,m["source_tree_sha256"])
    report.update(scope=scope,release=h,design=DESIGN,raw=inventory(path))
    exclusive_json(root/(slot+"-review.json"),report)


def serial(root,entries,start,invoke,*,slot_seconds,batch_seconds):
    stop=time.monotonic()+batch_seconds
    fresh(root)
    root.mkdir(exist_ok=False)
    exclusive_json(root/"start.json",start)
    state=dict(status="RUNNING",slots={e["slot"]:dict(status="NOT_STARTED") for e in entries})
    pairs=dict(c01=None,c02=None)
    seen={}
    def persist():
        state["joint"]=reviewer.joint(pairs)
        atomic_json(root/"batch.json",state)
    persist()
    current=None
    try:
        for e in entries:
            slot=e["slot"]; current=state["slots"][slot]
            deadline=min(stop,time.monotonic()+slot_seconds)
            require(time.monotonic()<deadline,"batch time exhausted")
            current["status"]="EXECUTING";persist()
            invoke(slot,deadline)
            p=root/(slot+"-review.json")
            r=read(p)
            require(all(r[k]==start[k] for k in ("scope","release","design")) and r["slot"]==slot and
                    r["cell"]==e["evaluator_cell"] and r["question_arm"]==e["question_arm"] and
                    r["run_id"] not in {v["run_id"] for v in seen.values()} and r["raw"]==inventory(root/slot),"foreign review/raw")
            for prev in seen.values():
                if prev["cell"]==r["cell"]:
                    require(sha(root/(prev["slot"]+"-review.json"))==state["slots"][prev["slot"]]["review_sha256"]
                            and prev["raw"]==inventory(root/prev["slot"]), "previous slot drift")
                    pairs[r["cell"]]=reviewer.pair(prev,r)
            require(time.monotonic()<deadline,"review exceeded wall budget")
            current.update(status="VERIFIED",run_id=r["run_id"],review_sha256=sha(p))
            seen[slot]=r
            persist()
        require(all(v is not None for v in pairs.values()) and time.monotonic()<stop,"incomplete or timed-out batch")
        state["status"]="COMPLETED";persist()
        return state
    except BaseException as exc:
        if current is not None and current["status"]!="VERIFIED":
            current.update(status="FAILED",I=None,partial=reviewer.shared.partial(root/slot))
        state.update(status="STOPPED",error=f"{type(exc).__name__}: {exc}")
        persist()
        raise


def preflight():
    subprocess.run([sys.executable,"-B","scripts/prepare_g6_question_coordinate.py","check-live","--sha256",DESIGN],
                   cwd=ROOT,check=True)
    return manifest()


def run(scope,h,statement=None):
    root=root_for(scope)
    if scope=="registered":
        release_check(h)
        approval(h,statement)
    m=preflight()
    start=dict(scope=scope,release=h,design=DESIGN,statement=statement,supervisor_pid=os.getpid(),code=code())
    def invoke(slot,deadline):
        supervised([sys.executable,"-B",str(SCRIPT),"_worker",scope,slot,h],deadline,root/(slot+".log"))
    return serial(root,m["slots"],start,invoke,slot_seconds=m["budget"]["supervisor_wall_seconds_per_slot"],
                  batch_seconds=m["total_caps"]["wall_seconds"])


def seal():
    m=preflight()
    start,batch=(read(PROBE/name) for name in ("start.json","batch.json"))
    require(start["scope"]=="fixture" and start["design"]==DESIGN and start["code"]==code() and
            batch["status"]=="COMPLETED" and batch["joint"]["observed_pairs"]==2,"unqualified fixture")
    paths=[PROBE/"start.json",PROBE/"batch.json",EVIDENCE/"checks.json",ROOT/"tests/test_g6_question_coordinate_launch.py"]
    for e in m["slots"]:
        slot=e["slot"]
        p=PROBE/(slot+"-review.json")
        require(batch["slots"][slot]["status"]=="VERIFIED" and sha(p)==batch["slots"][slot]["review_sha256"]
                and read(p)["raw"]==inventory(PROBE/slot),"changed fixture")
        paths.append(p)
    require(batch["joint"]["cells"]["c01"]["D"]>0 and batch["joint"]["cells"]["c02"]["D"]==0 and
            all(read(PROBE/(s+"-review.json"))["reason"]=="NO_RESERVATION" for s in ("s03","s04")),
            "expected engineering branches not exercised")
    require(read(EVIDENCE/"checks.json")["passed"] is True,"test qualification missing")
    PACKAGE.mkdir(exist_ok=True)
    exclusive_json(RELEASE,dict(status="ADMITTED_NOT_AUTHORIZED",design=DESIGN,root=str(REGISTERED),
                 members=code(),caps=m["total_caps"],qualification={str(p.relative_to(ROOT)):sha(p) for p in paths}))
    RELEASE.chmod(0o444)
    print("ADMITTED_NOT_AUTHORIZED",sha(RELEASE))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    for mode in ("fixture","seal"):
        sub.add_parser(mode)
    for mode in ("check","run"):
        a=sub.add_parser(mode)
        a.add_argument("--release-sha256",required=True)
        if mode=="run":
            a.add_argument("--user-statement",required=True)
    w=sub.add_parser("_worker")
    for name in ("scope","slot","release"):
        w.add_argument(name)
    a=p.parse_args()
    require(Path.cwd()==ROOT and sys.dont_write_bytecode and os.environ.get("OPENBLAS_NUM_THREADS")=="1","use pinned runtime")
    if a.cmd=="fixture":
        print(run("fixture","FIXTURE")["status"])
    elif a.cmd=="seal":
        seal()
    elif a.cmd=="_worker":
        worker(a.scope,a.slot,a.release)
    elif a.cmd=="check":
        release_check(a.release_sha256);preflight();print("Release verified; no dispatch")
    else:
        print(run("registered",a.release_sha256,a.user_statement)["status"])
