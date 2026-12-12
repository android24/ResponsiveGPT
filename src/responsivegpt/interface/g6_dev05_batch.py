"""One-shot, serial DEV-05 supervisor. Only the outer owner process holds signers."""
from contextlib import ExitStack, closing
from dataclasses import dataclass
import json
import multiprocessing as mp
import os
import signal
import sqlite3
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import g6_cloud_development as native
from ..application import g6_dev05_live as live, g6_presend_pair
from ..application import g6_dev05_followup as tail
from ..application.g6_cloud_runner import new_study_owner, public_study
from ..infrastructure.request_ledger import RequestLedger
from scripts.g6_dev05_launcher_handoff import Anchors

sdk, owner, require = live.sdk, live.owner, live.require
CTX = mp.get_context("spawn")


def _read(path):
    return json.loads(owner.receipt.read(path))


def _db(path):
    require(path == path.resolve() and path.is_file(), "missing or redirected ledger")
    return closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True))


def _fresh(a, key):
    require(type(a) is Anchors and type(key) is bytes and len(key) == 32, "missing live release identity")
    setup, plan, policy = sdk.checked_manifest(a, live_key=key)
    catalog = live.public_catalog()
    roster = tuple(catalog)
    scope = tail.scope_for(plan)
    if scope:
        scope.verify(setup.batch.parent, plan["slots"])
        roster = roster[scope.positions]
    require(tuple(setup.roster) == roster and all(
        owner.digest(owner.encode(s)) == catalog[sid]["public_slot_sha256"]
        for sid, s in setup.slots.items()), "not the frozen public roster")
    names = ["runs", "evaluator-private", "batch-started.json", "batch-status.json", "handoff-started.json"]
    names.extend(sid+".started.json" for sid in setup.roster)
    require(not any(os.path.lexists(setup.batch/n) for n in names), "used batch; no resume")
    with _db(setup.batch/owner.money.BOOK) as db:
        require(db.execute("SELECT policy,book_id,stop FROM owner").fetchall() ==
                [(a.policy_sha256,policy["book_id"],None)] and
                all(not db.execute("SELECT 1 FROM "+table+" LIMIT 1").fetchone()
                    for table in ("charges","enrollments")), "used or stopped book")
    return setup, plan


def _common(a, setup, supervisor):
    return dict(plan_sha256=setup.g["plan_sha256"],authorization_sha256=a.release_sha256,
                supervisor_pid=supervisor)


def _learner(a, key, sid, batch_pin, slot_pin, staged, rx, tx):
    os.setsid()  # The slow subprocess belongs to this group, including after a learner crash.
    with staged, rx, tx:
        setup, _, _ = sdk.checked_manifest(a, live_key=key)
        root, slot = setup.batch/"runs"/sid, setup.slots[sid]
        cfg = sdk.config_for(setup,slot,a)
        with closing(new_study_owner(root,cfg,public_study(cfg,slot))) as run:
            RequestLedger(root/"requests.sqlite",run_id=run.run_id,identity_hash=run.identity_hash,
                          run_limits=cfg["run_limits"]).close()
            staged.send_bytes(run.run_id.encode("ascii"))
            packet = json.loads(rx.recv_bytes(1024))
            access = live.LiveSDKRelease(a,os.getpid(),batch_pin,slot_pin,key,packet["evaluator_pid"],
                bytes.fromhex(packet["channel_key"]),bytes.fromhex(packet["opening_signature"]))
            native.execute_slot(a.plan,setup.batch/"authorization.json",sid,
                                supervised=live.LiveStage(run,access,rx,tx))


class _PublicSigner:
    """The evaluator only gets a one-message channel and its public identity."""
    def __init__(self, key, pipe):
        self.key = Ed25519PublicKey.from_public_bytes(key)
        self.pipe = pipe

    def public_key(self):
        return self.key

    def sign(self, message):
        self.pipe.send_bytes(message)
        signature = self.pipe.recv_bytes(64)
        self.key.verify(signature,message)
        self.pipe.close()
        return signature


def _evaluator(access, root, key, signing, inbox, outbox):
    with signing, inbox, outbox:
        live.serve_committed(access,root,_PublicSigner(key,signing),inbox,outbox)


