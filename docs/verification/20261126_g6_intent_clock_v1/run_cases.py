"""Run source-clock engineering fixtures over the unchanged offline execution route."""
import argparse
import gzip
import json
from pathlib import Path
import socket
import tempfile
from clock_replay import HERE, checked_intent, content_hash, replay_window, require, schedules
from responsivegpt.application.execution_config import execution_config
from responsivegpt.application.execution_runner import ExecutionRunner
from responsivegpt.application.execution_service import ExecutionService
from responsivegpt.application.g6_matched_controls import FEEDBACK_QUERY_INDICES
from responsivegpt.domain.preference_state import SCHEMA_VERSION

USER = "owned-clock-fixture"
INITIAL = dict(ego_speed_mps=20., lead_speed_mps=20., gap_m=85., previous_accel_mps2=0.)
TARGETS = {USER:dict(progress_speed_mps=29., following_margin_s=3.5,comfort_jerk_mps3=1.5)}
START = 60
# Source-time injections; effect times are deliberately not specified here.
CASES = {
    "whole": {41:("positive",16.)},
    "expiry": {41:("positive",13.)},
    "arrival": {61:("positive",20.)},
    "revocation": {41:("positive",20.),67:("revoke","positive")},
    "replacement": {41:("positive",20.),61:("negative",20.),62:("repeat","negative"),
                    73:("revoke","positive"),75:("revoke","negative")},
    "joint_expiry": {21:("headway",13.),41:("positive",13.)},
}


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)+"\n")


def receipt(db, proposal_body, run_id):
    proposal, result = proposal_body["proposal"], proposal_body["result"]
    fid, = proposal["feedback_ids"]
    row = db.execute("SELECT body,body_hash FROM feedback WHERE user_id=? AND feedback_id=?", (USER,fid)).fetchone()
    raw = json.loads(row["body"])
    saved = db.execute("SELECT body_hash,result FROM proposals WHERE user_id=? AND proposal_id=?",
                       (USER,proposal["proposal_id"])).fetchone()
    require(result == json.loads(saved["result"]), "transaction result")
    target = db.execute("SELECT body,body_hash FROM decisions WHERE user_id=? AND decision_id=?",
                        (USER,raw["target_decision_id"])).fetchone()
    decision = json.loads(target["body"])
    require(content_hash(decision)==target["body_hash"] and decision["run_id"]==run_id and decision["user_id"]==USER,"decision owner")
    return dict(event=raw,event_digest=row["body_hash"], proposal=proposal,proposal_digest=saved["body_hash"],
                result=result,target_snapshot_hash=decision["snapshot"]["effective_hash"])


class ClockExecutor(ExecutionService):
    """Attach the source-clock input to the same durable checked row as the action."""
    def __init__(self, runner):
        self.runner = runner

    def check(self, *args, **kwargs):
        checked = super().check(*args, **kwargs)
        if START-1 <= self.runner.frame < START+15:
            checked["window_clock"] = self.runner.capture(checked)
        return checked


