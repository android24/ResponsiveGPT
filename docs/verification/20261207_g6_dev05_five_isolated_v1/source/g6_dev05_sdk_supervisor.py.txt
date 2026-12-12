"""Offline DEV-05 adapter for the native sequential batch supervisor. No live CLI."""
from contextlib import closing, nullcontext
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import sqlite3
import sys

from responsivegpt.application import g6_sdk_release as sdk
from responsivegpt.infrastructure.atomic_io import atomic_json
from responsivegpt.infrastructure.request_ledger import RequestLedger
from scripts import g6_dev05_launcher_handoff as handoff, provision_g6_dev05_money as owner
from scripts import g6_dev05_bound_evaluation as evaluation


ROOT = Path(__file__).resolve().parents[1]
WORKER = "tests.g6_sdk_supervisor_worker"
DOMAIN = b"ResponsiveGPT/DEV05/local-sdk-supervisor-probe/v1\x00"
FIVE_ARM = "disclosed_first_unit_five_arm"
RESEARCH_ENTRY = "first_slot_isolated_study_local_sdk_v1"
ADAPTIVE_ENTRY = "fixed_and_full_isolated_local_sdk_v1"
FIVE_ISOLATED = "five_isolated_studies_first_public_unit_v1"


def isolated_slots(workload):
    unit = next(iter(owner.routing.UNITS))
    arms = {RESEARCH_ENTRY: ("fixed_profile",), ADAPTIVE_ENTRY: ("fixed_profile","full"),
            FIVE_ISOLATED: owner.routing.ARMS}.get(workload, ())
    return tuple(unit+"__"+arm for arm in arms)


def message(a, workload="transport"):
    files = [Path(__file__), ROOT/"tests/g6_sdk_supervisor_worker.py", ROOT/"tests/test_g6_sdk_release.py"]
    if workload in ("disclosed_full", FIVE_ARM):
        files.extend([ROOT/"tests/g6_disclosed_full_runner.py",Path(evaluation.__file__),
                      Path(evaluation.ev.__file__)])
        if workload == FIVE_ARM:
            files.append(ROOT/"tests/g6_disclosed_five_arm.py")
    elif workload in (RESEARCH_ENTRY, ADAPTIVE_ENTRY, FIVE_ISOLATED):
        files.extend(ROOT/p for p in ("scripts/g6_dev05_research_entry.py","scripts/g6_dev05_shared_identity.py",
            "scripts/g6_dev05_disconnected_ports.py","scripts/g6_dev05_isolated_loop.py",
            "scripts/g6_dev05_frame_evaluation.py","tests/g6_disclosed_full_runner.py",
            "src/responsivegpt/interface/g6_cloud_development.py"))
        if workload == FIVE_ISOLATED:
            files.append(ROOT/"tests/g6_disclosed_five_arm.py")
    elif workload != "transport":
        raise PermissionError("unknown probe workload")
    return DOMAIN + owner.encode(dict(release=a.release_sha256, plan=str(a.plan),
                        workload=workload, files={p.name:owner.digest(p.read_bytes()) for p in files}))


def connection(path):
    return closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True))


