"""One fixed explicit probe, paired with the existing offline P1 experiment."""
import argparse
from collections import Counter
import csv
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import socket
from statistics import mean
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
PREV = HERE.parent / "20261212_g6_dev05_schedule_pair_v1"
PIN = "0c4758b1a8147dc8897d3e008c068b5b80963f96dae23bbb54187995f048401d"
H, V = "following_margin_s", "progress_speed_mps"
EPS = 1e-9


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def check(test,label):
    if not test:
        raise ValueError(label)


check(sha(HERE/"protocol.json")==PIN,"protocol drift")
RULE=read(HERE/"protocol.json")
for key,path in (("runner","run.py"),("protocol","protocol.json"),("runs","output/runs.json")):
    check(sha(PREV/path)==RULE[f"previous_{key}_sha256"],"historical fixture drift: "+key)
spec=spec_from_file_location("schedule_fixture",PREV/"run.py")
old=module_from_spec(spec)
spec.loader.exec_module(old)
P=read(PREV/"protocol.json")


def explicit(writer,event,ctx):
    now=event["arrived_at_time_s"]
    got=writer.ingest(old.USER,event,now_s=now)
    row=dict(event=event,ingress=got,permitted=False,committed=False,window_status="not_applicable_explicit")
    if event["direction"]==0:
        check(got["status"]=="no_change","zero P2 not a no-change")
        return row
    check(got["status"]=="pending","unexpected explicit ingress")
    snap=writer.snapshot(old.USER,now_s=now,context_group_id=ctx)
    ids=[event["feedback_id"]]
    task=old.build_task(writer,snap,task_id="task:"+ids[0],feedback_ids=ids)
    proposal=task["permitted_proposal"]
    check(proposal["feedback_ids"]==ids and proposal["dimension"]==H and
          proposal["update_decision"]=="propose_persistent_update","unexpected P2 authority")
    reply=dict(schema_version=old.VERSION,task_id=task["task_id"],input_sha256=old.content_hash(task),
               conclusions=task["required_conclusions"],proposal=proposal)
    receipt=old.commit_output(writer,task,reply,now_s=now)
    check(receipt["status"]=="committed" and receipt["persistent_changed"],"P2 proposal not executed")
    return dict(row,permitted=True,committed=True,ids=ids,proposal_delta=proposal["delta"],receipt=receipt,
                rule=task["required_conclusions"]["eligibility"],task_input=reply["input_sha256"])


def learn(unit,order,arm,evaluators,path,emit):
    store=old.StateStore(path,run_id="schedule",create=True)
    windows=old.FixtureWindows()
    writer=old.ww.WindowCommitter(old.PreferenceCommitter(store,protocol="online_predict_then_feedback"),windows)
    writer.initialize(old.USER,values=P["neutral"])
    service=old.ExecutionService()
    records,visits,executed,prefix=[],[],{},[]
    q2=RULE["probe"]
    for b,letter in enumerate(order):
        env=old.environment(P["contexts"][letter],f"adapt:{b}",150*b)
        ctx=env.context_group_id
        visits.append(ctx)
        state=store.load(old.USER)
        for j in range(150):
            f=b*150+j
            if j-16 in P["block_probe_offsets"]:
                check(event["arrived_at_time_s"]==f/5,"bad delivery clock")
                got=(explicit(writer,event,ctx) if kind=="P2" else old.ingest(writer,windows,event,ctx))
                records.append(dict(start=start,arrival=f,context=ctx,origin_version=state.version,**got))
                state=store.load(old.USER)
            if j in P["block_probe_offsets"]:
                start=f
                with store.connection() as db:
                    previous_cursor=db.execute("SELECT max(sequence) FROM audits").fetchone()[0]
                snap=writer.snapshot(old.USER,now_s=f/5,context_group_id=ctx)
                did=f"{env.episode_id}:frame:{f}"
                writer.record_decision(snap,decision_id=did,window_end_time_s=(f+15)/5,
                                       longitudinal_observation=env.observation())
                with store.connection() as db:
                    cursor=db.execute("SELECT max(sequence) FROM audits").fetchone()[0]
                window=[]
            row=old.step(service,env,state)
            line=old.frame_row(unit,order,"adapt",b,ctx,state,row)
            emit(line)
            if f<q2["arrival_frame"]:
                prefix.append(line)
            executed.setdefault(state.version,f)
            if f-start<15:
                window.append(row)
            if f==start+14:
                observed=(f+1)/5
                i=len(records)
                kind="P2" if arm=="single_P2" and i==q2["zero_based_index"] else "P1"
                owner=evaluators[kind]
                score=owner.score(old.USER,[r["execution"] for r in window],required_frames=15)
                check(score["status"]=="observed","missing observation")
                event=owner.feedback(user_id=old.USER,decision_id=did,source_snapshot=snap.to_dict(),
                                     window_score=score,observed_at_s=observed,query_index=i)
                check(event is not None and event["feedback_id"]==kind+":"+did,"wrong feedback program")
                if kind=="P1":
                    windows.register(event,state,env,window,previous_cursor,cursor)
                else:
                    check(start==q2["start_frame"] and event["dimension"]==q2["dimension"]
                          and event["kind"]=="explicit_preference","wrong fixed question")
                writer.record_score(old.USER,did,scored_at_time_s=observed)
    ro=old.PreferenceCommitter(old.StateStore(path,run_id="schedule",read_only=True))
    state=ro.store.load(old.USER)
    updates=[e for e in records if e["committed"]]
    check(len(records)==8 and len(updates)==state.version and list(executed)==list(range(state.version+1))
          and all(executed[i]==e["arrival"] for i,e in enumerate(updates,1)),"budget/version mismatch")
    return dict(visits=visits,events=records,first_executed=executed,final=state.to_dict(),
                prefix_hash=old.content_hash(prefix)),ro


