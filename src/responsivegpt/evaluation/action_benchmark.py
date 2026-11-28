"""Independent action-label evaluation, separate from alarm F1 and collision claims."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random
from statistics import mean

from ..application.baselines import canonical_recording_id
from ..experiments.import_dilu_seed import write_artifact


def _actions(value, name):
    if (not isinstance(value, list) or not value or any(type(v) is not int or v not in range(5) for v in value)
            or len(value) != len(set(value))):
        raise ValueError(f"{name} must be a nonempty set of action IDs 0..4")
    return set(value)


def validate_labels(payload):
    if payload.get("schema_version") != "action_labels_v1" or not payload.get("rubric_id"):
        raise ValueError("A frozen action rubric is required")
    provenance = payload.get("provenance", {})
    annotators = provenance.get("annotators")
    if (provenance.get("source") != "independent_human_adjudication"
            or provenance.get("blinded_to_predictions") is not True
            or not isinstance(annotators, list) or any(not isinstance(a, str) or not a.strip() for a in annotators)
            or len(set(annotators)) < 2 or not provenance.get("adjudicator")):
        raise ValueError("Independent blinded annotations from two annotators plus adjudication are required")
    tasks = {}
    keys = set()
    for row in payload.get("tasks", []):
        for name in ("task_id", "dataset", "profile", "observation_sha256"):
            if not isinstance(row.get(name), str) or not row[name].strip():
                raise ValueError(f"Missing action-label field: {name}")
        if len(row["observation_sha256"]) != 64 or any(c not in "0123456789abcdef" for c in row["observation_sha256"]):
            raise ValueError("Invalid frozen observation hash")
        for name in ("event_index", "frame_index"):
            if type(row.get(name)) is not int or row[name] < 0:
                raise ValueError(f"Invalid {name}")
        recording = canonical_recording_id(row.get("recording_id"))
        key = (row["dataset"], recording, row["event_index"], row["frame_index"], row["profile"])
        if row["task_id"] in tasks or key in keys:
            raise ValueError("Duplicate task or source frame/profile")
        available = _actions(row["available_actions"], "available_actions")
        accepted = _actions(row["acceptable_actions"], "acceptable_actions")
        if not accepted <= available:
            raise ValueError("Acceptable action is not available")
        tasks[row["task_id"]] = {**row, "recording_id": recording}
        keys.add(key)
    if not tasks:
        raise ValueError("Empty action-label set")
    return tasks


def evaluate_actions(labels, predictions, *, reference_method, bootstrap_samples=2000, seed=20261018):
    tasks = validate_labels(labels)
    if type(bootstrap_samples) is not int or bootstrap_samples < 100:
        raise ValueError("At least 100 bootstrap samples required")
    if predictions.get("schema_version") != "action_predictions_v1":
        raise ValueError("Expected explicit discrete-action predictions; risk-to-action inference is forbidden")
    methods = predictions.get("methods", {})
    if len(methods) < 2 or reference_method not in methods:
        raise ValueError("At least two methods including the reference are required")
    validated = {}
    conditions = defaultdict(list)
    for task_id, task in tasks.items():
        conditions[(task["dataset"], task["profile"])].append(task_id)
    for method, artifact in methods.items():
        if not artifact.get("run_fingerprint") or artifact.get("output_contract") != "explicit_discrete_action":
            raise ValueError(f"Missing explicit action contract/fingerprint for {method}")
        rows = {}
        for row in artifact.get("predictions", []):
            task_id = row["task_id"]
            if task_id not in tasks or task_id in rows:
                raise ValueError("Unknown or duplicate action prediction")
            if row.get("observation_sha256") != tasks[task_id]["observation_sha256"]:
                raise ValueError("Prediction used a different observation")
            if type(row.get("action_id")) is not int or row["action_id"] not in range(5):
                raise ValueError("Prediction must supply an explicit action ID")
            rows[task_id] = row["action_id"]
        validated[method] = rows
    report = {"schema_version": "action_evaluation_v1", "rubric_id": labels["rubric_id"],
              "endpoint": "independent_acceptable_action_agreement_not_causal_safety",
              "all_methods_full_coverage": all(set(rows) == set(tasks) for rows in validated.values()),
              "conditions": []}
    rng = random.Random(seed)
    for (dataset, profile), ids in sorted(conditions.items()):
        condition = {"dataset": dataset, "profile": profile, "tasks": len(ids), "methods": {}, "paired": []}
        for method, rows in validated.items():
            present = [key for key in ids if key in rows]
            accepted = [key for key in present if rows[key] in tasks[key]["acceptable_actions"]]
            condition["methods"][method] = {
                "coverage": len(present) / len(ids), "predictions": len(present),
                "acceptable_action_rate_observed": len(accepted) / len(present) if present else None,
                "acceptable_action_rate_all_tasks": len(accepted) / len(ids),
                "unavailable_action_count": sum(rows[k] not in tasks[k]["available_actions"] for k in present),
            }
        reference = validated[reference_method]
        for method, rows in validated.items():
            if method == reference_method:
                continue
            groups = defaultdict(list)
            for key in ids:
                if key in rows and key in reference:
                    accepted = tasks[key]["acceptable_actions"]
                    groups[tasks[key]["recording_id"]].append(int(rows[key] in accepted) - int(reference[key] in accepted))
            values = [mean(v) for _, v in sorted(groups.items())]
            ci = None
            if len(values) >= 2:
                draws = sorted(mean(rng.choices(values, k=len(values))) for _ in range(bootstrap_samples))
                ci = [draws[int(0.025 * (bootstrap_samples - 1))], draws[int(0.975 * (bootstrap_samples - 1))]]
            matched = sum(map(len, groups.values()))
            condition["paired"].append({
                "method": method, "reference": reference_method, "matched_tasks": matched,
                "recordings": len(values), "recording_macro_difference": mean(values) if values else None,
                "recording_cluster_bootstrap_ci95": ci, "bootstrap_samples": bootstrap_samples, "seed": seed,
                "full_paired_coverage": matched == len(ids),
                "inference_status": "insufficient_recordings" if len(values) < 2 else
                                    "exploratory_missing_predictions" if matched != len(ids) else "paired_descriptive_ci",
            })
        report["conditions"].append(condition)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels_json", required=True)
    parser.add_argument("--predictions_json", required=True)
    parser.add_argument("--reference_method", required=True)
    parser.add_argument("--output_json", required=True)
    args = parser.parse_args()
    labels = Path(args.labels_json).read_bytes()
    predictions = Path(args.predictions_json).read_bytes()
    result = evaluate_actions(json.loads(labels), json.loads(predictions), reference_method=args.reference_method)
    result.update(labels_sha256=hashlib.sha256(labels).hexdigest(), predictions_sha256=hashlib.sha256(predictions).hexdigest())
    write_artifact(args.output_json, result)
    print(json.dumps({k: v for k, v in result.items() if k != "conditions"}, indent=2))
    if not result["all_methods_full_coverage"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
