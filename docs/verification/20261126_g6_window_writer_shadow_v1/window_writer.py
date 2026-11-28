"""Source-time qualification adapter for isolated, fresh G6 development runs."""
import json
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CLOCK = HERE.parent / "20261126_g6_intent_clock_v1"
sys.path.insert(0, str(CLOCK))
from clock_replay import checked_intent, content_hash, replay_window, require
from responsivegpt.application.execution_service import ExecutionService
from responsivegpt.application.longitudinal_risk import context_group_id
from responsivegpt.application.preference_committer import PreferenceCommitter
from responsivegpt.domain.preference_state import PreferenceState
from responsivegpt.infrastructure.execution_store import unpack_body

METHOD = "g6_source_time_window_writer_shadow_v1"
STARTS = tuple(episode + offset for episode in (0, 300) for offset in (0, 60, 120, 180))
CUTS = {i for start in STARTS for i in range(max(0, start-1), start+15)}


class ClockRecorder(ExecutionService):
    def __init__(self, store, binding):
        self.store = store
        self.binding = binding

    def check(self, observation, snapshot, **kwargs):
        action = super().check(observation, snapshot, **kwargs)
        frame = observation["source_frame"]
        if frame not in CUTS:
            return action
        user = snapshot.user_id
        with self.store.connection() as db:
            profile = self.store.load(user, db)
            version = db.execute("SELECT intent_version FROM profiles WHERE user_id=?", (user,)).fetchone()[0]
            cursor = db.execute("SELECT max(sequence) FROM audits WHERE user_id=?", (user,)).fetchone()[0]
            require(profile.content_hash == snapshot.profile_hash and profile.version == snapshot.profile_version
                    and version == snapshot.intent_version, "state changed during action check")
        action["clock_cut"] = dict(schema="window_intent_clock_v1", run_id=self.binding["run_id"],
             identity_hash=self.binding["execution_identity"], candidate=self.binding["method_hash"],
             user=user, frame=frame, source_time_s=observation["source_time_s"], cursor=cursor,
             profile_hash=profile.content_hash, profile_version=profile.version, intent_version=version,
             snapshot_hash=snapshot.effective_hash)
        return action


class IncompleteWindow(Exception):
    pass


class WindowIntegrityError(RuntimeError):
    """Stop this candidate even when the slow queue handles ordinary invalid model outputs."""


def row_at(journal, frame, phase):
    row = journal.execute("SELECT body,body_hash FROM phases WHERE frame_id=? AND phase=?", (frame,phase)).fetchone()
    if row is None:
        raise IncompleteWindow("missing journal frame")
    body = unpack_body(row[0])
    require(content_hash(body) == row[1], "corrupt journal record")
    return body


def intent_change(db, user, run_id, row):
    body = json.loads(row["body"])
    if row["action"] in ("intent_revoked","intent_expired"):
        return dict(action=row["action"].removeprefix("intent_"), intent=body, sequence=row["sequence"])
    proposal, result = body["proposal"], body["result"]
    if result["scope"] != "temporary" or result["status"] != "committed":
        return None
    fid, = proposal["feedback_ids"]
    feedback = db.execute("SELECT body,body_hash FROM feedback WHERE user_id=? AND feedback_id=?", (user,fid)).fetchone()
    event = json.loads(feedback["body"])
    target = db.execute("SELECT body,body_hash FROM decisions WHERE user_id=? AND decision_id=?",
                        (user,event["target_decision_id"])).fetchone()
    decision = json.loads(target["body"])
    require(content_hash(decision) == target["body_hash"] and decision["run_id"] == run_id
            and decision["user_id"] == user, "temporary evidence owner")
    saved = db.execute("SELECT body_hash,result FROM proposals WHERE user_id=? AND proposal_id=?",
                       (user,proposal["proposal_id"])).fetchone()
    require(json.loads(saved["result"]) == result, "temporary result changed")
    receipt = dict(event=event,event_digest=feedback["body_hash"],proposal=proposal,proposal_digest=saved["body_hash"],
                   result=result,target_snapshot_hash=decision["snapshot"]["effective_hash"])
    checked_intent(user,receipt)
    return dict(action="set", sequence=row["sequence"], receipt=receipt)


