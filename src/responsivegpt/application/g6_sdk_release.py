"""Single-use, process-bound DEV-05 SDK admission. Never loads keys or launches a batch."""
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import time
from contextlib import closing
from types import SimpleNamespace

from scripts import provision_g6_dev05_money as owner
from scripts.g6_dev05_launcher_handoff import Anchors, config_for, verifier_hash
from .g6_cloud_contract import STOP_POLICY
from .g6_host_runtime import MIN_BATTERY_PERCENT, verify_awake, wall_seconds
from .g6_spend_receipt import ReceiptTrust, read, require


DOMAIN = b"ResponsiveGPT/DEV05/execute-native-sdk/v1\x00"
PURPOSE = "single_use_g6_development_sdk_v1"
PRODUCTION_CHECK = "DEV05_PRODUCTION_PRE_DISPATCH_V1"


def production_guard_record(record):
    """Validate the signed record shape, not the live state of the machine."""
    if type(record) is not dict or set(record)!={"caffeinate_pid","assertions","initial_sleep_offset_s","initial_power"}:
        return False
    power = record["initial_power"]
    return (type(record["caffeinate_pid"]) is int and record["caffeinate_pid"]>0 and
            record["assertions"]==["PreventSystemSleep","PreventUserIdleSystemSleep"] and
            type(record["initial_sleep_offset_s"]) in (float,int) and math.isfinite(record["initial_sleep_offset_s"]) and
            type(power) is dict and power.get("source")=="AC Power" and
            power.get("minimum_battery_percent")==MIN_BATTERY_PERCENT and
            type(power.get("battery_percent")) is int and MIN_BATTERY_PERCENT<=power["battery_percent"]<=100)


def manifest_contract():
    return dict(version=PURPOSE, code_sha256=verifier_hash(), stop_policy=STOP_POLICY,
                design_sha256="43513a701e84bc8faed6349e93d24e0acc4d0d82ac6ef2cea4979b92ef5ef45e",
                draw_sha256="4cc61628cd5dc6062f9c705959137a903412b906d781ed2ff7dbdad5c1811c1e",
                limits=dict(slots=10, parallel_slots=1, attempts=6000, tokens=20000000, seconds=18000))


def pinned(path, digest):
    raw = read(path)
    require(hashlib.sha256(raw).hexdigest() == digest, "SDK input changed: " + path.name)
    return raw


def checked_manifest(a, *, live_key=None):
    require(type(a) is Anchors, "missing public SDK trust anchors")
    setup = owner.OwnerSetup(a.plan, a.grant, a.grant_signature, authority_key=a.authority_key,
                             grant_sha256=a.grant_sha256)
    g = setup.g
    plan = json.loads(pinned(a.plan, g["plan_sha256"]))
    contract, domain, purpose, extra = manifest_contract(), DOMAIN, PURPOSE, {}
    if live_key is not None:
        from . import g6_dev05_live as live
        from . import g6_dev05_followup as tail
        scope = tail.scope_for(plan)
        contract = live.contract(scope=scope)
        live.check_authorities(a, setup, live_key, seconds=contract["limits"]["seconds"])
        domain, purpose = (scope.domain, scope.version) if scope else (live.RELEASE_DOMAIN, live.KIND)
        extra = dict(evaluator_public_key=live_key.hex())
    require(set(plan) == {"scope","slots","binding","execution"} and
            owner.encode(plan["execution"]) == owner.encode(contract), "not the exact SDK execution manifest")
    auth = setup.batch / "authorization.json"
    raw = pinned(auth, a.release_sha256)
    owner.check_signature(a.authority_key, domain + raw, a.release_signature)
    require(json.loads(raw) == dict(purpose=purpose, plan_sha256=g["plan_sha256"], **extra,
                grant_sha256=a.grant_sha256, policy_sha256=a.policy_sha256,
                not_before=g["not_before"], expires_at=g["expires_at"]), "foreign SDK release")
    policy = json.loads(pinned(setup.batch/owner.money.POLICY, a.policy_sha256))
    book = setup.batch/owner.money.BOOK
    require(book == book.resolve() and book.is_file(), "missing or redirected money book")
    st = book.stat()
    require(policy == dict(setup.base, book_id=policy["book_id"], local_book_file=[st.st_dev, st.st_ino]),
            "policy does not implement signed funding grant")
    return setup, plan, policy


