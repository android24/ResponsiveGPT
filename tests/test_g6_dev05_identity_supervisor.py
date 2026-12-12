"""Two prepares only; the evaluator, enrollment operator and native run owner are separate."""
from contextlib import ExitStack
import fcntl
import json
import multiprocessing
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts import g6_dev05_identity_supervisor as stage
from tests.test_g6_dev05_owner_setup import batch, checked, template

match,owner = stage.identity,stage.owner


def disconnected(event,args):
    stage.guard(event,args)
    if event=="sqlite3.connect" or (event=="open" and isinstance(args[0],str) and
                                     Path(args[0]).name in {"targets.json","hidden-targets.json"}):
        raise AssertionError("out-of-scope resource")


def supervisor_process(argv):
    sys.addaudithook(disconnected)
    with ExitStack() as stack:
        for obj, name in ((match.ev,"open_on_owner"),(match.sdk.SDKRelease,"open"),
                          (stage.handoff.runtime,"model_components"),(owner.OwnerSetup,"provision")):
            stack.enter_context(patch.object(obj,name,side_effect=AssertionError("unexpected "+name)))
        raise SystemExit(stage.main(argv))


def evaluator_process(inbox,outbox,fault):
    sys.addaudithook(disconnected)
    key=Ed25519PrivateKey.generate()
    public=key.public_key().public_bytes_raw()
    with inbox,outbox:
        outbox.send(public)
        anchors,root,refs=inbox.recv()
        msg=match.evaluator_message(anchors,root,refs,evaluator_key=public)
        body=json.loads(msg.removeprefix(match.DOMAIN))
        if fault:
            body=dict(body,run_id="f"*32)
        presented=match.DOMAIN+owner.encode(body)
        outbox.send(dict(body=body,signature=key.sign(presented).hex(),pid=os.getpid()))


def reap(proc):
    if proc.is_alive():
        proc.terminate()
    proc.join(2)
    if proc.is_alive():
        proc.kill()
        proc.join()
    proc.close()


def wait_ready(folder,proc):
    end=time.monotonic()+15
    while not (folder/"ready.json").is_file():
        assert proc.is_alive() and time.monotonic()<end, "stage failed before publishing the native marker"
        time.sleep(.02)
    return json.loads((folder/"ready.json").read_bytes())


