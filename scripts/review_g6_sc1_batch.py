"""Review an already closed, SHA-bound SC1 v2 grid. This command cannot run a slot."""
import argparse
import hashlib
import json
from pathlib import Path

from responsivegpt.application.g6_window_candidate import ROOT
from responsivegpt.evaluation.g6_sc1_batch import require, review_grid, verify_slot
from responsivegpt.infrastructure.atomic_io import atomic_json


def review(manifest, digest, output):
    raw = manifest.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==digest, "manifest digest mismatch")
    records=json.loads(raw)["slots"]
    slots, inputs, paths = [], {}, set()
    for entry in records:
        key=(entry["coordinate"],entry["expected_sign"],entry["arm"])
        name=Path(entry["workspace"])
        path=ROOT/name
        require(not name.is_absolute() and name.parts[:1]==("runs",) and ".." not in name.parts
                and path.resolve()==path and path not in paths and not any(p in path.parents or path in p.parents for p in paths),
                "indirect or shared slot workspace")
        paths.add(path)
        slots.append(key)
        inputs[key]=(path,entry)
    output=output.absolute()
    require(output.resolve()==output and ROOT/"runs" not in (output,*output.parents), "report must be separate from raw runs")
    # Create the report directory only after grid validation, never overwrite an earlier review.
    def persist(state):
        if state["status"]=="CHECKING" and all(s["status"]=="NOT_STARTED" for s in state["slots"]):
            output.mkdir(exist_ok=False)
        atomic_json(output/"review.json",dict(manifest_sha256=digest,**state))
    def obtain(key):
        path,entry=inputs[key]
        return verify_slot(path,config=entry["public_config"],target=entry["evaluator_target"],coordinate=key[0],arm=key[2])
    return review_grid(slots,obtain,persist)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest",type=Path,required=True)
    parser.add_argument("--sha256",required=True)
    parser.add_argument("--new-report",type=Path,required=True)
    args=parser.parse_args()
    print(review(args.manifest,args.sha256,args.new_report)["status"])