@dataclass(frozen=True)
class SDKRelease:
    """Only public trust data crosses spawn. The opened RoleLease never does."""
    anchors: Anchors
    owner_pid: int
    batch_claim_sha256: str
    slot_claim_sha256: str

    def open(self, root, config, role, run_id, identity_hash, *, production_check_only=False):
        a = self.anchors
        require(type(a) is Anchors and role in ("fast", "slow") and type(self.owner_pid) is int
                and self.owner_pid == (os.getpid() if role == "fast" else os.getppid()), "foreign SDK worker")
        from .g6_dev05_live import LiveSDKRelease, KIND
        live = type(self) is LiveSDKRelease
        require(type(self) is SDKRelease or live, "unknown SDK admission type")
        require(not (live and production_check_only), "live and check-only releases cannot be combined")
        setup, plan, policy = checked_manifest(a, live_key=self.evaluator_key if live else None)
        g = setup.g
        sid = config["g6_binding"]["slot_id"]
        slot = setup.slots[sid]
        root = Path(root)
        require(root == root.resolve() == setup.batch/"runs"/sid and config == config_for(setup, slot, a),
                "foreign SDK slot or config")
        journal = root/"requests.sqlite"
        require(journal == journal.resolve() and journal.is_file(), "unstaged request journal")
        trust = ReceiptTrust(a.policy_sha256, setup.key)
        with closing(sqlite3.connect(journal.as_uri()+"?mode=ro", uri=True)) as db:
            require(db.execute("SELECT run_id,identity_hash FROM owner").fetchall() == [(run_id,identity_hash)],
                    "unstaged request owner")
            limits = db.execute("SELECT detail FROM events WHERE state='run_limits_bound'").fetchall()
            require(len(limits) == 1 and json.loads(limits[0][0]) == config["run_limits"], "unstaged limits")
            ticket = owner.receipt.verify(trust, folder=root, config=config, slot=slot,
                        ledger=SimpleNamespace(run_id=run_id, identity_hash=identity_hash, db=db), policy=policy)
            require((ticket.start,ticket.end) == (g["not_before"],g["expires_at"]), "foreign SDK ticket window")
        batch_file = setup.batch/"batch-started.json"
        slot_file = setup.batch/(sid+".started.json")
        batch = json.loads(pinned(batch_file, self.batch_claim_sha256))
        claim = json.loads(pinned(slot_file, self.slot_claim_sha256))
        if live:
            require(batch.get("execution_kind") == KIND and production_guard_record(batch.get("power_guard")),
                    "live supervisor and power guard required")
            self.verify_opening(root, run_id, identity_hash, ticket.digest, batch)
        elif production_check_only:
            require(batch.get("execution_kind")==PRODUCTION_CHECK and production_guard_record(batch.get("power_guard")),
                    "production claim required")
        else:
            require(batch.get("execution_kind")=="OFFLINE_SDK_PROBE" and
                    batch.get("power_guard")=={"fixture_awake":True}, "no dispatchable production SDK release")
        supervisor = batch["supervisor_pid"]
        require(type(supervisor) is int and supervisor > 0 and supervisor != self.owner_pid and
                (role != "fast" or os.getppid() == supervisor), "foreign SDK supervisor")
        common = dict(plan_sha256=g["plan_sha256"], authorization_sha256=a.release_sha256, supervisor_pid=supervisor)
        deadline = claim["deadline_wall_s"]
        require(all(batch.get(k) == v for k,v in common.items()) and batch.get("power_guard")
                and claim == dict(common, slot_id=sid, deadline_wall_s=deadline)
                and all(type(v) in (float,int) and math.isfinite(v) for v in
                        (deadline,batch["started_wall_s"],batch["deadline_wall_s"]))
                and batch["started_wall_s"] <= wall_seconds() < deadline <= batch["deadline_wall_s"]
                <= batch["started_wall_s"] + 18000 and deadline <= wall_seconds()+1800, "foreign SDK deadline")
        lease = RoleLease(self, root, role, os.getpid(), supervisor, deadline, g["not_before"], g["expires_at"],
                          g["plan_sha256"], tuple(setup.roster))
        lease.check()
        if production_check_only:
            # This boundary never returns a lease, opens a client, or claims a role in the book.
            return dict(role=role,pid=os.getpid(),run_id=run_id,identity=identity_hash,
                        slot=sid,release=a.release_sha256,policy=a.policy_sha256,enrollment=ticket.digest)
        verify_awake(batch["power_guard"])
        return plan, slot, trust, lease


