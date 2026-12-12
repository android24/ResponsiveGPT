"""Independent reconstruction of physical scores and attribution counts, plus negative controls."""
import csv
import json
from collections import Counter, defaultdict
from math import isclose, sqrt
from statistics import mean
from tempfile import TemporaryDirectory
from pathlib import Path

from run import ARMS, H, V, PIN, ROOT, assess, require, run, sha


def close(a,b):
    require(isclose(a,b,rel_tol=0,abs_tol=1e-10),"numeric mismatch")


def verify():
    out=ROOT/"output"
    p=json.loads((ROOT/"protocol.json").read_text())
    pairs=json.loads((out/"pairs.json").read_text())
    s=json.loads((out/"summary.json").read_text())
    require(sha(ROOT/"protocol.json")==PIN and all(sha(out/k)==v for k,v in s["artifacts"].items()),
            "input or raw evidence changed")
    traces=defaultdict(list)
    with (out/"frozen-frames.csv").open(newline="") as f:
        for r in csv.DictReader(f):
            traces[r["trace"]].append(r)
    for rows in traces.values():
        require(len(rows)==300 and all(float(r["t"])==i/5 and r["valid"]=="valid" and
                r["feasible"]=="known_feasible" and r["collision"]=="False"
                for i,r in enumerate(rows,1)),"incomplete physical trajectory")
    counts={a:Counter() for a in ARMS}
    totals={a:[] for a in ARMS}
    components=defaultdict(list)
    referenced=set()
    for pair in pairs:
        varied,val=p["evaluator_only_one_coordinate_targets"][pair["target"]]
        target={**p["base"],varied:val}
        ref=pair["events"]
        require(len(ref)==2 and [(r["input"],r.get("task_hash")) for r in pair["current"]["receipts"]]==
                [(r["input"],r.get("task_hash")) for r in pair["candidate"]["receipts"]],"information mismatch")
        for a in ARMS:
            r=pair[a]
            changed=[k for k,v in r["values"].items() if v!=p["base"][k]]
            require(len(changed)==r["version"]<=1,"state mismatch")
            actual="no_update"
            if changed:
                k,=changed
                receipt,=[(e,obs) for e,obs in zip(r["receipts"],ref,strict=True)
                          if e.get("result",{}).get("status")=="committed"]
                require(k==receipt[1]["event"]["dimension"],"typed axis mismatch")
                actual=("wrong_axis" if k!=varied else "correct" if
                        (r["values"][k]-p["base"][k])*(val-p["base"][k])>0 else "wrong_direction")
            require(actual==r["attribution"],"wrong attribution classification")
            counts[a][actual]+=1
            for g,score in r["scores"].items():
                referenced.add(score["trace"])
                w=[x for x in traces[score["trace"]] if 42<=float(x["t"])<57]
                require(len(w)==score["valid_count"]==75,"frozen clock mismatch")
                j="comfort_jerk_mps3"
                obs={H:mean(float(x["gap"])/float(x["v"]) for x in w),
                     V:mean(float(x["v"]) for x in w),j:sqrt(mean(float(x["jerk"])**2 for x in w))}
                losses={k:(max(0,v-target[k]) if k==j else abs(v-target[k]))/(20 if k==V else 2.5)
                        for k,v in obs.items()}
                for k,v in obs.items():
                    close(v,score["observed"][k])
                    close(losses[k],score["losses"][k])
                    components[a,g,k].append(losses[k]/3)
                totals[a].append(mean(losses.values()))
                close(totals[a][-1],score["value"])
    require(referenced==set(traces) and counts==s["overall"]["counts"],"roster or counts mismatch")
    close(mean(totals["candidate"])-mean(totals["current"]),s["overall"]["mean_delta"])
    require(assess(p,pairs[:-1])["status"]=="INCONCLUSIVE" and
            assess(p,pairs+[pairs[0]])["status"]=="INCONCLUSIVE" and
            assess(p,[{**pairs[0],"error":"injected censor"},*pairs[1:]])["status"]=="INCONCLUSIVE",
            "incomplete comparison accepted")
    with TemporaryDirectory() as tmp:
        rep=Path(tmp)/"result"
        run(rep)
        require(all(sha(rep/k)==sha(out/k) for k in (*s["artifacts"],"summary.json")),"nonidentical replay")
    print("Mean loss:", {a:mean(x) for a,x in totals.items()})
    print("Candidate-current contributions:", {g:{k:mean(components["candidate",g,k])-
          mean(components["current",g,k]) for k in p["base"]} for g in p["frozen"]})
    print("PASS: paired evidence, typed axis, physical loss components, coverage and deterministic replay")


if __name__=="__main__":
    verify()
