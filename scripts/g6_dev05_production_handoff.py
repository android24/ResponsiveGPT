"""Pre-dispatch branch of the native slot entry. No signer, target resolver or SDK client."""
from contextlib import closing
from dataclasses import dataclass
import json
import multiprocessing
import os
from pathlib import Path
import sqlite3
import stat
import time

from responsivegpt.application import g6_cloud_runtime as runtime, g6_sdk_release as sdk
from scripts import g6_dev05_shared_identity as identity

owner, require = identity.owner, identity.require
DOMAIN = b"ResponsiveGPT/DEV05/production-slot/pre-dispatch-only/v1\0"
OWNER_DOMAIN = b"ResponsiveGPT/DEV05/evaluator/public-readiness-only/v1\0"


def deployment_key():
    # Independent of the plan, its issuer field, CLI, credential environment and run directory.
    path = Path("/etc").resolve()/"responsivegpt"/"dev05-authority.pub"
    require(path==path.resolve() and path.is_file(),"no installed DEV-05 production trust anchor")
    for item in (path.parent,path):
        st = item.stat()
        require(st.st_uid==0 and not st.st_mode & (stat.S_IWGRP|stat.S_IWOTH),"untrusted production key installation")
    key = owner.receipt.read(path)
    require(len(key)==32,"expected a raw Ed25519 public key")
    return key


def references(a,root):
    return identity.SDKReferences(*(owner.receipt.read(p) for p in (a.plan.with_name("authorization.json"),
        a.plan.with_name(owner.money.POLICY),root/owner.receipt.RECEIPT,root/owner.receipt.SIGNATURE)))


def endorsement_message(access,statement):
    return DOMAIN+owner.encode(dict(statement=owner.digest(statement),batch_claim=access.batch_claim_sha256,
        slot_claim=access.slot_claim_sha256,owner_pid=access.owner_pid,roles=["fast","slow"],
        verifier=owner.digest(Path(__file__).read_bytes())))


@dataclass(frozen=True)
class OwnerReady:
    pid: int
    signature: bytes


def owner_message(challenge,pid):
    return OWNER_DOMAIN+owner.encode(dict(challenge_sha256=owner.digest(challenge),evaluator_pid=pid))


def attest_on_owner(access,root,key,endorsement,sign):
    """Owner service keeps its signing key. Only a proof about public bindings leaves it."""
    a = access.anchors
    require(a.authority_key==deployment_key(),"foreign production authority")
    sdk.checked_manifest(a)
    batch = json.loads(sdk.pinned(a.plan.with_name("batch-started.json"),access.batch_claim_sha256))
    pid = os.getpid()
    require(batch.get("execution_kind")==sdk.PRODUCTION_CHECK and pid not in
            (batch["supervisor_pid"],access.owner_pid),"separate production evaluator required")
    statement = identity.evaluator_message(a,root,references(a,root),evaluator_key=key)
    challenge = endorsement_message(access,statement)
    owner.check_signature(a.authority_key,challenge,endorsement)
    msg = owner_message(challenge,pid)
    proof = sign(msg)
    owner.check_signature(key,msg,proof)
    return OwnerReady(pid,proof)


@dataclass(frozen=True)
class PublicPacket:
    access: sdk.SDKRelease
    evaluator_key: bytes
    evaluator_proof: OwnerReady
    endorsement: bytes


def check_unused_slot(a,root,run,unit,*,window_seconds=18000):
    grant = json.loads(a.grant)
    require(grant["expires_at"]-grant["not_before"]==window_seconds,
            "not the registered grant window")
    with closing(sqlite3.connect((root/"requests.sqlite").as_uri()+"?mode=ro",uri=True)) as journal:
        require(not journal.execute("SELECT 1 FROM attempts LIMIT 1").fetchone(),"used slot journal")
    with closing(sqlite3.connect(a.plan.with_name(owner.money.BOOK).as_uri()+"?mode=ro",uri=True)) as book:
        policy = json.loads(sdk.pinned(a.plan.with_name(owner.money.POLICY),a.policy_sha256))
        require(book.execute("SELECT policy,book_id,stop FROM owner").fetchall()==
                [(a.policy_sha256,policy["book_id"],None)],"foreign or stopped production book")
        require(not book.execute("SELECT 1 FROM charges WHERE actual IS NULL OR actual<0 OR slot=? LIMIT 1",
                (root.name,)).fetchone(),"used slot or unsettled charge")
        require(not book.execute("SELECT 1 FROM enrollments WHERE slot=? OR run_id=? LIMIT 1",
                (root.name,run)).fetchone(),"slot already consumed")
        batch_cost,unit_cost = book.execute("SELECT COALESCE(SUM(actual),0),"
            "COALESCE(SUM(CASE WHEN unit=? THEN actual ELSE 0 END),0) FROM charges",(unit,)).fetchone()
        require(batch_cost<policy["batch_cap"] and unit_cost<policy["unit_cap"],"production cap exhausted")


