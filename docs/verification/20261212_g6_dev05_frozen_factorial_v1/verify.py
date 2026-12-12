"""Independent reconstruction from frame CSV, plus fail-closed checks and an offline replay."""
from collections import defaultdict
import csv
from math import sqrt
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory

from run import HERE, PIN, H, V, J, close, contrast, decompose, match, read, references, require, run, sha


def rejected(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("incomplete or inconsistent evidence accepted")


def verify():
    out=HERE/"output"
    p,s,sc=read(HERE/"protocol.json"),read(out/"summary.json"),read(out/"scores.json")
    require(s["protocol_sha256"]==PIN==sha(HERE/"protocol.json") and
            s["runner_sha256"]==sha(HERE/"run.py") and all(sha(out/k)==v for k,v in s["outputs"].items()),"file hashes")
    frames=defaultdict(list)
    with (out/"frames.csv").open(newline="") as f:
        for r in csv.DictReader(f):
            frames[r["cell"],r["phase"]].append(r)
    require(set(frames)=={(c,e) for c in p["cells"] for e in p["environments"]},"frame roster")
    independent={}
    for (cell,env),rows in frames.items():
        hs,vs=p["cells"][cell]
        lead,gap=p["environments"][env]
        speed=lead
        acc=0.
        require(len(rows)==300,"missing frame")
        for i,r in enumerate(rows):
            require((int(r["source_frame"]),int(r["local_step"]),int(r["version"]))==(600+i,i+1,3)
                    and (r["valid"],r["feasible"],r["collision"],r["compliance"])==
                    ("valid","known_feasible","False","compliant"),"invalid or disordered physics")
            require(r["gap_penalty_active"]==str(gap-2-speed*hs<0),"wrong pre-action branch")
            action=float(r["action"])
            v=float(r["speed"])
            g=float(r["gap"])
            require(close(v,speed+.2*action) and close(g,gap+.2*(lead-(v+speed)/2)) and
                    close(float(r["jerk"]),(action-acc)/.2),"dynamics do not match action")
            gap,speed,acc=g,v,action
        for wi,(label,lo,hi) in enumerate((("early",15,60),("late",210,285))):
            w=[r for r in rows if lo<=int(r["local_step"])<hi]
            require(len(w)==hi-lo and all(r["projected"]=="False" for r in w),"unqualified window")
            obs={H:mean(float(r["gap"])/float(r["speed"]) for r in w),
                 V:mean(float(r["speed"]) for r in w),J:sqrt(mean(float(r["jerk"])**2 for r in w))}
            loss={H:abs(obs[H]-1.6)/2.5,V:abs(obs[V]-20.)/20.,J:max(0,obs[J]-1.5)/2.5}
            saved=sc[cell][env]["windows"][wi]
            for k,v in obs.items():
                require(close(v,saved["raw_behavior"]["observed"][k]) and
                        close(loss[k],saved["raw_behavior"]["losses"][k]),"behavior/loss mismatch")
                independent[cell,env,label,k]=loss[k]/3
            independent[cell,env,label,"loss"]=mean(loss.values())
            require(close(mean(loss.values()),saved["preference_loss"]),"window loss mismatch")
    with (out/"contrasts.csv").open(newline="") as f:
        contrasts=list(csv.DictReader(f))
    expected={(e,w,m) for e in p["environments"] for w in ("early","late","both") for m in ("loss",H,V,J)}
    expected.update(("all","both",m) for m in ("loss",H,V,J))
    require({(r["env"],r["window"],r["metric"]) for r in contrasts}==expected and
            len(contrasts)==len(expected),"missing/duplicate contrast")
    for r in contrasts:
        means={cell:mean(v for (c,e,w,m),v in independent.items() if c==cell and
                         r["env"] in ("all",e) and r["window"] in ("both",w) and r["metric"]==m)
               for cell in p["cells"]}
        a,b,c,d=(means[k] for k in ("00","10","01","11"))
        coeffs=dict(**means,H_at_V0=b-a,H_at_V1=d-c,V_at_H0=c-a,V_at_H1=d-b,
                    joint=d-a,interaction=d+a-c-b,headway_share=(b+d-a-c)/2,speed_share=(c+d-a-b)/2)
        require(all(close(n,float(r[k])) for k,n in coeffs.items()),"incorrect contrast")
        if (r["env"],r["window"],r["metric"])==("all","both","loss"):
            require(all(close(n,s["overall"][k]) for k,n in coeffs.items()),"incorrect summary")
    rejected(lambda:contrast({"00":0.,"10":0.,"11":0.}))
    rejected(lambda:decompose(p,{**sc,"10":{"free":sc["10"]["free"]}}))
    ref=references()
    r=ref[1]["P1","ABAB"]
    changed=[dict(x) for x in frames["00","free"]]
    changed[0]["speed"]="0.0"
    rejected(lambda:match("00","free",r["final"],changed,sc["00"]["free"],ref))
    with TemporaryDirectory() as tmp:
        replica=Path(tmp)/"replica"
        run(replica)
        require(all(sha(out/k)==sha(replica/k) for k in (*s["outputs"],"summary.json")),"nonidentical replay")
    print("PASS: 2400 ordered frames, dynamics, branches, qualified means, factorial effects, negative controls and replay")


if __name__=="__main__":
    verify()
