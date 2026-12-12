"""Search only historical adaptation decision windows for budget-neutral speed probes."""
import argparse
from collections import Counter
import gzip
from importlib.util import module_from_spec, spec_from_file_location
from itertools import islice
import json
import math
from pathlib import Path
import socket
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_g6_held_feedback import BUNDLES, SELECTED, SPEED, checked, probe
from responsivegpt.application.g6_matched_controls import FEEDBACK_QUERY_INDICES
from responsivegpt.application.longitudinal_risk import context_group_id, local_contrasts
from responsivegpt.domain.preference_state import PARAMETERS

HOLD = Path("docs/verification/20261129_g6_hold_evidence_v1/manifest.json")
HOLD_SHA = "fc76fd5986512eef3f980060a2f41d0865d09d39e4c4c9259b609109bd4b0a3c"
R3 = Path("docs/verification/20261126_g6_feedback_window_r3_v1/replay.py")
R3_SHA = "37d3482f0b370009e5bfb5391b4b3d731bb34cabd09c07286010b19aa271f96a"
LENGTH, EPISODE, STRIDE = 15, 300, 5


def timing(start):
    end = start % EPISODE + LENGTH
    if end > EPISODE:
        return "incomplete"
    if end + 1 >= EPISODE:
        return "delivery_outside_episode"
    return "deliverable"


def safe(path):
    if len(path) != LENGTH:
        return False
    for step in path:
        ctrl, out = step["controller"], step["outcome"]
        if (ctrl["risk"]["validity"] != "valid" or ctrl["risk"]["feasibility"] != "known_feasible"
                or "common_constraint_projection" in ctrl["intervention_reasons"] or out["collision"]
                or out["terminal"] or not 1 < out["after"]["ego_speed_mps"] <= 30
                or not abs(out["actual_jerk_mps3"]) <= 8+1e-9):
            return False
    return True


def witness(candidates, scheduled, positive):
    probe.check(len(set(scheduled)) == len(scheduled) == 8 and positive in scheduled, "feedback budget")
    for start in sorted(set(candidates)-set(scheduled)):
        for remove in sorted(scheduled):
            if remove == positive or remove//EPISODE != start//EPISODE:
                continue
            retained = [i for i in scheduled if i != remove]
            if all(abs(i-start) >= LENGTH for i in retained):
                return dict(add=start, remove=remove, retained_positive=positive, schedule=sorted(retained+[start]))
    return None