class ClockFixture(ExecutionRunner):
    def _deliver(self, now):
        super()._deliver(now)
        spec = self.actions.get(self.frame)
        if not spec:
            return
        operation, parameter = spec
        if operation == "revoke":
            removed = self.session.committer.expire(USER, now_s=now,revoke_feedback_id=parameter)
            self.injections.append(dict(frame=self.frame,operation=operation,id=parameter,removed=removed))
            return
        if operation == "repeat":
            event = self.submitted[parameter]
        else:
            event = dict(schema_version=SCHEMA_VERSION,feedback_id=operation,user_id=USER,target_decision_id="episode:0:frame:0",
                         observed_at_time_s=now,arrived_at_time_s=now,source="controlled_simulation",kind="explicit_preference",
                         scope="temporary",dimension="following_margin_s" if operation=="headway" else "progress_speed_mps",
                         direction=-1 if operation=="negative" else 1,expires_at_time_s=parameter,raw_text="controlled clock fixture")
            self.submitted[operation] = event
        delivered = self.session.submit_queued_feedback(USER,event,now_s=now,context_group_id=self.env.context_group_id)
        self.injections.append(dict(frame=self.frame,operation=operation,id=event["feedback_id"],result=delivered))

    def capture(self, checked):
        # Settle the frame cut after any slow commit at the fast tick, before the simulator advances.
        owner = dict(run_id=self.owned.run_id, identity_hash=self.owned.identity_hash, schema="window_intent_clock_v1")
        store = self.session.committer.store
        with store.connection() as db:
            state = store.load(USER,db)
            cutoff = db.execute("SELECT MAX(sequence) FROM audits WHERE user_id=?",(USER,)).fetchone()[0]
            version = db.execute("SELECT intent_version FROM profiles WHERE user_id=?",(USER,)).fetchone()[0]
            if self.frame == START-1:
                initial = []
                for record in db.execute("SELECT body FROM intents WHERE user_id=? ORDER BY dimension",(USER,)):
                    intent = json.loads(record[0])
                    audit = db.execute("""SELECT body FROM audits WHERE user_id=? AND action='proposal_committed'
                       AND json_extract(body,'$.proposal.feedback_ids[0]')=? ORDER BY sequence DESC LIMIT 1""",(USER,intent["feedback_id"])).fetchone()
                    proof = receipt(db,json.loads(audit[0]),store.run_id)
                    require(checked_intent(USER,proof)==intent,"seed receipt")
                    initial.append(proof)
                return dict(**owner,user=USER,context=self.env.context_group_id,
                                start=START,episode=self.env.episode_id,program=self.env.program,initial=INITIAL,decision="episode:0:frame:60",
                                persistent=state.to_dict(),seed=initial,initial_cursor=cutoff,initial_intent_version=version)
            else:
                prior=self.store.get(self.frame-1,"checked")["window_clock"]
                previous_cursor=prior["initial_cursor"] if self.frame==START else prior["cursor"]
                require(all(prior[k]==v for k,v in owner.items()),"previous frame owner")
                changes = []
                for row in db.execute("SELECT sequence,action,body FROM audits WHERE user_id=? AND sequence>? AND sequence<=? ORDER BY sequence",
                                      (USER,previous_cursor,cutoff)):
                    action = row["action"]
                    body = json.loads(row["body"])
                    if action=="proposal_committed" and body["result"]["scope"]=="temporary" and body["result"]["status"]=="committed":
                        changes.append(dict(action="set",sequence=row["sequence"],receipt=receipt(db,body,store.run_id)))
                    if action in ("intent_revoked","intent_expired"):
                        changes.append(dict(action=action.removeprefix("intent_"),sequence=row["sequence"],intent=body))
                return dict(**owner,frame=self.frame,source_time_s=self.frame/5,user=USER,cursor=cutoff,changes=changes,
                                               profile_hash=state.content_hash,profile_version=state.version,intent_version=version,
                                               snapshot_hash=checked["effective_snapshot"]["effective_hash"])


def validate_case(name, cap, report, injections):
    ids = [r["active"] for r in report["timeline"]]
    def transitions(fid):
        active = [fid in row for row in ids]
        return [frame for frame,prev,cur in zip(range(61,75),active,active[1:]) if prev!=cur]
    if name=="whole":
        require(all(row==["positive"] for row in ids),"whole-window intent")
    elif name in ("expiry","revocation","joint_expiry"):
        frame = 67 if name=="revocation" else 65
        require(transitions("positive")==[frame] and ids[0] and not ids[-1],"removed at expected frame")
        if name=="joint_expiry":
            require(transitions("headway")==[65] and len(ids[0])==2 and report["timeline"][5]["version"]==report["timeline"][4]["version"]+1,"atomic grouped expiry")
    elif name=="arrival":
        require(len(transitions("positive"))==1 and transitions("positive")[0]>61 and ids[0]==[] and ids[-1]==["positive"],"delayed activation")
    elif name=="replacement":
        require(len(transitions("positive"))==1 and transitions("positive")==transitions("negative") and
                transitions("negative")[0]>61 and ids[0]==["positive"] and ids[-1]==["negative"],"replacement")
        require(any(r["frame"]==73 and r["removed"]==[] for r in injections) and
                any(r["frame"]==75 and r["removed"]==["negative"] for r in injections),"id-scoped revoke")
        require(sum(op["action"]=="set" for r in cap["frames"] for op in r["changes"])==1,"duplicate vote")