class WindowEvidence:
    """Read hashed execution phases and owned evidence; no evaluation store or writer port."""
    def __init__(self, root, binding, initial, programs):
        self.journal = (Path(root)/"execution.sqlite").resolve().as_uri()+"?mode=ro"
        self.binding = binding
        self.initial = dict(initial)
        self.programs = tuple(programs)
        self.results = {}
        self.inputs = {}
        self.delivered = {}
        self.validations = 0

    def qualify(self, db, event, target):
        try:
            return self._qualify(db,event,target)
        except IncompleteWindow:
            if event.feedback_id in self.results:
                raise WindowIntegrityError("Previously qualified source record disappeared")
            return {"status":"hold_missing_journal_frame"}
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise WindowIntegrityError(str(exc)) from exc

    def _qualify(self, db, event, target):
        decision = event.target_decision_id
        if self.delivered.get(event.feedback_id) != event.content_hash:
            return {"status":"hold_unattested_delivery"}
        if not target.get("longitudinal_observation"):
            return {"status":"hold_missing_observation"}
        start = target["longitudinal_observation"]["source_frame"]
        if start not in STARTS:
            return {"status":"hold_outside_development_schedule"}
        episode = start // 300
        user = event.user_id
        require(decision == f"episode:{episode}:frame:{start}" and event.feedback_id == "P1:"+decision,
                "feedback identity outside registered opportunity")
        target_row = db.execute("SELECT body_hash FROM decisions WHERE user_id=? AND decision_id=?",(user,decision)).fetchone()
        require(target_row["body_hash"] == content_hash(target) and target["run_id"] == self.binding["run_id"], "decision provenance")
        context = context_group_id(self.programs[episode],self.initial)
        require(context == target["snapshot"]["context_group_id"], "context identity")
        journal = sqlite3.connect(self.journal,uri=True)
        try:
            journal.execute("BEGIN")
            owner = json.loads(journal.execute("SELECT body FROM owner").fetchone()[0])
            require(owner["run_id"] == self.binding["run_id"] and owner["identity_hash"] == self.binding["execution_identity"], "wrong journal owner")
            def read_cut(frame):
                cut = row_at(journal,frame,"checked")["clock_cut"]
                require(cut["candidate"] == self.binding["method_hash"] and cut["run_id"] == owner["run_id"]
                        and cut["identity_hash"] == owner["identity_hash"] and cut["user"] == user
                        and cut["frame"] == frame, "cross-method or cross-user clock")
                return cut
            previous = read_cut(start-1) if start else dict(cursor=0,intent_version=0)
            frames, window = [], []
            for frame in range(start,start+15):
                cut = read_cut(frame)
                row = row_at(journal,frame,"outcome")
                execution = row["execution"]
                require(execution["clock_cut"] == cut, "checked/executed clock mismatch")
                frames.append(cut)
                window.append(dict(source_frame=frame,episode_id=row["episode_id"],
                    execution={k:execution[k] for k in ("effective_snapshot","bias_mps2","controller","outcome")}))
        finally:
            journal.close()
        require(window[0]["execution"]["effective_snapshot"] == target["snapshot"] and
                window[0]["execution"]["outcome"]["observation"] == target["longitudinal_observation"], "feedback decision differs from executed input")
        state = self._version(db, user, frames[0]["profile_version"])
        rows = db.execute("""SELECT sequence,action,body FROM audits WHERE user_id=? AND sequence<=?
             AND action IN ('proposal_committed','intent_revoked','intent_expired') ORDER BY sequence""",(user,frames[-1]["cursor"]))
        changes = [op for r in rows if (op:=intent_change(db,user,owner["run_id"],r)) is not None]
        active = {}
        for op in changes:
            if op["sequence"] > previous["cursor"]:
                break
            if op["action"] == "set":
                active[op["receipt"]["event"]["dimension"]] = op["receipt"]
            else:
                item = op["intent"]
                require(checked_intent(user, active[item["dimension"]]) == item, "seed removal identity")
                del active[item["dimension"]]
        cursor = previous["cursor"]
        for cut in frames:
            cut["changes"] = [op for op in changes if cursor < op["sequence"] <= cut["cursor"]]
            cursor = cut["cursor"]
        capsule = dict(schema="window_intent_clock_v1",user=user,run_id=owner["run_id"],identity_hash=owner["identity_hash"],
            episode=f"episode:{episode}",decision=decision,context=context,start=start,program=self.programs[episode],initial=self.initial,
            persistent=state,seed=list(active.values()),initial_cursor=previous["cursor"],initial_intent_version=previous["intent_version"],frames=frames)
        inputs = dict(capsule=capsule,window=window,feedback=event.to_dict(),owner=owner)
        digest = content_hash(inputs)
        self.validations += 1
        old = self.results.get(event.feedback_id)
        if old:
            require(old["input_hash"] == digest and content_hash(old["result"]) == old["result_hash"], "qualification receipt changed")
            return old["result"]
        require(len(self.results)<len(STARTS), "development window budget")
        if any(f["profile_version"] != state["version"] or f["profile_hash"] != state["content_hash"] for f in frames):
            result = dict(status="hold_persistent_state_changed")
        else:
            result = replay_window(capsule,window,event.to_dict(),owner)
        self.results[event.feedback_id] = dict(input_hash=digest,result_hash=content_hash(result),result=result,
            method_hash=self.binding["method_hash"],instantaneous_contrast=target["local_contrasts_mps2"][event.dimension])
        self.inputs[event.feedback_id] = inputs
        return result

    @staticmethod
    def _version(db, user, version):
        row = db.execute("SELECT body,content_hash FROM versions WHERE user_id=? AND version=?", (user,version)).fetchone()
        state = PreferenceState.create(user,json.loads(row["body"]),version)
        require(state.content_hash == row["content_hash"], "profile version hash")
        return state.to_dict()


