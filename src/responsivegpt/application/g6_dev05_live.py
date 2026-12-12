"""DEV-05 v2: bind metered native SDK roles to an independently opened P1 evaluator."""
from contextlib import closing
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from types import SimpleNamespace
from urllib.parse import unquote

from . import g6_sdk_release as sdk
from .g6_cloud_contract import ROOT
from .g6_cloud_runner import public_study, study_identity
from .g6_spend_receipt import ReceiptTrust, require
from .call_identity import semantic_hash
from scripts import provision_g6_dev05_money as owner
from scripts import check_g6_dev05_ten_slot_readiness as draw
from scripts import g6_dev05_frame_evaluation as frame
from scripts.g6_dev05_research_evaluator import public_catalog
from scripts.check_g6_dev05_matched_entry import evaluator_identity
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator


KIND = "dev05_committed_study_metered_v2"
RELEASE_DOMAIN = b"ResponsiveGPT/DEV05/live-batch/v2\0"
OPEN_DOMAIN = b"ResponsiveGPT/DEV05/committed-P1-open/v2\0"


def contract(*, supplemental=False, scope=None):
    spec = sdk.manifest_contract()
    # Source hashes already cover src/. Also bind the script-side scorer, public
    # roster, target reader, transport and owner checks used by this live route.
    paths = ("g6_dev05_frame_evaluation", "g6_dev05_isolated_loop", "g6_dev05_production_handoff",
             "g6_dev05_research_evaluator", "check_g6_dev05_ten_slot_readiness",
             "check_g6_dev05_matched_entry", "audit_g6_dev05_arm_bindings",
             "check_g6_dev05_native_routing_v2", "report_g6_frozen_preference", "g6_presend_transport")
    if supplemental:
        from . import g6_dev05_followup as tail
        scope = tail.NINE
    if scope is not None:
        paths += ("inspect_g6_dev05_unstarted",)
        spec.update(limits=scope.limits, followup=scope.provenance())
    return dict(spec, version=scope.version if scope else KIND, live_scripts={p: sdk.owner.digest(
        (ROOT/"scripts"/(p+".py")).read_bytes()) for p in paths})


def check_authorities(a, setup, key, *, seconds=18000):
    from scripts.g6_dev05_production_handoff import deployment_key
    require(a.authority_key == deployment_key() and type(key) is bytes and len(key) == 32
            and len({a.authority_key, setup.key, key}) == 3, "independent deployed live authorities required")
    g = setup.g
    require(g["expires_at"] - g["not_before"] == seconds, "not the registered live window")
    require((g["input_rate"], g["output_rate"]) == (1750, 14000)
            and g["slot_cap"] <= 18_560_000_000 and g["unit_cap"] <= 92_770_000_000
            and g["batch_cap"] <= 185_530_000_000, "outside reviewed USD terms")


def opening_body(access, root, run, identity, enrollment, evaluator_pid, channel_key):
    row = public_catalog()[root.name]
    return dict(purpose=KIND, slot=root.name, unit=row["unit"], user=row["user"],
                context=row["context"], commitment=row["commitment"], program="P1",
                run_id=run, run_identity=identity, enrollment=enrollment,
                release=access.anchors.release_sha256, policy=access.anchors.policy_sha256,
                batch=access.batch_claim_sha256, slot_claim=access.slot_claim_sha256,
                learner_pid=access.owner_pid, evaluator_pid=evaluator_pid, channel_key=channel_key.hex())


@dataclass(frozen=True)
class LiveSDKRelease(sdk.SDKRelease):
    evaluator_key: bytes
    evaluator_pid: int
    channel_key: bytes
    opening_signature: bytes

    def check_evaluator(self, supervisor):
        require(type(self.evaluator_pid) is int and self.evaluator_pid > 0 and
                self.evaluator_pid not in (self.owner_pid, supervisor, os.getpid()), "independent evaluator required")
        os.kill(self.evaluator_pid, 0)

    def verify_opening(self, root, run, identity, enrollment, batch):
        self.check_evaluator(batch["supervisor_pid"])
        require(type(self.channel_key) is bytes and len(self.channel_key) == 32
                and self.channel_key not in (self.evaluator_key, self.anchors.authority_key),
                "invalid per-run evaluation key")
        body = opening_body(self, root, run, identity, enrollment, self.evaluator_pid, self.channel_key)
        owner.check_signature(self.evaluator_key, OPEN_DOMAIN + owner.encode(body), self.opening_signature)
        sdk.pinned(root/"live-evaluator.claim", owner.digest(owner.encode(body)))
        return body


