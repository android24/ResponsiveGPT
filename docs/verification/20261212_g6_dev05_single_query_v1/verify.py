"""Reconstruct actual signals, version switches, behavior and assigned/crossed losses from frames."""
from collections import Counter,defaultdict
import csv
from math import isclose,sqrt
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from run import EPS,H,HERE,P,PIN,PREV,RULE,V,analyze,check,old,read,run,sha


def close(a,b):
    check(isclose(a,b,rel_tol=0,abs_tol=1e-9),"numeric mismatch")


def behavior(rows):
    return {H:mean(float(r["gap"])/float(r["speed"]) for r in rows),V:mean(float(r["speed"]) for r in rows),
            "comfort_jerk_mps3":sqrt(mean(float(r["jerk"])**2 for r in rows))}


def losses(physical,target):
    return {k:(max(0,v-target[k]) if k=="comfort_jerk_mps3" else abs(v-target[k]))/
            (20 if k==V else 2.5) for k,v in physical.items()}


def verify():
    out=HERE/"output"
    runs,s=read(out/"runs.json"),read(out/"summary.json")
    check(sha(HERE/"protocol.json")==s["protocol_sha256"]==PIN and
          all(sha(out/k)==v for k,v in s["artifacts"].items()) and s["runner_sha256"]==sha(HERE/"run.py"),"identity drift")
    targets=[{**P["neutral"],k:v} for k,v in P["evaluator_only_targets"]]
    partners={x:y for a,b in RULE["target_pairs"] for x,y in ((a,b),(b,a))}
    frames=defaultdict(list)
    with (out/"frames.csv").open(newline="") as f:
        for r in csv.DictReader(f):
            arm=r.pop("arm")
            frames[int(r["unit"]),r["order"],arm,r["phase"]].append(r)
            check(r["valid"]=="valid" and r["feasible"]=="known_feasible" and r["compliance"]=="compliant"
                  and r["collision"]=="False","invalid physical frame")
    # Compare every pure-P1 physical frame to the previous published execution.
    with (PREV/"output/frames.csv").open(newline="") as f:
        previous=defaultdict(list)
        for r in csv.DictReader(f):
            if r["order"] in RULE["orders"]:
                previous[int(r["unit"]),r["order"],"P1",r["phase"]].append(r)
    check(len(runs)==16 and len(frames)==48 and len(previous)==24 and
          all(frames[k]==v for k,v in previous.items()),"physical baseline or roster drift")
    actual={}
    for r in runs:
        u,order,arm=r["unit"],r["order"],r["arm"]
        key=(u,order,arm)
        rows=frames[*key,"adapt"]
        check([int(x["source_frame"]) for x in rows]==list(range(600)) and
              rows[:76]==frames[u,order,"P1","adapt"][:76],"physical prefix or clock mismatch")
        profile=P["neutral"].copy()
        events=r["events"]
        emits=[e["event"]["kind"] for e in events]
        check(emits==["explicit_preference" if i==1 and arm=="single_P2" else "behavior_comparison"
                      for i in range(8)],"question budget")
        by_id={}
        version=0
        next_frame=0
        for i,e in enumerate(events):
            start=e["start"]
            event=e["event"]
            check(start==150*(i//2)+60*(i%2) and e["arrival"]==start+16 and
                  event["observed_at_time_s"]==(start+15)/5 and event["arrived_at_time_s"]==(start+16)/5
                  and version==e["origin_version"] and [int(x["version"]) for x in rows[next_frame:start+16]]==
                  [version]*(start+16-next_frame),"feedback clock or executed version")
            target=targets[u]
            if event["kind"]=="explicit_preference":
                k=H
                d=target[k]-profile[k]
                sign=0 if abs(d)<=.1+1e-12 else 1 if d>0 else -1
                check(e["window_status"]=="not_applicable_explicit" and e["committed"]==bool(sign) and
                      (not sign or e["ids"]==[event["feedback_id"]]),"P2 authority")
            else:
                obs=behavior(rows[start:start+15])
                excess={k:(max(0,v-target[k]) if k=="comfort_jerk_mps3" else abs(v-target[k]))/
                        (.5 if k==V else .1) for k,v in obs.items()}
                k=min(excess,key=lambda d:(-excess[d],d))
                sign=(1 if k!="comfort_jerk_mps3" and obs[k]<target[k] else -1) if excess[k]>1+1e-12 else 0
            check((k,sign)==(event["dimension"],event["direction"]),"feedback mismatch")
            by_id[event["feedback_id"]]=e
            if e["committed"]:
                require_votes=[by_id[fid] for fid in e["ids"]]
                if event["kind"]=="behavior_comparison":
                    check(len({v["context"] for v in require_votes})>=2 and all(
                        v["origin_version"]==version and v["window_status"]=="informative" and
                        v["event"]["kind"]=="behavior_comparison" and v["event"]["dimension"]==k
                        for v in require_votes),"P1 consensus broken")
                close(e["proposal_delta"],mean(v["event"]["direction"] for v in require_votes)*(.5 if k==V else .1))
                profile[k]+=e["proposal_delta"]
                version+=1
                check(r["first_executed"][str(version)]==start+16,"commit not executed")
            next_frame=start+16
        check(r["final"]["values"]==profile and r["final"]["version"]==version and
              all(int(x["version"])==version for x in rows[next_frame:]),"incorrect final state")
        for env in P["frozen"]:
            frozen=frames[*key,env]
            check([int(x["source_frame"]) for x in frozen]==list(range(600,900)) and
                  all(int(x["version"])==version and x["profile_hash"]==r["final"]["content_hash"] for x in frozen),
                  "frozen write or missing execution")
            for name,idx in (("scores",u),("cross",partners[u])):
                window_losses=[]
                for j,(lo,hi) in enumerate(((3,12),(42,57))):
                    w=[x for x in frozen if lo*5<=int(x["local_step"])<hi*5]
                    check(len(w)==(hi-lo)*5 and all(x["projected"]=="False" for x in w),"unqualified score")
                    phys=behavior(w)
                    l=losses(phys,targets[idx])
                    logged=r[name][env]["windows"][j]
                    for k in l:
                        close(phys[k],logged["raw_behavior"]["observed"][k])
                        close(l[k],logged["raw_behavior"]["losses"][k])
                    window_losses.append(mean(l.values()))
                    close(window_losses[-1],logged["preference_loss"])
                actual[*key,env,name]=mean(window_losses)
                close(actual[*key,env,name],r[name][env]["preference_loss"])
    def score(u,o,a,name):
        return mean(actual[u,o,a,env,name] for env in P["frozen"])
    totals={a:mean(score(u,o,a,"scores") for u in range(4) for o in RULE["orders"]) for a in RULE["arms"]}
    close(totals["single_P2"]-totals["P1"],s["overall"])
    for g in s["discrimination"]:
        o=g["order"]
        close(mean(score(u,o,"P1","scores")-score(u,o,"P1","cross") for u in g["targets"]),0)
        close(mean(score(u,o,"single_P2","scores")-score(u,o,"single_P2","cross") for u in g["targets"]),
              g["own_minus_swapped"])
    for altered in (runs[:-1],runs+[runs[0]],[{**runs[0],"error":"injected censor"},*runs[1:]]):
        check(analyze(altered)["status"]=="INCONCLUSIVE","invalid comparison accepted")
    with TemporaryDirectory() as tmp:
        rep=Path(tmp)/"replica"
        run(rep)
        check(all(sha(rep/k)==sha(out/k) for k in (*s["artifacts"],"summary.json")),"nonidentical replay")
    print("PASS: historical P1 frames, feedback, permissions, executed versions, window and crossed scores, byte-identical replay")
    print("Equal-weight own losses:",totals)


if __name__=="__main__":
    verify()