class WindowCommitter(PreferenceCommitter):
    def __init__(self, previous, evidence):
        super().__init__(previous.store,protocol=previous.protocol,rule=previous.rule,fault=previous.fault)
        require(self.token is not None and self.rule == "risk_conditioned", "candidate requires adaptation authority")
        self.evidence = evidence

    def _eligibility(self, db, event, user_id, now_s):
        status, reason, target = super()._eligibility(db,event,user_id,now_s)
        if event.kind != "behavior_comparison" or event.scope != "persistent":
            return status, reason, target
        if (status,reason) not in (("pending","validated"),("held","held_uninformative")):
            return status, reason, target
        result = self.evidence.qualify(db,event,target)
        if result["status"] == "informative":
            return "pending","window_informative",target
        return "held","window_"+result["status"],target


def bind_slow_payload(inbox, evidence):
    enqueue = inbox.enqueue
    def with_window(**kwargs):
        if kwargs["kind"] == "preference":
            task = kwargs["payload"]
            for item, constraint in zip(task["evidence"],task["required_conclusions"]["constraints"],strict=True):
                signal = item["feedback"]
                if (signal["scope"],signal["kind"]) != ("persistent","behavior_comparison"):
                    continue
                receipt = evidence.results[signal["feedback_id"]]
                require(receipt["result"]["status"] == "informative", "noneligible slow input")
                item["window_qualification"] = {k:receipt[k] for k in ("method_hash","input_hash","result_hash")}
                constraint.update(selectability="window_informative", window_result_hash=receipt["result_hash"])
        return enqueue(**kwargs)
    inbox.enqueue = with_window
