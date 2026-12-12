from contextlib import closing, contextmanager, nullcontext
from dataclasses import asdict
import json
import multiprocessing
import os
from pathlib import Path
import sqlite3
import sys
import time
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from scripts import g6_dev05_predispatch_supervisor as sup
from scripts.audit_g6_dev05_evaluator_handoff import guard
from tests.test_g6_dev05_owner_setup import batch, template
from tests.test_g6_sdk_release import probe_inputs


def sign_service(a,sid,signers,fault):
    sys.addaudithook(guard)
    enrollment,authority,evaluator = (Ed25519PrivateKey.from_private_bytes(b) for b in signers)
    root = a.plan.parent/"runs"/sid
    def wait(name):
        end = time.monotonic()+20
        while not (root/name).exists() and time.monotonic()<end:
            time.sleep(.03)
        return json.loads(sup.read_packet(root/name))
    def answer(name,req,**fields):
        sup.native.atomic_json(root/name,dict(request_sha256=sup.owner.digest(sup.owner.encode(req)),**fields))
    req = wait("enrollment-request.json")
    setup,_,_ = sup.prod.sdk.checked_manifest(a)
    msg = setup.enrollment(sid,a.policy_sha256,authorization_sha256=a.release_sha256)
    assert bytes.fromhex(req["message_hex"])==msg
    answer("enrollment-reply.json",req,signature=enrollment.sign(msg if fault!="bad_enrollment" else b"foreign").hex())
    if fault=="bad_enrollment":
        return
    req = wait("endorsement-request.json")
    msg = bytes.fromhex(req["message_hex"])
    assert msg.startswith(sup.prod.DOMAIN)
    with patch.object(sup.prod,"deployment_key",return_value=a.authority_key):
        bundle = a.plan.with_name("check-bundle.json")
        challenge = sup.owner_challenge(bundle)[-1]
        assert challenge==msg
        result = sup.owner_reply(bundle,authority.sign(challenge),evaluator.sign)
    if fault=="stale_reply":
        result["request_sha256"]="1"*64
    elif fault=="bad_endorsement":
        result["endorsement"]=authority.sign(b"wrong").hex()
    sup.native.atomic_json(root/"owner-reply.json",result)
    until = time.monotonic()+20
    while time.monotonic()<until:
        if json.loads(sup.read_packet(a.plan.with_name("batch-status.json")))["status"]!="CHECK_IN_PROGRESS":
            return
        time.sleep(.05)
    raise TimeoutError("supervisor did not finalize")


@pytest.fixture
def fresh(batch,monkeypatch):
    path,terms,authority,signer = batch
    terms["expires_at"] = terms["not_before"]+18000
    setup,a = probe_inputs(batch)
    ev = Ed25519PrivateKey.generate()
    key = ev.public_key().public_bytes_raw()
    bundle = path.with_name("check-bundle.json")
    fields = {k:v.hex() if isinstance(v,bytes) else str(v) for k,v in asdict(a).items() if k!="authority_key"}
    fields.update(evaluator_key=key.hex(),permit=authority.sign(sup.permit_message(a,key)).hex())
    sup.native.atomic_json(bundle,fields)
    monkeypatch.setattr(sup.prod,"deployment_key",lambda:a.authority_key)
    power = dict(caffeinate_pid=os.getpid(),assertions=["PreventSystemSleep","PreventUserIdleSystemSleep"],
        initial_sleep_offset_s=0,initial_power=dict(source="AC Power",battery_percent=75,minimum_battery_percent=20))
    monkeypatch.setattr(sup.native,"hold_awake",lambda:nullcontext(power))
    monkeypatch.setattr(sup.native,"verify_awake",lambda p: p==power or pytest.fail("unexpected guard"))
    return a,setup,bundle,[s.private_bytes_raw() for s in (signer,authority,ev)]


