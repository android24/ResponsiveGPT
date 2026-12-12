"""Supervised DEV-05 study entry. Only signed disconnected workloads are admitted."""
from contextlib import closing, nullcontext
from dataclasses import dataclass
from functools import partial
import json
import multiprocessing
import os
from pathlib import Path
import socket
import sys
import time
from urllib.parse import unquote

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from responsivegpt.application import g6_cloud_runtime as runtime
from responsivegpt.infrastructure.atomic_io import atomic_json
from scripts import g6_dev05_disconnected_ports as ports, g6_dev05_frame_evaluation as frame
from scripts import g6_dev05_isolated_loop as loop, g6_dev05_sdk_supervisor as supervisor

owner, require, match = ports.owner, ports.require, ports.match
DOMAIN = b"ResponsiveGPT/DEV05/first-disclosed-study/open/v1\0"


@dataclass(frozen=True)
class DisclosedSlot:
    probe: supervisor.SDKProbe
    owned: match.RunDirectory
    config: dict
    access: supervisor.sdk.SDKRelease


def references(a, root):
    return match.SDKReferences(*(owner.receipt.read(p) for p in (a.plan.with_name("authorization.json"),
        a.plan.with_name(owner.money.POLICY),root/owner.receipt.RECEIPT,root/owner.receipt.SIGNATURE)))


def opening(a, root, key, workload=supervisor.RESEARCH_ENTRY):
    statement = match.evaluator_message(a,root,references(a,root),evaluator_key=key)
    b = json.loads(statement[len(match.DOMAIN):])
    require(b["slot"] in supervisor.isolated_slots(workload) and b["unit"] == ports.UNIT and
            b["commitment"] != frame.SUBSTITUTES[ports.UNIT], "not the approved disclosed substitute")
    body = dict(purpose=workload,slot=b["slot"],run_id=b["run_id"],run_identity=b["identity_hash"],
        user=b["user"],unit=b["unit"],commitment=frame.SUBSTITUTES[b["unit"]],key=key.hex(),
        statement_sha256=owner.digest(statement))
    return statement, body


def private_folder(root, run):
    return root.parent.parent/"evaluator-private"/run


def isolate(private):
    def check(event, args):
        if event == "socket.__new__" and args[1] == socket.AF_UNIX:
            return  # Only anonymous multiprocessing pipes; bind/connect are still denied.
        ports.staging.guard(event,args)
        if event in ("open","os.listdir","os.scandir","sqlite3.connect") and isinstance(args[0],(str,bytes,Path)):
            name = os.fsdecode(args[0])
            path = Path(unquote(name[5:].split("?")[0]) if name.startswith("file:") else name)
            if path.resolve().is_relative_to(private):
                raise PermissionError("owner scores are not learner inputs")
    sys.addaudithook(check)


def _evaluate(a, root, inbox, outbox, deadline, workload):
    sys.addaudithook(ports.staging.guard)
    with inbox,outbox:
        key = Ed25519PrivateKey.generate()
        public = key.public_key().public_bytes_raw()
        outbox.send_bytes(owner.encode(public.hex()))
        statement,body = opening(a,root,public,workload)
        signature = bytes.fromhex(frame.receive(inbox,deadline))
        owner.check_signature(a.authority_key,DOMAIN+owner.encode(body),signature)
        # Only the evaluator process constructs the public substitute. There is no target-file input.
        goals = {body["user"]:dict(following_margin_s=3.123456,comfort_jerk_mps3=1.234567,progress_speed_mps=20.123456)}
        match.ev.evaluator_identity(ports.UNIT,body["commitment"],unit=body["unit"],user=body["user"],targets=goals)
        opened = match.ev.feedback_evaluator.ControlledEvaluator(goals,program="P1")
        outbox.send_bytes(owner.encode(key.sign(statement).hex()))
        frame.serve_opened(root,body,goals,opened,key,inbox,outbox,private_folder(root,body["run_id"]),deadline)


