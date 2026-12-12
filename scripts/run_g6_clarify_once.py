"""G6 controlled development comparison: clarify once within the original budget."""
import argparse
from collections import defaultdict
import gzip
from importlib.util import module_from_spec, spec_from_file_location
import json
import math
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_g6_dimension_query as dq
import audit_g6_gap_warning as warning
import audit_g6_speed_opportunities as physical
from responsivegpt.application.longitudinal_risk import controller

GAP,SPEED=dq.GAP,dq.SPEED
probe,check,checked=dq.probe,dq.probe.check,dq.checked
DESIGN=Path("docs/verification/20261129_g6_clarify_once_v1/design.md")
DESIGN_SHA="6a0dafdd187f4f4b07bbf430f311362ea07f93275c4c5c1201ffaac9f28e58d9"
PRIOR=Path("docs/verification/20261129_g6_gap_warning_v1/manifest.json")
PRIOR_SHA="5d411c12ff9036e292665a0ce250c27537563188f4d4dc9ba05525e9cb2aa207"


class Judge(dq.SimulationJudge):
    def dimension_answer(self, dim, start, snap, rows):
        user=snap.user_id
        score=self._p1.score(user,rows,required_frames=15)
        if score["status"]!="observed":
            return None
        did=f"episode:{start//300}:frame:{start}"
        return dq.FeedbackEvent.parse(dict(schema_version=dq.SCHEMA_VERSION,feedback_id="CQ1:"+did,user_id=user,
            target_decision_id=did,observed_at_time_s=(start+15)/5,arrived_at_time_s=(start+16)/5,
            source="controlled_simulation",kind="behavior_comparison",scope="persistent",dimension=dim,
            direction=dq.signed_answer(dim,score["observed"][dim],self._targets[user][dim]),
            expires_at_time_s=None,raw_text="controlled CQ1 signed feedback")).to_dict()


def selectable(obs,values,bias):
    controls=[]
    low,high,_,step=dq.PARAMETERS[GAP]
    for shift in (-step,0.,step):
        profile=dict(values,following_margin_s=min(high,max(low,values[GAP]+shift)))
        controls.append(controller(obs,profile,bias=bias))
    contrast=abs(controls[-1]["final_accel_mps2"]-controls[0]["final_accel_mps2"])
    safe=all(c["risk"]["feasibility"]=="known_feasible" and c["risk"]["validity"]=="valid"
             and "common_constraint_projection" not in c["intervention_reasons"] for c in controls)
    return dict(contrast=contrast,safe=safe,eligible=safe and contrast>=.01)


