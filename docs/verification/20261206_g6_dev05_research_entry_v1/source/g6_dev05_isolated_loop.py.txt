"""Native staged frame loop with a substitute-only evaluator and deterministic local inference."""
from contextlib import closing
import gzip
import json
import multiprocessing
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from urllib.parse import unquote

from responsivegpt.application import g6_window_candidate as candidate
from responsivegpt.application.execution_components import build_execution_session, model_components
from responsivegpt.application.execution_config import execution_config
from responsivegpt.application.execution_service import ExecutionService
from responsivegpt.application.g6_matched_controls import install_control
from responsivegpt.application.g6_staged import StagedDevelopmentRunner, sha
from responsivegpt.application.pattern_preference_baseline import install_pattern_policy
from responsivegpt.application.slow_tasks import execute_slow_task
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.atomic_io import atomic_json
from responsivegpt.infrastructure.execution_store import ExecutionStore
from scripts.g6_dev05_frame_evaluation import Channel, ev, owner, permit, receive, require, verify
from scripts.audit_g6_dev05_evaluator_handoff import guard


class LocalSlow:
    """Use the existing offline task protocol; no provider or cloud SDK worker is started."""
    def __init__(self, root, owned, cfg):
        _, self.planning, self.reasoner, self.ledger, _, _ = model_components(
            root, owned.run_id, owned.identity_hash, cfg, role="slow")

    def execute_and_wait(self, task_id, *, inbox, ledger):
        result = inbox.execute(task_id, lambda body: execute_slow_task(
            body, planning=self.planning, reasoner=self.reasoner))
        require(result["status"] != "failed", "offline slow task failed")
        return result

    def close(self):
        self.ledger.close()


class IsolatedStudy(StagedDevelopmentRunner):
    """Inherits the native run, execution, delivery and freeze checks, but has no target argument."""
    def __init__(self, owned, slot, cfg_public, channel):
        self.root = owned.path
        require(type(channel) is Channel and channel.root == self.root and channel.run == owned.run_id and
                self.root.name == slot["slot_id"] and channel.frame == 0, "foreign learner channel")
        self.config = cfg_public
        self.study = ev.public_study(self.config, slot)
        marker = json.loads(owner.receipt.read(self.root/"run_identity.json"))
        require(marker["run_id"] == owned.run_id and marker["identity_hash"] == owned.identity_hash and
                marker["identity"] == ev.study_identity(self.config, self.study), "learner study identity drift")
        self.arm = slot["arm"]
        cfg = execution_config(**slot["public_execution"])
        require(cfg["inference_mode"] == "offline_contract" and "cloud_binding" not in cfg, "local contract only")
        require(not (self.root/"execution.sqlite").exists() and (self.root/ev.CLAIM).is_file(), "used learner")
        self._initialize(owned, channel, cfg, build_execution_session, LocalSlow, local=True)

    def _initialize(self, owned, channel, cfg, build_session, slow_type, *, local):
        self._config_body_hash, self._study_body_hash = content_hash(self.config), content_hash(self.study)
        self.fault = lambda stage: None
        self.worker = self.ledger = None
        self.owned, self.evaluations = owned, channel
        self.phase, self.freeze_capsule, self.frozen_checks = "adaptation", None, 0
        try:
            files = [("config", self.config), ("study", self.study)]
            if local:
                files.append(("local-component-config",cfg))
            for name, data in files:
                owner.new_file(self.root/(name+".json"), owner.encode(data))
            self.study_sha256 = sha(self.root/"study.json")
            self.session, self.ledger, self.cache = build_session(self.root, owned, cfg, create=True)
            self.store = ExecutionStore(self.root/"execution.sqlite", run_id=owned.run_id,
                                        identity_hash=owned.identity_hash, create=True)
            self.executor = ExecutionService()
            self.frame = self.episode = self.offset = 0
            self.held = None
            self.env = self._environment()
            self.worker = slow_type(self.root, owned, cfg)
            if self.arm in ("fixed_profile", "full_history_direct"):
                install_control(self.session, self.arm)
            if self.arm == "respond_pattern_plus_transparent":
                install_pattern_policy(self.session, lambda: self.env.observation())
            if self.arm == "full":
                candidate.install(self)
        except BaseException:
            self.close()
            raise

    def _score_closed_windows(self):
        self.evaluations.appended(self.frame)
        start = self.frame-14
        if self.frame%300 >= 14 and start%5 == 0 and self.frame < 600:
            did = f"episode:{self.episode}:frame:{start}"
            now = (self.frame+1)/5
            self.evaluations.clock_marks[did] = dict(scored_at_time_s=now)
            self.session.committer.record_score(self.env.user_id, did, scored_at_time_s=now)

    def summary(self, status):
        complete = status == "technical_complete" and self.frame == self.evaluations.frame == 900
        if complete:
            require(self.frozen_checks == 300 and self.freeze_capsule and
                    sha(self.session.committer.store.path) == self.freeze_capsule["preference_store_sha256"],
                    "frozen learner state drift")
        return dict(status=status, technical_complete=complete, run_id=self.owned.run_id, source_frames=self.frame,
                    frozen_checks=self.frozen_checks, arrivals=self.evaluations.arrivals,
                    export_digest=self.evaluations.finish() if complete else None,
                    formal_result_eligibility="ENGINEERING_ONLY", cost=self.ledger.summary())

    def close(self):
        self.owned = None  # The supervisor retains the original lock through export.
        super().close()