class _Channel(frame.Channel):
    def __init__(self, root, body, key, rx, tx, deadline):
        self.root,self.run,self.key,self.rx,self.tx,self.deadline = root,body["run_id"],key,rx,tx,deadline
        self._start_clock(body["user"])


def _slow(pipe,root,run_id,identity,config,fault_spec=None,*,sdk_release):
    isolate(private_folder(Path(root),run_id).parent)
    from tests.g6_disclosed_full_runner import worker
    worker(pipe,root,run_id,identity,config,fault_spec,sdk_release=sdk_release)


class _LocalMeteredSlow(runtime.G6SlowProcess):
    entry = staticmethod(_slow)


class _Study(loop.IsolatedStudy):
    def __init__(self, stage, slot, channel):
        owned = stage.owned
        self.root, self.arm, self.config = owned.path, slot["arm"], stage.config
        self.study = match.ev.public_study(self.config,slot)
        require(channel.root == owned.path and channel.run == owned.run_id and stage.probe.isolated_slot(slot["slot_id"]),
                "foreign channel or unqualified method")
        self._initialize(owned,channel,self.config,partial(runtime.build_session,sdk_release=stage.access),
                         partial(_LocalMeteredSlow,sdk_release=stage.access),local=False)


def execute_disclosed_slot(path, authorization, sid, stage):
    require(type(stage) is DisclosedSlot and type(stage.probe) is supervisor.SDKProbe and
            stage.probe.isolated_slot(sid) and type(stage.access) is supervisor.sdk.SDKRelease and
            type(stage.owned) is match.RunDirectory, "signed first-slot study handoff required")
    a,root = stage.probe.anchors,stage.owned.path
    require(stage.access.anchors == a and (Path(path),Path(authorization),root) ==
            (a.plan,a.plan.with_name("authorization.json"),a.plan.parent/"runs"/sid), "foreign staged paths")
    plan = stage.probe.schedule(a.plan,Path(authorization))
    slot = next(s for s in plan["slots"] if s["slot_id"]==sid)
    marker = json.loads(owner.receipt.read(root/"run_identity.json"))
    require(sid==ports.UNIT+"__"+slot["arm"] and stage.owned._lock is not None and
            marker["run_id"]==stage.owned.run_id and marker["identity_hash"]==stage.owned.identity_hash and
            marker["identity"]==match.ev.study_identity(stage.config,match.ev.public_study(stage.config,slot))
            and not (root/"execution.sqlite").exists(), "not a fresh owned public study")
    batch = json.loads(supervisor.sdk.pinned(a.plan.with_name("batch-started.json"),stage.access.batch_claim_sha256))
    require(batch["execution_kind"]=="OFFLINE_SDK_PROBE" and batch["power_guard"]=={"fixture_awake":True},
            "disconnected supervisor required")
    # Open validates supervisor PID, native enrollment, order and deadline but does not consume a role.
    from tests.test_g6_sdk_release import local_http
    with local_http(root,stage.config):
        _,_,_,lease = stage.access.open(root,stage.config,"fast",stage.owned.run_id,stage.owned.identity_hash)
    remaining = min(lease.deadline-supervisor.handoff.wall_seconds(),stage.probe.expires_at-time.time())
    require(remaining>0, "study window expired")
    deadline = time.monotonic()+remaining
    workload = stage.probe.workload
    owner.new_file(root/"study-entry.claim",owner.encode(dict(scope=workload,run=stage.owned.run_id)))
    ctx = multiprocessing.get_context("spawn")
    rx,outbox = ctx.Pipe(False)
    inbox,tx = ctx.Pipe(False)
    worker = ctx.Process(target=_evaluate,args=(a,root,inbox,outbox,deadline,workload))
    try:
        worker.start()
        inbox.close()
        outbox.close()
        isolate(private_folder(root,stage.owned.run_id).parent)
        key = bytes.fromhex(frame.receive(rx,deadline))
        _,body = opening(a,root,key,workload)
        atomic_json(root/"evaluator-opening.json",body)
        while not (root/"evaluator-opening.sig").is_file():
            supervisor.handoff.before(lease.deadline)
            require(time.monotonic()<deadline,"opening expired")
            time.sleep(.02)
        sig = ports.staging.read_packet(root/"evaluator-opening.sig",64)
        owner.check_signature(a.authority_key,DOMAIN+owner.encode(body),sig)
        tx.send_bytes(owner.encode(sig.hex()))
        proof = bytes.fromhex(frame.receive(rx,deadline))
        match.verify_shared_identity(a,stage.owned,references(a,root),evaluator_key=key,evaluator_signature=proof)
        channel = _Channel(root,body,key,rx,tx,deadline)
        from tests.g6_disclosed_full_runner import fixture_clients
        from tests.g6_disclosed_five_arm import observe_fast_history
        observation = observe_fast_history(root) if workload==supervisor.FIVE_ISOLATED else nullcontext()
        with fixture_clients(root,stage.config), observation, closing(_Study(stage,slot,channel)) as study:
            summary = study.run()
            require(summary["technical_complete"],"incomplete native study")
        worker.join(max(0.,deadline-time.monotonic()))
        require(worker.exitcode==0 and time.monotonic()<deadline,"incomplete evaluator exit")
        return 0
    finally:
        for pipe in (rx,tx,inbox,outbox):
            pipe.close()
        pid = worker.pid
        loop.reap(worker)
        atomic_json(root/"study-processes.json",dict(evaluator=pid,slot=os.getpid(),reaped=True))


