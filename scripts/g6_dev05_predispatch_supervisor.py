"""One-shot external supervisor. A successful child exit is never a completed study."""
import argparse
from contextlib import closing, ExitStack
import json
import math
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryFile
import time

from responsivegpt.interface import g6_cloud_development as native
from scripts import g6_dev05_launcher_handoff as launch, g6_dev05_production_handoff as prod
from scripts.g6_dev05_identity_supervisor import read_packet

owner, require = prod.owner, prod.require
MODE = "FIRST_SLOT_PRE_DISPATCH_ONLY_V1"
MODULE = "scripts.g6_dev05_predispatch_supervisor"
DOMAIN = b"ResponsiveGPT/DEV05/one-shot-first-slot-check/v1\0"


def permit_message(a,key):
    return DOMAIN+owner.encode(dict(mode=MODE,plan=str(a.plan),grant=a.grant_sha256,policy=a.policy_sha256,
        release=a.release_sha256,evaluator=key.hex(),supervisor=owner.digest(Path(__file__).read_bytes()),
        role_check=owner.digest(Path(prod.__file__).read_bytes())))


def inputs(bundle,pin):
    raw = read_packet(bundle)
    require(owner.digest(raw)==pin,"supervisor bundle changed")
    data = prod.identity._object(raw)
    require(set(data)=={"plan","grant","grant_signature","grant_sha256","policy_sha256","release_sha256",
                        "release_signature","evaluator_key","permit"},"invalid public supervisor bundle")
    key = bytes.fromhex(data.pop("evaluator_key"))
    permit = bytes.fromhex(data.pop("permit"))
    data["plan"] = Path(data["plan"])
    for field in ("grant","grant_signature","release_signature"):
        data[field] = bytes.fromhex(data[field])
    a = launch.Anchors(**data,authority_key=prod.deployment_key())
    owner.check_signature(a.authority_key,permit_message(a,key),permit)
    setup,_,policy = prod.sdk.checked_manifest(a)
    require(setup.g["expires_at"]-setup.g["not_before"]==18000 and len(key)==32 and
            len({key,setup.key,a.authority_key})==3,"invalid window or evaluator identity")
    return a,key,setup,policy


def reply(root,name,request,deadline):
    while True:
        launch.before(deadline)
        try:
            data = prod.identity._object(read_packet(root/name))
        except FileNotFoundError:
            time.sleep(min(.05,max(0,deadline-launch.wall_seconds())))
            continue
        require(data.pop("request_sha256",None)==owner.digest(owner.encode(request)),"reply for another request")
        return data


