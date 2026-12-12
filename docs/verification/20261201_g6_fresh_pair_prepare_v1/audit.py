"""Reproduce the offline admission review for the second independent technical pair."""
import csv
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/"src")]
from responsivegpt.application import g6_presend_pair as pair, g6_cloud_contract as contract

EXPECTED="c4d9e947a8d5683b1cee8f420c3fd54e88517c3e592db4e9cb0288221129f705"
ENTRY_PATHS={"src/responsivegpt/application/g6_presend_pair.py",
             "src/responsivegpt/application/g6_cloud_contract.py",
             "src/responsivegpt/interface/g6_cloud_development.py"}


def read(p):
    return json.loads(p.read_bytes())


def check(ok,msg):
    if not ok:
        raise ValueError(msg)


def hashfile(p):
    with p.open("rb") as f:
        h=sha256()
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
        return h.hexdigest()


def review():
    path=ROOT/pair.FRESH_DEST
    plan=contract.validate_plan(path)
    check(hashfile(path)==EXPECTED,"independent plan identity")
    design=read(ROOT/pair.FRESH_DESIGN)
    bundles={}
    for rel,key in ((pair.PRIOR_LIVE,"source_terminal_manifest_sha256"),
                    (pair.HOST_WINDOW,"protected_host_window_manifest_sha256")):
        manifest=ROOT/rel
        check(hashfile(manifest)==design[key],"prior manifest")
        bundle=read(manifest)
        for group,base in (("files",manifest.parent),("raw",ROOT)):
            for name,digest in bundle[group].items():
                check(hashfile(base/name)==digest,"sealed evidence drift: "+name)
        bundles[str(rel)]={group:len(bundle[group]) for group in ("files","raw")}
    old_path=ROOT/pair.DEST
    check(hashfile(old_path)==design["source_pair_sha256"],"previous plan")
    old=read(old_path)
    diffs={k for k in plan["source_sha256"].keys()|old["source_sha256"].keys()
           if plan["source_sha256"].get(k)!=old["source_sha256"].get(k)}
    check(diffs==ENTRY_PATHS,"unexpected method/runner/score source change")
    for k in diffs:
        check(hashfile(HERE/"previous-entry"/(Path(k).name+".snapshot"))==old["source_sha256"][k],"original source snapshot")
    for k in ("presend","scope","candidate","binding","budgets","stop_policy","holdout_manifest"):
        check(plan[k]==old[k],"non-matching pairs: "+k)

    def member(p,meta,key):
        file=p.with_name(meta[key])
        check(hashfile(file)==meta[key+"_sha256"],"member hash: "+key)
        return read(file)
    previous,=member(old_path,old,"split")["units"]
    split=member(path,plan,"split")
    unit,=split["units"]
    idx=member(path,plan,"exposure_index")
    old_idx=member(old_path,old,"exposure_index")
    check(split["seed"]==design["seed"] and unit["unit_id"]==design["unit_id"]==pair.FRESH_UNIT
          and split["independent_units"]==1 and split["formal_N"] is None,"draw or denominator")
    for key,field in (("target_fingerprints","target_fingerprint"),("context_fingerprints","context_fingerprints")):
        added=previous[field] if isinstance(previous[field],list) else [previous[field]]
        check(set(idx[key])==set(old_idx[key])|set(added),"incomplete exposure index")
        check(idx["holdout_"+key]==old_idx["holdout_"+key],"held-out pool changed")
        forbidden=set(idx[key])|set(idx["holdout_"+key])
        actual=unit[field] if isinstance(unit[field],list) else [unit[field]]
        check(not forbidden.intersection(actual),"fingerprint overlap")
    check([s["arm"] for s in plan["slots"]]==design["arm_order"],"arm order")
    for s,t in zip(plan["slots"],old["slots"],strict=True):
        expected=deepcopy(t)
        expected.update(slot_id=unit["unit_id"]+"__"+t["arm"],unit_id=unit["unit_id"],evaluation_initial=unit["evaluation_initial"])
        expected["public_execution"].update(initial=unit["adaptation_initial"],users=[unit["user_id"]])
        check(s==expected,"unexpected method-specific drift")
    with path.with_name("run-manifest.csv").open(newline="") as f:
        rows=list(csv.DictReader(f))
    for s,r in zip(plan["slots"],rows,strict=True):
        check((s["slot_id"],s["arm"],"600","300","PENDING_NEW_APPROVAL")==
              (r["slot_id"],r["arm"],r["adaptation_frames"],r["frozen_frames"],r["status"]),"run manifest")
    request=read(path.with_name("authorization-request.json"))
    check(request["plan_sha256"]==EXPECTED and request["status"]=="PREPARED_PENDING_NEW_APPROVAL"
          and plan["real_model_calls_authorized"] is False,"draft/approval boundary")
    check(not any(path.with_name(k).exists() for k in ("authorization.json","batch-started.json","batch-status.json","runs")),
          "not an unused plan anymore: use the execution review instead")
    return dict(status="VALID_PREPARED_NOT_AUTHORIZED",plan_sha256=EXPECTED,unit=unit["unit_id"],
        arms=[s["arm"] for s in plan["slots"]],exclusions={k:len(v) for k,v in idx.items() if isinstance(v,list)},
        checked_parent_evidence=bundles,changed_execution_sources=sorted(diffs),
        matched_original_templates=True,fingerprint_overlap=False,formal_N=None,model_calls=0,
        new_runs_completed=0,paired_loss_delta=None,scientific_support="NOT_EVALUATED")


if __name__=="__main__":
    print(json.dumps(review(),indent=2))