def score(unit,order,frozen,target,other,emit):
    own,cross={},{}
    state=frozen.store.load(old.USER)
    for k,s in P["frozen"].items():
        env=old.environment(s,"episode:2",600)
        rows=[]
        service=old.ExecutionService()
        for _ in range(300):
            r=old.step(service,env,state)
            rows.append(r)
            emit(old.frame_row(unit,order,k,0,env.context_group_id,state,r))
        check(env.state.terminal=="time_limit_survival" and frozen.store.load(old.USER)==state,"invalid freeze")
        for dest,goal in ((own,target),(cross,other)):
            report=old.report_phase(old.USER,rows,{old.USER:goal},s[1])
            check(report["status"]=="observed" and [w["eligible_frames"] for w in report["windows"]]==[45,75],
                  "unqualified window")
            dest[k]=report
    return own,cross


def signal(e):
    return e["event"]["dimension"],e["event"]["direction"]


def analyze(runs):
    cells={(r["unit"],r["order"],r["arm"]):r for r in runs}
    units=list(range(len(P["evaluator_only_targets"])))
    expected={(u,s,a) for u in units for s in RULE["orders"] for a in RULE["arms"]}
    if set(cells)!=expected or len(runs)!=len(expected) or any("error" in r for r in runs):
        return {"status":"INCONCLUSIVE"}
    ownpairs,groups=[],[]
    for u in units:
        for s in RULE["orders"]:
            a,b=[cells[u,s,arm] for arm in RULE["arms"]]
            check(a["prefix_hash"]==b["prefix_hash"] and a["events"][0]==b["events"][0] and a["visits"]==b["visits"]
                  and [e["arrival"] for e in a["events"]]==[e["arrival"] for e in b["events"]],"different exposure")
            delta={k:b["scores"][k]["preference_loss"]-a["scores"][k]["preference_loss"] for k in P["frozen"]}
            ownpairs.append(dict(unit=u,order=s,question=signal(b["events"][1]),versions=[a["final"]["version"],b["final"]["version"]],
                                 delta=delta,mean_delta=mean(delta.values())))
    for x,y in RULE["target_pairs"]:
        for s in RULE["orders"]:
            a,b=[cells[u,s,"P1"] for u in (x,y)]
            check([e["event"] for e in a["events"]]==[e["event"] for e in b["events"]],"baseline not indistinguishable")
            c,d=[cells[u,s,"single_P2"] for u in (x,y)]
            def assignment(r):
                return mean(r["scores"][k]["preference_loss"]-r["cross"][k]["preference_loss"] for k in P["frozen"])
            check(abs(mean(assignment(r) for r in (a,b)))<=EPS,"nonzero baseline assignment effect")
            differences={dim:max(abs(c["scores"][k]["windows"][j]["raw_behavior"]["observed"][dim]-
                                     d["scores"][k]["windows"][j]["raw_behavior"]["observed"][dim])
                                 for k in P["frozen"] for j in (0,1)) for dim in (H,V)}
            groups.append(dict(targets=[x,y],order=s,answers=[signal(r["events"][1])[1] for r in (c,d)],
                different_answers=signal(c["events"][1])!=signal(d["events"][1]),
                max_abs_window_diffs=differences,different_behavior=max(differences.values())>EPS,
                own_minus_swapped=mean(assignment(r) for r in (c,d))))
    overall=mean(r["mean_delta"] for r in ownpairs)
    envs={k:mean(r["delta"][k] for r in ownpairs) for k in P["frozen"]}
    orders={s:mean(r["mean_delta"] for r in ownpairs if r["order"]==s) for s in RULE["orders"]}
    checks=dict(information=all(r["different_answers"] for r in groups),behavior=all(r["different_behavior"] for r in groups),
                aggregate=overall< -EPS and max(*envs.values(),*orders.values())<=EPS,
                assignment=all(r["own_minus_swapped"]< -EPS for r in groups))
    commits={arm:dict(Counter(e["event"]["kind"] for r in runs if r["arm"]==arm
                              for e in r["events"] if e["committed"])) for arm in RULE["arms"]}
    return dict(status="COMPLETE",favorable=all(checks.values()),checks=checks,overall=overall,by_frozen=envs,
                by_order=orders,commits=commits,conditions=ownpairs,discrimination=groups)


