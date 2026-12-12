"""Budget-matched G6 simulation: change only which behavior dimension can be reported."""
import argparse
from collections import Counter
import gzip
from itertools import islice
import json
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_g6_held_feedback import BUNDLES, SELECTED
from audit_g6_speed_opportunities import HOLD, HOLD_SHA
import run_g6_profile_transfer as transfer
from responsivegpt.application.control_proposal import control_context
from responsivegpt.application.effective_snapshot import materialize
from responsivegpt.application.execution_service import ExecutionService
from responsivegpt.application.preference_committer import PreferenceCommitter
from responsivegpt.application.preference_reasoning import build_task, commit_output
from responsivegpt.domain.feedback import FeedbackEvent
from responsivegpt.domain.preference_state import SCHEMA_VERSION, PARAMETERS
from responsivegpt.infrastructure.state_store import StateStore
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator, DEADZONES
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv

probe, checked = transfer.probe, transfer.checked
SPEED, GAP, JERK = "progress_speed_mps", "following_margin_s", "comfort_jerk_mps3"
ORDER = (GAP, SPEED, JERK, SPEED)
STARTS = (0,60,120,180,300,360,420,480)
DESIGN = Path("docs/verification/20261129_g6_dimension_query_v1/design.md")
DESIGN_SHA = "ec457d94eaae69adbe5a529026b9bc7c6567cecc4260b86b0bbf6b14bfb1bffb"
TRANSFER = Path("docs/verification/20261129_g6_profile_transfer_v1/manifest.json")
TRANSFER_SHA = "9df2dd0378dbcba4f356a06e0d5f2ec51eb7c62d46b698d748e50ffd41e190e8"


def signed_answer(dim, actual, target):
    error = actual-target
    excess = max(0.,error) if dim==JERK else abs(error)
    return 0 if excess/DEADZONES[dim]<=1+1e-12 else (-1 if error>0 else 1)