def restrict_learner(private):
    def check(event, args):
        guard(event, args)
        if event in ("open", "os.scandir", "os.listdir", "sqlite3.connect") and isinstance(args[0], (str, bytes, Path)):
            raw = os.fsdecode(args[0])
            path = Path(unquote(raw[5:].split("?")[0]) if raw.startswith("file:") else raw)
            if path.resolve().is_relative_to(private):
                raise PermissionError("evaluation storage is not a learner input")
    sys.addaudithook(check)


def learner(root, slot, cfg, run, identity, channel):
    restrict_learner(root.parent.parent/"evaluator-private")
    try:
        with closing(IsolatedStudy(SimpleNamespace(path=root,run_id=run,identity_hash=identity),
                                   slot,cfg,channel)) as study:
            result = study.run()
            require(result["technical_complete"], "native frame loop stopped")
    except Exception as exc:
        atomic_json(root/"loop-error.json", dict(run=run, error=type(exc).__name__))
        raise SystemExit(2) from None


def reap(proc):
    if proc.pid is not None:
        if proc.is_alive():
            proc.terminate()
        proc.join(2)
        if proc.is_alive():
            proc.kill()
            proc.join()
    proc.close()


def reconcile(root, private, body, key):
    """Supervisor checks an owner signature against the actual learner trace, after learner exit."""
    summary = json.loads(owner.receipt.read(root/"summary.json"))
    raw = owner.receipt.read(private/"frozen.json")
    export = verify(key, json.loads(raw))
    require(export["opening"] == body and summary["run_id"] == body["run_id"] and
            summary["export_digest"] == owner.digest(raw) and
            summary["technical_complete"] and summary["source_frames"] == export["source_frames"] == 900,
            "foreign or incomplete owner export")
    chain, n = "", 0
    with gzip.open(root/"trajectory.jsonl.gz","rt") as trace:
        for line in trace:
            item = json.loads(line)
            require(item.pop("source_frame") == n, "non-contiguous learner trace")
            chain = content_hash([chain,n,content_hash(item)])
            n += 1
    score = export["score"]
    require(n == 900 and chain == export["outcome_chain"] and
            [w["window_s"] for w in score["windows"]] == [[3.,12.],[42.,57.]] and
            score["safety"]["observed_frames"] == 300 and not score["integrity_errors"],
            "unmatched trajectory or frozen window contract")
    return summary


class WorkerStopped(RuntimeError):
    pass