def slot_check(bundle,bundle_pin,batch_pin,slot_pin):
    a,key,setup,_ = inputs(bundle,bundle_pin)
    sid = next(iter(setup.roster))
    root = setup.batch/"runs"/sid
    marker = json.loads(prod.sdk.pinned(setup.batch/"batch-started.json",batch_pin))
    claim = json.loads(prod.sdk.pinned(setup.batch/(sid+".started.json"),slot_pin))
    common = dict(plan_sha256=setup.g["plan_sha256"],authorization_sha256=a.release_sha256,
                  supervisor_pid=os.getppid())
    deadline = claim["deadline_wall_s"]
    require(all(marker.get(k)==v for k,v in common.items()) and marker.get("bundle")==bundle_pin and
            marker.get("execution_kind")==prod.sdk.PRODUCTION_CHECK and marker.get("purpose")==MODE and
            prod.sdk.production_guard_record(marker.get("power_guard")) and
            claim==dict(common,slot_id=sid,deadline_wall_s=deadline) and
            marker["started_wall_s"]<=launch.wall_seconds()<deadline==marker["deadline_wall_s"]
            <=marker["started_wall_s"]+60,"not the active first-slot supervisor")
    require(root==root.resolve() and not os.path.lexists(root),"already staged slot")
    native.claim_once(setup.batch/(sid+".consumed.json"),claim)
    cfg = launch.config_for(setup,setup.slots[sid],a)
    access = prod.sdk.SDKRelease(a,os.getpid(),batch_pin,slot_pin)
    with closing(launch.new_study_owner(root,cfg,launch.public_study(cfg,setup.slots[sid]))) as run:
        launch.RequestLedger(root/"requests.sqlite",run_id=run.run_id,identity_hash=run.identity_hash,
                             run_limits=cfg["run_limits"]).close()
        kw = dict(authorization_sha256=a.release_sha256)
        msg = setup.enrollment(sid,a.policy_sha256,**kw)
        req = dict(slot=sid,run_id=run.run_id,message_hex=msg.hex(),purpose="enroll_only")
        native.atomic_json(root/"enrollment-request.json",req)
        signed = reply(root,"enrollment-reply.json",req,deadline)
        require(set(signed)=={"signature"},"invalid enrollment reply")
        setup.enrollment(sid,a.policy_sha256,signature=bytes.fromhex(signed["signature"]),**kw)
        args = (a.plan,a.plan.with_name("authorization.json"),sid)
        req = native.execute_slot(*args,supervised=prod.StagedRequest(run,access,key))
        native.atomic_json(root/"endorsement-request.json",req)
        signed = reply(root,"owner-reply.json",req,deadline)
        require(set(signed)=={"endorsement","evaluator_pid","evaluator_signature"},"invalid owner reply")
        packet = prod.PublicPacket(access,key,prod.OwnerReady(signed["evaluator_pid"],
            bytes.fromhex(signed["evaluator_signature"])),bytes.fromhex(signed["endorsement"]))
        return native.execute_slot(*args,supervised=prod.StagedCheck(run,packet))


def bound_request(a,key,setup,sid,pid,batch_pin,slot_pin):
    root = setup.batch/"runs"/sid
    refs = prod.references(a,root)
    statement = prod.identity.evaluator_message(a,root,refs,evaluator_key=key)
    body = json.loads(statement[len(prod.identity.DOMAIN):])
    access = prod.sdk.SDKRelease(a,pid,batch_pin,slot_pin)
    challenge = prod.endorsement_message(access,statement)
    request = prod.identity._object(read_packet(root/"endorsement-request.json"))
    require(request==dict(status="AWAITING_PRODUCTION_ENDORSEMENT",dispatchable=False,slot=sid,
            run_id=body["run_id"],release=a.release_sha256,message_hex=challenge.hex()),"slot request mismatch")
    return access,body,statement,challenge,request


def owner_challenge(bundle):
    """Authority and evaluator can independently reconstruct the current public signing bytes."""
    pin = owner.digest(read_packet(bundle))
    a,key,setup,_ = inputs(bundle,pin)
    sid = next(iter(setup.roster))
    root = setup.batch/"runs"/sid
    marker,claim = [read_packet(setup.batch/n) for n in ("batch-started.json",sid+".started.json")]
    batch = prod.identity._object(marker)
    slot = prod.identity._object(claim)
    status = prod.identity._object(read_packet(setup.batch/"batch-status.json"))
    common = dict(plan_sha256=setup.g["plan_sha256"],authorization_sha256=a.release_sha256,
                  supervisor_pid=batch["supervisor_pid"])
    deadline = slot["deadline_wall_s"]
    require(batch.get("bundle")==pin and batch.get("purpose")==MODE and
            batch.get("execution_kind")==prod.sdk.PRODUCTION_CHECK and prod.sdk.production_guard_record(batch["power_guard"])
            and all(batch.get(k)==v and status.get(k)==v for k,v in common.items()) and
            slot==dict(common,slot_id=sid,deadline_wall_s=deadline) and
            batch["started_wall_s"]<=launch.wall_seconds()<deadline==batch["deadline_wall_s"]<=batch["started_wall_s"]+60
            and status.get("status")=="CHECK_IN_PROGRESS" and status.get("dispatchable") is False and
            status["runs"]==[dict(slot_id=s,status="STARTED_WITHOUT_FINAL_STATUS" if s==sid else "NOT_STARTED")
                             for s in setup.roster],"not an active owner exchange")
    raw = bytes.fromhex(prod.identity._object(read_packet(root/"endorsement-request.json"))["message_hex"])
    require(raw.startswith(prod.DOMAIN),"not a pre-dispatch challenge")
    pid = prod.identity._object(raw[len(prod.DOMAIN):])["owner_pid"]
    require(type(pid) is int and pid>0 and pid!=common["supervisor_pid"],"invalid slot process")
    access,body,_,challenge,req = bound_request(a,key,setup,sid,pid,owner.digest(marker),owner.digest(claim))
    prod.check_unused_slot(a,root,body["run_id"],body["unit"])
    return root,key,access,req,challenge