@dataclass(frozen=True)
class RoleLease:
    release: SDKRelease
    root: Path
    role: str
    pid: int
    supervisor: int
    deadline: float
    start: int
    end: int
    plan_sha256: str
    roster: tuple

    def __reduce__(self):
        raise TypeError("An opened SDK role cannot cross a process boundary")

    def check(self):
        a = self.release.anchors
        require(os.getpid() == self.pid and os.getppid() ==
                (self.release.owner_pid if self.role == "slow" else self.supervisor), "SDK process changed")
        require(self.start <= time.time() < self.end and wall_seconds() < self.deadline, "SDK release expired")
        os.kill(self.supervisor, 0)
        from .g6_dev05_live import LiveSDKRelease
        if type(self.release) is LiveSDKRelease:
            self.release.check_evaluator(self.supervisor)
        pinned(a.plan.with_name("authorization.json"), a.release_sha256)
        pinned(a.plan.with_name("batch-started.json"), self.release.batch_claim_sha256)
        pinned(a.plan.with_name(self.root.name+".started.json"), self.release.slot_claim_sha256)
        status = json.loads(read(a.plan.with_name("batch-status.json")))
        check_active_slot(status, self.roster, self.root.name, dict(plan_sha256=self.plan_sha256,
                          authorization_sha256=a.release_sha256, supervisor_pid=self.supervisor))

    def claim(self, meter):
        require((meter.enrollment.start, meter.enrollment.end) == (self.start, self.end),
                "SDK enrollment window mismatch")
        with meter.transaction() as db:
            self.check()
            require(meter.stop_reason(db) is None, "batch halted")
            meter.check_pending(db)
            db.execute("""CREATE TABLE IF NOT EXISTS sdk_roles
                (slot TEXT, role TEXT, run TEXT, receipt TEXT, release TEXT, pid INTEGER,
                 PRIMARY KEY(slot,role))""")
            try:
                db.execute("INSERT INTO sdk_roles VALUES(?,?,?,?,?,?)", self.record(meter))
            except sqlite3.IntegrityError:
                meter.halt(db, "SDK role already consumed")

    def record(self, meter):
        return (meter.slot, self.role, meter.native.run_id, meter.enrollment.digest,
                self.release.anchors.release_sha256, self.pid)

    def before_sdk(self, meter, db):
        try:
            self.check()
            require(meter.stop_reason(db) is None, "batch halted")
            pinned(meter.plan_path, self.plan_sha256)
            pinned(meter.batch / owner.money.POLICY, self.release.anchors.policy_sha256)
            meter.enrollment.check_current()
            require(db.execute("SELECT * FROM sdk_roles WHERE slot=? AND role=?",
                               (meter.slot,self.role)).fetchone() == self.record(meter), "foreign SDK role claim")
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            meter.halt(db, "SDK release no longer current")


def check_active_slot(status, roster, sid, common):
    rows = status["runs"]
    i = roster.index(sid)
    require(all(status.get(k) == v for k, v in common.items()) and status["stop_policy"] == STOP_POLICY
            and tuple(r["slot_id"] for r in rows) == roster
            and all(r["status"] == "COMPLETED" and r.get("exit_code") == 0 and not r.get("batch_stop")
                    and not r.get("wall_stop") for r in rows[:i])
            and rows[i]["status"] == "STARTED_WITHOUT_FINAL_STATUS"
            and all(r["status"] == "NOT_STARTED" for r in rows[i+1:]), "inactive or out-of-order SDK slot")
