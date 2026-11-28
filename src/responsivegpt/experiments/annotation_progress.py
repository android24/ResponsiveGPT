"""Inspect independent reviews and prepare an unlabelled adjudication queue."""

import argparse
import json
from pathlib import Path

from ..application.baselines import artifact_sha256
from .import_dilu_seed import write_artifact
from .prepare_action_annotations import load_bundle, validate_judgment


def inspect_reviews(bundle_path, review_paths):
    if len(review_paths) != 2:
        raise ValueError("Exactly two review files required")
    bundle = load_bundle(bundle_path)
    tasks = {t["task_id"]: t for t in bundle["tasks"]}
    reports, completed, names = [], [], []
    for path in review_paths:
        review = json.loads(Path(path).read_text(encoding="utf-8"))
        identity = review.get("annotator")
        name = identity.strip() if isinstance(identity, str) else ""
        names.append(name)
        issues = []
        if review.get("schema_version") != "action_review_v1":
            issues.append("wrong_review_schema")
        if review.get("bundle_sha256") != bundle["bundle_sha256"]:
            issues.append("wrong_bundle_identity")
        if review.get("blinded_to_predictions") is not True:
            issues.append("review_not_blinded")
        if not name:
            issues.append("missing_reviewer_identity")
        seen, valid, pending, invalid = set(), {}, [], []
        for row in review.get("tasks", []):
            if not isinstance(row, dict):
                issues.append("malformed_task")
                continue
            key = row.get("task_id")
            if key not in tasks or key in seen:
                issues.append("unknown_or_duplicate_task")
                continue
            seen.add(key)
            try:
                valid[key] = validate_judgment(row, tasks[key])
            except ValueError:
                # Only wholly blank rows are ordinary pending work. Partially
                # entered or malformed rows require attention, never coercion.
                if (row.get("acceptable_actions") is None and row.get("risk_label") is None
                        and not row.get("rationale")):
                    pending.append(key)
                else:
                    invalid.append(key)
        physical = {}
        for key, row in valid.items():
            task = tasks[key]
            frame = (task["recording_id"], task["event_index"], task["frame_index"])
            if frame in physical and physical[frame] != row["risk_label"]:
                issues.append("physical_risk_changes_with_profile")
            physical[frame] = row["risk_label"]
        missing = sorted(set(tasks) - seen)
        reports.append({"path": str(path), "sha256": artifact_sha256(path), "annotator": name,
                        "complete_tasks": len(valid), "pending_tasks": len(pending), "invalid_tasks": len(invalid),
                        "missing_tasks": len(missing), "pending_task_ids": pending, "invalid_task_ids": invalid,
                        "missing_task_ids": missing, "issues": sorted(set(issues))})
        completed.append(valid)
    independent = all(names) and names[0] != names[1]
    shared = set(completed[0]) & set(completed[1])
    conflicts = []
    for key in tasks:
        if key not in shared:
            continue
        left, right = completed[0][key], completed[1][key]
        if any(left[field] != right[field] for field in ("risk_label", "acceptable_actions")):
            conflicts.append({"task_id": key, "reviewer_judgments": [
                {"annotator": name, **row} for name, row in zip(names, (left, right))]})
    ready = bool(independent and all(not r["issues"] and r["complete_tasks"] == len(tasks) for r in reports))
    report = {"schema_version": "action_annotation_progress_v1", "bundle_sha256": bundle["bundle_sha256"],
              "expected_tasks": len(tasks), "reviews": reports, "distinct_named_reviewers": bool(independent),
              "jointly_complete_tasks": len(shared), "disagreements": len(conflicts),
              "exact_agreement_observed": 1 - len(conflicts) / len(shared) if shared else None,
              "ready_for_adjudication": ready, "final_labels_ready": False,
              "scope": "annotation_progress_not_proof_of_human_independence", "conflicts": conflicts}
    return report


def prepare_adjudication(bundle_path, review_paths, output_json):
    report = inspect_reviews(bundle_path, review_paths)
    if not report["ready_for_adjudication"]:
        raise ValueError("Reviews are incomplete, invalid, non-independent or not blinded")
    payload = {"schema_version": "action_adjudication_v1", "bundle_sha256": report["bundle_sha256"],
               "adjudicator": "", "rubric_id": "",
               "review_sha256": [r["sha256"] for r in report["reviews"]],
               "tasks": [{**c, "acceptable_actions": None, "risk_label": None, "rationale": ""}
                         for c in report["conflicts"]]}
    write_artifact(output_json, payload)
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["inspect", "adjudicate"])
    parser.add_argument("--bundle_path", required=True)
    parser.add_argument("--review_paths", nargs=2, required=True)
    parser.add_argument("--output_json", required=True)
    args = parser.parse_args()
    if args.operation == "adjudicate":
        result = prepare_adjudication(args.bundle_path, args.review_paths, args.output_json)
        print(json.dumps({"pending_adjudications": len(result["tasks"])}))
    else:
        report = inspect_reviews(args.bundle_path, args.review_paths)
        write_artifact(args.output_json, report)
        print(json.dumps({k: v for k, v in report.items() if k not in {"reviews", "conflicts"}}, indent=2))
        if not report["ready_for_adjudication"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