def examine(replay, window, cfg):
    row = window[0]
    x = row["execution"]
    values = x["effective_snapshot"]["values"]
    args = (window, cfg["programs"][row["source_frame"]//EPISODE], cfg["initial"])
    base = replay.branch(*args,values)
    probe.check(len(base)==LENGTH and all(
        s["controller"]==r["execution"]["controller"] and s["outcome"]==r["execution"]["outcome"]
        for s,r in zip(base,window)), "conditional factual replay drift")
    speed_cap, step = PARAMETERS[SPEED][1], PARAMETERS[SPEED][3]
    probe.check(step==0.5 and values[SPEED]+step<=speed_cap, "unsupported speed intervention")
    alt_values = dict(values,progress_speed_mps=values[SPEED]+step)
    alt = replay.branch(*args,alt_values)
    base2, alt2 = replay.branch(*args,values), replay.branch(*args,alt_values)
    probe.check(base==base2 and alt==alt2, "repeat branch drift")
    local = local_contrasts(x["observation"],values,bias=x["bias_mps2"])[SPEED]
    facts = dict(first_tick_contrast_mps2=local, admission=local is not None and local>=0.01,
                 safe_base=safe(base), safe_plus=safe(alt), response_mps=None, epsilon_mps=None)
    if not (facts["safe_base"] and facts["safe_plus"]):
        return dict(**facts,status="unsafe_or_unobservable")
    means = [replay.metric([s["outcome"] for s in p])[SPEED] for p in (base,base2,alt,alt2)]
    a,b,c,d = means
    eps = max(abs(a-b),abs(c-d),8*math.ulp(max(map(abs,means))))
    delta = (c+d)/2-(a+b)/2
    facts.update(response_mps=delta,epsilon_mps=eps)
    status = ("below_resolution" if abs(delta)<=eps else "wrong_direction" if delta<0
              else "qualifies" if facts["admission"] else "window_only")
    return dict(**facts,status=status)


def run(archive):
    local, sources = {}, {}
    tree = {str(p.relative_to(probe.ROOT)):probe.digest(p) for p in (probe.ROOT/"src/responsivegpt").rglob("*.py")}
    probe.check(probe.content_hash(tree)==probe.SOURCE_SHA, "production source changed")
    mf = json.loads(checked(probe.ROOT,HOLD,HOLD_SHA,local).read_bytes())
    p = Path("runs/g6_hold_evidence_v1/as-of.json")
    previous = json.loads(checked(probe.ROOT,p,mf["raw"][str(p)],local).read_bytes())
    spec = spec_from_file_location("sealed_r3_replay",checked(probe.ROOT,R3,R3_SHA,local))
    replay = module_from_spec(spec)
    spec.loader.exec_module(replay)
    units = {}
    probe.check(set(previous["units"])==set(SELECTED), "changed cohort")
    for unit, old in previous["units"].items():
        folder, = (n for n in BUNDLES if n.endswith("_"+SELECTED[unit]))
        root = Path("docs/verification")/folder
        m = json.loads(checked(archive,root/"manifest.json",BUNDLES[folder],sources).read_bytes())
        def member(name):
            rel = Path("raw/runs")/old["slot"]/name
            return checked(archive,root/rel,m["files"][str(rel)],sources)
        cfg = json.loads(member("config.json").read_bytes())
        probe.check(cfg["users"]==[old["user"]] and cfg["feedback_program"]=="P1","wrong user or program")
        with gzip.open(member("trajectory.jsonl.gz"),"rt") as stream:
            frames = list(map(json.loads,islice(stream,2*EPISODE)))
        probe.check(len(frames)==2*EPISODE,"missing adaptation frames")
        contexts = [context_group_id(p,cfg["initial"]) for p in cfg["programs"][:2]]
        probe.check(len(set(contexts))==2,"not two independent contexts")
        for i,r in enumerate(frames):
            x=r["execution"]
            snap=x["effective_snapshot"]
            probe.check((r["source_frame"],r["episode_id"],snap["user_id"],snap["context_group_id"],
                         snap["profile_version"],x["is_decision_tick"]) ==
                        (i,"episode:"+str(i//EPISODE),old["user"],contexts[i//EPISODE],0,i%STRIDE==0),
                        "trajectory clock, owner, context or profile drift")
        events = {}
        for e in old["timeline"]:
            frame=int(e["decision_id"].rsplit(":",1)[1])
            probe.check(e["decision_id"]==f"episode:{frame//EPISODE}:frame:{frame}" and
                        e["context"]==contexts[frame//EPISODE] and e["arrival_s"]==(frame+LENGTH+1)/5,
                        "archived feedback link differs")
            events[frame]=e
        scheduled=sorted(events)
        probe.check(scheduled==[ep*EPISODE+i*STRIDE for ep in range(2) for i in FEEDBACK_QUERY_INDICES],
                    "historical schedule differs")
        positive, = (i for i,e in events.items() if e["dimension"]==SPEED and e["direction"]==1 and e["status"]=="pending")
        rows=[]
        for i in range(0,len(frames),STRIDE):
            ctx=contexts[i//EPISODE]
            t=timing(i)
            stats=examine(replay,frames[i:i+LENGTH],cfg) if t=="deliverable" else dict(status=t)
            event=events.get(i)
            if event and event["dimension"]==SPEED:
                probe.check(stats["first_tick_contrast_mps2"]==event["local_contrast_mps2"],"saved speed contrast differs")
            rows.append(dict(frame=i,context=ctx,scheduled=i in events,
                             feedback_id=event["id"] if event else None,
                             observed_dimension=event["dimension"] if event else None,
                             observed_direction=event["direction"] if event else None,**stats))
        other=[r for r in rows if r["context"]!=events[positive]["context"]]
        valid=[r["frame"] for r in other if r["status"]=="qualifies"]
        units[unit]=dict(slot=old["slot"],contexts=contexts,positive_frame=positive,
            positive_window_status=rows[positive//STRIDE]["status"],scheduled=scheduled,
            other_context_status=dict(Counter(r["status"] for r in other)),
            other_context_scheduled_eligible=sorted(set(valid)&set(scheduled)),
            other_context_unscheduled_eligible=sorted(set(valid)-set(scheduled)),
            single_swap=witness(valid,scheduled,positive),windows=rows)
    return dict(scope="retrospective conditional query opportunity; not user feedback",units=units,
                source_tree=probe.SOURCE_SHA,archive_inputs=sources,local_inputs=local,
                external_calls=0,new_feedback=0)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",required=True,type=Path)
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args(argv)
    archive,out=args.archive.resolve(strict=True),args.output.resolve()
    if any(p in (out,*out.parents) for p in (archive,probe.ROOT/"docs/verification")):
        parser.error("cannot write into sealed archive")
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    with patch.object(socket,"socket",side_effect=AssertionError("offline only")) as guard:
        result=run(archive)
        guard.assert_not_called()
    probe.save_new(out/"windows.json",result)
    for unit,r in result["units"].items():
        print(unit,r["other_context_status"],"single_swap",r["single_swap"])


if __name__=="__main__":
    main()