@dataclass(frozen=True)
class SDKProbe:
    anchors: handoff.Anchors
    endorsement: bytes
    workload: str = "transport"

    @property
    def first_slot_only(self):
        return self.workload == RESEARCH_ENTRY

    @property
    def admitted_prefix(self):
        if self.workload in (ADAPTIVE_ENTRY,FIVE_ISOLATED):
            return 5
        return 1 if self.first_slot_only else None

    def isolated_slot(self, sid):
        return sid in isolated_slots(self.workload)

    def full_slot(self, sid):
        return self.workload in ("disclosed_full", FIVE_ARM) and sid==next(iter(owner.routing.UNITS))+"__full"

    def study_slot(self, sid):
        first = next(iter(owner.routing.UNITS))
        return self.full_slot(sid) or (self.workload == FIVE_ARM and
                                      sid in {first+"__"+arm for arm in owner.routing.ARMS})

    @property
    def expires_at(self):
        return json.loads(self.anchors.grant)["expires_at"]

    def schedule(self, path, authorization, *, fresh=False):
        a = self.anchors
        owner.require((path, authorization) == (a.plan, a.plan.with_name("authorization.json")),
                      "foreign supervisor inputs")
        owner.check_signature(a.authority_key, message(a,self.workload), self.endorsement)
        setup, plan, policy = sdk.checked_manifest(a)
        with connection(setup.batch/owner.money.BOOK) as db:
            owner.require(db.execute("SELECT policy,book_id,stop FROM owner").fetchall() ==
                          [(a.policy_sha256,policy["book_id"],None)], "foreign or stopped supervisor book")
            owner.require(not db.execute("SELECT 1 FROM charges WHERE actual IS NULL LIMIT 1").fetchone(),
                          "unresolved slot reservation")
            if fresh:
                owner.require(not any(os.path.lexists(setup.batch/n) for n in
                              ("runs","batch-started.json","batch-status.json",handoff.CLAIM,handoff.STATUS))
                              and not db.execute("SELECT 1 FROM enrollments LIMIT 1").fetchone()
                              and not db.execute("SELECT 1 FROM charges LIMIT 1").fetchone(), "batch already used")
        return dict(plan, budgets=dict(max_wall_time_s=plan["execution"]["limits"]["seconds"]),
                    stop_policy=plan["execution"]["stop_policy"])

    def child(self, path, sid, ownership, deadline):
        a = self.anchors
        batch, slot = (owner.receipt.read(path.with_name(n)) for n in ("batch-started.json",sid+".started.json"))
        marker = json.loads(batch)
        owner.require(all(marker[k] == v for k,v in ownership.items()) and
                      marker["execution_kind"] == "OFFLINE_SDK_PROBE" and marker["supervisor_pid"] == os.getpid()
                      and json.loads(slot) == dict(ownership, slot_id=sid, deadline_wall_s=deadline),
                      "foreign supervisor claims")
        anchors = {k:(v.hex() if isinstance(v,bytes) else str(v)) for k,v in asdict(a).items()}
        data = owner.encode(dict(anchors=anchors, endorsement=self.endorsement.hex(), workload=self.workload,
                                 batch=owner.digest(batch), slot=owner.digest(slot)))
        packet = path.with_name(sid+".sdk-probe.json")
        owner.new_file(packet,data)
        # No credentials, inherited PYTHONPATH, provider endpoints or proxy settings in the worker.
        env = dict(PYTHONPATH=os.pathsep.join(map(str,(ROOT,ROOT/"src"))), PYTHONDONTWRITEBYTECODE="1",
                   OPENBLAS_NUM_THREADS="1")
        return [sys.executable,"-B","-m",WORKER,str(packet),owner.digest(data),sid], env

    def reconcile(self, sid, pid):
        a = self.anchors
        self.schedule(a.plan,a.plan.with_name("authorization.json"))
        root = a.plan.parent/"runs"/sid
        with connection(root/"requests.sqlite") as journal, connection(a.plan.parent/owner.money.BOOK) as db:
            run, identity = journal.execute("SELECT run_id,identity_hash FROM owner").fetchone()
            enrollment = db.execute("SELECT receipt FROM enrollments WHERE slot=? AND run_id=? AND identity=?",
                                    (sid,run,identity)).fetchone()
            roles = dict(db.execute("SELECT role,pid FROM sdk_roles WHERE slot=? AND run=? AND release=? AND receipt=?",
                             (sid,run,a.release_sha256,enrollment[0] if enrollment else "")))
            settled = dict(db.execute("SELECT attempt,actual FROM charges WHERE slot=?", (sid,)))
            rates = json.loads(a.grant)
            costs = {}
            plan = json.loads(a.plan.read_bytes())
            binding = plan["binding"]
            chat = binding["chat_model"]
            others = journal.execute("SELECT DISTINCT model,context,state FROM attempts WHERE model!=?",(chat,)).fetchall()
            owner.require(not others or ((self.study_slot(sid) or self.isolated_slot(sid)) and others==[(binding["embedding_model"],"retrieval","parsed")]),
                          "unexpected non-chat attempt")
            for aid, payload in journal.execute("SELECT attempt_id,usage FROM attempts WHERE usage_status='known' AND model=?", (chat,)):
                usage = json.loads(payload)
                costs[aid] = (usage["prompt_tokens"]*rates["input_rate"] +
                              (usage["total_tokens"]-usage["prompt_tokens"])*rates["output_rate"])
            sent = {r for r, in journal.execute("SELECT DISTINCT attempt_id FROM events JOIN attempts USING(attempt_id) WHERE events.state='dispatch_started' AND model=?", (chat,))}
            if self.study_slot(sid):
                from tests.g6_disclosed_full_runner import read, public_goal, verify_result
                cfg = read(root,"config.json")
                if self.workload == FIVE_ARM:
                    from tests.g6_disclosed_five_arm import verify_study
                    score = verify_study(root,run,identity,next(s for s in plan["slots"] if s["slot_id"]==sid))
                else:
                    score = verify_result(root,run,identity)
                checked = evaluation.verify_export(self,root,cfg,public_goal(cfg["users"][0]),score)
                owner.require(checked == read(root,"disclosed-bound-export.json"), "frozen handoff export drift")
            if self.isolated_slot(sid):
                from scripts.g6_dev05_research_entry import verify_completed
                verify_completed(self,root,run,identity,roles)
            owner.require(roles.keys()=={"fast","slow"} and roles["fast"]==pid!=roles["slow"]
                          and (len(sent)>0 if self.study_slot(sid) or self.isolated_slot(sid) else len(sent)==3)
                          and settled.keys()==sent and settled==costs,
                          "incomplete offline SDK slot accounting")