def owner_reply(bundle,endorsement,sign):
    """Called only on the separate evaluator; the supervisor does not receive its signer."""
    root,key,access,req,_ = owner_challenge(bundle)
    ready = prod.attest_on_owner(access,root,key,endorsement,sign)
    return dict(request_sha256=owner.digest(owner.encode(req)),endorsement=endorsement.hex(),
                evaluator_pid=ready.pid,evaluator_signature=ready.signature.hex())


def validate_receipt(receipt,a,key,setup,sid,pid,batch_pin,slot_pin):
    root = setup.batch/"runs"/sid
    _,body,statement,challenge,request = bound_request(a,key,setup,sid,pid,batch_pin,slot_pin)
    signed = prod.identity._object(read_packet(root/"owner-reply.json"))
    require(signed["request_sha256"]==owner.digest(owner.encode(request)),"parent response mismatch")
    owner.check_signature(a.authority_key,challenge,bytes.fromhex(signed["endorsement"]))
    ep = signed["evaluator_pid"]
    owner.check_signature(key,prod.owner_message(challenge,ep),bytes.fromhex(signed["evaluator_signature"]))
    slow = receipt["slow"]["pid"]
    require(type(slow) is int and slow>0 and type(ep) is int and ep>0 and
            len({os.getpid(),pid,ep,slow})==4,"parent role identities differ")
    fast = dict(role="fast",pid=pid,run_id=body["run_id"],identity=body["identity_hash"],slot=sid,
        release=a.release_sha256,policy=a.policy_sha256,enrollment=body["enrollment_sha256"],
        evaluator_pid=ep,owner_statement_sha256=owner.digest(statement),dispatchable=False)
    require(receipt==dict(status="VERIFIED_PRE_DISPATCH_ONLY",dispatchable=False,fast=fast,
                          slow=dict(fast,role="slow",pid=slow)),"parent role receipt mismatch")
    prod.check_unused_slot(a,root,body["run_id"],body["unit"])


