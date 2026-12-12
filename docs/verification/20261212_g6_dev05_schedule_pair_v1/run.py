"""Offline, balanced ordering contrast. Run with PYTHONPATH=.:src from repo root."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import socket
from statistics import mean
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from responsivegpt.application import g6_window_candidate as r4
from responsivegpt.application.control_proposal import control_context
from responsivegpt.application.effective_snapshot import materialize
from responsivegpt.application.execution_service import ExecutionService
from responsivegpt.application.preference_committer import PreferenceCommitter
from responsivegpt.application.preference_reasoning import VERSION, build_task, commit_output
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.state_store import StateStore
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv
from scripts.report_g6_frozen_preference import report_phase

HERE = Path(__file__).resolve().parent
PIN = "5e756e0016376feea19522144030b2dc03ae30ac4ed2ee38b9cf6b20002f0873"
USER = "public-schedule-fixture"
r4.method_contract()
sys.path.insert(0, str(r4.WRITER))
import window_writer as ww


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    with path.open("x") as f:
        json.dump(value, f, indent=2, allow_nan=False)
        f.write("\n")


def environment(spec, episode, offset):
    v,gap = spec
    return LongitudinalEnv(user_id=USER, episode_id=episode, program="constant", source_offset=offset,
        initial=dict(ego_speed_mps=v, lead_speed_mps=v, gap_m=gap, previous_accel_mps2=0))


class FixtureWindows:
    """Schedule-specific booking/clock capture; the replay and eligibility functions are sealed R4 code."""
    def __init__(self):
        self.results, self.bound = {}, {}

    def register(self, event, state, env, rows, previous_cursor, cursor):
        fid = event["feedback_id"]
        start = rows[0]["source_frame"]
        ctx = env.context_group_id
        head = rows[0]["execution"]
        schema = "window_intent_clock_v1"
        owner = dict(run_id="schedule", identity_hash=PIN, schema_version="execution_journal_v2_lossless_zlib")
        ids = dict(run_id=owner["run_id"], identity_hash=owner["identity_hash"], schema=schema, user=USER)
        cuts = [dict(**ids, frame=r["source_frame"],source_time_s=r["source_frame"]/5,
                     cursor=cursor, changes=[],intent_version=0,profile_hash=state.content_hash,
                     profile_version=state.version,snapshot_hash=r["execution"]["effective_snapshot"]["effective_hash"])
                for r in rows]
        cap = dict(**ids,episode=env.episode_id,decision=event["target_decision_id"],context=ctx,start=start,
                   program=env.program,initial=env.initial,persistent=state.to_dict(),seed=[],
                   initial_cursor=previous_cursor,initial_intent_version=0,frames=cuts)
        require(fid not in self.results and all(r["execution"]["effective_snapshot"]["context_group_id"]==ctx
                and r["execution"]["effective_snapshot"]["profile_version"]==state.version for r in rows),"mixed window")
        result = ww.replay_window(cap,rows,event,owner)
        self.results[fid] = dict(input_hash=content_hash([cap,rows,event,owner]),method_hash=r4.METHOD,
                                 result_hash=content_hash(result),result=result)
        self.bound[fid] = (content_hash(event),event["target_decision_id"],head["effective_snapshot"],
                           head["outcome"]["observation"])
        return result

    def qualify(self, db, event, target):
        require(self.bound[event.feedback_id] == (event.content_hash,target["decision_id"],target["snapshot"],
                target["longitudinal_observation"]), "unbound qualification")
        return self.results[event.feedback_id]["result"]


def ingest(writer, evidence, event, ctx):
    now = event["arrived_at_time_s"]
    got = writer.ingest(USER,event,now_s=now)
    row = dict(event=event,ingress=got,permitted=False,committed=False)
    rec = evidence.results[event["feedback_id"]]
    row.update(window_status=rec["result"]["status"],window_hash=rec["result_hash"],
               window_input=rec["input_hash"],response=rec["result"].get("directional_response"))
    if got["status"]!="pending":
        require(got["status"] in ("held","no_change"),"invalid ingress")
        return row
    with writer.store.connection() as db:
        ids = [r["feedback_id"] for r in writer._pending(db,USER,event["dimension"])]
    snap = writer.snapshot(USER,now_s=now,context_group_id=ctx)
    task = build_task(writer,snap,task_id="task:"+event["feedback_id"],feedback_ids=ids)
    inbox = SimpleNamespace(enqueue=lambda **kwargs: kwargs["payload"])
    ww.bind_slow_payload(inbox,evidence)
    task = inbox.enqueue(kind="preference",payload=task)
    proposal = task["permitted_proposal"]
    reply = dict(schema_version=VERSION,task_id=task["task_id"],input_sha256=content_hash(task),
                 conclusions=task["required_conclusions"],proposal=proposal)
    receipt = commit_output(writer,task,reply,now_s=now)
    allowed = proposal["update_decision"]=="propose_persistent_update"
    require(receipt["status"]==("committed" if allowed else "held"),"proposal/receipt mismatch")
    row.update(permitted=allowed,committed=receipt.get("persistent_changed",False),receipt=receipt,
               ids=ids,rule=task["required_conclusions"]["eligibility"],proposal_delta=proposal["delta"],
               evidence_contexts=[e["original_snapshot"]["context_group_id"] for e in task["evidence"]],
               evidence_versions=[e["original_snapshot"]["profile_version"] for e in task["evidence"]],
               task_input=reply["input_sha256"])
    return row


def step(service, env, state):
    obs = env.observation()
    f = obs["source_frame"]
    snap = materialize(state,[],intent_version=0,context_group_id=env.context_group_id,source_time_s=f/5)
    did = f"{env.episode_id}:frame:{f}"
    raw = dict(**control_context(snap,did),longitudinal_bias_mps2=0.)
    ex = service.execute(env,service.check(obs,snap,decision_id=did,raw_proposal=raw,episode_id=env.episode_id))
    require(ex["normal_success"] and not ex["outcome"]["collision"],"invalid physical execution")
    ex.pop("contract_outcome")  # Wall clock is not part of a deterministic physical comparison.
    return dict(source_frame=f,episode_id=env.episode_id,execution=ex)


def frame_row(unit,order,phase,block,ctx,state,row):
    ex = row["execution"]
    out = ex["outcome"]
    s = out["after"]
    return dict(unit=unit,order=order,phase=phase,block=block,context=ctx,source_frame=row["source_frame"],
                local_step=s["local_frame"],version=state.version,profile_hash=state.content_hash,
                speed=s["ego_speed_mps"],gap=s["lead_x_m"]-s["ego_x_m"],jerk=out["actual_jerk_mps3"],
                action=out["executed_accel_mps2"],valid=ex["risk"]["validity"],feasible=ex["risk"]["feasibility"],
                projected="common_constraint_projection" in ex["controller"]["intervention_reasons"],
                collision=out["collision"],compliance=ex["decision_result"]["compliance"])


def adapt(p,order,path,evaluator,emit,unit):
    store=StateStore(path,run_id="schedule",create=True)
    evidence=FixtureWindows()
    writer=ww.WindowCommitter(PreferenceCommitter(store,protocol="online_predict_then_feedback"),evidence)
    writer.initialize(USER,values=p["neutral"])
    service=ExecutionService()
    records,visits,executed={},[],{}
    length=p["block_frames"]
    n=p["feedback_window_frames"]
    for b,letter in enumerate(order):
        env=environment(p["contexts"][letter],f"adapt:{b}",b*length)
        ctx=env.context_group_id
        visits.append(ctx)
        state=store.load(USER)
        for j in range(length):
            f=b*length+j
            probe=j in p["block_probe_offsets"]
            if j-p["arrival_after_start_frames"] in p["block_probe_offsets"]:
                require(event["arrived_at_time_s"]==f/5,"wrong delivery time")
                records[start]=dict(start=start,arrival=f,context=ctx,origin_version=state.version,
                                    **ingest(writer,evidence,event,ctx))
                state=store.load(USER)
            if probe:
                start=f
                with store.connection() as db:
                    previous_cursor=db.execute("SELECT max(sequence) FROM audits").fetchone()[0]
                snap=writer.snapshot(USER,now_s=f/5,context_group_id=ctx)
                writer.record_decision(snap,decision_id=f"{env.episode_id}:frame:{f}",window_end_time_s=(f+n)/5,
                                       longitudinal_observation=env.observation())
                with store.connection() as db:
                    cursor=db.execute("SELECT max(sequence) FROM audits").fetchone()[0]
                window=[]
            row=step(service,env,state)
            emit(frame_row(unit,order,"adapt",b,ctx,state,row))
            executed.setdefault(state.version,f)
            if 0<=f-start<n:
                window.append(row)
            if f==start+n-1:
                close=(f+1)/5
                did=f"{env.episode_id}:frame:{start}"
                obs=evaluator.score(USER,[x["execution"] for x in window],required_frames=n)
                require(obs["status"]=="observed","feedback window missing")
                event=evaluator.feedback(user_id=USER,decision_id=did,source_snapshot=window[0]["execution"]["effective_snapshot"],
                                         window_score=obs,observed_at_s=close,query_index=len(records))
                require(event is not None,"missing feedback")
                evidence.register(event,state,env,window,previous_cursor,cursor)
                writer.record_score(USER,did,scored_at_time_s=close)
    require(len(records)==8 and Counter(visits)==dict.fromkeys(visits,2) and len(set(visits))==2,"unequal exposure")
    frozen=PreferenceCommitter(StateStore(path,run_id="schedule",read_only=True))
    state=frozen.store.load(USER)
    updates=[r for r in records.values() if r["committed"]]
    require(len(updates)==state.version and list(executed)==list(range(state.version+1)) and
            all(executed[i]==r["arrival"] and r["origin_version"]==i-1 for i,r in enumerate(updates,1)),
            "update did not reach execution")
    return dict(visits=visits,events=list(records.values()),first_executed=executed,final=state.to_dict(),
                second_permitted=sum(r["permitted"] for r in records.values())>=2,
                second_committed=len(updates)>=2,second_executed=2 in executed),frozen


def evaluate(p,order,unit,frozen,target,emit):
    scores={}
    for label,spec in p["frozen"].items():
        env=environment(spec,"episode:2",600)
        state=frozen.store.load(USER)
        rows=[]
        service=ExecutionService()
        for _ in range(300):
            row=step(service,env,state)
            emit(frame_row(unit,order,label,0,env.context_group_id,state,row))
            rows.append(row)
        require(env.state.terminal=="time_limit_survival" and frozen.store.load(USER)==state,"incomplete freeze")
        s=report_phase(USER,rows,{USER:target},spec[1])
        require(s["status"]=="observed" and [w["eligible_frames"] for w in s["windows"]]==[45,75],
                "unqualified frozen loss")
        scores[label]=s
    return scores


def compare(p,runs):
    expected={(i,s) for i in range(len(p["evaluator_only_targets"])) for arms in p["matched_orders"] for s in arms}
    cells={(r["unit"],r["order"]):r for r in runs}
    if set(cells)!=expected or len(cells)!=len(runs) or any("error" in r for r in runs):
        return dict(status="INCONCLUSIVE")
    pairs=[]
    for unit,_ in enumerate(p["evaluator_only_targets"]):
        for blocked,alt in p["matched_orders"]:
            a,b=cells[unit,blocked],cells[unit,alt]
            require(Counter(a["visits"])==Counter(b["visits"]) and
                    [x["arrival"] for x in a["events"]]==[x["arrival"] for x in b["events"]],"unmatched schedules")
            effect={k:b["scores"][k]["preference_loss"]-a["scores"][k]["preference_loss"] for k in p["frozen"]}
            pairs.append(dict(unit=unit,start=blocked[0],blocked=blocked,interleaved=alt,
                new_second=all(b[k] and not a[k] for k in ("second_permitted","second_committed","second_executed")),
                versions=[a["final"]["version"],b["final"]["version"]],loss_delta=effect,delta=mean(effect.values())))
    envs={k:mean(r["loss_delta"][k] for r in pairs) for k in p["frozen"]}
    starts={k:mean(r["delta"] for r in pairs if r["start"]==k) for k in p["contexts"]}
    d=mean(r["delta"] for r in pairs)
    count=sum(r["new_second"] for r in pairs)
    return dict(status="COMPLETE",new_opportunities=count,uniform=count==len(pairs),
                consistent_behavior_benefit=bool(count and d< -1e-9 and max(*envs.values(),*starts.values())<=1e-9),
                mean_delta=d,by_frozen=envs,by_start=starts,pairs=pairs)


def run(out):
    require(sha(HERE/"protocol.json")==PIN,"protocol identity")
    p=json.loads((HERE/"protocol.json").read_text())
    out.mkdir(parents=True,exist_ok=False)
    runs=[]
    with TemporaryDirectory() as tmp,(out/"frames.csv").open("x",newline="") as file,patch.object(
            socket,"socket",side_effect=AssertionError("offline only")) as network:
        sink=None
        def emit(row):
            nonlocal sink
            if sink is None:
                sink=csv.DictWriter(file,list(row),lineterminator="\n")
                sink.writeheader()
            sink.writerow(row)
        for i,(k,v) in enumerate(p["evaluator_only_targets"]):
            target={**p["neutral"],k:v}
            for arms in p["matched_orders"]:
                for order in arms:
                    r=dict(unit=i,order=order)
                    runs.append(r)
                    try:
                        a,ro=adapt(p,order,Path(tmp)/f"{i}-{order}.sqlite",
                                   ControlledEvaluator({USER:target},program="P1"),emit,i)
                        r.update(a)
                        r["scores"]=evaluate(p,order,i,ro,target,emit)
                    except (ValueError,RuntimeError,KeyError,ArithmeticError) as exc:
                        r["error"]=f"{type(exc).__name__}: {exc}"
        network.assert_not_called()
    save(out/"runs.json",runs)
    report=compare(p,runs)
    sources=[Path(__file__),r4.WRITER/"window_writer.py",r4.CLOCK/"clock_replay.py",r4.REPLAY/"replay.py"]
    sources += [Path(sys.modules[m].__file__) for m in (
        "responsivegpt.application.preference_committer","responsivegpt.application.preference_reasoning",
        "responsivegpt.application.execution_service","responsivegpt.application.longitudinal_risk",
        "responsivegpt.simulation.longitudinal_env","responsivegpt.simulation.feedback_evaluator",
        "scripts.report_g6_frozen_preference","responsivegpt.evaluation.staged_preference",
        "responsivegpt.evaluation.preference_fixed_windows")]
    save(out/"summary.json",dict(**report,protocol_sha256=PIN,method=r4.METHOD,
         source_hashes={s.name:sha(s) for s in sources},outputs={n:sha(out/n) for n in ("frames.csv","runs.json")}))
    print(report["status"],len(runs),"runs; qualifying new second updates:",report.get("new_opportunities"),
          "mean loss delta:",report.get("mean_delta"))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    run(parser.parse_args().out)