def open_case(name, directory, *, resume=False):
    cfg = execution_config(users=[USER],programs=["constant"],initial=INITIAL,max_frames=77)
    run = ClockFixture(directory,cfg,TARGETS,resume=resume)
    run.executor = ClockExecutor(run)
    run.actions, run.injections, run.submitted = CASES[name], [], {}
    original = run.evaluator.feedback
    run.evaluator.feedback = lambda **kw: original(**kw) if kw["query_index"] in FEEDBACK_QUERY_INDICES else None
    return run


class InjectedStop(Exception):
    pass


def interrupt_and_resume(run, name, directory):
    def after_checked(phase):
        if phase == "checked" and run.frame == 70:
            raise InjectedStop()
    run.fault = after_checked
    try:
        run.run()
    except InjectedStop:
        checked = run.store.get(70, "checked")
        require(run.store.get(70, "outcome") is None, "interruption was too late")
        require([op["receipt"]["event"]["feedback_id"] for op in checked["window_clock"]["changes"]]
                == ["negative"], "interruption missed replacement")
        injections = list(run.injections)
    else:
        raise RuntimeError("intended interruption did not occur")
    run.close()
    reopened = open_case(name, directory, resume=True)
    try:
        require(reopened.frame == 70 and reopened.store.get(70, "checked") == checked, "restart cursor or action changed")
        reopened.injections = injections
        original = reopened.capture
        def capture_after_resume(action):
            require(reopened.frame != 70, "recomputed committed action")
            return original(action)
        reopened.capture = capture_after_resume
        return reopened, dict(frame=70, before_checked_hash=content_hash(checked), outcome_present_at_stop=False,
                              resumed_from_frame=reopened.frame)
    except BaseException:
        reopened.close()
        raise


def execute(name, directory, restart=False):
    run = open_case(name, directory)
    probe = None
    try:
        if restart:
            run, probe = interrupt_and_resume(run, name, directory)
        result = run.run()
        require(result["technical_complete"],"runner incomplete")
        identity = json.loads((directory/"execution.owner.json").read_text())
        cap = run.store.get(START-1,"checked")["window_clock"]
        cap["frames"] = [run.store.get(i,"checked")["window_clock"] for i in range(START,START+15)]
        require(identity["run_id"]==cap["run_id"] and identity["identity_hash"]==cap["identity_hash"],"execution owner")
        require(all(run.store.get(i,"outcome")["execution"]["window_clock"]==cap["frames"][i-START]
                    for i in range(START,START+15)), "checked/outcome mismatch")
        with gzip.open(directory/"trajectory.jsonl.gz","rt") as stream:
            window = [r for r in map(json.loads,stream) if START<=r["source_frame"]<START+15]
        signal = json.loads(run.session.committer.store.feedback(USER,"P1:episode:0:frame:60")["body"])
        # Keep only the execution fields consumed by the verifier (no prompts, evaluator targets or wall clocks).
        window = [dict(episode_id=r["episode_id"],source_frame=r["source_frame"],execution={
            k:r["execution"][k] for k in ("effective_snapshot","bias_mps2","controller","outcome")}) for r in window]
        report = replay_window(cap,window,signal,identity)
        validate_case(name,cap,report,run.injections)
        report.update(case=name,qualification_scope="engineering shadow", factual_frames=result["source_frames"],
                      fixture_attempts=result["cost"]["attempts"] if "attempts" in result["cost"] else result["cost"].get("total_attempts"),
                      injections=run.injections)
        if probe is not None:
            probe["after_checked_hash"] = content_hash(run.store.get(70, "checked"))
            require(probe["before_checked_hash"] == probe["after_checked_hash"], "checked record changed")
            report["restart"] = probe
        return dict(capsule=cap,window=window,feedback=signal,execution_owner=identity,report=report)
    finally:
        run.close()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--restart",action="store_true", help="interrupt and reopen the replacement case")
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    def deny(*a,**kw):
        raise RuntimeError("socket connection prohibited")
    socket.socket.connect = socket.socket.connect_ex = socket.create_connection = deny
    with tempfile.TemporaryDirectory() as root:
        for name in (["replacement"] if args.restart else CASES):
            result = execute(name,Path(root)/name, restart=args.restart)
            write(args.output/(name+".json"),result)
            print(name, result["report"]["exact_frames"],result["report"]["status"],flush=True)


if __name__ == "__main__":
    main()
