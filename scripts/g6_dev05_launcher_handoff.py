"""Offline-only DEV-05 launcher handshake. Never constructs an SDK client or an evaluator."""
import argparse
from contextlib import closing
from dataclasses import dataclass
import json
import multiprocessing
import os
from pathlib import Path
import sqlite3
import sys
import time
from types import SimpleNamespace

from responsivegpt.application import g6_cloud_runtime as runtime
from responsivegpt.application.g6_cloud_contract import source_hashes
from responsivegpt.application.g6_cloud_runner import new_study_owner, public_study
from responsivegpt.application.g6_host_runtime import wall_seconds
from responsivegpt.infrastructure.atomic_io import atomic_json
from responsivegpt.infrastructure.request_ledger import RequestLedger
from scripts import provision_g6_dev05_money as owner
from scripts.provision_g6_dev05_money import require


DOMAIN = b"ResponsiveGPT/DEV05/no-send-handoff/v1\x00"
CLAIM = "handoff-started.json"
STATUS = "handoff-status.json"


def verifier_hash():
    sources = source_hashes()
    for path in (Path(__file__), Path(owner.__file__)):
        sources[path.name] = owner.digest(path.read_bytes())
    return owner.digest(owner.encode(sources))


@dataclass(frozen=True)
class Anchors:
    plan: Path
    authority_key: bytes
    grant: bytes
    grant_signature: bytes
    grant_sha256: str
    policy_sha256: str
    release_sha256: str
    release_signature: bytes

    def checked(self):
        setup = owner.OwnerSetup(self.plan, self.grant, self.grant_signature, authority_key=self.authority_key,
                                 grant_sha256=self.grant_sha256)
        require(set(json.loads(owner.receipt.read(self.plan))) == {"scope", "binding", "slots"},
                "only a public handoff manifest, never an executable research plan")
        raw = owner.receipt.read(self.plan.with_name("authorization.json"))
        require(owner.digest(raw) == self.release_sha256, "changed launcher release")
        owner.check_signature(self.authority_key, DOMAIN + raw, self.release_signature)
        expected = dict(purpose="verify_two_roles_without_dispatch_v1", verifier_sha256=verifier_hash(),
                        plan_sha256=setup.g["plan_sha256"],
                        scope=owner.routing.SCOPE, grant_sha256=self.grant_sha256, policy_sha256=self.policy_sha256)
        require(json.loads(raw) == expected, "release does not bind exact no-send scope")
        raw = owner.receipt.read(setup.batch / owner.money.POLICY)
        require(owner.digest(raw) == self.policy_sha256, "changed money policy")
        policy = json.loads(raw)
        book = setup.batch / owner.money.BOOK
        require(book == book.resolve() and book.is_file(), "missing or redirected book")
        st = book.stat()
        require(policy == dict(setup.base, local_book_file=[st.st_dev, st.st_ino], book_id=policy["book_id"]),
                "foreign book or grant")
        with closing(sqlite3.connect(book.as_uri()+"?mode=ro", uri=True)) as db:
            require(db.execute("SELECT policy,book_id,stop FROM owner").fetchall() ==
                    [(self.policy_sha256, policy["book_id"], None)], "foreign or stopped book")
            require(db.execute("SELECT 1 FROM charges LIMIT 1").fetchone() is None, "not an unused rehearsal book")
        return setup


def config_for(setup, slot, anchors):
    return owner.normalize_config(slot["public_execution"], binding=setup.binding, plan_path=setup.path,
                                  plan_sha256=setup.g["plan_sha256"], authorization_path=setup.batch/"authorization.json",
                                  authorization_sha256=anchors.release_sha256, slot_id=slot["slot_id"],
                                  scope=owner.routing.SCOPE, slot=slot)


def before(deadline):
    if wall_seconds() >= deadline:
        raise TimeoutError("handoff deadline reached")


def verify_role(anchors, deadline, *, root, config, run_id, identity_hash, role):
    before(deadline)
    setup = anchors.checked()
    sid = config["g6_binding"]["slot_id"]
    slot = setup.slots[sid]
    cfg = config_for(setup, slot, anchors)
    require(cfg == config and Path(root) == setup.batch/"runs"/sid, "foreign role configuration or root")
    path = setup.batch / "runs" / sid / "requests.sqlite"
    require(path == path.resolve() and path.is_file(), "missing native journal")
    # A verifier must never create/repair the native owner or journal it is verifying.
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        require(db.execute("SELECT 1 FROM attempts LIMIT 1").fetchone() is None, "journal already used")
        limits = db.execute("SELECT detail FROM events WHERE state='run_limits_bound'").fetchall()
        require(len(limits) == 1 and json.loads(limits[0][0]) == cfg["run_limits"], "native budget drift")
        native = SimpleNamespace(db=db, path=path, run_id=run_id, identity_hash=identity_hash)
        bound = owner.money.MeteredChatLedger(native, config=cfg, slot=slot, role=role,
                    trust=owner.receipt.ReceiptTrust(anchors.policy_sha256, setup.key))
        ticket = bound.enrollment
        require((ticket.start, ticket.end) == (setup.g["not_before"], setup.g["expires_at"]),
                "slot validity differs from signed funding window")
        ticket.check_current()
    before(deadline)
    return dict(role=role, pid=os.getpid(), run_id=run_id, identity_hash=identity_hash, receipt=ticket.digest,
                policy=anchors.policy_sha256, release=anchors.release_sha256)