def qualify(replay,window,cfg,direction):
    if not direction:
        return dict(eligible=False,reason="zero_direction")
    values=window[0]["execution"]["effective_snapshot"]["values"]
    args=(window,cfg["programs"][window[0]["source_frame"]//300],cfg["initial"])
    lo,hi,_,step=dq.PARAMETERS[GAP]
    base=replay.branch(*args,values)
    check(len(window)==len(base)==15 and all(x["execution"]["outcome"]==s["outcome"] for x,s in zip(window,base)),
          "clarification factual replay differs")
    alt=replay.branch(*args,dict(values,following_margin_s=max(lo,min(hi,values[GAP]+direction*step))))
    if not all(physical.safe(path) for path in (base,alt)):
        return dict(eligible=False,reason="unsafe_or_unobserved")
    a,b=[replay.metric([r["outcome"] for r in path])[GAP] for path in (base,alt)]
    eps=8*math.ulp(max(abs(a),abs(b)))
    ok=direction*(b-a)>eps
    return dict(eligible=ok,reason="informative" if ok else "no_signed_window_response",delta_s=b-a,epsilon_s=eps)


class Policy:
    def __init__(self,arm):
        check(arm in ("DEFER","ASK"),"unknown intervention arm")
        self.arm=arm
        self.lock=None
        self.used=False
        self.scans=[]
        self.reviews=[]

    def slot(self,i,count,last,version,obs,values,bias):
        if count==len(dq.STARTS):
            return None
        due=dq.STARTS[count]
        check(i<=due,"missed an original opportunity")
        scan=(self.arm=="ASK" and self.lock==version and not self.used and i%5==0 and
              i//300==due//300 and i+16<300*(1+i//300) and (last is None or i>=last+16))
        if scan:
            s=selectable(obs,values,bias)
            self.scans.append(dict(frame=i,reserved=due,**s))
            if s["eligible"]:
                self.used=True
                return due,GAP,True
        return (due,dq.ORDER[count%4],False) if i==due else None

    def review(self,writer,user,dim,i,ctx,log,rows,key,*,reconsider=False):
        snap=writer.snapshot(user,now_s=i/5,context_group_id=ctx)
        with writer.store.connection() as db:
            ids=[r["feedback_id"] for r in writer._pending(db,user,dim)]
        if not ids and reconsider:
            return None
        task=dq.build_task(writer,snap,task_id=key,feedback_ids=ids)
        p=task["permitted_proposal"]
        proposed=p
        signal=reason=None
        gap_ids=[]
        if dim==GAP and p["update_decision"]=="propose_persistent_update":
            failed_ids={v["event"]["feedback_id"] for v in log.values() if v["event"] and v["clarification"]
                        and not (v.get("qualification") or {}).get("eligible")}
            if failed_ids.intersection(ids):
                reason="unqualified_clarification_in_batch"
                proposed=dict(p,update_decision="hold",delta=0.,expires_at_time_s=None)
        if dim==SPEED and p["update_decision"]=="propose_persistent_update":
            events={v["event"]["feedback_id"]:v for v in log.values() if v["event"] and v["ingress"] and
                    v["source_version"]==snap.profile_version and v["ingress"]["status"]=="pending"}
            def window(e):
                return warning.observed_window(e,lambda j:dq.brief(rows[j]),i,user,snap.profile_version)
            gaps=[v for v in events.values() if v["dimension"]==GAP and
                  (not v["clarification"] or (v.get("qualification") or {}).get("eligible"))]
            gap_ids=[v["event"]["feedback_id"] for v in gaps]
            forecast=warning.predict(dict(user=user,cutoff=i,delta=p["delta"],speed=[window(events[k]) for k in ids],
                                          gaps=[window(v) for v in gaps]))
            signal=forecast["signal"]
            allow=signal in ("lower","neutral") and (self.lock!=snap.profile_version or reconsider)
            if not allow:
                reason="cross_dimension_"+signal if self.lock!=snap.profile_version or reconsider else "unresolved_version"
                if signal=="abstain":
                    self.lock=snap.profile_version
                proposed=dict(p,update_decision="hold",delta=0.,expires_at_time_s=None)
            elif reconsider:
                self.lock=None
        output=dict(schema_version=task["schema_version"],task_id=key,input_sha256=probe.content_hash(task),
                    conclusions=task["required_conclusions"],proposal=proposed)
        receipt=dq.commit_output(writer,task,output,now_s=i/5)
        check(receipt["status"] in ("held","no_change","committed"),"invalid/stale reviewer receipt")
        record=dict(frame=i,dimension=dim,version=snap.profile_version,eligibility=task["required_conclusions"]["eligibility"],
            permitted=p,submitted=proposed,receipt=receipt,signal=signal,reason=reason,headway_ids=gap_ids,
            reconsider=reconsider,task_sha256=output["input_sha256"])
        self.reviews.append(record)
        return record


def intervention(arm,user,values,cfg,biases,answer,db_path,replay):
    writer=dq.PreferenceCommitter(dq.StateStore(db_path,run_id="clarify-once:"+arm+":"+user,create=True),
                                  rule="risk_conditioned",protocol="online_predict_then_feedback")
    state=writer.initialize(user,values=values)
    policy=Policy(arm)
    service=dq.ExecutionService()
    rows,log,snaps=[],{},{}
    for ep in range(2):
        episode=f"episode:{ep}"
        env=dq.LongitudinalEnv(user_id=user,episode_id=episode,program=cfg["programs"][ep],initial=cfg["initial"],source_offset=300*ep)
        ctx=env.context_group_id
        for i in range(ep*300,(ep+1)*300):
            check(not env.state.terminal,"early termination; keep failed run")
            e=log.get(i-16)
            if e:
                f=e["event"]
                if f:
                    check(e["context"]==ctx and f["arrived_at_time_s"]==i/5,"foreign or late delivery")
                    e["ingress"]=writer.ingest(user,f,now_s=i/5)
                if e["clarification"]:
                    e["qualification"]=(qualify(replay,rows[e["start"]:e["start"]+15],cfg,f["direction"])
                        if f and e["ingress"]["status"]=="pending" else
                        dict(eligible=False,reason=e["ingress"]["reason"] if f else "missing_answer"))
                if f and e["ingress"]["status"]=="pending" and (not e["clarification"] or e["qualification"]["eligible"]):
                    policy.review(writer,user,f["dimension"],i,ctx,log,rows,"r:"+f["feedback_id"])
                state=writer.store.load(user)
                if e["clarification"] and e["qualification"]["eligible"] and state.version==e["source_version"]==policy.lock:
                    policy.review(writer,user,SPEED,i,ctx,log,rows,"confirm:"+f["feedback_id"],reconsider=True)
                    state=writer.store.load(user)
            snap=dq.materialize(state,[],intent_version=0,source_time_s=i/5,context_group_id=ctx)
            did=f"{episode}:frame:{i}"
            obs=env.observation()
            selected=policy.slot(i,len(log),next(reversed(log),None),state.version,obs,state.values,biases[i])
            c=service.check(obs,snap,episode_id=episode,decision_id=did,
                raw_proposal=dict(dq.control_context(snap,did),longitudinal_bias_mps2=biases[i]))
            check(c["bias_mps2"]==biases[i] and c["decision_result"]["native_status"]=="valid","invalid bias")
            if selected:
                due,dim,clarify=selected
                writer.record_decision(snap,decision_id=did,window_end_time_s=(i+15)/5,
                    longitudinal_observation=obs,controller_bias=biases[i])
                log[i]=dict(start=i,reserved=due,dimension=dim,clarification=clarify,context=ctx,source_version=state.version,
                            replaced_dimension=dq.ORDER[dq.STARTS.index(due)%4] if clarify else None,event=None,ingress=None)
                snaps[i]=snap
            rows.append(dict(source_frame=i,episode_id=episode,execution=service.execute(env,c)))
            e=log.get(i-14)
            if e:
                start=e["start"]
                e["event"]=answer(e["dimension"],start,snaps[start],[x["execution"] for x in rows[-15:]])
                writer.record_score(user,f"{episode}:frame:{start}",scored_at_time_s=(i+1)/5)
    check([e["reserved"] for e in log.values()]==list(dq.STARTS) and
          sum(e["clarification"] for e in log.values())<=1 and len(rows)==600,"budget or horizon drift")
    deferred=[r for r in policy.reviews if r["reason"]=="cross_dimension_abstain"]
    fresh=[r for r in policy.reviews if r["reconsider"]]
    confirmation=next((e for e in log.values() if e["clarification"]),None)
    if not deferred:
        status="not_needed"
    elif arm=="DEFER":
        status="deferred_without_query"
    elif confirmation is None:
        status=("no_remaining_slot" if all(e["start"]<=deferred[0]["frame"] for e in log.values())
                else "no_selectable_slot")
    elif fresh:
        status=({"warn":"confirmed_conflict","abstain":"still_ambiguous","lower":"cleared","neutral":"cleared"}
                .get(fresh[-1]["signal"],"speed_gate_not_permitted"))
    elif not confirmation["qualification"]["eligible"]:
        status=confirmation["qualification"]["reason"]
    else:
        status="no_current_speed_proposal"
    notes=dict(scans=policy.scans,reviews=policy.reviews,speed_version_held=policy.lock==state.version,
               clarification_status=status,clarification_used=policy.used)
    return state,rows,list(log.values()),notes


def disposition(native,initial,candidate,loss):
    if native==initial:
        return "no_original_update"
    if candidate==native:
        return "retained"
    if candidate!=initial:
        return "different_profile"
    return "avoided_harm" if loss>1e-12 else "missed_benefit" if loss < -1e-12 else "withheld_neutral"


def run(archive,emit,tmp):
    inputs,local={},{}
    checked(probe.ROOT,DESIGN,DESIGN_SHA,local)
    tree={str(p.relative_to(probe.ROOT)):probe.digest(p) for p in (probe.ROOT/"src/responsivegpt").rglob("*.py")}
    check(probe.content_hash(tree)==probe.SOURCE_SHA,"production source changed")
    wm=json.loads(checked(probe.ROOT,PRIOR,PRIOR_SHA,local).read_bytes())
    dm=json.loads(checked(probe.ROOT,warning.SOURCE,warning.SOURCE_SHA,local).read_bytes())
    for m in (wm,dm):
        for name,h in m["implementation"].items():
            checked(probe.ROOT,Path(name),h,local)
    spec=spec_from_file_location("sealed_r3",checked(probe.ROOT,physical.R3,physical.R3_SHA,local))
    replay=module_from_spec(spec)
    spec.loader.exec_module(replay)
    def raw(name):
        rel="runs/g6_dimension_query_v1/"+name
        return checked(probe.ROOT,Path(rel),dm["raw"][rel],local)
    original=json.loads(raw("results.json").read_bytes())["units"]
    traces=defaultdict(list)
    with gzip.open(raw("frames.jsonl.gz"),"rt") as f:
        for r in map(json.loads,f):
            if r["arm"]=="DQ1":
                traces[r["unit"]].append(r)
    check(set(original)==set(traces)==set(dq.SELECTED),"wrong cohort")
    results={}
    for uid,unit in original.items():
        def member(n):
            path,=(p for p in dm["archive_inputs"] if p.endswith("/"+unit["slot"]+"/"+n))
            return json.loads(checked(archive,Path(path),dm["archive_inputs"][path],inputs).read_bytes())
        cfg=member("config.json")
        user,=cfg["users"]
        targets=member("evaluation/targets.json")["targets"]
        check(set(targets)=={user},"wrong evaluator")
        judge=Judge(targets)
        source=traces[uid]
        check([v["frame"] for v in source]==list(range(900)),"archive trajectory drift")
        values=source[0]["snapshot"]["values"]
        biases=tuple(v["bias"] for v in source[:600])
        freeze=dict(user_id=user,episode_id="episode:2",source_offset=600,program=cfg["programs"][2],
                    initial=member("study.json")["evaluation_initial"])
        arms={}
        for arm in ("DQ1","DEFER","ASK"):
            db=tmp/(uid+arm+".sqlite")
            if arm=="DQ1":
                state,rows,events=dq.adapt(arm,user,values,cfg,biases,judge.answer,db)
                notes={}
            else:
                state,rows,events,notes=intervention(arm,user,values,cfg,biases,judge.dimension_answer,db,replay)
            frozen=dq.transfer.simulate(state,freeze)
            score=judge.frozen_score(user,frozen,freeze["initial"]["gap_m"])
            check(not score["integrity_errors"] and score["status"]!="invalid","invalid frozen result")
            check(dq.LongitudinalEnv(**freeze).context_group_id not in {e["context"] for e in events},"overlap")
            for row in rows+frozen:
                x=dq.brief(row)
                if arm=="DQ1":
                    check(x=={k:source[x["frame"]][k] for k in x},"DQ1 frame mismatch")
                emit(dict(unit=uid,arm=arm,**x))
            if arm=="DQ1":
                anchor=unit["arms"][arm]
                check(events==anchor["events"] and state.values==anchor["values"] and score==anchor["score"],
                      "DQ1 original anchor differs")
            arms[arm]=dict(values=state.values,version=state.version,events=events,opportunities=len(events),
                responses=sum(e["event"] is not None for e in events),score=score,safety=dq.transfer.safety(frozen),
                adaptation_safety=dq.transfer.safety(rows),**notes)
        cmp={a+"_minus_"+b:dq.transfer.compare(arms[a],arms[b]) for a,b in
             (("ASK","DQ1"),("ASK","DEFER"),("DEFER","DQ1"))}
        reference=unit["arms"]["P1"]
        check(reference["values"]==values and reference["version"]==0,"not a no-update reference")
        loss=unit["dq1_minus_p1"]
        tags={k:{key:disposition(arms["DQ1"]["values"],values,arms[k]["values"],delta)
                 for key,delta in (("overall",loss["delta"]),("headway",loss["dimension_delta"][GAP]))}
              for k in ("ASK","DEFER")}
        results[uid]=dict(slot=unit["slot"],arms=arms,comparisons=cmp,original_delta_vs_initial=loss,disposition=tags)
    return dict(units=results,source_tree=probe.SOURCE_SHA,archive_inputs=inputs,local_inputs=local,model_calls=0)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args(argv)
    root,out=args.archive.resolve(strict=True),args.output.resolve()
    for protected in (root,probe.ROOT/"docs/verification",probe.ROOT/"runs/g6_dimension_query_v1",probe.ROOT/"runs/g6_gap_warning_v1"):
        check(protected not in (out,*out.parents),"sealed source is read only")
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    try:
        with patch.object(socket,"socket",side_effect=AssertionError("offline only")) as guard, TemporaryDirectory() as tmp:
            with (out/"frames.jsonl.gz").open("xb") as f,gzip.GzipFile(filename="",fileobj=f,mode="wb",mtime=0) as gz:
                report=run(root,lambda v:gz.write((json.dumps(v,sort_keys=True,allow_nan=False)+"\n").encode()),Path(tmp))
            guard.assert_not_called()
        report["frames_sha256"]=probe.digest(out/"frames.jsonl.gz")
        probe.save_new(out/"results.json",report)
    except Exception as exc:
        probe.save_new(out/"interruption.json",dict(error=type(exc).__name__,message=str(exc)))
        raise
    for uid,u in report["units"].items():
        print(uid,u["disposition"]["ASK"],"ASK-DQ1",u["comparisons"]["ASK_minus_DQ1"]["delta"],
              "ASK-DEFER",u["comparisons"]["ASK_minus_DEFER"]["delta"])


if __name__=="__main__":
    main()