def _committed_goals(row):
    # Called only within the evaluator worker, after verifying its signed batch and native slot.
    try:
        base = ROOT/draw.BASE
        receipt = json.loads(sdk.pinned(base/"receipt.json", draw.RECEIPT))
        name = "owner/hidden-targets.json"
        raw = sdk.pinned(base/name, receipt["package_sha256"][name])
        goals = {row["user"]: json.loads(raw)[row["unit"]]}
        evaluator_identity(row["unit"], row["commitment"], unit=row["unit"], user=row["user"], targets=goals)
        return goals
    except Exception:
        raise PermissionError("committed evaluation package could not be opened") from None


def serve_committed(access, root, evaluator_signer, inbox, outbox):
    """Owner-process entry. Never hand the signer, goals, score DB or evaluator to either model."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    a = access.anchors
    root = Path(root)
    pub = evaluator_signer.public_key().public_bytes_raw()
    setup, plan, policy = sdk.checked_manifest(a, live_key=pub)
    slot = setup.slots[root.name]
    row = public_catalog()[root.name]
    require(root == root.resolve() == setup.batch/"runs"/root.name and
            owner.digest(owner.encode(slot)) == row["public_slot_sha256"], "foreign evaluator slot")
    cfg = sdk.config_for(setup, slot, a)
    marker = json.loads(owner.receipt.read(root/"run_identity.json"))
    run, identity = marker["run_id"], marker["identity_hash"]
    expected = study_identity(cfg, public_study(cfg, slot))
    require(marker["identity"] == expected and identity == semantic_hash(expected), "foreign evaluator study")
    journal = root/"requests.sqlite"
    require(journal == journal.resolve(), "redirected request journal")
    with closing(sqlite3.connect(journal.as_uri()+"?mode=ro", uri=True)) as db:
        ticket = owner.receipt.verify(ReceiptTrust(a.policy_sha256, setup.key), folder=root, config=cfg,
            slot=slot, ledger=SimpleNamespace(db=db, run_id=run, identity_hash=identity), policy=policy)
        require(not db.execute("SELECT 1 FROM attempts LIMIT 1").fetchone(), "evaluator must open before inference")
    batch = json.loads(sdk.pinned(setup.batch/"batch-started.json", access.batch_claim_sha256))
    claim = json.loads(sdk.pinned(setup.batch/(root.name+".started.json"), access.slot_claim_sha256))
    supervisor = os.getppid()
    common = dict(supervisor_pid=supervisor, plan_sha256=setup.g["plan_sha256"], authorization_sha256=a.release_sha256)
    end = claim["deadline_wall_s"]
    require(batch.get("execution_kind") == KIND and sdk.production_guard_record(batch.get("power_guard"))
            and all(batch.get(k) == v for k,v in common.items())
            and claim == dict(common, slot_id=root.name, deadline_wall_s=end)
            and (ticket.start, ticket.end) == (setup.g["not_before"], setup.g["expires_at"])
            and batch["started_wall_s"] <= sdk.wall_seconds() < end <= batch["deadline_wall_s"]
            <= batch["started_wall_s"] + 18000 and end <= sdk.wall_seconds()+1800
            and type(access.owner_pid) is int and access.owner_pid > 0
            and access.owner_pid not in (os.getpid(), supervisor), "not a supervised live evaluator")
    sdk.verify_awake(batch["power_guard"])
    os.kill(access.owner_pid, 0)
    from scripts.g6_dev05_production_handoff import check_unused_slot
    check_unused_slot(a, root, run, row["unit"],window_seconds=plan["execution"]["limits"]["seconds"])
    status = json.loads(owner.receipt.read(setup.batch/"batch-status.json"))
    sdk.check_active_slot(status, tuple(setup.roster), root.name, common)
    deadline = time.monotonic() + min(end-sdk.wall_seconds(), ticket.end-time.time())
    def owner_only(event, args):
        if event.startswith(("socket.", "subprocess.")):
            raise PermissionError("the evaluator has no inference transport")
    sys.addaudithook(owner_only)
    require(not os.path.lexists(root/"live-evaluator.claim"), "evaluator already opened")
    goals = _committed_goals(row)
    scorer = ControlledEvaluator(goals, program="P1")
    channel = Ed25519PrivateKey.generate()
    key = channel.public_key().public_bytes_raw()
    body = opening_body(access, root, run, identity, ticket.digest, os.getpid(), key)
    private = setup.batch/"evaluator-private"/run
    require(not os.path.lexists(private) and private == private.resolve(), "used or redirected score storage")
    # No second opening for this run, including after a crash before the first outcome.
    owner.new_file(root/"live-evaluator.claim", owner.encode(body))
    owner.sync_dir(root)
    ticket.check_current()
    require(time.monotonic() < deadline, "evaluator opening expired")
    with inbox, outbox:
        outbox.send_bytes(owner.encode(dict(evaluator_pid=os.getpid(), channel_key=key.hex(),
            opening_signature=evaluator_signer.sign(OPEN_DOMAIN + owner.encode(body)).hex())))
        frame.serve_opened(root, body, goals, scorer, channel, inbox, outbox, private, deadline)


def restrict_learner(batch):
    """Apply in the dedicated slot and spawned slow processes, never in the supervisor."""
    private = ((ROOT/draw.BASE/"owner").resolve(), (batch/"evaluator-private").resolve())
    def guard(event, args):
        if event in ("open", "os.listdir", "os.scandir", "sqlite3.connect") and isinstance(args[0], (str, bytes, Path)):
            value = os.fsdecode(args[0])
            path = Path(unquote(value[5:].split("?")[0]) if value.startswith("file:") else value)
            if any(path.resolve().is_relative_to(folder) for folder in private):
                raise PermissionError("owner-only evaluation data is not a model input")
    sys.addaudithook(guard)


class LiveChannel(frame.Channel):
    def __init__(self, owned, access, lease, user, rx, tx):
        self.root, self.run = owned.path, owned.run_id
        self.key, self.rx, self.tx = access.channel_key, rx, tx
        self.deadline = time.monotonic() + min(lease.deadline-sdk.wall_seconds(), lease.end-time.time())
        self._start_clock(user)


@dataclass(frozen=True)
class LiveStage:
    owned: object
    access: LiveSDKRelease
    rx: object
    tx: object


def execute_slot(path, authorization, sid, stage):
    from functools import partial
    from . import g6_cloud_runtime as runtime
    from .run_identity import RunDirectory
    from scripts.g6_dev05_isolated_loop import IsolatedStudy
    access, owned = stage.access, stage.owned
    require(type(access) is LiveSDKRelease and type(owned) is RunDirectory and owned._lock is not None
            and not owned._lock.closed and os.path.samestat(os.fstat(owned._lock.fileno()),
            (owned.path/".run.lock").lstat()), "live slot requires the native writer lock")
    a = access.anchors
    require((Path(path), Path(authorization), owned.path) ==
            (a.plan, a.plan.with_name("authorization.json"), a.plan.parent/"runs"/sid), "foreign live run")
    setup, _, _ = sdk.checked_manifest(a, live_key=access.evaluator_key)
    slot = setup.slots[sid]
    cfg = sdk.config_for(setup, slot, a)
    _, _, _, lease = access.open(owned.path, cfg, "fast", owned.run_id, owned.identity_hash)
    require(not (owned.path/"execution.sqlite").exists(), "live study cannot resume")
    restrict_learner(setup.batch)
    channel = LiveChannel(owned, access, lease, cfg["users"][0], stage.rx, stage.tx)
    class Study(IsolatedStudy):
        def __init__(self):
            self.root, self.arm, self.config = owned.path, slot["arm"], cfg
            self.study = public_study(cfg, slot)
            self._initialize(owned, channel, cfg, partial(runtime.build_session, sdk_release=access),
                             partial(runtime.G6SlowProcess, sdk_release=access), local=False)

    with stage.rx, stage.tx, closing(Study()) as study:
        result = study.run()
        require(result["technical_complete"] and result["source_frames"] == 900 and result["frozen_checks"] == 300,
                "live slot did not finish; no retry")
        return result  # The supervisor must reconcile the independent signed export before advancing.


def reconcile_slot(access, root):
    """Read-only post-exit check for the supervisor; never settle or retry a request."""
    from ..infrastructure.request_ledger import normalize_usage
    from scripts.g6_dev05_isolated_loop import reconcile, sha
    a = access.anchors
    setup, _, policy = sdk.checked_manifest(a, live_key=access.evaluator_key)
    require(root == root.resolve() == setup.batch/"runs"/root.name and root.name in setup.slots,
            "foreign completion directory")
    batch = json.loads(sdk.pinned(setup.batch/"batch-started.json", access.batch_claim_sha256))
    sdk.pinned(setup.batch/(root.name+".started.json"), access.slot_claim_sha256)
    require(batch["execution_kind"] == KIND and batch["supervisor_pid"] == os.getpid(), "not the live supervisor")
    marker = json.loads(owner.receipt.read(root/"run_identity.json"))
    run, ident = marker["run_id"], marker["identity_hash"]
    slot = setup.slots[root.name]
    cfg = sdk.config_for(setup, slot, a)
    require(marker["identity"] == study_identity(cfg, public_study(cfg,slot)), "changed study at completion")
    journal = root/"requests.sqlite"
    require(journal == journal.resolve(), "redirected request ledger")
    expected = {}
    with closing(sqlite3.connect(journal.as_uri()+"?mode=ro", uri=True)) as db:
        ticket = owner.receipt.verify(ReceiptTrust(a.policy_sha256,setup.key), folder=root,config=cfg,
            slot=slot,ledger=SimpleNamespace(db=db,run_id=run,identity_hash=ident),policy=policy)
        for aid, raw, response, digest, known in db.execute(
                "SELECT attempt_id,usage,response,response_sha256,usage_status FROM attempts WHERE model=?",
                (policy["model"],)):
            require(known == "known" and response is not None and owner.digest(response.encode()) == digest,
                    "missing durable chat usage")
            usage = normalize_usage(json.loads(raw))
            require(usage is not None, "invalid reported token counts")
            inputs = usage["prompt_tokens"]
            expected[aid] = inputs*policy["input_rate"] + (usage["total_tokens"]-inputs)*policy["output_rate"]
    body = opening_body(access,root,run,ident,ticket.digest,access.evaluator_pid,access.channel_key)
    owner.check_signature(access.evaluator_key, OPEN_DOMAIN + owner.encode(body), access.opening_signature)
    sdk.pinned(root/"live-evaluator.claim", owner.digest(owner.encode(body)))
    private = setup.batch/"evaluator-private"/run
    require(private == private.resolve() and not (root/"evaluation").exists(), "redirected or exposed scores")
    summary = reconcile(root,private,body,access.channel_key)
    capsule = json.loads(owner.receipt.read(root/"freeze-capsule.json"))
    require(summary["frozen_checks"] == 300 and capsule["source_frame"] == 600 and capsule["writer_token_revoked"]
            and capsule["owned_identity_hash"] == ident and capsule["run_id"] == run
            and capsule["preference_store_sha256"] == sha(root/"preferences.sqlite"), "invalid frozen state")
    with closing(sqlite3.connect((setup.batch/owner.money.BOOK).as_uri()+"?mode=ro", uri=True)) as db:
        require(db.execute("SELECT policy,book_id,stop FROM owner").fetchall() ==
                [(a.policy_sha256,policy["book_id"], None)], "stopped or foreign book")
        rows = db.execute("SELECT attempt,actual,reserved FROM charges WHERE slot=?",(root.name,)).fetchall()
        require(expected and expected == {i:n for i,n,_ in rows} and
                all(type(n) is int and 0 <= n <= h for _,n,h in rows), "unreconciled slot charges")
        totals = db.execute("SELECT sum(actual), sum(CASE WHEN unit=? THEN actual ELSE 0 END), "
            "count(*)-count(actual) FROM charges", (slot["unit_id"],)).fetchone()
        require(totals[2] == 0 and totals[0] <= policy["batch_cap"] and totals[1] <= policy["unit_cap"]
                and sum(expected.values()) <= policy["slot_cap"], "unsettled batch or exceeded spend cap")
        roles = dict(db.execute("SELECT role,pid FROM sdk_roles WHERE slot=? AND run=? AND receipt=? AND release=?",
            (root.name,run,ticket.digest,a.release_sha256)))
        require(set(roles) == {"fast","slow"} and roles["fast"] == access.owner_pid and
                len({os.getpid(), access.evaluator_pid, *roles.values()}) == 4, "unmatched SDK workers")
    return dict(slot=root.name, run_id=run, source_frames=900, frozen_checks=300,
                export_sha256=summary["export_digest"], chat_attempts=len(expected),
                metered_nano_usd=sum(expected.values()), formal_result=False)
