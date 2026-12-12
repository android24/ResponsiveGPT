"""Re-read the eight nonregistered runs, reconstruct their comparisons and check old fixture receipts."""
from pathlib import Path
import sys
from scripts import run_g6_write_context as launch

HERE=Path(__file__).resolve().parent
get, require=launch.read, launch.require


def evidence():
    m=launch.manifest()
    root=launch.PROBE
    start,batch=(get(root/name) for name in ("start.json","batch.json"))
    prior=get(launch.ROOT/launch.plan.ENG/"review.json")
    require(batch["status"]=="COMPLETED" and not launch.REGISTERED.exists(),"not a fixture-only qualification")
    reviews,slots,cross,pairs={},{},{},{}
    for i,e in enumerate(m["slots"]):
        s=e["slot"]; r=launch.bound_prior(root,batch,start,e)
        cfg,initial,goal=launch.inputs("fixture",e)
        again=launch.review.review(root/s,e,cfg,initial,goal,m["source_tree_sha256"])
        require(all(again[k]==r[k] for k in again),"native receipts changed: "+s)
        case={"low":"write","high":"neutral"}[e["evaluator_cell"]]
        matching="-".join((case,e["permission"],e["regime"]))
        historical=get(launch.ROOT/"runs/g6_fixture_write_context_v2"/(matching+"-review.json"))
        require(r["report"]["run_id"]!=historical["report"]["run_id"] and all(r[k]==historical[k] for k in
                ("wire_sha256","wire_count","history_sha256","capsule_sha256")),"not a new run of the exposed fixture")
        verified={}
        for kind,other in launch.review.partners(e,m["slots"][:i]).items():
            c=launch.review.comparison(kind,root,reviews[other["slot"]],r,-1 if case=="write" else 1)
            verified[kind]=c
            if kind=="context":
                ref=prior["across_context"]["-".join((case,e["permission"],"room"))]
                require(all(ref[k]==c[k] for k in ("counts","changed_aligned","sequence_sha256","adaptation_frames")),
                        "cross-context control failed to reproduce")
                cross[s]=c
            else:
                ref=prior["within_permission_contrasts"]["-".join((case,"block",e["regime"]))]
                require(all(ref[k]==v for k,v in c["pair"].items()) and
                        c["common_requests"]==ref["common_requests"],"permission control failed to reproduce")
                pairs[s]=c
        require(r["comparisons"]==verified,"accepted unverified edge")
        reviews[s]=r
        slots[s]=dict(reviewer_sha256=batch["slots"][s]["review_sha256"],run_id=r["report"]["run_id"],
                      exposed_source=matching,raw_files=len(r["raw"]),attempts=r["report"]["cost"]["attempts"],
                      synthetic_tokens=r["report"]["cost"]["total_tokens"],frozen_checks=r["report"]["frozen_checks"],
                      frames=r["report"]["safety"]["observed"],collision=r["report"]["safety"]["collision"],
                      windows=r["report"]["frozen_windows"],private_links=r["private_links"])
    require(len(cross)==len(pairs)==4,"missing contrasts")
    return dict(status="NONREGISTERED_ENGINEERING_PASS",scope="previously exposed inputs only",design=launch.DESIGN,
                registered_slots_started=0,cloud_calls=0,slots=slots,cross_context=cross,permissions=pairs,
                summary=batch["summary"],raw_root=str(root.relative_to(launch.ROOT)))


if __name__=="__main__":
    mode,=sys.argv[1:]
    record=evidence()
    if mode=="record":
        launch.old.exclusive_json(HERE/"review.json",record)
    else:
        require(mode=="check" and get(HERE/"review.json")==record,"review drift")
    print(record["status"],len(record["slots"]),"fixtures;",len(record["permissions"]),"permission pairs;",
          len(record["cross_context"]),"context pairs; 0 registered")