def check_first(bundle,*,timeout_s=60):
    require(type(timeout_s) in (int,float) and math.isfinite(timeout_s) and 0<timeout_s<=60,"invalid timeout")
    bundle = Path(bundle).absolute()
    pin = owner.digest(read_packet(bundle))
    a,key,setup,policy = inputs(bundle,pin)
    base = setup.batch
    sid = next(iter(setup.roster))
    names = ["runs","batch-started.json","batch-status.json",launch.CLAIM,launch.STATUS]
    names.extend(s+ext for s in setup.roster for ext in (".started.json",".consumed.json"))
    require(not any(os.path.lexists(base/n) for n in names),"batch already used; no resume")
    with closing(sqlite3.connect((base/owner.money.BOOK).as_uri()+"?mode=ro",uri=True)) as db:
        require(db.execute("SELECT policy,book_id,stop FROM owner").fetchall()==[(a.policy_sha256,policy["book_id"],None)]
                and all(not db.execute("SELECT 1 FROM "+t+" LIMIT 1").fetchone() for t in ("charges","enrollments")),
                "book is not fresh")
    common = dict(plan_sha256=setup.g["plan_sha256"],authorization_sha256=a.release_sha256,supervisor_pid=os.getpid())
    rows = [dict(slot_id=s,status="NOT_STARTED") for s in setup.roster]
    report = dict(common,purpose=MODE,dispatchable=False,stop_policy=prod.sdk.STOP_POLICY,runs=rows,
                  status="CHECK_IN_PROGRESS",scientific_support="NOT_EVALUATED")
    with ExitStack() as host:
        guard = host.enter_context(native.hold_awake())
        native.verify_awake(guard)
        started = launch.wall_seconds()
        deadline = started+min(timeout_s,setup.g["expires_at"]-time.time())
        launch.before(deadline)
        require(prod.sdk.production_guard_record(guard),"invalid power record")
        native.claim_once(base/"batch-started.json",dict(common,execution_kind=prod.sdk.PRODUCTION_CHECK,
            started_wall_s=started,deadline_wall_s=deadline,power_guard=guard,bundle=pin,purpose=MODE))
        step = "stage_first_slot"
        try:
            (base/"runs").mkdir(mode=0o700)
            native.claim_once(base/(sid+".started.json"),dict(common,slot_id=sid,deadline_wall_s=deadline))
            batch_pin,slot_pin = [owner.digest(read_packet(base/n)) for n in ("batch-started.json",sid+".started.json")]
            rows[0]["status"]="STARTED_WITHOUT_FINAL_STATUS"
            native.atomic_json(base/"batch-status.json",report)
            cmd = [sys.executable,"-B","-m",MODULE,"worker",str(bundle),pin,batch_pin,slot_pin]
            env = dict(PYTHONPATH=os.pathsep.join(map(str,(native.ROOT,native.ROOT/"src"))),
                       PYTHONDONTWRITEBYTECODE="1",OPENBLAS_NUM_THREADS="1")
            step = "worker_exchange"
            with TemporaryFile() as output, (base/(sid+".log")).open("xb") as log:
                child = subprocess.Popen(cmd,cwd=native.ROOT,stdout=output,stderr=log,env=env,start_new_session=True)
                try:
                    code = native.wait_for_slot(child,deadline,guard,cmd)
                    native.require_group_exit(child)
                    require(code==0,"slot worker refused")
                    step = "parent_receipt"
                    output.seek(0)
                    raw = output.read(16385)
                    require(0<len(raw)<=16384,"invalid worker receipt length")
                    receipt = prod.identity._object(raw)
                    setup.check_current()
                    prod.sdk.pinned(base/"batch-started.json",batch_pin)
                    prod.sdk.pinned(base/(sid+".started.json"),slot_pin)
                    require(prod.identity._object(read_packet(base/"batch-status.json"))==report,
                            "active roster changed")
                    validate_receipt(receipt,a,key,setup,sid,child.pid,batch_pin,slot_pin)
                    native.verify_awake(guard)
                    launch.before(deadline)
                except BaseException:
                    native.terminate_group(child)
                    raise
            step = "release_power_guard"
            host.close()
            launch.before(deadline)
            rows[0].update(status="VERIFIED_PRE_DISPATCH_ONLY",receipt=receipt)
            report["status"]="FIRST_SLOT_CHECK_ONLY"
        except BaseException as exc:
            rows[0].update(status="REFUSED",failure_stage=step,error_type=type(exc).__name__)
            report["status"]="STOPPED_NO_DISPATCH"
            native.atomic_json(base/"batch-status.json",report)
            raise
        native.atomic_json(base/"batch-status.json",report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action",required=True)
    sub.add_parser("check-first").add_argument("bundle",type=Path)
    worker = sub.add_parser("worker")
    worker.add_argument("bundle",type=Path)
    for name in ("bundle_pin","batch_pin","slot_pin"):
        worker.add_argument(name)
    args = parser.parse_args()
    if args.action=="check-first":
        value = check_first(args.bundle)
    else:
        value = slot_check(args.bundle,args.bundle_pin,args.batch_pin,args.slot_pin)
    sys.stdout.buffer.write(owner.encode(value))


if __name__=="__main__":
    main()