def _reap(worker, group=False):
    if worker.pid is not None:
        if group:
            # The process might have exited before setsid, or left a slow worker behind.
            try:
                os.killpg(worker.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        if worker.is_alive():
            worker.terminate()
        worker.join(2)
        if worker.is_alive():
            worker.kill()
            worker.join(2)
        require(not worker.is_alive(), "worker did not exit")
        if group and not native.wait_group_exit(worker.pid):
            try:
                os.killpg(worker.pid,signal.SIGKILL)
            except ProcessLookupError:
                pass
            require(native.wait_group_exit(worker.pid), "slow process group survived halt")
    worker.close()


@dataclass
class _Watch:
    setup: object
    guard: dict
    deadline: float

    def check(self):
        native.verify_awake(self.guard)
        self.setup.check_current()
        if sdk.wall_seconds() >= self.deadline:
            raise TimeoutError("DEV-05 wall limit")

    def receive(self, pipe, limit, workers):
        while True:
            self.check()
            require(all(w.is_alive() for w in workers), "worker exited during handoff")
            if pipe.poll(.2):
                return pipe.recv_bytes(limit)


def _one(a, key, signer, sid, bp, sp, watch):
    setup = watch.setup
    root = setup.batch/"runs"/sid
    with ExitStack() as stack:
        def pipe(duplex=False):
            ends = CTX.Pipe(duplex)
            for end in ends:
                stack.callback(end.close)
            return ends
        ready, staged = pipe()
        rx, outbox = pipe()
        inbox, tx = pipe()
        request, signing = pipe(True)
        learner = CTX.Process(target=_learner,args=(a,key,sid,bp,sp,staged,rx,tx))
        stack.callback(_reap,learner,True)
        learner.start()
        staged.close()
        rx.close()
        tx.close()
        run = watch.receive(ready,32,[learner]).decode("ascii")
        require(os.getpgid(learner.pid) == learner.pid and _read(root/"run_identity.json")["run_id"] == run,
                "unowned learner or mismatched run")
        kw = dict(authorization_sha256=a.release_sha256)
        message = setup.enrollment(sid,a.policy_sha256,**kw)
        signer.send_bytes(message)
        signature = watch.receive(signer,64,[learner])
        setup.enrollment(sid,a.policy_sha256,signature=signature,**kw)
        access = sdk.SDKRelease(a,learner.pid,bp,sp)
        evaluator = CTX.Process(target=_evaluator,args=(access,root,key,signing,inbox,outbox))
        stack.callback(_reap,evaluator)
        evaluator.start()
        signing.close()
        inbox.close()
        outbox.close()
        workers = (learner,evaluator)
        message = watch.receive(request,4096,workers)
        body = _read(root/"live-evaluator.claim")
        require(body["evaluator_pid"] == evaluator.pid and body["learner_pid"] == learner.pid
                and message == live.OPEN_DOMAIN+owner.encode(body), "foreign evaluation process")
        signer.send_bytes(message)
        signature = watch.receive(signer,64,workers)
        owner.check_signature(key,message,signature)
        release = live.LiveSDKRelease(a,learner.pid,bp,sp,key,evaluator.pid,bytes.fromhex(body["channel_key"]),signature)
        release.verify_opening(root,run,body["run_identity"],body["enrollment"],_read(setup.batch/"batch-started.json"))
        owner.new_file(root/"live-evaluator.sig",signature)
        request.send_bytes(signature)
        while any(w.is_alive() for w in workers):
            watch.check()
            require(all(w.exitcode in (None,0) for w in workers), "slot worker failed")
            for worker in workers:
                worker.join(.1)
        require(all(w.exitcode == 0 for w in workers), "slot worker failed")
        require(native.wait_group_exit(learner.pid), "slot left an active process group")
    watch.check()
    result = live.reconcile_slot(release,root)
    # Adapt the isolated runner's verified freeze fields to the native wire audit.
    summary = _read(root/"summary.json")
    frozen = json.loads(sdk.pinned(setup.batch/"evaluator-private"/run/"frozen.json",result["export_sha256"]))
    accounting = _account(setup,sid)
    require(not accounting["unsettled"] and accounting["metered_nano_usd"] == result["metered_nano_usd"],
            "spend changed during completion")
    cost = accounting["cost"]
    audit = g6_presend_pair.slot_acceptance(root,dict(summary,frozen_state_checks=result["frozen_checks"],
        frozen_store_unchanged=True),frozen["body"]["score"],cost)
    native.atomic_json(root/"g6-technical-acceptance.json",audit)
    require(audit["technical_pass"], "native transport acceptance failed")
    return dict(result,**accounting,technical_review=audit)


def _account(setup, sid):
    root = setup.batch/"runs"/sid
    path = root/"requests.sqlite"
    cost = native.ledger_cost(path,embedding_model=setup.binding["embedding_model"])
    known = held_tokens = 0
    if path.exists():
        with _db(path) as db:
            for usage, status, reservation in db.execute(
                    "SELECT usage,usage_status,reservation FROM attempts WHERE model=?",
                    (setup.binding["chat_model"],)):
                if status == "known":
                    known += json.loads(usage)["total_tokens"]
                else:
                    held_tokens += reservation
    cost.update(cloud_known_tokens=known,cloud_reserved_tokens=held_tokens,
                local_known_tokens=cost["known_tokens"]-known,
                local_reserved_tokens=cost["reserved_tokens"]-held_tokens)
    with _db(setup.batch/owner.money.BOOK) as db:
        actual, held, unknown = db.execute("SELECT COALESCE(sum(actual),0), "
            "COALESCE(sum(CASE WHEN actual IS NULL THEN reserved ELSE 0 END),0), count(*)-count(actual) "
            "FROM charges WHERE slot=?",(sid,)).fetchone()
    return dict(cost=cost,metered_nano_usd=actual,reserved_nano_usd=held,unsettled=unknown)


def supervise(a, key, signer):
    """Run only the entire signed roster once. A stopped batch is never resumable."""
    native.gate()
    started = sdk.wall_seconds()
    setup, plan = _fresh(a,key)
    base = setup.batch
    end = min(started+plan["execution"]["limits"]["seconds"], started+setup.g["expires_at"]-time.time())
    common = _common(a,setup,os.getpid())
    rows = [dict(slot_id=s,status="NOT_STARTED") for s in setup.roster]
    report = dict(common,status="RUNNING",stop_policy=sdk.STOP_POLICY,runs=rows,
                  execution_kind=live.KIND,scientific_support="NOT_EVALUATED",formal_result=False)
    scope = tail.scope_for(plan)
    if scope:
        report["followup"] = scope.provenance()
    status = base/"batch-status.json"
    with ExitStack() as host:
        guard = host.enter_context(native.hold_awake())
        require(sdk.production_guard_record(guard), "invalid host guard")
        watch = _Watch(setup,guard,end)
        watch.check()
        marker = base/"batch-started.json"
        native.claim_once(marker,dict(common,execution_kind=live.KIND,power_guard=guard,
                                     started_wall_s=started,deadline_wall_s=end))
        active = None
        stage = "batch_setup"
        try:
            bp = owner.digest(owner.receipt.read(marker))
            (base/"runs").mkdir(mode=0o700)
            native.atomic_json(status,report)
            previous_unit = None
            for row in rows:
                stage = "slot_readiness"
                sid = row["slot_id"]
                slot_start = sdk.wall_seconds()
                unit = setup.roster[sid]
                if unit != previous_unit:
                    unit_start = started if previous_unit is None else slot_start
                    unit_end = min(end,unit_start+1800*sum(u==unit for u in setup.roster.values()))
                    previous_unit = unit
                watch.deadline = min(unit_end,slot_start+1800)
                watch.check()
                sdk.checked_manifest(a,live_key=key)
                native.check_readiness(plan)
                watch.check()
                sdk.pinned(marker,bp)
                require(_read(status) == report, "batch status changed")
                claim = base/(sid+".started.json")
                native.claim_once(claim,dict(common,slot_id=sid,deadline_wall_s=watch.deadline))
                active = row
                row.update(status="STARTED_WITHOUT_FINAL_STATUS",started_wall_s=slot_start)
                native.atomic_json(status,report)
                stage = "slot_execution_and_reconciliation"
                result = _one(a,key,signer,sid,bp,owner.digest(owner.receipt.read(claim)),watch)
                watch.check()
                require(_read(status) == report, "active roster changed")
                row.update(result,status="COMPLETED",exit_code=0,elapsed_s=sdk.wall_seconds()-slot_start)
                native.atomic_json(status,report)
                active = None
            stage = "batch_close"
            host.close()
            require(sdk.wall_seconds() < watch.deadline and time.time() < setup.g["expires_at"], "late batch close")
            report["status"] = "COMPLETED"
        except BaseException as exc:
            report.update(status="STOPPED",failure_stage=stage,error_type=type(exc).__name__,retry_allowed=False)
            if active is not None:
                active.update(status="FAILED",batch_stop=True,elapsed_s=sdk.wall_seconds()-slot_start)
                try:
                    active.update(_account(setup,active["slot_id"]))
                except Exception as error:
                    active["accounting_unavailable"] = type(error).__name__
            for row in rows:
                if row["status"] == "NOT_STARTED":
                    row["status"] = "NOT_STARTED_BATCH_STOP"
            raise
        finally:
            report["elapsed_s"] = sdk.wall_seconds()-started
            native.atomic_json(status,report)
    return report


def serve_owner(a, enrollment, evaluator, pipe, supervisor_pid):
    """Sign only reconstructed, in-order requests, never arbitrary bytes from a child."""
    key = evaluator.public_key().public_bytes_raw()
    setup, _, _ = sdk.checked_manifest(a,live_key=key)
    require(setup.key == enrollment.public_key().public_bytes_raw(), "wrong enrollment identity")
    common = _common(a,setup,supervisor_pid)
    base = setup.batch
    for sid in setup.roster:
        root = base/"runs"/sid
        for signer in (enrollment,evaluator):
            while not pipe.poll(.25):
                setup.check_current()
            raw = pipe.recv_bytes(4096)
            setup.check_current()
            status = _read(base/"batch-status.json")
            sdk.check_active_slot(status,tuple(setup.roster),sid,common)
            batch = owner.receipt.read(base/"batch-started.json")
            claim = owner.receipt.read(base/(sid+".started.json"))
            header, record = json.loads(batch), json.loads(claim)
            end = record["deadline_wall_s"]
            require(header["execution_kind"] == live.KIND and status["status"] == "RUNNING"
                    and all(header.get(k)==v for k,v in common.items())
                    and record == dict(common,slot_id=sid,deadline_wall_s=end)
                    and header["started_wall_s"] <= sdk.wall_seconds() < end <= header["deadline_wall_s"]
                    <= header["started_wall_s"]+18000, "invalid owner exchange")
            if signer is enrollment:
                expected = setup.enrollment(sid,a.policy_sha256,authorization_sha256=a.release_sha256)
            else:
                body = _read(root/"live-evaluator.claim")
                marker = _read(root/"run_identity.json")
                access = sdk.SDKRelease(a,body["learner_pid"],owner.digest(batch),owner.digest(claim))
                receipt = owner.receipt.read(root/owner.receipt.RECEIPT)
                owner.check_signature(setup.key,owner.receipt.DOMAIN+receipt,owner.receipt.read(root/owner.receipt.SIGNATURE))
                expected = live.OPEN_DOMAIN+owner.encode(live.opening_body(access,root,marker["run_id"],
                    marker["identity_hash"],owner.digest(receipt),body["evaluator_pid"],bytes.fromhex(body["channel_key"])))
            require(raw == expected, "refusing foreign signing request")
            pipe.send_bytes(signer.sign(expected))


def _supervisor_entry(a, key, pipe):
    with pipe:
        try:
            supervise(a,key,pipe)
        except Exception:
            # The durable batch report records the stage. Do not print provider or signing material.
            raise SystemExit(1) from None


def run_with_owner(a, enrollment, evaluator):
    """Owner application entry. Keys are already unlocked locally and are never serialized."""
    key = evaluator.public_key().public_bytes_raw()
    setup, _ = _fresh(a,key)
    require(enrollment.public_key().public_bytes_raw() == setup.key, "wrong enrollment identity")
    local, remote = CTX.Pipe()
    process = CTX.Process(target=_supervisor_entry,args=(a,key,remote))
    try:
        process.start()
        remote.close()
        with local:
            try:
                serve_owner(a,enrollment,evaluator,local,process.pid)
            except (EOFError, ConnectionError):
                raise PermissionError("supervisor stopped before all slots were signed; no resume") from None
        process.join()
        require(process.exitcode == 0, "batch stopped; inspect the retained status")
        result = _read(setup.batch/"batch-status.json")
        require(result["status"] == "COMPLETED" and result["supervisor_pid"] == process.pid
                and [r["slot_id"] for r in result["runs"]] == list(setup.roster)
                and all(r["status"]=="COMPLETED" for r in result["runs"]), "incomplete batch receipt")
        return result
    finally:
        local.close()
        remote.close()
        if process.pid is not None:
            process.join()
        process.close()
