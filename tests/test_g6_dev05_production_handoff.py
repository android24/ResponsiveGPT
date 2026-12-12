from contextlib import closing, contextmanager
from dataclasses import replace
import json
import multiprocessing
import os
import sqlite3
import time
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from responsivegpt.interface import g6_cloud_development as native
from scripts import g6_dev05_production_handoff as prod
from scripts.audit_g6_dev05_evaluator_handoff import guard
from tests.test_g6_dev05_owner_setup import batch, template
from tests.test_g6_sdk_release import kit


def owner_attest(pipe,access,root):
    import sys
    sys.addaudithook(guard)
    with pipe:
        key = Ed25519PrivateKey.generate()
        public = key.public_key().public_bytes_raw()
        pipe.send(public)
        if not pipe.poll(20):
            raise TimeoutError("missing test endorsement")
        with patch.object(prod,"deployment_key",return_value=access.anchors.authority_key):
            pipe.send(prod.attest_on_owner(access,root,public,pipe.recv_bytes(64),key.sign))
        if pipe.poll(60):
            pipe.recv_bytes(8)


@pytest.fixture
def staged(batch,monkeypatch):
    _,grant,authority,_ = batch
    grant["expires_at"] = grant["not_before"]+18000
    with contextmanager(kit.__wrapped__)(batch) as (root,run,cfg,access):
        a = access.anchors
        path = a.plan.with_name("batch-started.json")
        old = path.read_bytes()
        claim = dict(json.loads(old),execution_kind=prod.sdk.PRODUCTION_CHECK,
                     power_guard=dict(caffeinate_pid=os.getpid(),assertions=["PreventSystemSleep","PreventUserIdleSystemSleep"],
                                      initial_sleep_offset_s=0,initial_power=dict(source="AC Power",battery_percent=75,
                                                                                   minimum_battery_percent=20)))
        raw = prod.owner.encode(claim)
        path.write_bytes(raw)
        access = replace(access,batch_claim_sha256=prod.owner.digest(raw))
        monkeypatch.setattr(prod,"deployment_key",lambda:a.authority_key)
        ctx = multiprocessing.get_context("spawn")
        rx,tx = ctx.Pipe()
        child = ctx.Process(target=owner_attest,args=(tx,access,root))
        try:
            child.start()
            tx.close()
            assert rx.poll(20)
            key = rx.recv()
            statement = prod.identity.evaluator_message(a,root,prod.references(a,root),evaluator_key=key)
            sign = lambda access: authority.sign(prod.endorsement_message(access,statement))
            requested = native.execute_slot(a.plan,a.plan.with_name("authorization.json"),root.name,
                supervised=prod.StagedRequest(run,access,key))
            assert not requested["dispatchable"] and requested["status"]=="AWAITING_PRODUCTION_ENDORSEMENT"
            endorsement = authority.sign(bytes.fromhex(requested["message_hex"]))
            rx.send_bytes(endorsement)
            assert rx.poll(20)
            proof = rx.recv()
            assert proof.pid==child.pid and child.is_alive()
            packet = prod.PublicPacket(access,key,proof,endorsement)
            yield prod.StagedCheck(run,packet),cfg,sign,old
        finally:
            if child.is_alive():
                rx.send_bytes(b"done")
                child.join(3)
            rx.close()
            tx.close()
            if child.is_alive():
                child.kill()
                child.join()
            child.close()


def check(stage):
    a = stage.packet.access.anchors
    return native.execute_slot(a.plan,a.plan.with_name("authorization.json"),stage.owned.path.name,supervised=stage)