@pytest.mark.parametrize("case",["matched","wrong_run"])
def test_native_staging(batch,tmp_path,case):
    path,g,authority,enroller=batch
    plan=json.loads(path.read_bytes())
    plan["execution"]=match.sdk.manifest_contract()
    path.write_bytes(owner.encode(plan))
    g["plan_sha256"]=owner.digest(path.read_bytes())
    setup=checked(batch)
    raw_grant=owner.encode(g)
    policy=owner.encode(dict(setup.base,book_id="b"*32,local_book_file=[0,1]))
    release=owner.encode(dict(purpose=match.sdk.PURPOSE,plan_sha256=g["plan_sha256"],grant_sha256=owner.digest(raw_grant),
                              policy_sha256=owner.digest(policy),not_before=g["not_before"],expires_at=g["expires_at"]))
    a=stage.handoff.Anchors(path,authority.public_key().public_bytes_raw(),raw_grant,authority.sign(owner.GRANT_DOMAIN+raw_grant),
        owner.digest(raw_grant),owner.digest(policy),owner.digest(release),authority.sign(match.sdk.DOMAIN+release))
    detached=tmp_path/"test-references"
    detached.mkdir(mode=0o700)
    for name,raw in (("grant.json",raw_grant),("grant.sig",a.grant_signature),("release.json",release),
                     ("release.sig",a.release_signature),("policy.json",policy)):
        (detached/name).write_bytes(raw)
    ctx=multiprocessing.get_context("spawn")
    rx,child_tx=ctx.Pipe(False)
    child_rx,tx=ctx.Pipe(False)
    folder=tmp_path/stage.STAGE
    with ExitStack() as end:
        ev=ctx.Process(target=evaluator_process,args=(child_rx,child_tx,case=="wrong_run"))
        ev.start()
        end.callback(reap,ev)
        child_rx.close()
        child_tx.close()
        end.callback(rx.close)
        end.callback(tx.close)
        assert rx.poll(10)
        public=rx.recv()
        argv=["--plan",str(path),"--references-dir",str(detached),"--authority-key",a.authority_key.hex(),
              "--grant-sha256",a.grant_sha256,"--release-sha256",a.release_sha256,"--policy-sha256",a.policy_sha256,
              "--evaluator-key",public.hex()]
        supervisor=ctx.Process(target=supervisor_process,args=(argv,))
        supervisor.start()
        end.callback(reap,supervisor)
        request=wait_ready(folder,supervisor)
        sid=next(iter(setup.roster))
        root=tmp_path/"runs"/sid
        marker=json.loads((root/"run_identity.json").read_bytes())
        assert request==dict(mode=stage.MODE,slot=sid,plan_sha256=g["plan_sha256"],
                             run_id=marker["run_id"],identity_hash=marker["identity_hash"])
        with (root/".run.lock").open() as lock, pytest.raises(BlockingIOError):
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        enrollment=owner.encode(dict(version="g6_slot_enrollment_v2",plan_sha256=g["plan_sha256"],policy_sha256=a.policy_sha256,
            unit_id=setup.roster[sid],slot_id=sid,arm=setup.slots[sid]["arm"],run_id=request["run_id"],
            identity_hash=request["identity_hash"],book_id="b"*32,not_before=g["not_before"],expires_at=g["expires_at"]))
        esig=enroller.sign(owner.receipt.DOMAIN+enrollment)
        refs=match.SDKReferences(release,policy,enrollment,esig)
        tx.send((a,root,refs))
        assert rx.poll(10)
        peer=rx.recv()
        assert peer["pid"]==ev.pid and len({ev.pid,supervisor.pid,os.getpid()})==3
        stage.atomic_json(folder/"reply.json",dict(run_id=request["run_id"],enrollment_hex=enrollment.hex(),
                    enrollment_signature=esig.hex(),evaluator_signature=peer["signature"]))
        supervisor.join(10)
        ev.join(10)
        assert ev.exitcode==0 and supervisor.exitcode==(0 if case=="matched" else 2)
        status=json.loads((folder/"status.json").read_bytes())
        assert status["supervisor_pid"]==supervisor.pid and not status["dispatchable"]
        first,*rest=status["rows"]
        assert [r["slot"] for r in status["rows"]]==list(setup.roster)
        assert first["run_id"]==request["run_id"] and first["identity_hash"]==request["identity_hash"]
        msg=match.DOMAIN+owner.encode(peer["body"])
        owner.check_signature(public,msg,bytes.fromhex(peer["signature"]))
        expected=json.loads(match.evaluator_message(a,root,refs,evaluator_key=public).removeprefix(match.DOMAIN))
        assert peer["body"]==(expected if case=="matched" else dict(expected,run_id="f"*32))
        if case=="matched":
            assert status["status"]=="PREPARATION_COMPLETE_NO_DISPATCH" and all(r["status"]=="NOT_STAGED_SCOPE" for r in rest)
            assert first["receipt"]==dict(status="IDENTITY_MATCHED_NO_DISPATCH",dispatchable=False,slot=sid,
                                          run_id=request["run_id"],statement_sha256=owner.digest(msg))
        else:
            assert all(r["status"]=="NOT_STARTED_BATCH_STOP" for r in rest) and status["status"]=="BATCH_STOP_NO_DISPATCH"
            assert first["status"]=="FAILED" and first["failure_stage"]=="verify_shared_identity"
            assert first["reason"]=="SIGNATURE_REJECTED" and "receipt" not in first
            assert peer["body"]["run_id"]!=request["run_id"]
        assert {p.name for p in root.iterdir()}=={".run.lock","run_identity.json"}
        assert list(root.parent.iterdir())==[root]
        assert {p.name for p in tmp_path.iterdir()}=={stage.STAGE,"runs",path.name,detached.name}
        assert stage.main(argv)==2 and json.loads((folder/"status.json").read_bytes())==status
        with (root/".run.lock").open() as lock:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        stage.atomic_json(tmp_path/"public-proof.json",dict(evaluator_key=public.hex(),**peer))