def verified_slot(anchors, run, deadline, evaluator_entry, sign):
    """Both children are supervisor-owned. Learner gets no signing capability, resolver or score store."""
    setup = anchors.checked()
    slot = setup.slots[run.path.name]
    cfg = ev.handoff.config_for(setup, slot, anchors)
    private = setup.batch/"evaluator-private"/run.run_id
    ctx = multiprocessing.get_context("spawn")
    rx, child_out = ctx.Pipe(False)
    child_in, tx = ctx.Pipe(False)
    peer = ctx.Process(target=evaluator_entry, args=(anchors,run.path,child_in,child_out,private,deadline))
    child = None
    try:
        peer.start()
        child_in.close()
        child_out.close()
        key = bytes.fromhex(receive(rx, deadline))
        delegated = ev.Delegation(key, sign(ev.delegation_message(anchors,key)))
        tx.send_bytes(owner.encode(delegated.signature.hex()))
        attestation = bytes.fromhex(receive(rx, deadline))
        body = ev._challenge(anchors, run.path, delegated)
        endorsement = sign(permit(body))
        channel = Channel(anchors,run,delegated,attestation,endorsement,rx,tx,deadline)
        owner.new_file(run.path/"frame-endorsement.json", owner.encode(dict(scope="OFFLINE_SUBSTITUTE_ONLY",
            authority_key=anchors.authority_key.hex(), delegation_message=ev.delegation_message(anchors,key).hex(),
            endorsement=endorsement.hex())))
        tx.send_bytes(owner.encode(endorsement.hex()))
        child = ctx.Process(target=learner, args=(run.path,slot,cfg,run.run_id,run.identity_hash,channel))
        child.start()
        rx.close()
        tx.close()
        child.join(max(0.,deadline-time.monotonic()))
        if child.is_alive() or time.monotonic() >= deadline:
            raise TimeoutError("supervised offline loop deadline")
        if child.exitcode != 0:
            path = run.path/"loop-error.json"
            error = json.loads(owner.receipt.read(path)) if path.exists() else {}
            raise WorkerStopped(error.get("error","learner interrupted"))
        peer.join(max(0.,deadline-time.monotonic()))
        if peer.is_alive() or time.monotonic() >= deadline:
            raise TimeoutError("evaluator shutdown deadline")
        require(peer.exitcode == 0, "evaluator stopped without successful export")
        return reconcile(run.path,private,body,key)
    finally:
        for handle in (rx,tx,child_in,child_out):
            handle.close()
        pids = dict(evaluator=peer.pid, learner=child.pid if child else None)
        if child is not None:
            reap(child)
        reap(peer)
        atomic_json(run.path/"frame-workers.json",dict(**pids,reaped=True,supervisor=os.getpid()))


def supervise(anchors, slots, evaluator_entry, sign, *, deadline):
    """Non-resumable offline harness. Exercise must return a verified export or stop the declared batch."""
    setup = anchors.checked()
    ids = list(setup.roster)
    require(slots and len(set(slots)) == len(slots) and slots == [s for s in ids if s in slots],
            "wrong engineering roster")
    root = setup.batch
    claim = root/"isolated-started.json"
    require(not os.path.lexists(root/"runs"), "not a fresh engineering batch")
    owner.new_file(claim, owner.encode(dict(slots=slots, release=anchors.release_sha256)))
    rows = [dict(slot=s, status="NOT_STARTED") for s in slots]
    report = dict(scope="OFFLINE_SUBSTITUTE_ONLY", research_slots=0, external_requests=0, rows=rows)
    def save():
        atomic_json(root/"isolated-status.json", report)
    save()
    deadline = min(deadline, time.monotonic() + setup.g["expires_at"] - time.time())
    for index, row in enumerate(rows):
        try:
            require(time.monotonic() < deadline, "expired before slot")
            sid = row["slot"]
            slot = setup.slots[sid]
            cfg = ev.handoff.config_for(setup, slot, anchors)
            row["status"] = "STAGING"
            save()
            with closing(ev.handoff.new_study_owner(root/"runs"/sid, cfg, ev.public_study(cfg, slot))) as run:
                row["run_id"] = run.run_id
                result = verified_slot(anchors,run,deadline,evaluator_entry,sign)
                require(time.monotonic() < deadline and result["technical_complete"] and result["run_id"] == run.run_id
                        and result["export_digest"] and result["source_frames"] == 900, "incomplete offline loop")
                row.update(status="COMPLETED", export_digest=result["export_digest"])
            save()
        except BaseException as exc:
            row.update(status="FAILED", error=type(exc).__name__)
            for later in rows[index+1:]:
                later["status"] = "NOT_STARTED_BATCH_STOP"
            save()
            raise
    return report
