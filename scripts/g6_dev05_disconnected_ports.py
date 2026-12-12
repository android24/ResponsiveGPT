"""One locked native run, one disclosed P1 opening and two formatter-only model ports."""
from dataclasses import dataclass
import fcntl
import json
import multiprocessing
import os
from pathlib import Path
import sys
import time

from scripts import g6_dev05_identity_supervisor as staging
from scripts.g6_dev05_frame_evaluation import SUBSTITUTES
from scripts.g6_dev05_isolated_loop import reap

match, owner, require = staging.identity, staging.owner, staging.require
SID = "dev05-offline-20261206-01__fixed_profile"
UNIT = "dev05-offline-20261206-01"
SAMPLE = Path(__file__).resolve().parents[1]/"docs/verification/20261206_g6_dev05_research_evaluator_v1/raw"/(SID+".json")
SAMPLE_HASH = "8e1f52afa763904ca380052d06b5862f73543d9d60217029c2aad03441b50333"
DOMAIN = b"ResponsiveGPT/DEV05/disclosed-ports-no-send/v1\x00"
OPERATIONS = {"evaluator": ("open_disclosed_p1",), "fast": ("reactive",), "slow": ("preference", "planning")}
SAMPLES = {"reactive": "fast", "preference": "slow", "planning": "planning"}


def permit_message(statement, role):
    """A signature here cannot be used as a research opening or as an SDK role lease."""
    require(role in OPERATIONS and statement.startswith(match.DOMAIN), "not a role or identity statement")
    body = match._object(statement[len(match.DOMAIN):])
    require(body["purpose"] == "verify_identity_only_no_dispatch" and body["slot"] == SID and
            body["unit"] == UNIT and body["commitment"] not in SUBSTITUTES.values(), "wrong preparation scope")
    return DOMAIN + owner.encode(dict(statement_sha256=owner.digest(statement), role=role,
        operations=OPERATIONS[role], disclosed_commitment=SUBSTITUTES[UNIT], sample_sha256=SAMPLE_HASH))