class SimulationJudge:
    """The learner receives one signed answer, never the scores or hidden target."""
    def __init__(self, targets):
        self._targets = targets
        self._p1 = ControlledEvaluator(targets,program="P1")

    def answer(self, arm, start, snap, executions):
        probe.check(start in STARTS and arm in ("P1","DQ1"), "unauthorized query")
        user = snap.user_id
        did = f"episode:{start//300}:frame:{start}"
        observe = (start+15)/5
        score = self._p1.score(user,executions,required_frames=15)
        if arm=="P1":
            return self._p1.feedback(user_id=user,decision_id=did,source_snapshot=snap.to_dict(),
                window_score=score,observed_at_s=observe,query_index=(start%300)//5)
        if score["status"]!="observed":
            return None
        dim = ORDER[STARTS.index(start)%4]
        direction = signed_answer(dim,score["observed"][dim],self._targets[user][dim])
        return FeedbackEvent.parse(dict(schema_version=SCHEMA_VERSION,feedback_id="DQ1:"+did,user_id=user,
            target_decision_id=did,observed_at_time_s=observe,arrived_at_time_s=(start+16)/5,
            source="controlled_simulation",kind="behavior_comparison",scope="persistent",dimension=dim,
            direction=direction,expires_at_time_s=None,raw_text="controlled DQ1 signed feedback")).to_dict()

    def frozen_score(self, user, rows, gap):
        return transfer.score_frozen_phase(user,rows,targets=self._targets,initial_gap_m=gap)


def deliver(writer, user, event, now, context):
    receipt = writer.ingest(user,event,now_s=now)
    result = dict(ingress=receipt,review=None)
    if receipt["status"]!="pending":
        return result
    snap=writer.snapshot(user,now_s=now,context_group_id=context)
    with writer.store.connection() as db:
        ids=[r["feedback_id"] for r in writer._pending(db,user,event["dimension"])]
    task=build_task(writer,snap,task_id="dq:"+event["feedback_id"],feedback_ids=ids)
    proposal=task["permitted_proposal"]
    output=dict(schema_version=task["schema_version"],task_id=task["task_id"],input_sha256=probe.content_hash(task),
                conclusions=task["required_conclusions"],proposal=proposal)
    commit=commit_output(writer,task,output,now_s=now)
    probe.check(commit["status"] in ("held","committed","no_change"), "review failed")
    result["review"]=dict(eligibility=task["required_conclusions"]["eligibility"],proposal=proposal,receipt=commit,
                         contexts=sorted({e["original_snapshot"]["context_group_id"] for e in task["evidence"]}))
    return result


def brief(row):
    x=row["execution"]
    return dict(frame=row["source_frame"],episode=row["episode_id"],snapshot=x["effective_snapshot"],
                bias=x["bias_mps2"],risk=x["risk"],interventions=x["controller"]["intervention_reasons"],
                compliance=x["decision_result"]["compliance"],outcome=x["outcome"])


def adapt(arm,user,values,cfg,biases,answer,db_path):
    writer=PreferenceCommitter(StateStore(db_path,run_id="dimension-query-v1:"+arm+":"+user,create=True),
                              rule="risk_conditioned",protocol="online_predict_then_feedback")
    state=writer.initialize(user,values=values)
    service=ExecutionService()
    rows, log = [], {}
    for ep in range(2):
        episode=f"episode:{ep}"
        env=LongitudinalEnv(user_id=user,episode_id=episode,program=cfg["programs"][ep],initial=cfg["initial"],source_offset=300*ep)
        ctx=env.context_group_id
        for i in range(ep*300,(ep+1)*300):
            probe.check(not env.state.terminal,"interrupted adaptation; do not replace user")
            now=i/5
            if i-16 in STARTS:
                entry=log[i-16]
                if entry["event"] is not None:
                    probe.check(entry["event"]["arrived_at_time_s"]==now and entry["context"]==ctx,"wrong delivery")
                    entry.update(deliver(writer,user,entry["event"],now,ctx))
                    state=writer.store.load(user)
            snap=materialize(state,[],intent_version=0,source_time_s=now,context_group_id=ctx)
            did=f"{episode}:frame:{i}"
            obs=env.observation()
            # This numeric input is a controlled historical bias, not a new model response.
            control=service.check(obs,snap,episode_id=episode,decision_id=did,
                raw_proposal=dict(control_context(snap,did),longitudinal_bias_mps2=biases[i]))
            probe.check(control["bias_mps2"]==biases[i] and control["decision_result"]["native_status"]=="valid",
                        "invalid exogenous bias")
            if i in STARTS:
                writer.record_decision(snap,decision_id=did,window_end_time_s=(i+15)/5,
                    longitudinal_observation=obs,controller_bias=biases[i])
                start_snap=snap
                log[i]=dict(start=i,context=ctx,source_version=state.version,ingress=None,review=None)
            x=service.execute(env,control)
            rows.append(dict(source_frame=i,episode_id=episode,execution=x))
            if i-14 in STARTS:
                start=i-14
                event=answer(arm,start,start_snap,[r["execution"] for r in rows[-15:]])
                writer.record_score(user,f"{episode}:frame:{start}",scored_at_time_s=(i+1)/5)
                log[start]["event"]=event
    probe.check(tuple(log)==STARTS and len(rows)==len(biases)==600,"incomplete adaptation")
    return state,rows,list(log.values())


def coverage(entries):
    report={}
    for dim in PARAMETERS:
        relevant=[e for e in entries if e["event"] and e["event"]["dimension"]==dim]
        pending=[e for e in relevant if e["ingress"]["status"]=="pending"]
        report[dim]=dict(reported=len(relevant),directions=dict(Counter(str(e["event"]["direction"]) for e in relevant)),
            pending_entries=len(pending),pending_contexts=sorted({e["context"] for e in pending}),
            committed=sum(bool(e["review"] and e["review"]["receipt"].get("persistent_changed")) for e in relevant))
    return report


def run(archive,emit,tmp):
    local,inputs={},{}
    checked(probe.ROOT,DESIGN,DESIGN_SHA,local)
    tree={str(p.relative_to(probe.ROOT)):probe.digest(p) for p in (probe.ROOT/"src/responsivegpt").rglob("*.py")}
    probe.check(probe.content_hash(tree)==probe.SOURCE_SHA,"production identity changed")
    def raw(manifest,sha,path):
        m=json.loads(checked(probe.ROOT,manifest,sha,local).read_bytes())
        return json.loads(checked(probe.ROOT,Path(path),m["raw"][path],local).read_bytes())
    old=raw(HOLD,HOLD_SHA,"runs/g6_hold_evidence_v1/as-of.json")["units"]
    anchors=raw(TRANSFER,TRANSFER_SHA,"runs/g6_profile_transfer_v1/results.json")["units"]
    probe.check(set(old)==set(SELECTED),"cohort drift")
    results={}
    for uid,r in old.items():
        folder,=(n for n in BUNDLES if n.endswith("_"+SELECTED[uid]))
        root=Path("docs/verification")/folder
        m=json.loads(checked(archive,root/"manifest.json",BUNDLES[folder],inputs).read_bytes())
        def member(name):
            path=Path("raw/runs")/r["slot"]/name
            return checked(archive,root/path,m["files"][str(path)],inputs)
        cfg=json.loads(member("config.json").read_bytes())
        user,=cfg["users"]
        probe.check(user==r["user"] and cfg["feedback_program"]=="P1","wrong assignment")
        targets=json.loads(member("evaluation/targets.json").read_bytes())["targets"]
        probe.check(set(targets)=={user},"wrong target owner")
        judge=SimulationJudge(targets)
        with gzip.open(member("trajectory.jsonl.gz"),"rt") as f:
            factual=list(map(json.loads,islice(f,600)))
        probe.check([x["source_frame"] for x in factual]==list(range(600)),"missing source")
        biases=tuple(x["execution"]["bias_mps2"] for x in factual)
        initial=factual[0]["execution"]["effective_snapshot"]["values"]
        freeze=dict(user_id=user,episode_id="episode:2",source_offset=600,program=cfg["programs"][2],
                    initial=json.loads(member("study.json").read_bytes())["evaluation_initial"])
        anchor,=(a for a in anchors if a["slot"]==r["slot"] and a["user"]==user)
        arms={}
        for arm in ("P1","DQ1"):
            state,rows,events=adapt(arm,user,initial,cfg,biases,judge.answer,tmp/(uid+arm+".sqlite"))
            ctx={e["context"] for e in events}
            probe.check(len(ctx)==2 and LongitudinalEnv(**freeze).context_group_id not in ctx,"context overlap")
            frozen=transfer.simulate(state,freeze)
            score=judge.frozen_score(user,frozen,freeze["initial"]["gap_m"])
            probe.check(not score["integrity_errors"] and score["status"]!="invalid","invalid frozen score")
            if arm=="P1":
                probe.check(all(x["execution"]["outcome"]==y["execution"]["outcome"] for x,y in zip(rows,factual,strict=True)),
                            "P1 adaptation does not reproduce original physics")
                for e,h in zip(events,r["timeline"],strict=True):
                    v=e["event"]
                    probe.check((v["feedback_id"],v["direction"],v["dimension"],v["arrived_at_time_s"],e["context"],
                                 e["ingress"]["status"],e["ingress"]["reason"])==
                                (h["id"],h["direction"],h["dimension"],h["arrival_s"],h["context"],h["status"],h["reason"]),
                                "P1 feedback anchor mismatch")
                probe.check(state.version==0 and score==anchor["arms"]["initial"]["score"] and
                    anchor["arms"]["initial"]["path_sha256"]==probe.content_hash([x["execution"]["outcome"]["state_hash"] for x in frozen]),
                    "P1 freeze anchor mismatch")
            for row in rows+frozen:
                emit(dict(unit=uid,arm=arm,**brief(row)))
            arms[arm]=dict(values=state.values,version=state.version,bias_schedule_sha256=probe.content_hash(biases),
                           opportunities=len(events),responses=sum(e["event"] is not None for e in events),events=events,
                           coverage=coverage(events),adaptation_safety=transfer.safety(rows),
                           safety=transfer.safety(frozen),score=score)
        results[uid]=dict(slot=r["slot"],arms=arms,dq1_minus_p1=transfer.compare(arms["DQ1"],arms["P1"]))
    return dict(design_sha256=DESIGN_SHA,source_tree=probe.SOURCE_SHA,local_inputs=local,archive_inputs=inputs,
                external_calls=0,scope="outcome-selected exposed development users; conditional simulation only",units=results)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive",required=True,type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args(argv)
    root,out=a.archive.resolve(strict=True),a.output.resolve()
    if any(r in (out,*out.parents) for r in (root,probe.ROOT/"docs/verification")):
        p.error("sealed source is read-only")
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    with patch.object(socket,"socket",side_effect=AssertionError("offline only")) as guard, TemporaryDirectory() as tmp:
        with (out/"frames.jsonl.gz").open("xb") as f,gzip.GzipFile(filename="",fileobj=f,mode="wb",mtime=0) as gz:
            result=run(root,lambda row:gz.write((json.dumps(row,sort_keys=True,allow_nan=False)+"\n").encode()),Path(tmp))
        guard.assert_not_called()
    result["frames_sha256"]=probe.digest(out/"frames.jsonl.gz")
    probe.save_new(out/"results.json",result)
    for uid,r in result["units"].items():
        print(uid,r["dq1_minus_p1"]["delta"],"versions",[a["version"] for a in r["arms"].values()])


if __name__=="__main__":
    main()