def run(dest):
    baseline={(r["unit"],r["order"]):r for r in read(PREV/"output/runs.json")}
    targets=[{**P["neutral"],k:v} for k,v in P["evaluator_only_targets"]]
    partners={u:v for x,y in RULE["target_pairs"] for u,v in ((x,y),(y,x))}
    dest.mkdir(parents=True,exist_ok=False)
    runs=[]
    with TemporaryDirectory() as tmp,(dest/"frames.csv").open("x",newline="") as f,patch.object(
            socket,"socket",side_effect=AssertionError("offline only")) as network:
        writer=None
        for u,target in enumerate(targets):
            for order in RULE["orders"]:
                for arm in RULE["arms"]:
                    def emit(row):
                        nonlocal writer
                        fields=dict(arm=arm,**row)
                        if writer is None:
                            writer=csv.DictWriter(f,list(fields),lineterminator="\n")
                            writer.writeheader()
                        writer.writerow(fields)
                    rec=dict(unit=u,order=order,arm=arm)
                    runs.append(rec)
                    try:
                        owners={k:old.ControlledEvaluator({old.USER:target},program=k) for k in ("P1","P2")}
                        learning,ro=learn(u,order,arm,owners,Path(tmp)/f"{u}-{order}-{arm}.sqlite",emit)
                        rec.update(learning)
                        rec["scores"],rec["cross"]=score(u,order,ro,target,targets[partners[u]],emit)
                        if arm=="P1":
                            hist=baseline[u,order]
                            check(all(old.content_hash(rec[k])==old.content_hash(hist[k])
                                  for k in ("visits","events","first_executed","final","scores")),"P1 archive mismatch")
                    except (ValueError,RuntimeError,KeyError,ArithmeticError) as exc:
                        rec["error"]=f"{type(exc).__name__}: {exc}"
        network.assert_not_called()
    old.save(dest/"runs.json",runs)
    result=analyze(runs)
    old.save(dest/"summary.json",dict(**result,protocol_sha256=PIN,runner_sha256=sha(Path(__file__)),
             r4_method=old.r4.METHOD,previous_runner_sha256=RULE["previous_runner_sha256"],
             artifacts={k:sha(dest/k) for k in ("frames.csv","runs.json")}))
    print(result["status"],len(runs),"runs; checks:",result.get("checks"),"loss delta:",result.get("overall"))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",required=True,type=Path)
    run(cli.parse_args().out)
