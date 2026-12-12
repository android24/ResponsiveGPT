"""Stage only the first DEV-05 identity. This entry ends before evaluation or model admission."""
import argparse
from contextlib import ExitStack, closing
import math
import os
from pathlib import Path
import stat
import sys
import time

from responsivegpt.infrastructure.atomic_io import atomic_json
from scripts import g6_dev05_launcher_handoff as handoff
from scripts import g6_dev05_shared_identity as identity
from scripts.audit_g6_dev05_evaluator_handoff import guard

owner, require = handoff.owner, handoff.require
STAGE = "identity-preparation-v1"
MODE = "VERIFY_FIRST_IDENTITY_ONLY"


def read_packet(path, limit=16384):
    """A peer may publish only a bounded regular file; never block on a special file."""
    require(path.parent == path.parent.resolve(), "redirected packet directory")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        require(stat.S_ISREG(os.fstat(fd).st_mode), "not a regular packet")
        raw = stream.read(limit+1)
    require(0 < len(raw) <= limit, "invalid packet length")
    return raw


def await_reply(folder, run_id, deadline):
    while True:
        handoff.before(deadline)
        try:
            raw = read_packet(folder/"reply.json")
        except FileNotFoundError:
            time.sleep(min(.05, max(0.,deadline-handoff.wall_seconds())))
            continue
        packet = identity._object(raw)
        require(set(packet)=={"run_id","enrollment_hex","enrollment_signature","evaluator_signature"}
                and packet["run_id"]==run_id, "foreign reply envelope")
        blobs = [bytes.fromhex(packet[k]) for k in ("enrollment_hex","enrollment_signature","evaluator_signature")]
        require(blobs[0] and len(blobs[1])==len(blobs[2])==64, "invalid identity proof length")
        handoff.before(deadline)
        return blobs


def prepare_first(anchors, *, release, policy, evaluator_key, timeout_s):
    """Single-use preparation batch; never accepts an execution callback or returns a run handle."""
    require(type(anchors) is handoff.Anchors and math.isfinite(timeout_s) and 0 < timeout_s <= 60,
            "invalid preparation inputs")
    start = handoff.wall_seconds()
    setup = owner.OwnerSetup(anchors.plan,anchors.grant,anchors.grant_signature,
        authority_key=anchors.authority_key,grant_sha256=anchors.grant_sha256)
    require(type(evaluator_key) is bytes and len(evaluator_key)==32 and
            evaluator_key not in (setup.key,anchors.authority_key), "independent evaluator key required")
    require(owner.digest(release)==anchors.release_sha256 and owner.digest(policy)==anchors.policy_sha256,
            "detached input pin mismatch")
    owner.check_signature(anchors.authority_key,identity.sdk.DOMAIN+release,anchors.release_signature)
    plan = identity._object(identity.sdk.pinned(anchors.plan,setup.g["plan_sha256"]))
    require(set(plan)=={"scope","binding","slots","execution"} and
            owner.encode(plan["execution"])==owner.encode(identity.sdk.manifest_contract()), "not the execution plan")
    deadline = min(start+timeout_s, handoff.wall_seconds()+setup.g["expires_at"]-time.time())
    root = setup.batch
    require(not any(os.path.lexists(root/n) for n in ("runs","batch-started.json","batch-status.json")),
            "not a fresh preparation batch")
    folder = root/STAGE
    folder.mkdir(mode=0o700)  # Exclusive claim persists even on interruption. No takeover.
    owner.sync_dir(root)
    rows = [dict(slot=s,status="NOT_STARTED") for s in setup.roster]
    row = rows[0]
    sid = row["slot"]
    report = dict(schema=MODE, supervisor_pid=os.getpid(), plan_sha256=setup.g["plan_sha256"],
                  dispatchable=False, status="PREPARING", rows=rows)

    def save():
        atomic_json(folder/"status.json",report)

    with ExitStack() as stack:
        step = "create_owner"
        try:
            save()
            handoff.before(deadline)
            slot = setup.slots[sid]
            cfg = handoff.config_for(setup,slot,anchors)
            (root/"runs").mkdir(mode=0o700,exist_ok=False)
            run = stack.enter_context(closing(handoff.new_study_owner(root/"runs"/sid,cfg,handoff.public_study(cfg,slot))))
            row.update(status="AWAITING_IDENTITY",run_id=run.run_id,identity_hash=run.identity_hash)
            save()
            step = "receive_proof"
            atomic_json(folder/"ready.json",dict(mode=MODE,plan_sha256=report["plan_sha256"],slot=sid,
                        run_id=run.run_id,identity_hash=run.identity_hash))
            raw, enrolled, proof = await_reply(folder,run.run_id,deadline)
            step = "verify_shared_identity"
            refs = identity.SDKReferences(release,policy,raw,enrolled)
            receipt = identity.verify_shared_identity(anchors,run,refs,evaluator_key=evaluator_key,
                                                      evaluator_signature=proof)
            handoff.before(deadline)
            require(receipt["status"]=="IDENTITY_MATCHED_NO_DISPATCH" and receipt["dispatchable"] is False and
                    (receipt["slot"],receipt["run_id"])==(sid,run.run_id), "invalid identity verdict")
            row.update(status=receipt["status"],receipt=receipt)
            for later in rows[1:]:
                later["status"]="NOT_STAGED_SCOPE"
            report["status"]="PREPARATION_COMPLETE_NO_DISPATCH"
            save()
        except BaseException as exc:
            # Do not copy peer-controlled text or any detached credentials into the status file.
            reason = ("DEADLINE" if isinstance(exc,TimeoutError) else
                      "SIGNATURE_REJECTED" if isinstance(exc,PermissionError) and str(exc)=="detached signature refused"
                      else "PREPARATION_REJECTED")
            row.pop("receipt",None)
            row.update(status="FAILED",failure_stage=step,reason=reason,error_type=type(exc).__name__)
            for later in rows[1:]:
                later["status"]="NOT_STARTED_BATCH_STOP"
            report["status"]="BATCH_STOP_NO_DISPATCH"
            save()
            raise
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--references-dir", type=Path, required=True)
    for name in ("authority-key","evaluator-key","grant-sha256","policy-sha256","release-sha256"):
        parser.add_argument("--"+name, required=True)
    parser.add_argument("--timeout-s", type=float, default=30.)
    args = parser.parse_args(argv)
    folder = args.references_dir.absolute()
    anchors = handoff.Anchors(args.plan.absolute(),bytes.fromhex(args.authority_key),read_packet(folder/"grant.json"),
        read_packet(folder/"grant.sig"),args.grant_sha256,args.policy_sha256,args.release_sha256,read_packet(folder/"release.sig"))
    try:
        result = prepare_first(anchors,release=read_packet(folder/"release.json"),policy=read_packet(folder/"policy.json"),
                               evaluator_key=bytes.fromhex(args.evaluator_key),timeout_s=args.timeout_s)
    except (PermissionError,TimeoutError,FileExistsError,ValueError):
        print("Preparation refused; no dispatch.",file=sys.stderr)
        return 2
    print(result["status"])
    return 0


if __name__=="__main__":
    sys.addaudithook(guard)
    raise SystemExit(main())