@pytest.mark.parametrize("fault",["ok","bad_enrollment","bad_endorsement","stale_reply","damaged_receipt","timeout","cleanup"])
def test_first_slot_only(fresh,monkeypatch,fault):
    a,setup,bundle,keys = fresh
    sid = next(iter(setup.roster))
    base = a.plan.parent
    root = base/"runs"/sid
    popen = sup.subprocess.Popen
    def worker(cmd,**kw):
        assert cmd[:5]==[sys.executable,"-B","-m",sup.MODULE,"worker"]
        assert set(kw["env"])=={"PYTHONPATH","PYTHONDONTWRITEBYTECODE","OPENBLAS_NUM_THREADS"}
        return popen([*cmd[:3],"tests.g6_predispatch_worker",fault,a.authority_key.hex(),*cmd[5:]],**kw)
    monkeypatch.setattr(sup.subprocess,"Popen",worker)
    if fault=="cleanup":
        original = sup.native.hold_awake
        @contextmanager
        def failed_cleanup():
            with original() as power:
                yield power
            raise PermissionError("test cleanup failed")
        monkeypatch.setattr(sup.native,"hold_awake",failed_cleanup)
    peer = None
    try:
        if fault!="timeout":
            peer = multiprocessing.get_context("spawn").Process(target=sign_service,args=(a,sid,keys,fault))
            peer.start()
        if fault=="ok":
            receipt = sup.check_first(bundle,timeout_s=30)
            assert receipt["runs"][0]["receipt"]["status"]=="VERIFIED_PRE_DISPATCH_ONLY"
        else:
            with pytest.raises((PermissionError,sup.subprocess.TimeoutExpired,TimeoutError)):
                sup.check_first(bundle,timeout_s=2 if fault=="timeout" else 30)
    finally:
        if peer is not None:
            peer.join(5)
            if peer.is_alive():
                peer.kill()
                peer.join()
            assert peer.exitcode==0
            peer.close()
    report = json.loads(sup.read_packet(base/"batch-status.json"))
    assert report["dispatchable"] is False and report["scientific_support"]=="NOT_EVALUATED"
    assert [r["slot_id"] for r in report["runs"]]==list(setup.roster)
    assert report["runs"][1:]==[dict(slot_id=s,status="NOT_STARTED") for s in list(setup.roster)[1:]]
    assert [p.name for p in base.glob("*.started.json")]==[sid+".started.json"]
    assert set((base/"runs").iterdir()) <= {root}
    if fault=="ok":
        assert report==receipt and report["status"]=="FIRST_SLOT_CHECK_ONLY"
        assert report["runs"][0]["status"]=="VERIFIED_PRE_DISPATCH_ONLY"
    else:
        assert report["status"]=="STOPPED_NO_DISPATCH" and report["runs"][0]["status"]=="REFUSED"
        assert report["runs"][0]["failure_stage"]==dict(damaged_receipt="parent_receipt",
            cleanup="release_power_guard").get(fault,"worker_exchange")
    with pytest.raises(PermissionError,match="already used"):
        sup.check_first(bundle)
    with closing(sqlite3.connect((base/sup.owner.money.BOOK).as_uri()+"?mode=ro",uri=True)) as db:
        assert all(db.execute("SELECT COUNT(*) FROM "+t).fetchone()==(0,) for t in ("charges","enrollments"))
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='sdk_roles'").fetchone()
    if (root/"requests.sqlite").exists():
        with closing(sqlite3.connect((root/"requests.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
            assert db.execute("SELECT count(*) FROM attempts").fetchone()==(0,)
    assert not any((root/k).exists() for k in ("execution.sqlite","evaluation","worker_state.json"))


@pytest.mark.parametrize("fault",["missing_permit","foreign_evaluator","foreign_trust","used_book","existing_claim"])
def test_refuse_before_claim(fresh,monkeypatch,fault):
    a,setup,bundle,_ = fresh
    body = json.loads(bundle.read_bytes())
    if fault=="missing_permit":
        body["permit"]=a.release_signature.hex()
    elif fault=="foreign_evaluator":
        body["evaluator_key"]=(b"x"*32).hex()
    elif fault=="foreign_trust":
        monkeypatch.setattr(sup.prod,"deployment_key",lambda:b"x"*32)
    elif fault=="used_book":
        with closing(sqlite3.connect(setup.batch/sup.owner.money.BOOK)) as db:
            db.execute("UPDATE owner SET stop='existing stop'")
            db.commit()
    else:
        (setup.batch/(list(setup.roster)[-1]+".consumed.json")).touch()
    sup.native.atomic_json(bundle,body)
    with pytest.raises(PermissionError):
        sup.check_first(bundle)
    assert not any((setup.batch/n).exists() for n in ("runs","batch-status.json","batch-started.json"))
