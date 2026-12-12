"""Reconcile the closed question-coordinate batch without constructing any study."""
import argparse
from collections import Counter
import json
from pathlib import Path

from scripts import run_g6_question_coordinate as launch

HERE = Path(__file__).resolve().parent
PACKAGE = "5b5aa9e04a270391e7a4c4406193320c5054c6218778aaf2e6afc94569a060a2"
read, require, sha = launch.read, launch.require, launch.sha


def reconcile():
    root = launch.REGISTERED
    launch.release_check(PACKAGE)
    manifest = launch.manifest()
    start, batch = [read(root/k) for k in ("start.json", "batch.json")]
    require(start["scope"] == "registered" and start["release"] == PACKAGE and start["design"] == launch.DESIGN
            and start["code"] == launch.code(), "batch binding changed")
    launch.approval(PACKAGE, start["statement"])
    require(batch["status"] in ("COMPLETED", "STOPPED") and set(batch["slots"]) ==
            {s["slot"] for s in manifest["slots"]}, "batch open or slot missing")
    members = [launch.plan.FROZEN/"manifest.json", launch.RELEASE, root/"start.json", root/"batch.json"]
    pairs = {"c01": None, "c02": None}
    by_cell, details, owners = {}, {}, set()
    costs, safety = Counter(), Counter()
    stopped = False
    for entry in manifest["slots"]:
        slot, cell = entry["slot"], entry["evaluator_cell"]
        path, state = root/slot, batch["slots"][slot]
        report_file = root/(slot+"-review.json")
        if state["status"] == "NOT_STARTED":
            require(stopped and not path.exists() and not report_file.exists(), "unaccounted slot")
            details[slot] = dict(status="NOT_STARTED", I=None)
            continue
        require(not stopped, "slot after failure")
        log = root/(slot+".log")
        if log.exists():
            members.append(log)
        if state["status"] == "FAILED":
            stopped = True
            require(batch["status"] == "STOPPED" and state["I"] is None, "failed slot scored")
            details[slot] = dict(status="FAILED", I=None, partial=state["partial"],
                                 raw=launch.inventory(path) if path.is_dir() else {})
            if report_file.exists():
                members.append(report_file)
            continue
        require(state["status"] == "VERIFIED" and sha(report_file) == state["review_sha256"], "changed slot review")
        saved = read(report_file)
        require(saved["scope"] == "registered" and saved["design"] == launch.DESIGN and saved["release"] == PACKAGE
                and saved["run_id"] == state["run_id"] and saved["run_id"] not in owners and
                saved["raw"] == launch.inventory(path), "scope, raw file or owner mismatch")
        owners.add(saved["run_id"])
        cfg, initial, goals = launch.inputs("registered", entry)
        r = launch.reviewer.review(path, entry, cfg, initial, goals, manifest["source_tree_sha256"])
        require(json.loads(json.dumps(r)) == {k:v for k,v in saved.items() if k not in ("scope","design","release","raw")},
                "reconstruction differs from sealed review")
        members.append(report_file)
        other = by_cell.get(cell)
        if other is not None:
            pairs[cell] = launch.reviewer.pair(other, r)
        by_cell[cell] = r
        safety.update(r["safety"])
        costs.update(raw_files=len(saved["raw"]), local_attempts=r["cost"]["attempts"],
                     synthetic_tokens=r["cost"]["total_tokens"], unresolved=r["cost"]["unresolved_requests"],
                     frozen_checks=r["frozen_checks"], adaptation_feedback=r["adaptation_feedback"])
        details[slot] = {k:r[k] for k in ("cell","question_arm","run_id","I","reason","answer","p2_tasks","writes",
                                            "versions","windows","loss","cost","safety","repeated_physical_windows")}
        details[slot].update(status="VERIFIED",request=r["matched"]["request"],matched_frames=r["matched"]["cut"],
                             active_frames=r["active_frames"],feedback_count=r["adaptation_feedback"])
    joint = launch.reviewer.joint(pairs)
    require(joint == batch["joint"] and (batch["status"] != "COMPLETED" or len(owners) == 4), "joint verdict drift")
    return dict(scope="registered offline G6 development; no additional runs", status=batch["status"],
                error=batch.get("error"), joint=joint, slots=details, verified_slot_accounting=costs,
                safety_over_verified_slot_frames=safety,
                evidence_sha256={str(p.relative_to(launch.ROOT)):sha(p) for p in members})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("record","check"))
    args = parser.parse_args()
    result = reconcile()
    path = HERE/"result.json"
    if args.mode == "record":
        launch.exclusive_json(path, result)
    else:
        require(read(path) == json.loads(json.dumps(result)), "recorded evidence changed")
    print(result["status"], result["joint"]["status"], dict(result["verified_slot_accounting"]))