def unchanged(stage):
    a = stage.packet.access.anchors
    with closing(sqlite3.connect(a.plan.with_name(prod.owner.money.BOOK))) as db:
        assert db.execute("SELECT count(*) FROM charges").fetchone()==(0,)
        assert db.execute("SELECT count(*) FROM enrollments").fetchone()==(0,)
        assert not db.execute("SELECT name FROM sqlite_master WHERE name='sdk_roles'").fetchone()
    root = stage.owned.path
    with closing(sqlite3.connect(root/"requests.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM attempts").fetchone()==(0,)
    assert not any((root/name).exists() for name in ("execution.sqlite","evaluation","worker_state.json"))


def test_both_native_roles_match_detached_owner_without_dispatch(staged,monkeypatch):
    stage,cfg,_,_ = staged
    def forbidden(*args,**kwargs):
        pytest.fail("crossed the production pre-dispatch boundary")
    monkeypatch.setattr(native,"check_readiness",forbidden)
    monkeypatch.setattr(prod.runtime,"build_role_chat",forbidden)
    got = check(stage)
    assert got["dispatchable"] is False and got["status"]=="VERIFIED_PRE_DISPATCH_ONLY"
    assert got["fast"]["pid"]!=got["slow"]["pid"] and got["fast"]["run_id"]==stage.owned.run_id
    assert got["slow"]==dict(got["fast"],role="slow",pid=got["slow"]["pid"])
    assert len({os.getppid(),got["fast"]["pid"],got["slow"]["pid"],got["fast"]["evaluator_pid"]})==4
    with pytest.raises(PermissionError,match="no dispatchable production"):
        prod.runtime.model_components(stage.owned.path,stage.owned.run_id,stage.owned.identity_hash,cfg,
                                      role="fast",sdk_release=stage.packet.access)
    unchanged(stage)
    batch_root = stage.owned.path.parent.parent
    (batch_root/"public-test-receipt.json").write_text(json.dumps(got,indent=2))
    p = stage.packet
    request = prod.signature_request(p.access.anchors.plan,p.access.anchors.plan.with_name("authorization.json"),
        stage.owned.path.name,prod.StagedRequest(stage.owned,p.access,p.evaluator_key))
    (batch_root/"public-test-proof.json").write_text(json.dumps(dict(test_keys_only=True,
        request=request,authority_public=p.access.anchors.authority_key.hex(),endorsement=p.endorsement.hex(),
        evaluator_public=p.evaluator_key.hex(),owner_signature=p.evaluator_proof.signature.hex(),
        owner_pid=p.evaluator_proof.pid,observed_after=dict(charges=0,enrollments=0,attempts=0,sdk_roles_table=False,
                                                          execution_db=False)),indent=2))


@pytest.mark.parametrize("fault",["foreign_root","sdk_as_endorsement","foreign_evaluator","offline_marker",
                                   "expired","insufficient_funding","stop","closed_lock","missing_book",
                                   "unsettled","exhausted","stale_owner","invalid_power_record"])
def test_predispatch_rejections(staged,batch,monkeypatch,fault):
    stage,cfg,sign,old = staged
    p = stage.packet
    a = p.access.anchors
    book = a.plan.with_name(prod.owner.money.BOOK)
    if fault=="foreign_root":
        monkeypatch.setattr(prod,"deployment_key",lambda:b"x"*32)
    elif fault=="sdk_as_endorsement":
        p = replace(p,endorsement=a.release_signature)
    elif fault=="foreign_evaluator":
        p = replace(p,evaluator_proof=a.release_signature)
    elif fault in ("offline_marker","invalid_power_record"):
        if fault=="invalid_power_record":
            old = prod.owner.encode(dict(json.loads(old),execution_kind=prod.sdk.PRODUCTION_CHECK,
                                         power_guard={"not_a_native_guard":True}))
        a.plan.with_name("batch-started.json").write_bytes(old)
        access = replace(p.access,batch_claim_sha256=prod.owner.digest(old))
        p = replace(p,access=access,endorsement=sign(access))
        with pytest.raises(PermissionError,match="production claim required"):
            access.open(stage.owned.path,cfg,"fast",stage.owned.run_id,stage.owned.identity_hash,production_check_only=True)
    elif fault=="expired":
        monkeypatch.setattr(time,"time",lambda:json.loads(a.grant)["expires_at"]+1)
    elif fault=="insufficient_funding":
        raw = prod.owner.encode(dict(json.loads(a.grant),covered_nano_usd=1))
        a = replace(a,grant=raw,grant_sha256=prod.owner.digest(raw),
                    grant_signature=batch[2].sign(prod.owner.GRANT_DOMAIN+raw))
        p = replace(p,access=replace(p.access,anchors=a))
    elif fault=="stop":
        with closing(sqlite3.connect(book)) as db:
            db.execute("UPDATE owner SET stop='existing stop'")
            db.commit()
    elif fault=="closed_lock":
        stage.owned.close()
    elif fault=="stale_owner":
        # A valid owner signature is not sufficient after the external owner is gone.
        for child in multiprocessing.active_children():
            if child.pid==p.evaluator_proof.pid:
                child.terminate()
                child.join()
    elif fault in ("unsettled","exhausted"):
        with closing(sqlite3.connect(book)) as db:
            db.execute("INSERT INTO charges VALUES(?,?,?,?,?,?)",("previous","other","unit","a",300000,
                       None if fault=="unsettled" else 300000))
            db.commit()
    else:
        book.rename(book.with_suffix(".held"))
    reasons = dict(foreign_root="foreign production authority",sdk_as_endorsement="detached signature refused",
        foreign_evaluator="separate evaluator proof",offline_marker="detached signature refused",
        invalid_power_record="detached signature refused",
        expired="grant outside window",insufficient_funding="invalid rates, caps or attested funding",
        stop="stopped production book",closed_lock="native run lock not owned",missing_book="missing or redirected",
        unsettled="unsettled charge",exhausted="production cap exhausted",stale_owner="owner evaluator is not available")
    with pytest.raises(PermissionError,match=reasons[fault]):
        check(replace(stage,packet=p))
    if fault not in ("sdk_as_endorsement","foreign_evaluator","stale_owner"):
        request_reason = "production claim required" if fault in ("offline_marker","invalid_power_record") else reasons[fault]
        with pytest.raises(PermissionError,match=request_reason):
            native.execute_slot(a.plan,a.plan.with_name("authorization.json"),stage.owned.path.name,
                                supervised=prod.StagedRequest(stage.owned,p.access,p.evaluator_key))
    if fault not in ("missing_book","unsettled","exhausted"):
        unchanged(stage)
