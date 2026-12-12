from contextlib import closing, contextmanager
from dataclasses import replace
import json
import multiprocessing
import os
import sys
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from scripts import g6_dev05_frame_evaluation as frame
from scripts import g6_dev05_shared_identity as match
from scripts.audit_g6_dev05_evaluator_handoff import guard
from tests.test_g6_dev05_owner_setup import batch, template

ev, owner, sdk = match.ev, match.owner, match.sdk


@contextmanager
def staged(batch, *, index=0, edit_plan=None, edit_identity=None):
    path, initial, authority, enrollment_key = batch
    public = lambda k: k.public_key().public_bytes_raw()
    plan = json.loads(path.read_bytes())
    plan["execution"] = sdk.manifest_contract()
    # Re-sign the altered bytes in counterexamples: a correct digest alone must not pass.
    if edit_plan:
        edit_plan(plan)
    if path.read_bytes()!=owner.encode(plan):
        path.write_bytes(owner.encode(plan))
    plan_hash = owner.digest(path.read_bytes())
    grant = dict(initial, plan_sha256=plan_hash)
    raw_grant = owner.encode(grant)
    policy = owner.encode(dict(version="g6_dev05_native_money_v2",model=plan["binding"]["chat_model"],
        plan_sha256=plan_hash,preparation_grant_sha256=owner.digest(raw_grant),
        enrollment_key_sha256=owner.digest(public(enrollment_key)),book_id="b"*32,local_book_file=[0,1],
        slots={s["slot_id"]:s["unit_id"] for s in plan["slots"]},
        **{k:grant[k] for k in ("input_rate","output_rate","slot_cap","unit_cap","batch_cap")}))
    policy_hash = owner.digest(policy)
    release_body = dict(purpose=sdk.PURPOSE, plan_sha256=plan_hash, grant_sha256=owner.digest(raw_grant),
                        policy_sha256=policy_hash, not_before=grant["not_before"], expires_at=grant["expires_at"])
    release = owner.encode(release_body)
    anchors = match.Anchors(path, public(authority), raw_grant, authority.sign(owner.GRANT_DOMAIN+raw_grant),
        owner.digest(raw_grant), policy_hash, owner.digest(release), authority.sign(sdk.DOMAIN+release))
    slot = plan["slots"][index]
    sid = slot["slot_id"]
    cfg = owner.normalize_config(slot["public_execution"],binding=plan["binding"],plan_path=path,plan_sha256=plan_hash,
        authorization_path=path.with_name("authorization.json"),authorization_sha256=anchors.release_sha256,
        slot_id=sid,scope=plan["scope"],slot=slot)
    identity = ev.study_identity(cfg, ev.public_study(cfg,slot))
    if edit_identity:
        edit_identity(identity)
    with closing(match.RunDirectory(path.parent/"runs"/sid,identity=identity)) as run:
        enrollment = owner.encode(dict(version="g6_slot_enrollment_v2", plan_sha256=plan_hash, policy_sha256=policy_hash,
            unit_id=slot["unit_id"],slot_id=sid,arm=slot["arm"],run_id=run.run_id,identity_hash=run.identity_hash,
            book_id="b"*32,not_before=grant["not_before"],expires_at=grant["expires_at"]))
        refs = match.SDKReferences(release,policy,enrollment,enrollment_key.sign(owner.receipt.DOMAIN+enrollment))
        key = Ed25519PrivateKey.generate()
        yield SimpleNamespace(anchors=anchors, run=run, refs=refs, key=key, pub=public(key), slot=slot)


def message(c):
    return match.evaluator_message(c.anchors,c.run.path,c.refs,evaluator_key=c.pub)


def verify(c,sig):
    return match.verify_shared_identity(c.anchors,c.run,c.refs,evaluator_key=c.pub,evaluator_signature=sig)


def sign_from_public_files(inbox,outbox):
    sys.addaudithook(guard)
    key=Ed25519PrivateKey.generate()
    public=key.public_key().public_bytes_raw()
    with inbox,outbox:
        outbox.send((os.getpid(),public))
        while True:
            args=inbox.recv()
            if args is None:
                return
            outbox.send(key.sign(match.evaluator_message(*args,evaluator_key=public)))


