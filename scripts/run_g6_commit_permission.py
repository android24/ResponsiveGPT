"""One-shot serial G6 development launcher. Never infer a registered release from a fixture."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from scripts import prepare_g6_commit_permission as plan, review_g6_commit_permission as reviewer
from scripts.run_g6_sc1_registered_v2 import exclusive_json, fresh, offline
from responsivegpt.application import g6_window_candidate as r4
from responsivegpt.application.g6_persistent_write_contrast import PersistentWriteStudy
from responsivegpt.infrastructure.atomic_io import atomic_json, sync_directory

ROOT = plan.ROOT
DESIGN = "965711ed83796be998c2891a8b14faa72a6fcacd821a3b988167f5e1569f6b31"
PACKAGE = ROOT/"docs/plans/20261205_g6_commit_permission_launch_v1"
EVIDENCE = ROOT/"docs/verification/20261205_g6_commit_permission_launch_v1"
PROBE = ROOT/"artifacts/g6_commit_permission_dispatch_probe_v1_qualified"
REGISTERED = ROOT/plan.BATCH
SCRIPT = Path(__file__).resolve()
RELEASE = PACKAGE/"release.json"
AUTH = PACKAGE/"authorization.json"
read, require, sha = plan.audit.read, plan.require, plan.audit.sha


def manifest():
    path = plan.FROZEN/"manifest.json"
    require(sha(path) == DESIGN,"wrong design")
    m = read(path)
    for name,h in m["input_file_sha256"].items():
        plan.audit.check_member(plan.FROZEN,name,h)
    for name,h in m["source_sha256"].items():
        plan.audit.check_member(ROOT,name,h)
    return m


def inputs(scope, entry):
    if scope == "registered":
        public = read(plan.FROZEN/"public-input.json")
        cfg, initial = public["config"], public["evaluation_initial"]
        goal = read(plan.FROZEN/"evaluator-inputs.json")["cells"][entry["evaluator_cell"]]
        uid, = cfg["users"]
        require(plan.audit.identity(cfg)==entry["public_config_hash"] and
                plan.target_fingerprint(goal[uid])==entry["evaluator_target_fingerprint"],"slot input mismatch")
        sign = 1 if goal[uid][plan.SPEED] > cfg["initial_preferences"][uid][plan.SPEED] else -1
    else:
        require(scope=="fixture","invalid scope")
        # Previously exposed inputs only. c02 is the neutral reference: the + sign
        # is solely a scorer fixture, not a directional target or a scientific pair.
        base = ROOT/("runs/g6_engineering_commit_permission_v1/allow" if entry["evaluator_cell"]=="c01"
                     else "runs/g6_diag_20261203_confirm_write_v1/reference__cw1")
        cfg, initial, goal = read(base/"config.json"), read(base/"study.json")["evaluation_initial"], read(base/"evaluation/targets.json")["targets"]
        uid, = cfg["users"]
        withheld = read(plan.FROZEN/"exposure.json")
        require(plan.target_fingerprint(goal[uid]) in withheld["historical_targets"] and
                all(plan.environment_fingerprint(p,i) in withheld["historical_contexts"]
                    for p,i in zip(plan.PROGRAMS,(cfg["initial"],cfg["initial"],initial),strict=True)), "not historical fixture")
        sign = -1 if entry["evaluator_cell"]=="c01" else 1
    require(cfg["inference_mode"]=="offline_contract" and cfg["fixture_bias"]==0 and "cloud_binding" not in cfg,
            "local contract only")
    return cfg, initial, goal, sign


def inventory(path):
    require(path.resolve()==path and not any(p.is_symlink() for p in path.rglob("*")), "indirect raw files")
    return {str(p.relative_to(path)):sha(p) for p in sorted(path.rglob("*")) if p.is_file()}


def registered_release(h):
    require(isinstance(h,str) and RELEASE.resolve()==RELEASE and sha(RELEASE)==h,"release digest mismatch")
    release = read(RELEASE)
    require(release["design_sha256"]==DESIGN and release["root"]==str(REGISTERED) and
            release["limits"]==manifest()["total_caps"],"release scope")
    for name,digest in release["members"].items():
        plan.audit.check_member(ROOT,name,digest)
    return release


def approval(h,statement):
    expected=f"批准按清单 965711ed 和运行包 {h[:8]} 顺序执行 4 个 G6 离线开发槽位"
    require(statement==expected,"explicit release-specific approval statement required")
    return dict(manifest_sha256=DESIGN,release_sha256=h,statement=statement,status="AUTHORIZED_ONCE")


def check_auth(h):
    registered_release(h)
    receipt = read(plan.audit.member(ROOT,AUTH.relative_to(ROOT)))
    require(receipt==approval(h,receipt["statement"]),"release not authorized")


def root_for(scope):
    if scope == "registered":
        return REGISTERED
    require(scope=="fixture","wrong scope")
    return PROBE


def check_worker(scope, slot, stage, release):
    m = manifest()
    root = root_for(scope)
    if scope == "registered":
        check_auth(release)
    require(root.resolve()==root and read(root/"start.json")==dict(scope=scope,design=DESIGN,release=release,
            supervisor_pid=os.getppid(),launch_code=launch_code()),
            "no bound supervisor claim")
    batch = read(root/"batch.json")
    entries = m["slots"]
    i = [e["slot"] for e in entries].index(slot)
    require(batch["status"]=="RUNNING" and batch["slots"][slot]["status"]==stage and
            all(batch["slots"][e["slot"]]["status"]=="VERIFIED" for e in entries[:i]) and
            all(batch["slots"][e["slot"]]["status"]=="NOT_STARTED" for e in entries[i+1:]),
            "out-of-order, stopped or unclaimed slot")
    require(plan.audit.identity(plan.source_identity())==m["source_tree_sha256"],"live source drift")
    return m, root, batch, entries[i]


def worker(scope, slot, stage, release):
    m,root,batch,entry = check_worker(scope,slot,stage,release)
    cfg, initial, goal, sign = inputs(scope,entry)
    path = root/slot
    if stage=="EXECUTING":
        fresh(path)
        with offline():
            study = PersistentWriteStudy(path,cfg,goal,permission=entry["permission"],evaluation_initial=initial)
            try:
                old = study.session.committer
                result = study.run()
                if not result["technical_complete"]:
                    raise RuntimeError("incomplete slot: "+result["status"])
                for w in (old,study.session.committer):
                    try:
                        w.commit(cfg["users"][0],{},now_s=180)
                    except PermissionError:
                        pass
                    else:
                        raise RuntimeError("retained write authority")
                r4.save_receipts(study)
                exclusive_json(path/"cw1.json",dict(request=study.confirmation.request,answer=study.confirmation.answer,frozen_denials=2))
            finally:
                study.close()
        return
    require(stage=="REVIEWING","unknown stage")
    report = reviewer.review(path,entry,cfg,initial,goal,m["source_tree_sha256"])
    report.update(scope=scope,design=DESIGN,release=release,cell=entry["evaluator_cell"],raw=inventory(path))
    previous = [e for e in m["slots"] if e["evaluator_cell"]==report["cell"] and batch["slots"][e["slot"]]["status"]=="VERIFIED"]
    if previous:
        other, = previous
        p = root/(other["slot"]+"-review.json")
        require(sha(p)==batch["slots"][other["slot"]]["review_sha256"], "previous review changed")
        first = read(p)
        require(first["raw"]==inventory(root/other["slot"]),"previous raw slot changed")
        report["pair"] = reviewer.pair({r["permission"]:r for r in (first,report)},sign)
    exclusive_json(root/(slot+"-review.json"),report)


def supervised(argv, deadline, log):
    """Bound the entire child session, including spawned slow workers and verification."""
    with log.open("xb") as stream:
        if time.monotonic() >= deadline:
            raise TimeoutError("wall budget exhausted before launch")
        child = subprocess.Popen(argv,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            code = child.wait(timeout=max(0.,deadline-time.monotonic()))
            if code:
                raise RuntimeError(f"child exit {code}; see {log.name}")
        except BaseException as exc:
            try:
                os.killpg(child.pid,signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
            if isinstance(exc,subprocess.TimeoutExpired):
                raise TimeoutError("wall budget exceeded: "+log.name) from exc
            raise


def serial(root, entries, start, *, slot_seconds, batch_seconds, invoke):
    deadline = time.monotonic()+batch_seconds
    fresh(root)
    root.mkdir(exist_ok=False)
    sync_directory(root.parent)
    exclusive_json(root/"start.json",start)
    cells = dict(c01=None,c02=None)
    state = dict(**start,status="RUNNING",slots={e["slot"]:dict(status="NOT_STARTED") for e in entries})
    def persist():
        state["joint"] = reviewer.score.joint(cells)
        atomic_json(root/"batch.json",state)
    persist()
    current = None
    try:
        for entry in entries:
            slot=entry["slot"]
            current=state["slots"][slot]
            stop=min(deadline,time.monotonic()+slot_seconds)
            for stage in ("EXECUTING","REVIEWING"):
                if time.monotonic()>=stop:
                    raise TimeoutError("no wall time left")
                current["status"]=stage
                persist()
                invoke(slot,stage,stop)
            p=root/(slot+"-review.json")
            report=read(p)
            require(report["slot"]==slot and report["permission"]==entry["permission"] and
                    report["scope"]==start["scope"] and report["design"]==start["design"] and report["release"]==start["release"]
                    and report["cell"]==entry["evaluator_cell"] and
                    report["run_id"] not in [r.get("run_id") for r in state["slots"].values()], "foreign review")
            if time.monotonic()>=stop:
                raise TimeoutError("review exceeded wall time")
            has_partner=any(e["evaluator_cell"]==report["cell"] and state["slots"][e["slot"]]["status"]=="VERIFIED" for e in entries)
            require(("pair" in report)==has_partner, "missing or premature pair review")
            if has_partner:
                cells[report["cell"]]=report["pair"]
            current.update(status="VERIFIED",run_id=report["run_id"],review_sha256=sha(p))
            persist()
        require(all(c is not None for c in cells.values()),"missing pair reports")
        if time.monotonic()>=deadline:
            raise TimeoutError("batch exceeded wall time")
        state["status"]="COMPLETED"
        persist()
        return state
    except BaseException as exc:
        if current is not None and current["status"]!="VERIFIED":
            current.update(stopped_during=current["status"],status="INTERRUPTED" if isinstance(exc,KeyboardInterrupt) else "FAILED")
            current["partial"]=reviewer.partial(root/slot)
        state.update(status="STOPPED",error=f"{type(exc).__name__}: {exc}")
        persist()
        raise


def launch_code():
    files=(SCRIPT,ROOT/"scripts/review_g6_commit_permission.py",ROOT/"scripts/run_g6_sc1_registered_v2.py")
    return {str(p.relative_to(ROOT)):sha(p) for p in files}


def run(scope, release):
    plan.save_or_check(plan.build(),plan.FROZEN,"check",DESIGN)
    m=manifest()
    if scope=="registered":
        check_auth(release)
    root=root_for(scope)
    root.parent.mkdir(parents=True,exist_ok=True)
    def invoke(slot,stage,deadline):
        argv=[sys.executable,"-B",str(SCRIPT),"_worker",scope,slot,stage,release]
        supervised(argv,deadline,root/(slot+"-"+stage.lower()+".log"))
    return serial(root,m["slots"],dict(scope=scope,release=release,design=DESIGN,
                  supervisor_pid=os.getpid(),launch_code=launch_code()),
                  slot_seconds=m["budget_per_slot"]["supervisor_wall_seconds_per_slot"],
                  batch_seconds=m["total_caps"]["supervisor_wall_seconds"],invoke=invoke)


def seal():
    plan.save_or_check(plan.build(),plan.FROZEN,"check",DESIGN)
    fresh(RELEASE)
    b=read(PROBE/"batch.json")
    require(b["status"]=="COMPLETED" and b["scope"]=="fixture" and b["design"]==DESIGN,"unfinished nonregistered probe")
    paths=[SCRIPT,ROOT/"scripts/review_g6_commit_permission.py",ROOT/"scripts/run_g6_sc1_registered_v2.py",
           ROOT/"tests/test_g6_commit_permission_launch.py",EVIDENCE/"checks.txt",PROBE/"batch.json",PROBE/"start.json"]
    for slot, s in b["slots"].items():
        p=PROBE/(slot+"-review.json")
        require(s["status"]=="VERIFIED" and sha(p)==s["review_sha256"] and read(p)["raw"]==inventory(PROBE/slot),"probe changed")
        paths.append(p)
    require(b["launch_code"]==launch_code() and b["joint"]["cells"]["c01"]["loss_direction"]=="HIGHER"
            and b["joint"]["cells"]["c02"]["exercise"]=="NO_WRITE" and b["joint"]["cells"]["c02"]["delta"]==0,
            "negative/no-write fixtures or launch code not verified")
    PACKAGE.mkdir(exist_ok=True)
    exclusive_json(RELEASE,dict(design_sha256=DESIGN,root=str(REGISTERED),limits=manifest()["total_caps"],
                   status="ADMITTED_NOT_AUTHORIZED",members={str(p.relative_to(ROOT)):sha(p) for p in paths}))
    RELEASE.chmod(0o444)
    print("ADMITTED_NOT_AUTHORIZED",sha(RELEASE))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_subparsers(dest="mode",required=True)
    for mode in ("fixture","seal"):
        modes.add_parser(mode)
    for mode in ("check","authorize","run"):
        p=modes.add_parser(mode)
        p.add_argument("--release-sha256",required=True)
        if mode=="authorize":
            p.add_argument("--user-statement",required=True)
    p=modes.add_parser("_worker")
    for arg in ("scope","slot","stage","release"):
        p.add_argument(arg)
    a=parser.parse_args()
    require(Path.cwd()==ROOT and sys.dont_write_bytecode and os.environ.get("OPENBLAS_NUM_THREADS")=="1","use pinned offline runtime")
    if a.mode=="_worker":
        worker(a.scope,a.slot,a.stage,a.release)
    elif a.mode=="fixture":
        print(run("fixture","NONREGISTERED_FIXTURE")["status"])
    elif a.mode=="seal":
        seal()
    else:
        h=a.release_sha256
        registered_release(h)
        if a.mode=="run":
            print(run("registered",h)["status"])
        else:
            plan.save_or_check(plan.build(),plan.FROZEN,"check",DESIGN)
            if a.mode=="authorize":
                exclusive_json(AUTH,approval(h,a.user_statement))
                AUTH.chmod(0o444)
            if AUTH.exists():
                check_auth(h)
            print("AUTHORIZED_NOT_STARTED" if AUTH.exists() else "ADMITTED_NOT_AUTHORIZED")


if __name__=="__main__":
    main()