@dataclass(frozen=True)
class DisclosedStage:
    probe: SDKProbe
    owned: object
    access: sdk.SDKRelease
    evaluation: evaluation.OpenedEvaluation

    def bind(self,runner_type,root,cfg,targets):
        from tests.g6_disclosed_full_runner import active_fixture, public_goal, OfflineSlow
        from responsivegpt.application.run_identity import RunDirectory
        a=self.probe.anchors
        sid=cfg["g6_binding"]["slot_id"]
        owner.require(type(self.probe) is SDKProbe and type(self.access) is sdk.SDKRelease and
                      self.access.anchors==a and self.probe.study_slot(sid) and
                      active_fixture.get()==(root,owner.digest(owner.encode(cfg))) and
                      targets==public_goal(cfg["users"][0]),"disconnected prospect-free workload required")
        self.probe.schedule(a.plan,a.plan.with_name("authorization.json"))
        _,slot,_,_=self.access.open(root,cfg,"fast",self.owned.run_id,self.owned.identity_hash)
        marker=json.loads(owner.receipt.read(root/"run_identity.json"))
        owner.require(type(self.owned) is RunDirectory and
                      self.owned.path==root and self.owned._lock is not None and
                      marker["identity"]["study"]==handoff.public_study(cfg,slot) and
                      runner_type is owner.routing.select(owner.routing.SCOPE,slot).runner_type() and
                      not (root/"execution.sqlite").exists(),"not a fresh staged native study arm")
        owner.require(type(self.evaluation) is evaluation.OpenedEvaluation, "missing original evaluator")
        return slot,OfflineSlow,self.evaluation.take(self.owned,self.probe,cfg,targets)


def stage_probe(packet, digest, sid, exercise):
    """Only the fixed disconnected probe calls this, from inside the owned slot child."""
    body = json.loads(sdk.pinned(packet,digest))
    fields = dict(body["anchors"])
    fields["plan"] = Path(fields["plan"])
    for k in ("authority_key","grant","grant_signature","release_signature"):
        fields[k] = bytes.fromhex(fields[k])
    a = handoff.Anchors(**fields)
    p = SDKProbe(a,bytes.fromhex(body["endorsement"]),body["workload"])
    plan = p.schedule(a.plan,a.plan.with_name("authorization.json"))
    setup = owner.OwnerSetup(a.plan,a.grant,a.grant_signature,authority_key=a.authority_key,grant_sha256=a.grant_sha256)
    slot = setup.slots[sid]
    owner.require(p.admitted_prefix is None or sid in list(setup.roster)[:p.admitted_prefix], "outside signed slot scope")
    owner.require(packet == setup.batch/(sid+".sdk-probe.json"), "foreign probe path")
    common = dict(plan_sha256=setup.g["plan_sha256"],authorization_sha256=a.release_sha256,supervisor_pid=os.getppid())
    batch = json.loads(sdk.pinned(setup.batch/"batch-started.json",body["batch"]))
    claim = json.loads(sdk.pinned(setup.batch/(sid+".started.json"),body["slot"]))
    deadline = claim["deadline_wall_s"]
    owner.require(all(batch[k]==v for k,v in common.items()) and batch["execution_kind"]=="OFFLINE_SDK_PROBE"
                  and claim == dict(common,slot_id=sid,deadline_wall_s=deadline)
                  and plan["stop_policy"]==sdk.STOP_POLICY, "not an owned offline slot")
    handoff.before(deadline)
    owner.new_file(setup.batch/(sid+".consumed.json"),owner.encode(claim))
    cfg = handoff.config_for(setup,slot,a)
    root = setup.batch/"runs"/sid
    owner.require(root == root.resolve() and not os.path.lexists(root), "slot already staged")
    access = sdk.SDKRelease(a,os.getpid(),body["batch"],body["slot"])
    with closing(handoff.new_study_owner(root,cfg,handoff.public_study(cfg,slot))) as run, (
            evaluation.prepare(p,run,cfg,slot,deadline) if p.study_slot(sid) else nullcontext()) as opened:
        RequestLedger(root/"requests.sqlite",run_id=run.run_id,identity_hash=run.identity_hash,
                      run_limits=cfg["run_limits"]).close()
        atomic_json(root/"ready-to-enroll.json",dict(slot=sid,run_id=run.run_id,policy_sha256=a.policy_sha256,
                                                     authorization_sha256=a.release_sha256))
        handoff.wait_for_signature(root,deadline)
        handoff.before(deadline)
        if p.isolated_slot(sid):
            from responsivegpt.interface.g6_cloud_development import execute_slot
            from scripts.g6_dev05_research_entry import DisclosedSlot
            execute_slot(a.plan,a.plan.with_name("authorization.json"),sid,supervised=DisclosedSlot(p,run,cfg,access))
        elif p.study_slot(sid):
            from tests.g6_disclosed_full_runner import exercise_full, public_goal, read
            stage = DisclosedStage(p,run,access,opened)
            if p.workload == FIVE_ARM:
                from tests.g6_disclosed_five_arm import exercise_study
                exercise_study(root,cfg,stage,slot)
            else:
                exercise_full(root,cfg,stage,slot)
            checked = evaluation.verify_export(p,root,cfg,public_goal(cfg["users"][0]),read(root,"disclosed-score.json"))
            owner.new_file(root/"disclosed-bound-export.json", owner.encode(checked))
        else:
            exercise((root,run,cfg,access))
