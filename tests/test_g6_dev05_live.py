from contextlib import closing, ExitStack, contextmanager
from dataclasses import replace
import json
import multiprocessing
import os
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from responsivegpt.application import g6_dev05_live as live, g6_cloud_runtime as rt, g6_cloud_contract as contract
from responsivegpt.interface import g6_cloud_development as native
from responsivegpt.infrastructure.request_ledger import RequestLedger
from scripts import g6_dev05_launcher_handoff as launch, g6_dev05_production_handoff as prod
from scripts.prepare_g6_holdout import target_fingerprint
from tests.g6_disclosed_full_runner import fixture_clients, public_goal
from tests.test_g6_dev05_owner_setup import batch, checked, template

owner, sdk = live.owner, live.sdk
GOAL = public_goal("test")["test"]


@contextmanager
def local_boundary(a):
    catalog = live.public_catalog()
    for row in catalog.values():
        row["commitment"] = target_fingerprint(GOAL)
    with ExitStack() as stack:
        for module, attr, value in (
            (prod, "deployment_key", lambda:a.authority_key),
            (live, "public_catalog", lambda:catalog),
            (sdk, "verify_awake", lambda record:owner.require(sdk.production_guard_record(record), "wrong guard")),
            (contract, "verify_awake", lambda record:sdk.verify_awake(record)),
        ):
            stack.enter_context(patch.object(module, attr, value))
        yield