def slow_check(pipe, root, run_id, identity_hash, config, handoff):
    # spawn does not inherit the parent's Python audit hook.
    from scripts.audit_g6_dev05_evaluator_handoff import guard
    sys.addaudithook(guard)
    runtime.slow_worker(pipe, root, run_id, identity_hash, config, handoff_only=handoff)


def verify_slow(anchors, root, run_id, identity_hash, cfg, deadline):
    before(deadline)
    ctx = multiprocessing.get_context("spawn")
    rx, tx = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=slow_check, args=(tx, root, run_id, identity_hash, cfg, (anchors, deadline)))
    try:
        proc.start()
        tx.close()
        if not rx.poll(max(0, deadline-wall_seconds())):
            raise TimeoutError("slow verifier deadline")
        result = rx.recv()
        require(result.get("role") == "slow", "slow verifier refused: " + result.get("error_type", "invalid reply"))
        proc.join(max(0, deadline-wall_seconds()))
        before(deadline)
        require(proc.exitcode == 0 and result["pid"] == proc.pid, "invalid slow verifier exit")
        return result
    finally:
        tx.close()
        rx.close()
        if proc.pid is not None:
            if proc.is_alive():
                proc.terminate()
                proc.join(2)
            if proc.is_alive():
                proc.kill()
            proc.join()
        proc.close()


def wait_for_signature(folder, deadline):
    while not (folder / owner.receipt.SIGNATURE).is_file():
        before(deadline)
        time.sleep(min(.1, max(0, deadline-wall_seconds())))


def rehearse(anchors):
    started = wall_seconds()
    setup = anchors.checked()
    root = setup.batch
    require(not any(os.path.lexists(root/f) for f in ("runs", CLAIM, STATUS)), "handoff is single-use")
    owner.new_file(root/CLAIM, owner.encode(dict(pid=os.getpid(), release=anchors.release_sha256)))
    owner.sync_dir(root)
    rows = [dict(slot=sid, status="NOT_STARTED") for sid in setup.roster]
    report = dict(scope="ENGINEERING_HANDOFF_ONLY", research_slots=0, model_calls=0, runs=rows)
    atomic_json(root/STATUS, report)
    end = min(started + 18000, wall_seconds() + setup.g["expires_at"] - time.time())
    unit_ends = {}
    for index, row in enumerate(rows):
        sid = row["slot"]
        slot = setup.slots[sid]
        start = wall_seconds() if index else started
        deadline = min(end, unit_ends.setdefault(slot["unit_id"], start+9000), start+1800)
        stage = "before_owner"
        try:
            before(deadline)
            anchors.checked()
            cfg = config_for(setup, slot, anchors)
            folder = root/"runs"/sid
            require(folder == folder.resolve() and not os.path.lexists(folder), "existing or redirected slot")
            row["status"] = "STAGING"
            atomic_json(root/STATUS, report)
            stage = "stage_owner_and_journal"
            with closing(new_study_owner(folder, cfg, public_study(cfg, slot))) as run:
                RequestLedger(folder/"requests.sqlite", run_id=run.run_id, identity_hash=run.identity_hash,
                              run_limits=cfg["run_limits"]).close()
                before(deadline)
                atomic_json(folder/"ready-to-enroll.json", dict(slot=sid, run_id=run.run_id,
                            policy_sha256=anchors.policy_sha256, authorization_sha256=anchors.release_sha256))
                stage = "await_enrollment"
                wait_for_signature(folder, deadline)
                args = (folder, run.run_id, run.identity_hash, cfg)
                stage = "verify_fast"
                fast = runtime.model_components(*args, role="fast", handoff_only=(anchors, deadline))
                stage = "verify_slow"
                slow = verify_slow(anchors, *args, deadline)
                require(slow == dict(fast, role="slow", pid=slow["pid"]) and slow["pid"] != fast["pid"],
                        "roles did not bind the same owner/release")
                stage = "final_check"
                require(runtime.model_components(*args, role="fast", handoff_only=(anchors, deadline)) == fast,
                        "fast evidence changed during spawn")
                row.update(status="HANDOFF_VERIFIED", roles=[fast, slow])
            atomic_json(root/STATUS, report)
            before(deadline)
        except BaseException as exc:
            row.update(status="HANDOFF_STOPPED", failure_stage=stage, reason=type(exc).__name__)
            for remaining in rows[index+1:]:
                remaining["status"] = "NOT_STARTED_BATCH_STOP"
            atomic_json(root/STATUS, report)
            raise
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("plan", "grant", "grant-signature", "release-signature"):
        p.add_argument("--"+name, type=Path, required=True)
    for name in ("authority-public-key", "grant-sha256", "policy-sha256", "release-sha256"):
        p.add_argument("--"+name, required=True)
    a = p.parse_args(argv)
    anchors = Anchors(a.plan, bytes.fromhex(a.authority_public_key), a.grant.read_bytes(),
                      a.grant_signature.read_bytes(), a.grant_sha256, a.policy_sha256,
                      a.release_sha256, a.release_signature.read_bytes())
    print(json.dumps(rehearse(anchors)))
    return 0