@pytest.fixture
def independent_evaluator():
    ctx=multiprocessing.get_context("spawn")
    rx,child_tx=ctx.Pipe(False)
    child_rx,tx=ctx.Pipe(False)
    worker=ctx.Process(target=sign_from_public_files,args=(child_rx,child_tx))
    worker.start()
    child_rx.close()
    child_tx.close()
    try:
        assert rx.poll(10)
        pid,public=rx.recv()
        assert pid==worker.pid!=os.getpid()
        yield tx,rx,pid,public
        tx.send(None)
        worker.join(10)
        assert worker.exitcode==0
    finally:
        tx.close()
        rx.close()
        if worker.is_alive():
            worker.terminate()
        worker.join()
        worker.close()


def test_ten_native_identities_no_dispatch(batch,tmp_path,independent_evaluator):
    witnesses = []
    initial = batch[0].read_bytes()
    catalog = ev.public_catalog()
    tx,rx,pid,public=independent_evaluator
    for index,(sid,row) in enumerate(catalog.items()):
        # One temporary plan and no new target, release file, ledger or runtime.
        with staged(batch,index=index) as c:
            c.pub = public
            tx.send((c.anchors,c.run.path,c.refs))
            assert rx.poll(10)
            signed = rx.recv()
            msg = message(c)
            body = json.loads(msg.removeprefix(match.DOMAIN))
            require_same = dict(slot=sid,unit=row["unit"],arm=row["arm"],context=row["context"],
                                commitment=row["commitment"],run_id=c.run.run_id,identity_hash=c.run.identity_hash)
            assert all(body[k]==v for k,v in require_same.items())
            res = verify(c,signed)
            assert res == dict(status="IDENTITY_MATCHED_NO_DISPATCH",dispatchable=False,slot=sid,
                               run_id=c.run.run_id,statement_sha256=owner.digest(msg))
            witnesses.append(dict(body=body,signature=signed.hex(),verdict=res))
            assert {p.name for p in c.run.path.iterdir()}=={".run.lock","run_identity.json"}
    assert len({r["body"]["plan_sha256"] for r in witnesses})==1
    assert len({r["body"]["run_id"] for r in witnesses})==10
    assert {p.name for p in tmp_path.iterdir()}=={"development-plan.json","runs"}
    assert owner.digest(initial)!=witnesses[0]["body"]["plan_sha256"]
    # Only evaluator identity signatures and public bindings are retained, never SDK/grant credentials.
    (tmp_path/"identity-witnesses.json").write_bytes(owner.encode(dict(
        evaluator_pid=pid,owner_pid=os.getpid(),evaluator_key=public.hex(),witnesses=witnesses)))


@pytest.mark.parametrize("field",["plan_sha256","unit","arm","slot","context","commitment","run_id","identity_hash",
                                  "draw_sha256","public_slot_sha256","marker_sha256","enrollment_sha256","sdk_release_sha256"])
def test_valid_evaluator_signature_for_other_identity_refused(batch,field):
    with staged(batch) as c:
        body = json.loads(message(c).removeprefix(match.DOMAIN))
        body[field]="foreign"
        with pytest.raises(PermissionError,match="signature"):
            verify(c,c.key.sign(match.DOMAIN+owner.encode(body)))


@pytest.mark.parametrize("domain",[frame.DOMAIN,ev.DOMAIN,ev.handoff.DOMAIN,sdk.DOMAIN,owner.receipt.DOMAIN])
def test_foreign_purpose_is_not_evaluator_proof(batch,domain):
    with staged(batch) as c:
        sig = c.key.sign(domain+message(c).removeprefix(match.DOMAIN))
        with pytest.raises(PermissionError,match="signature"):
            verify(c,sig)


@pytest.mark.parametrize("domain",[frame.DOMAIN,ev.DOMAIN,ev.handoff.DOMAIN,match.DOMAIN])
def test_identity_only_domains_cannot_sign_sdk_release(batch,domain):
    with staged(batch) as c:
        c.anchors=replace(c.anchors,release_signature=batch[2].sign(domain+c.refs.release))
        with pytest.raises(PermissionError,match="signature"):
            message(c)


def test_no_send_purpose_in_sdk_envelope_still_denied(batch):
    with staged(batch) as c:
        raw = owner.encode(dict(json.loads(c.refs.release),purpose="verify_two_roles_without_dispatch_v1"))
        c.anchors=replace(c.anchors,release_sha256=owner.digest(raw),release_signature=batch[2].sign(sdk.DOMAIN+raw))
        c.refs=replace(c.refs,release=raw)
        with pytest.raises(PermissionError,match="SDK release identity"):
            message(c)