def verify_completed(probe, root, run, identity, roles):
    """Called by the outer supervisor after slot exit, never by the learner."""
    read = lambda name: json.loads(owner.receipt.read(root/name))
    body = read("evaluator-opening.json")
    key = bytes.fromhex(body["key"])
    require(body == opening(probe.anchors,root,key,probe.workload)[1], "export opening drift")
    owner.check_signature(probe.anchors.authority_key,DOMAIN+owner.encode(body),owner.receipt.read(root/"evaluator-opening.sig"))
    workers = read("study-processes.json")
    require(body["run_id"]==run and body["run_identity"]==identity and workers["reaped"] is True and
            workers["slot"]==roles["fast"] and len({workers["evaluator"],roles["slow"],roles["fast"]})==3,
            "foreign worker or export identity")
    result = loop.reconcile(root,private_folder(root,run),body,key)
    capsule = read("freeze-capsule.json")
    require(result["frozen_checks"]==300 and capsule["run_id"]==run and capsule["owned_identity_hash"]==identity
            and capsule["source_frame"]==600 and capsule["writer_token_revoked"] and
            capsule["preference_store_sha256"]==loop.sha(root/"preferences.sqlite") and
            not (root/"evaluation").exists(), "incomplete isolation or freeze")
    if probe.workload == supervisor.FIVE_ISOLATED:
        from tests.g6_disclosed_five_arm import policy_evidence
        policy_evidence(root,read("study.json")["arm"],capsule,owner_scores=private_folder(root,run)/"scores.sqlite")


def failed_accounting(probe,sid):
    """Never settle or retry. Retain unknown charges even when the failed study produced no export."""
    a = probe.anchors
    with supervisor.connection(a.plan.with_name(owner.money.BOOK)) as book:
        stop, = book.execute("SELECT stop FROM owner WHERE policy=?",(a.policy_sha256,)).fetchone()
        holds = book.execute("SELECT attempt,reserved FROM charges WHERE slot=? AND actual IS NULL ORDER BY attempt",
                             (sid,)).fetchall()
    return dict(can_retry=False,book_stopped=stop is not None,unsettled=len(holds),
                reserved_test_nano_usd=sum(n for _,n in holds),actual_for_unsettled=None)