def no_network(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise AssertionError("external transport attempted")


def slow_child(pipe, root, run, identity, cfg, fault_spec=None, *, sdk_release):
    sys.addaudithook(no_network)
    with fixture_clients(Path(root), cfg), local_boundary(sdk_release.anchors):
        rt.slow_worker(pipe, root, run, identity, cfg, fault_spec, sdk_release=sdk_release)


class TestSlowProcess(rt.G6SlowProcess):
    __test__ = False
    entry = staticmethod(slow_child)


def learner(a, sid, pipe, rx, tx, batch_pin, slot_pin):
    sys.addaudithook(no_network)
    with pipe, rx, tx:
        key = pipe.recv_bytes(32)
        with local_boundary(a):
            setup, _, _ = sdk.checked_manifest(a, live_key=key)
            cfg = sdk.config_for(setup, setup.slots[sid], a)
            root = setup.batch/"runs"/sid
            with closing(launch.new_study_owner(root, cfg, launch.public_study(cfg, setup.slots[sid]))) as run:
                RequestLedger(root/"requests.sqlite", run_id=run.run_id, identity_hash=run.identity_hash,
                              run_limits=cfg["run_limits"]).close()
                pipe.send_bytes(b"staged")
                packet = json.loads(rx.recv_bytes(1024))
                access = live.LiveSDKRelease(a, os.getpid(), batch_pin, slot_pin, key, packet["evaluator_pid"],
                    bytes.fromhex(packet["channel_key"]), bytes.fromhex(packet["opening_signature"]))
                with fixture_clients(root,cfg), local_boundary(a), patch.object(rt,"G6SlowProcess",TestSlowProcess):
                    for bad in (replace(access,opening_signature=b"?"*64), replace(access,evaluator_pid=os.getpid())):
                        with pytest.raises(PermissionError):
                            rt.model_components(root,run.run_id,run.identity_hash,cfg,role="fast",sdk_release=bad)
                    assert not (root/"peer.jsonl").exists()
                    stage = live.LiveStage(run, access, rx, tx)
                    result = native.execute_slot(a.plan, a.plan.with_name("authorization.json"), sid, supervised=stage)
                    assert result["technical_complete"]
                    with pytest.raises(PermissionError, match="owner-only"):
                        (setup.batch/"evaluator-private"/run.run_id/"frozen.json").read_bytes()
                pipe.send_bytes(owner.encode(packet))


def evaluator(access, root, seed, inbox, outbox, test_draw, receipt):
    sys.addaudithook(no_network)
    with local_boundary(access.anchors), patch.object(live.draw,"BASE",test_draw), patch.object(live.draw,"RECEIPT",receipt):
        live.serve_committed(access, root, Ed25519PrivateKey.from_private_bytes(seed), inbox, outbox)


def prepare(batch, key):
    path, terms, authority, _ = batch
    plan = json.loads(path.read_bytes())
    plan["execution"] = live.contract()
    path.write_bytes(owner.encode(plan))
    terms.update(plan_sha256=owner.digest(path.read_bytes()), input_rate=1750, output_rate=14000,
                 expires_at=terms["not_before"]+18000, slot_cap=18_560_000_000, unit_cap=92_770_000_000,
                 batch_cap=185_530_000_000, covered_nano_usd=185_530_000_000)
    setup = checked(batch)
    trust = setup.provision()
    grant = owner.encode(terms)
    release = owner.encode(dict(purpose=live.KIND, plan_sha256=terms["plan_sha256"], grant_sha256=owner.digest(grant),
        policy_sha256=trust.policy_sha256, not_before=terms["not_before"], expires_at=terms["expires_at"],
        evaluator_public_key=key.hex()))
    path.with_name("authorization.json").write_bytes(release)
    a = launch.Anchors(path, authority.public_key().public_bytes_raw(), grant, authority.sign(owner.GRANT_DOMAIN+grant),
        owner.digest(grant), trust.policy_sha256, owner.digest(release), authority.sign(live.RELEASE_DOMAIN+release))
    return setup, a


def test_staged_live_sdk_and_committed_evaluator(batch, tmp_path, record_property):
    ctx = multiprocessing.get_context("spawn")
    signer = Ed25519PrivateKey.generate()
    key = signer.public_key().public_bytes_raw()
    setup, a = prepare(batch, key)
    sid = next(iter(setup.roster))
    root = setup.batch/"runs"/sid
    folder = tmp_path/"test-draw"
    (folder/"owner").mkdir(parents=True)
    targets = owner.encode({uid: GOAL for uid in setup.roster.values()})
    (folder/"owner/hidden-targets.json").write_bytes(targets)
    receipt = owner.encode(dict(package_sha256={"owner/hidden-targets.json":owner.digest(targets)}))
    (folder/"receipt.json").write_bytes(receipt)
    common = dict(supervisor_pid=os.getpid(), plan_sha256=setup.g["plan_sha256"], authorization_sha256=a.release_sha256)
    guard = dict(caffeinate_pid=os.getpid(), assertions=["PreventSystemSleep","PreventUserIdleSystemSleep"],
                 initial_sleep_offset_s=0, initial_power=dict(source="AC Power",battery_percent=80,minimum_battery_percent=20))
    now = sdk.wall_seconds()
    marker = owner.encode(dict(common, execution_kind=live.KIND, power_guard=guard, started_wall_s=now, deadline_wall_s=now+180))
    claim = owner.encode(dict(common, slot_id=sid, deadline_wall_s=now+180))
    (setup.batch/"batch-started.json").write_bytes(marker)
    (setup.batch/(sid+".started.json")).write_bytes(claim)
    (setup.batch/"batch-status.json").write_bytes(owner.encode(dict(common, stop_policy=sdk.STOP_POLICY,
        runs=[dict(slot_id=s,status="STARTED_WITHOUT_FINAL_STATUS" if s==sid else "NOT_STARTED") for s in setup.roster])))
    bp, sp = owner.digest(marker), owner.digest(claim)
    rx, outbox = ctx.Pipe(False)
    inbox, tx = ctx.Pipe(False)
    parent, child = ctx.Pipe()
    pupil = ctx.Process(target=learner, args=(a,sid,child,rx,tx,bp,sp))
    peer = None
    try:
        pupil.start()
        child.close(); rx.close(); tx.close()
        parent.send_bytes(key)
        assert parent.poll(30) and parent.recv_bytes() == b"staged"
        kw = dict(authorization_sha256=a.release_sha256)
        msg = setup.enrollment(sid,a.policy_sha256,**kw)
        setup.enrollment(sid,a.policy_sha256,signature=batch[3].sign(msg),**kw)
        peer = ctx.Process(target=evaluator, args=(sdk.SDKRelease(a,pupil.pid,bp,sp),root,
            signer.private_bytes_raw(),inbox,outbox,folder,owner.digest(receipt)))
        peer.start()
        inbox.close(); outbox.close()
        pupil.join(180)
        assert pupil.exitcode == 0
        peer.join(5)
        assert peer.exitcode == 0
        packet = json.loads(parent.recv_bytes())
        body = json.loads((root/"live-evaluator.claim").read_bytes())
        assert packet["evaluator_pid"] == body["evaluator_pid"] == peer.pid
        owner.check_signature(key, live.OPEN_DOMAIN+owner.encode(body),bytes.fromhex(packet["opening_signature"]))
        access = live.LiveSDKRelease(a,pupil.pid,bp,sp,key,peer.pid,bytes.fromhex(packet["channel_key"]),
                                     bytes.fromhex(packet["opening_signature"]))
        with local_boundary(a):
            summary = live.reconcile_slot(access,root)
        assert (summary["source_frames"],summary["frozen_checks"]) == (900,300)
        for field in ("source_frames", "frozen_checks", "chat_attempts", "metered_nano_usd", "export_sha256"):
            record_property("fixture_"+field, summary[field])
        with closing(sqlite3.connect(setup.batch/owner.money.BOOK)) as db:
            charges = db.execute("SELECT count(*),count(actual),sum(actual) FROM charges").fetchone()
            assert charges[0] == charges[1] > 0 and charges[2] == charges[0]*(6*1750 + 4*14000)
            assert (summary["chat_attempts"],summary["metered_nano_usd"]) == (charges[0],charges[2])
            assert db.execute("SELECT stop FROM owner").fetchone() == (None,)
            roles = dict(db.execute("SELECT role,pid FROM sdk_roles"))
            assert roles["fast"] == pupil.pid and len({roles["slow"], pupil.pid, peer.pid, os.getpid()}) == 4
            db.execute("UPDATE charges SET actual=actual-1 WHERE attempt=(SELECT min(attempt) FROM charges)")
            db.commit()
        with local_boundary(a), pytest.raises(PermissionError, match="unreconciled slot charges"):
            live.reconcile_slot(access,root)
    finally:
        for pipe in (rx,tx,inbox,outbox,child,parent):
            pipe.close()
        for worker in (pupil,peer):
            if worker is not None and worker.pid is not None:
                if worker.is_alive():
                    worker.kill()
                worker.join()
                worker.close()


@pytest.mark.parametrize("fault", ["book_only", "probe", "wrong_evaluator", "foreign_authority"])
def test_check_only_material_cannot_enable_live_sdk(batch, fault):
    key = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    setup, a = prepare(batch,key)
    with local_boundary(a):
        if fault == "book_only":
            a = replace(a, release_signature=a.grant_signature)
        elif fault == "probe":
            a = replace(a,release_signature=batch[2].sign(sdk.DOMAIN+a.plan.with_name("authorization.json").read_bytes()))
        elif fault == "wrong_evaluator":
            key = bytes(reversed(key))
        elif fault == "foreign_authority":
            a = replace(a,authority_key=key)
        with pytest.raises(PermissionError):
            sdk.checked_manifest(a,live_key=key)
    with closing(sqlite3.connect(setup.batch/owner.money.BOOK)) as db:
        assert not db.execute("SELECT 1 FROM charges").fetchall()
        assert not db.execute("SELECT 1 FROM enrollments").fetchall()


@pytest.mark.parametrize("fault", ["package", "unit", "commitment"])
def test_wrong_owner_package_refused_without_disclosing_coordinates(tmp_path,monkeypatch,fault):
    data = owner.encode({"u":GOAL})
    (tmp_path/"owner").mkdir()
    (tmp_path/"owner/hidden-targets.json").write_bytes(data)
    receipt = owner.encode(dict(package_sha256={"owner/hidden-targets.json":
                         "0"*64 if fault=="package" else owner.digest(data)}))
    (tmp_path/"receipt.json").write_bytes(receipt)
    monkeypatch.setattr(live.draw,"BASE",tmp_path)
    monkeypatch.setattr(live.draw,"RECEIPT",owner.digest(receipt))
    with pytest.raises(PermissionError) as error:
        live._committed_goals(dict(user="learner", unit="other" if fault=="unit" else "u",
            commitment="1"*64 if fault=="commitment" else target_fingerprint(GOAL)))
    assert str(error.value) == "committed evaluation package could not be opened"