@dataclass(frozen=True)
class Peer:
    root: Path
    statement: bytes
    authority: bytes
    signature: bytes
    deadline: float

    def check(self, role):
        staging.handoff.before(self.deadline)
        require(type(self.signature) is bytes and len(self.signature) == 64, "detached port permission required")
        owner.check_signature(self.authority, permit_message(self.statement, role), self.signature)
        body = match._object(self.statement[len(match.DOMAIN):])
        raw = staging.read_packet(self.root/"run_identity.json", 262144)
        marker = match._object(raw)
        require(self.root.name == body["slot"] and owner.digest(raw) == body["marker_sha256"] and
                marker["run_id"] == body["run_id"] and marker["identity_hash"] == body["identity_hash"],
                "port does not belong to current run")
        # A readable marker outlives its owner. Probe the actual lock from a separate descriptor.
        fd = os.open(self.root/".run.lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                raise PermissionError("no active native writer")
        finally:
            os.close(fd)
        return body


def open_substitute(peer):
    body = peer.check("evaluator")
    # These are the published first-unit canaries, never the coordinates of the research draw.
    user = body["user"]
    goals = {user: dict(following_margin_s=3.123456, comfort_jerk_mps3=1.234567, progress_speed_mps=20.123456)}
    match.ev.evaluator_identity(UNIT, SUBSTITUTES[UNIT], unit=body["unit"], user=user, targets=goals)
    evaluator = match.ev.feedback_evaluator.ControlledEvaluator(goals, program="P1")
    return {"open_disclosed_p1": evaluator.program}


def _samples():
    raw = staging.read_packet(SAMPLE, 131072)
    require(owner.digest(raw) == SAMPLE_HASH, "request samples changed")
    return match._object(raw)


def format_only(peer, role):
    require(role in ("fast", "slow"), "not a model port")
    peer.check(role)
    samples = _samples()
    slot, = (s for _, _, s in match.ev.native.inputs() if s["slot_id"] == SID)
    model = owner.routing.select(owner.routing.SCOPE, slot).model_type(role)
    results = {}
    for op in OPERATIONS[role]:
        sample = samples[SAMPLES[op]]
        # Use the selected native formatter without constructing a model, transport or SDK client.
        wire = model._request_kwargs(None, "gpt-5.2", sample["messages"], 2048, None)
        require(wire == sample, "wire format differs from pinned native request")
        results[op] = owner.digest(owner.encode(wire))
    return results


def _child(tx, peer, role):
    sys.addaudithook(staging.guard)
    with tx:
        try:
            require(role in ("evaluator", "slow"), "wrong worker port")
            out = open_substitute(peer) if role == "evaluator" else format_only(peer, "slow")
            tx.send_bytes(owner.encode(dict(pid=os.getpid(), run=peer.check(role)["run_id"], observed=out)))
        except Exception:
            tx.send_bytes(b'{"refused":true}')


def _in_process(peer, role):
    ctx = multiprocessing.get_context("spawn")
    rx, tx = ctx.Pipe(False)
    worker = ctx.Process(target=_child, args=(tx, peer, role))
    try:
        worker.start()
        tx.close()
        left = lambda: max(0., peer.deadline - staging.handoff.wall_seconds())
        if not rx.poll(left()):
            raise TimeoutError("port worker timed out")
        reply = json.loads(rx.recv_bytes(4096))
        worker.join(left())
        staging.handoff.before(peer.deadline)
        require(worker.exitcode == 0 and set(reply) == {"pid", "run", "observed"} and
                reply["pid"] == worker.pid and reply["pid"] != os.getpid(), "worker refused or incomplete")
        return reply
    finally:
        rx.close()
        tx.close()
        reap(worker)


def check_ports(anchors, owned, refs, *, evaluator_key, evaluator_signature, permissions, timeout_s=30):
    """Caller retains the native lock. All permissions must match before opening the substitute."""
    require(type(timeout_s) in (int, float) and 0 < timeout_s <= 60, "invalid offline deadline")
    start = staging.handoff.wall_seconds()
    receipt = match.verify_shared_identity(anchors, owned, refs, evaluator_key=evaluator_key,
                                           evaluator_signature=evaluator_signature)
    statement = match.evaluator_message(anchors, owned.path, refs, evaluator_key=evaluator_key)
    require(owned.path.name == SID and receipt["statement_sha256"] == owner.digest(statement) and
            receipt["dispatchable"] is False, "not the first prepared identity")
    deadline = min(start + timeout_s, staging.handoff.wall_seconds() + json.loads(anchors.grant)["expires_at"] - time.time())
    folder = owned.path/"disclosed-ports"
    require({p.name for p in owned.path.iterdir()} <= {".run.lock", "run_identity.json", folder.name},
            "not an unused native run")
    folder.mkdir(mode=0o700)  # Single use, including on interruption or denial.
    owner.sync_dir(owned.path)
    result = dict(scope="DISCLOSED_PORT_CHECK_ONLY", run_id=owned.run_id, identity_hash=owned.identity_hash,
                  identity_receipt=receipt, dispatchable=False, supervisor_pid=os.getpid(), ports={})
    stage = "permissions"
    try:
        require(type(permissions) is dict and set(permissions) == set(OPERATIONS), "three separate permissions required")
        peers = {r: Peer(owned.path, statement, anchors.authority_key, permissions[r], deadline) for r in OPERATIONS}
        for role, peer in peers.items():
            peer.check(role)
        for role, peer in peers.items():
            stage = role
            if role == "fast":
                row = dict(pid=os.getpid(), run=owned.run_id, observed=format_only(peer, role))
            else:
                row = _in_process(peer, role)
            if role == "evaluator":
                allowed = {"open_disclosed_p1": "P1"}
            else:
                samples = _samples()
                allowed = {op: owner.digest(owner.encode(samples[SAMPLES[op]])) for op in OPERATIONS[role]}
            require(set(row) == {"pid", "run", "observed"} and type(row["pid"]) is int and
                    row["run"] == owned.run_id and row["observed"] == allowed, "unexpected port result")
            result["ports"][role] = row
        stage = "final_identity"
        require(match.verify_shared_identity(anchors, owned, refs, evaluator_key=evaluator_key,
                evaluator_signature=evaluator_signature) == receipt, "owner identity changed")
        staging.handoff.before(deadline)
        result["status"] = "VERIFIED_NO_DISPATCH"
    except BaseException as exc:
        result.update(status="STOP_NO_DISPATCH", failed_at=stage, error=type(exc).__name__)
        staging.atomic_json(folder/"result.json", result)
        raise
    staging.atomic_json(folder/"result.json", result)
    return result