@dataclass(frozen=True)
class RoleCheck:
    packet: PublicPacket
    trusted_key: bytes

    def verify(self,root,cfg,role,run,marker):
        p = self.packet
        require(type(p) is PublicPacket and type(p.access) is sdk.SDKRelease,"production packet required")
        a = p.access.anchors
        require(a.authority_key==self.trusted_key,"foreign production authority")
        root = Path(root)
        statement = identity.evaluator_message(a,root,references(a,root),evaluator_key=p.evaluator_key)
        challenge = endorsement_message(p.access,statement)
        owner.check_signature(self.trusted_key,challenge,p.endorsement)
        ready = p.evaluator_proof
        require(type(ready) is OwnerReady and type(ready.pid) is int and ready.pid>0 and
                ready.pid not in (p.access.owner_pid,os.getpid(),os.getppid()),"separate evaluator proof required")
        owner.check_signature(p.evaluator_key,owner_message(challenge,ready.pid),ready.signature)
        try:
            os.kill(ready.pid,0)
        except OSError:
            raise PermissionError("owner evaluator is not available") from None
        receipt = p.access.open(root,cfg,role,run,marker,production_check_only=True)
        body = json.loads(statement[len(identity.DOMAIN):])
        require((body["run_id"],body["identity_hash"])==(run,marker),"foreign run identity")
        check_unused_slot(a,root,run,body["unit"])
        return dict(receipt,evaluator_pid=ready.pid,owner_statement_sha256=owner.digest(statement),dispatchable=False)


@dataclass(frozen=True)
class StagedCheck:
    owned: identity.RunDirectory
    packet: PublicPacket


@dataclass(frozen=True)
class StagedRequest:
    owned: identity.RunDirectory
    access: sdk.SDKRelease
    evaluator_key: bytes


def signature_request(path,authorization,sid,stage):
    """Prepare exactly the public bytes to be endorsed, without collecting a signature or claiming a role."""
    owned,access = stage.owned,stage.access
    trusted = deployment_key()
    require(type(access) is sdk.SDKRelease and access.anchors.authority_key==trusted,"foreign production authority")
    a = access.anchors
    root = a.plan.parent/"runs"/sid
    require(type(owned) is identity.RunDirectory and owned.path==root and (Path(path),Path(authorization))==
            (a.plan,a.plan.with_name("authorization.json")),"foreign staged slot")
    setup,_,_ = sdk.checked_manifest(a)
    require(sid in setup.slots,"unregistered production slot")
    body = identity.owned_binding(a,owned,references(a,root),stage.evaluator_key)
    cfg = sdk.config_for(setup,setup.slots[sid],a)
    access.open(root,cfg,"fast",owned.run_id,owned.identity_hash,production_check_only=True)
    check_unused_slot(a,root,owned.run_id,body["unit"])
    msg = endorsement_message(access,identity.DOMAIN+owner.encode(body))
    return dict(status="AWAITING_PRODUCTION_ENDORSEMENT",dispatchable=False,slot=sid,
                run_id=owned.run_id,release=a.release_sha256,message_hex=msg.hex())


def check_slot(path,authorization,sid,stage):
    p,owned = stage.packet,stage.owned
    trusted = deployment_key()
    require(type(p) is PublicPacket and type(p.access) is sdk.SDKRelease and
            p.access.anchors.authority_key==trusted,"foreign production authority")
    a = p.access.anchors
    root = a.plan.parent/"runs"/sid
    require(type(owned) is identity.RunDirectory and owned.path==root and
            (Path(path),Path(authorization))==(a.plan,a.plan.with_name("authorization.json")),"foreign staged slot")
    setup,_,_ = sdk.checked_manifest(a)
    require(sid in setup.slots,"unregistered production slot")
    cfg = sdk.config_for(setup,setup.slots[sid],a)
    identity.owned_binding(a,owned,references(a,root),p.evaluator_key)
    check = RoleCheck(p,trusted)
    def fast():
        return runtime.model_components(root,owned.run_id,owned.identity_hash,cfg,role="fast",handoff_only=check)
    first = fast()
    claim = json.loads(sdk.pinned(root.parent.parent/(sid+".started.json"),p.access.slot_claim_sha256))
    ctx = multiprocessing.get_context("spawn")
    rx,tx = ctx.Pipe(False)
    child = ctx.Process(target=runtime.slow_worker,args=(tx,str(root),owned.run_id,owned.identity_hash,cfg),
                        kwargs=dict(handoff_only=check))
    def remaining():
        return max(0,min(claim["deadline_wall_s"]-sdk.wall_seconds(),setup.g["expires_at"]-time.time(),30))
    try:
        child.start()
        tx.close()
        require(rx.poll(remaining()),"slow role pre-dispatch timeout")
        slow = rx.recv()
        child.join(remaining())
        require(child.exitcode==0 and slow==dict(first,role="slow",pid=child.pid) and child.pid!=os.getpid(),
                "slow role did not verify the same owner/release")
        require(fast()==first,"handoff changed while checking slow role")
        return dict(status="VERIFIED_PRE_DISPATCH_ONLY",dispatchable=False,fast=first,slow=slow)
    finally:
        rx.close()
        tx.close()
        if child.pid is not None:
            if child.is_alive():
                child.terminate()
                child.join(2)
            if child.is_alive():
                child.kill()
            child.join()
        child.close()