@pytest.mark.parametrize("field",["run_id","identity_hash","slot_id","unit_id","arm","plan_sha256","policy_sha256","book_id"])
def test_independently_signed_wrong_sdk_enrollment(batch,field):
    with staged(batch) as c:
        raw=owner.encode(dict(json.loads(c.refs.enrollment),**{field:"c"*32 if field=="book_id" else "foreign"}))
        c.refs=replace(c.refs,enrollment=raw,enrollment_signature=batch[3].sign(owner.receipt.DOMAIN+raw))
        with pytest.raises(PermissionError,match="enrollment identity"):
            message(c)


@pytest.mark.parametrize("fault",["roster","other_slot_config","old_plan","extra_field","execution_rules"])
def test_changed_plan_still_refused_when_repinned(batch,fault):
    def change(p):
        if fault=="roster":
            p["slots"][1:3]=p["slots"][1:3][::-1]
        elif fault=="other_slot_config":
            p["slots"][1]["public_execution"]["users"]=["other"]
        elif fault=="old_plan":
            del p["execution"]
        elif fault=="extra_field":
            p["unused"]=1
        else:
            p["execution"]["limits"]["seconds"]+=1
    with staged(batch,edit_plan=change) as c, pytest.raises(PermissionError):
        message(c)


@pytest.mark.parametrize("fault",["closed","wrong_lock","post_sign_change","frozen_context","aliased_evaluator",
                                  "wrong_evaluator_key","grant_expired","wrong_grant","duplicate_slot_key","changed_policy"])
def test_binding_requires_current_native_owner_and_trust(batch,monkeypatch,fault):
    def edit(i):
        if fault=="frozen_context":
            i["study"]["phases"][-1]["context_groups"]=["other"]
    with staged(batch,edit_identity=edit) as c:
        if fault=="closed":
            c.run.close()
        elif fault=="wrong_lock":
            lock=c.run.path/".run.lock"
            lock.rename(lock.with_suffix(".other"))
            lock.touch()
        elif fault=="post_sign_change":
            sig=c.key.sign(message(c))
            c.anchors.plan.write_bytes(c.anchors.plan.read_bytes()+b" ")
            with pytest.raises(PermissionError):
                verify(c,sig)
            return
        elif fault=="aliased_evaluator":
            c.pub=c.anchors.authority_key
        elif fault=="wrong_evaluator_key":
            sig=c.key.sign(message(c))
            c.pub=Ed25519PrivateKey.generate().public_key().public_bytes_raw()
            with pytest.raises(PermissionError):
                verify(c,sig)
            return
        elif fault=="grant_expired":
            monkeypatch.setattr(owner.time,"time",lambda:batch[1]["expires_at"])
        elif fault=="wrong_grant":
            c.anchors=replace(c.anchors,grant_signature=c.key.sign(owner.GRANT_DOMAIN+c.anchors.grant))
        elif fault=="changed_policy":
            c.refs=replace(c.refs,policy=owner.encode(dict(json.loads(c.refs.policy),book_id="c"*32)))
        elif fault=="duplicate_slot_key":
            raw=b'{"slot_id":"ignored",'+c.refs.enrollment[1:]
            c.refs=replace(c.refs,enrollment=raw,enrollment_signature=batch[3].sign(owner.receipt.DOMAIN+raw))
        if fault in ("closed","wrong_lock"):
            with pytest.raises(PermissionError,match="run lock not owned"):
                verify(c,c.key.sign(message(c)))
        else:
            with pytest.raises(PermissionError):
                message(c)


def test_genuine_evaluation_for_another_live_slot_fails(batch):
    with staged(batch,index=0) as first, staged(batch,index=1) as second:
        sig = first.key.sign(message(first))
        second.pub = first.pub
        with pytest.raises(PermissionError,match="signature"):
            verify(second,sig)


@pytest.mark.parametrize("role",["fast","slow"])
def test_match_is_not_an_sdk_lease(batch,role):
    with staged(batch) as c:
        verdict = verify(c,c.key.sign(message(c)))
        with pytest.raises(PermissionError,match="Explicit trusted SDK release required"):
            ev.handoff.runtime.model_components(c.run.path,c.run.run_id,c.run.identity_hash,{},
                                                role=role,sdk_release=verdict)
