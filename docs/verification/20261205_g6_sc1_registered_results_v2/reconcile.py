"""Read-only reconciliation of the one authorized SC1 grid and its post-run replay."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PLAN = ROOT/"docs/plans/20261205_g6_sc1_dispatch_v2"
DIGEST = "e53318fee139760f0871c0eb8290fae8971448ba46ab700daf7c88e95ffc3604"


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def reconcile():
    require(sha(PLAN/"manifest.json")==DIGEST,"wrong dispatch manifest")
    plan=read(PLAN/"manifest.json")
    root=ROOT/plan["batch_root"]
    start=read(root/"start.json")
    require(start["manifest_sha256"]==DIGEST and start["release"]==read(PLAN/"authorization.json"),"wrong release")
    batch=read(root/"batch.json")
    replay=read(PLAN/"postrun-review/review.json")
    require(batch["manifest_sha256"]==replay["manifest_sha256"]==DIGEST and
            batch["status"]==replay["status"]=="REVIEWED","not a completed and replayed batch")
    require(batch["verdicts"]==replay["verdicts"] and batch["positive_recommendation"]==replay["positive_recommendation"],
            "replayed interpretation differs")
    slots=[]
    totals,models=Counter(),Counter()
    for entry,original,checked in zip(plan["slots"],batch["slots"],replay["slots"],strict=True):
        require(original["status"]==checked["status"]=="VERIFIED" and all(
            entry[k]==original[k]==checked[k] for k in ("arm","coordinate","expected_sign")), "incomplete or swapped slot")
        r=checked["report"]
        path=ROOT/entry["workspace"]
        inv=path/"raw-sha256.json"
        require(path.resolve()==path and inv.resolve()==inv and
                original["report"]==dict(r,raw_inventory_sha256=sha(inv)), "per-slot replay mismatch")
        refs=read(inv)
        observed={str(p.relative_to(path)) for p in path.rglob("*") if p.is_file() and p!=inv}
        require(observed==set(refs) and all((path/p).resolve()==path/p and sha(path/p)==h for p,h in refs.items()),
                f"raw files changed: {entry['slot']}")
        summary=read(path/"summary.json")
        seen=Counter(json.loads(line)["request"]["model"] for line in (path/"provider_calls.jsonl").read_text().splitlines())
        require(set(seen)<={"contract-local-v1","contract-embedding-v1"} and sum(seen.values())==summary["cost"]["attempts"],
                "provider type or count mismatch")
        models.update(seen)
        totals.update(dict(slots=1,source_frames=r["source_frames"],raw_files=len(refs),frozen_checks=summary["frozen_state_checks"],
                           simulated_tokens=summary["cost"]["total_tokens"],offline_attempts=sum(seen.values())))
        slots.append(dict(slot=entry["slot"],run_id=r["run_id"],workspace=entry["workspace"],
                          expected_sign=entry["expected_sign"],coordinate=r["coordinate"],arm=r["arm"],
                          observed_p1_sign=r["p1_sign"],qualified=r["qualified"],direction=r["direction"],
                          action_audit=r["audit"],metrics=r["metric"],safety=r["safety"],persistent_writes=r["persistent_writes"],
                          raw_inventory_sha256=sha(inv),cost=summary["cost"],models=seen,frames=r["source_frames"],
                          frozen_windows=[w for w in summary["declared_preference_windows"] if w["episode_id"]=="episode:2"]))
    require(len({s["run_id"] for s in slots})==len(slots)==12,"wrong number of owners")
    return dict(manifest_sha256=DIGEST,batch_sha256=sha(root/"batch.json"),replay_sha256=sha(PLAN/"postrun-review/review.json"),
                scope=plan["scope"],totals=totals,provider_counts=models,cloud_requests=0,slots=slots,
                verdicts=replay["verdicts"],positive_recommendation=replay["positive_recommendation"])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["record","check"])
    args=parser.parse_args()
    result=reconcile()
    output=Path(__file__).with_name("results.json")
    if args.mode=="record":
        with output.open("x") as f:
            json.dump(result,f,sort_keys=True,indent=2,allow_nan=False)
            f.write("\n")
    else:
        require(result==read(output),"reconciliation drift")
    print(json.dumps({k:result[k] for k in ("totals","verdicts","positive_recommendation")},sort_keys=True))
