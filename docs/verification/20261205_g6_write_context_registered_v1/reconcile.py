"""Reconstruct this authorized, closed development batch. Never dispatch or resume."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean

from scripts import run_g6_write_context as launch

HERE=Path(__file__).resolve().parent
PACKAGE="b17925df5f4f161d1af00415e9bf0f25eee32e387b9c612841ae89923b7c7d24"
read, require, sha=launch.read, launch.require, launch.sha


def windows(a,b):
    by_arm=[{tuple(w["window_s"]):w["score"] for w in r["frozen_windows"]} for r in (a,b)]
    details=[]
    for interval in launch.old.reviewer.score.WINDOWS:
        x,y=(arm.get(tuple(interval)) for arm in by_arm)
        complete=all(v and v["status"]=="observed" for v in (x,y))
        details.append(dict(window_s=list(interval),allow=x,block=y,
                delta=x["value"]-y["value"] if complete else None,
                component_deltas={k:x["losses"][k]-y["losses"][k] for k in x["losses"]} if complete else None))
    return details


def reconcile():
    root=launch.REGISTERED
    launch.release_check(PACKAGE)
    m=launch.manifest()
    start,batch=(read(root/name) for name in ("start.json","batch.json"))
    require(start["scope"]=="registered" and start["design"]==launch.DESIGN and start["release"]==PACKAGE and
            start["code"]==launch.code(),"batch binding")
    launch.approval(PACKAGE,start["statement"])
    require(batch["status"] in ("COMPLETED","STOPPED") and set(batch["slots"])=={e["slot"] for e in m["slots"]},
            "batch open or slots differ")
    refs=[launch.plan.FROZEN/"manifest.json",launch.RELEASE,root/"start.json",root/"batch.json"]
    slots,closed,edges,components,owners={},{},{},{},set()
    cells={k:None for k in launch.contract.CELLS}
    costs,safety=Counter(),Counter()
    stopped=False
    for i,e in enumerate(m["slots"]):
        s=e["slot"]; path=root/s
        state=batch["slots"][s]
        status=state["status"]
        log,receipt=root/(s+".log"),root/(s+"-review.json")
        if status=="NOT_STARTED":
            require(stopped and not any(p.exists() for p in (path,log,receipt)),"unexpected unstarted slot evidence")
            slots[s]=dict(status=status)
            continue
        require(not stopped,"executed slot after stop")
        if log.exists():
            refs.append(log)
        if status=="FAILED":
            stopped=True
            require(batch["status"]=="STOPPED","failure without stop")
            slots[s]=dict(status=status,partial=state["partial"],raw=launch.old.inventory(path) if path.is_dir() else {})
            if receipt.exists():
                refs.append(receipt)
            continue
        saved=launch.bound_prior(root,batch,start,e)
        cfg,initial,goal=launch.inputs("registered",e)
        r=launch.review.review(path,e,cfg,initial,goal,m["source_tree_sha256"])
        require(all(saved[k]==v for k,v in r.items()),"raw review differs: "+s)
        report=r["report"]; rid=report["run_id"]
        require(rid not in owners,"reused native identity")
        owners.add(rid); refs.append(receipt)
        links={}
        for kind,other in launch.review.partners(e,m["slots"][:i]).items():
            prev=closed[other["slot"]]
            links[kind]=launch.review.comparison(kind,root,prev,saved,{"low":-1,"high":1}[e["evaluator_cell"]])
            if kind=="permission":
                key=(e["evaluator_cell"],e["regime"])
                pair=links[kind]["pair"]
                cells[key]=pair
                by_arm={p["permission"]:p["report"] for p in (prev,saved)}
                w=windows(by_arm["allow"],by_arm["block"])
                ds=[row["delta"] for row in w]
                require((pair["delta"] is None and None in ds) or
                        (None not in ds and abs(mean(ds)-pair["delta"])<1e-12),"window reduction mismatch")
                components[":".join(key)]=w
        require(links==saved["comparisons"],"paired raw replay disagrees")
        edges[s]=links
        cw=read(path/"cw1.json")
        slots[s]=dict(launch.tags(start,e),status=status,**{k:report[k] for k in
            ("run_id","first_proposal","p1","p2","frozen_feedback","frozen_state","frozen_loss","safety","cost")},
            clarification=dict(request=cw["request"],answer=cw["answer"]),active_sc1_frames=len(report["active_frames"]),
            frozen_windows=report["frozen_windows"],raw_files=len(saved["raw"]),review_sha256=sha(receipt))
        costs.update(frames=report["safety"]["observed"],raw_files=len(saved["raw"]),attempts=report["cost"]["attempts"],
                     synthetic_tokens=report["cost"]["total_tokens"],frozen_checks=report["frozen_checks"],
                     unresolved=report["cost"]["unresolved_requests"],private_links=r["private_links"])
        safety.update(report["safety"])
        closed[s]=saved
    summary=json.loads(json.dumps(launch.contract.describe(cells)))
    named={":".join(k):v for k,v in cells.items()}
    require(batch["cells"]==named and batch["summary"]==summary,"batch reduction changed")
    if batch["status"]=="COMPLETED":
        require(len(owners)==8 and sum("context" in v for v in edges.values())==4 and len(components)==4 and
                costs["frames"]==7200 and costs["frozen_checks"]==2400,"incomplete outcome marked complete")
    return dict(status=batch["status"],error=batch.get("error"),scope="registered offline development only",
                design=launch.DESIGN,release=PACKAGE,raw_root=str(root.relative_to(launch.ROOT)),
                summary=summary,cells=named,window_contrasts=components,comparisons=edges,slots=slots,
                verified_slot_resources=costs,safety_over_verified_frames=safety,
                evidence_sha256={str(p.relative_to(launch.ROOT)):sha(p) for p in refs})


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("record","check"))
    a=parser.parse_args()
    result=reconcile()
    if a.mode=="record":
        launch.old.exclusive_json(HERE/"result.json",result)
    else:
        require(read(HERE/"result.json")==result,"sealed result changed")
    print(result["status"],result["summary"],dict(result["verified_slot_resources"]))
