"""Read-only post-run reconciliation. No simulator, model, authorize, or dispatch calls."""
import argparse
from collections import Counter
from pathlib import Path

from scripts import run_g6_commit_permission as launch

HERE = Path(__file__).resolve().parent
PACKAGE = "e32e5e62764c293f2b82a929389944bac8e7d5722b93c8db192a7a559e35ae3b"
require, read, sha = launch.require, launch.read, launch.sha


def reconcile():
    root = launch.REGISTERED
    manifest = launch.manifest()
    launch.check_auth(PACKAGE)
    batch, start = read(root/"batch.json"), read(root/"start.json")
    require(all(batch[k] == v for k,v in start.items()) and start["scope"] == "registered"
            and start["design"] == launch.DESIGN and start["release"] == PACKAGE
            and start["launch_code"] == launch.launch_code() and batch["status"] == "COMPLETED",
            "foreign or incomplete batch")
    owners = set()
    reports, cells, costs = {}, {}, Counter()
    safety = Counter()
    for entry in manifest["slots"]:
        slot, permission, cell = (entry[k] for k in ("slot","permission","evaluator_cell"))
        path = root/slot
        report_file = root/(slot+"-review.json")
        state = batch["slots"][slot]
        require(state["status"] == "VERIFIED" and sha(report_file) == state["review_sha256"], "changed slot review")
        saved = read(report_file)
        require(saved["raw"] == launch.inventory(path) and saved["run_id"] not in owners
                and saved["run_id"] == state["run_id"], "raw inventory or UUID mismatch")
        owners.add(saved["run_id"])
        cfg, initial, goal, sign = launch.inputs("registered",entry)
        result = launch.reviewer.review(path,entry,cfg,initial,goal,manifest["source_tree_sha256"])
        reports.setdefault(cell,{})[permission] = result
        require(all(result[k] == saved[k] for k in result), "raw reconstruction differs")
        costs.update(attempts=result["cost"]["attempts"],synthetic_tokens=result["cost"]["total_tokens"],
                     unresolved=result["cost"]["unresolved_requests"],raw_files=len(saved["raw"]),
                     frozen_checks=result["frozen_checks"])
        safety.update(result["safety"])
        if len(reports[cell]) == 2:
            cells[cell] = launch.reviewer.pair(reports[cell],sign)
            require(cells[cell] == saved["pair"], "paired decision drift")
    joint = launch.reviewer.score.joint(cells)
    require(len(owners) == 4 and joint == batch["joint"], "joint verdict mismatch")
    details = {}
    for cell, pair in reports.items():
        a,b = (pair[k] for k in ("allow","block"))
        cw = read(root/a["slot"]/"cw1.json")
        windows = []
        for x,y in zip(a["frozen_windows"],b["frozen_windows"],strict=True):
            sx,sy = x["score"],y["score"]
            delta = sx["value"]-sy["value"] if sx["value"] is not None and sy["value"] is not None else None
            windows.append(dict(window_s=x["window_s"], allow=sx, block=sy, delta=delta))
        details[cell] = dict(windows=windows,confirmation=cw,first_proposal=a["first_proposal"],
                             matched_prefix_frames=a["prefix"]["cut"],
                             arms={k:{f:r[f] for f in ("slot","run_id","frozen_state","p1","p2","active_frames","safety","cost")}
                                   for k,r in pair.items()})
    sources = [launch.plan.FROZEN/"manifest.json"]
    sources += [launch.RELEASE, launch.AUTH, root/"start.json",root/"batch.json"] + sorted(root.glob("s??-review.json"))
    return dict(scope="registered G6 offline development; read-only recomputation of same outcomes",
                joint=joint,details=details,safety_over_slot_frames=safety,accounting=costs,
                evidence_sha256={str(p.relative_to(launch.ROOT)):sha(p) for p in sources})


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("record","check"))
    args=p.parse_args()
    summary=reconcile()
    path=HERE/"result.json"
    if args.mode=="record":
        launch.exclusive_json(path,summary)
    else:
        require(read(path)==summary,"post-run evidence changed")
    print(summary["joint"]["status"], dict(summary["accounting"]))
