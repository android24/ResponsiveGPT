"""Freeze current-frame action tasks and collect blinded, independent annotations."""

import argparse
import csv
import json
from pathlib import Path
from types import SimpleNamespace

from ..application.action_contract import observation_snapshot, canonical_hash
from ..application.baselines import artifact_sha256, recording_id_from_metadata
from ..evaluation.action_benchmark import validate_labels
from ..interface.adapters.adapter_factory import build_event_adapter, build_sequence_adapter
from .import_dilu_seed import write_artifact


def load_bundle(path):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    digest = payload.pop("bundle_sha256", None)
    if payload.get("schema_version") != "action_task_bundle_v1" or digest != canonical_hash(payload):
        raise ValueError("Task bundle hash/schema mismatch")
    tasks = payload.get("tasks", [])
    if not tasks or len({t["task_id"] for t in tasks}) != len(tasks):
        raise ValueError("Empty or duplicate frozen action tasks")
    for task in tasks:
        if (canonical_hash(task["observation"]) != task["observation_sha256"]
                or task["available_actions"] != task["observation"]["available_actions"]):
            raise ValueError("Frozen observation/action mask mismatch")
    return {**payload, "bundle_sha256": digest}


def validate_judgment(row, task):
    actions = row.get("acceptable_actions")
    if (not isinstance(actions, list) or not actions
            or any(type(a) is not int for a in actions)
            or len(actions) != len(set(actions)) or not set(actions) <= set(task["available_actions"])
            or type(row.get("risk_label")) is not int or row["risk_label"] not in (0, 1)
            or not isinstance(row.get("rationale"), str) or not row["rationale"].strip()):
        raise ValueError("Pending/invalid human judgment; risk labels must be explicit 0 or 1")
    return {**row, "acceptable_actions": sorted(actions)}


def prepare_tasks(*, dataset, summary_csv, sequence_root, output_dir,
                  profiles=("aggressive", "balanced", "conservative"), interval_frames=25, max_events=0):
    if (type(interval_frames) is not int or interval_frames <= 0 or max_events < 0
            or not profiles or len(set(profiles)) != len(profiles)
            or set(profiles) - {"aggressive", "balanced", "conservative"}):
        raise ValueError("Invalid task cadence, limit or profiles")
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError(output)
    adapter = build_event_adapter(dataset, summary_csv)
    summary_hash = artifact_sha256(summary_csv)
    tasks, sources = [], []
    usable_frames = 0
    for event_index, row in enumerate(adapter.iter_rows()):
        if max_events and event_index >= max_events:
            break
        metadata = adapter.row_metadata(row)
        recording = recording_id_from_metadata(metadata)
        if recording is None:
            raise ValueError("Missing recording identity")
        sequence, path, _ = build_sequence_adapter(dataset, metadata, SimpleNamespace(sequence_root=sequence_root))
        if sequence is None:
            raise FileNotFoundError(path)
        sequence.validate_schema()
        clip_sha = artifact_sha256(path)
        source = {"event_index": event_index, "recording_id": recording, "clip_sha256": clip_sha}
        sources.append(source)
        with Path(path).open(encoding="utf-8-sig", newline="") as stream:
            raw_frames = {int(float(r["frame"])) for r in csv.DictReader(stream)}
        emitted_frames = set()
        last = None
        previous = None
        for scene in sequence.iter_scenes():
            usable_frames += 1
            emitted_frames.add(scene.frame_index)
            if previous is not None and scene.frame_index <= previous:
                raise ValueError("Source frames must strictly increase within an episode")
            previous = scene.frame_index
            if last is not None and scene.frame_index - last < interval_frames:
                continue
            last = scene.frame_index
            snapshot = observation_snapshot(scene)
            for profile in profiles:
                identity = {"dataset": dataset, **source, "summary_sha256": summary_hash,
                            "frame_index": scene.frame_index, "profile": profile,
                            "observation_sha256": canonical_hash(snapshot)}
                tasks.append({"task_id": canonical_hash(identity), **identity,
                              "available_actions": snapshot["available_actions"], "observation": snapshot})
        if previous is None:
            raise ValueError(f"No usable frames in event {event_index}")
        source.update(raw_frame_count=len(raw_frames), usable_frame_count=len(emitted_frames),
                      not_emitted_source_frames=sorted(raw_frames - emitted_frames))
    if not tasks:
        raise ValueError("No action tasks selected")
    bundle = {"schema_version": "action_task_bundle_v1", "dataset": dataset,
              "summary_sha256": summary_hash, "interval_frames": interval_frames, "profiles": list(profiles),
              "selection": "fixed_source_frame_cadence_no_risk_filter", "max_events": max_events,
              "scope": "adapter_usable_frames_not_raw_window_coverage", "usable_frames_seen": usable_frames,
              "sources": sources, "tasks": tasks}
    bundle["bundle_sha256"] = canonical_hash(bundle)
    output.mkdir(parents=True)
    write_artifact(output / "tasks.json", bundle)
    template = {"schema_version": "action_review_v1", "bundle_sha256": bundle["bundle_sha256"],
                "annotator": "", "blinded_to_predictions": True,
                "tasks": [{"task_id": t["task_id"], "acceptable_actions": None,
                           "risk_label": None, "rationale": ""} for t in tasks]}
    for name in ("reviewer_1.json", "reviewer_2.json"):
        write_artifact(output / name, template)
    write_artifact(output / "adjudication.json", {
        "schema_version": "action_adjudication_v1", "bundle_sha256": bundle["bundle_sha256"],
        "adjudicator": "", "rubric_id": "", "tasks": [],
    })
    return bundle


def finalize_annotations(bundle_path, review_paths, adjudication_path, output_dir):
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError(output)
    bundle = load_bundle(bundle_path)
    tasks = {t["task_id"]: t for t in bundle["tasks"]}
    if len(review_paths) != 2:
        raise ValueError("Two independently completed reviews required")
    reviewers, reviews = [], []

    def judgments(rows):
        result = {}
        for row in rows:
            key = row["task_id"]
            if key not in tasks or key in result:
                raise ValueError("Unknown/duplicate annotation task")
            result[key] = validate_judgment(row, tasks[key])
        return result

    for path in review_paths:
        review = json.loads(Path(path).read_text(encoding="utf-8"))
        reviewer = review.get("annotator", "").strip()
        if (review.get("schema_version") != "action_review_v1" or not reviewer or reviewer in reviewers
                or review.get("bundle_sha256") != bundle["bundle_sha256"]
                or review.get("blinded_to_predictions") is not True):
            raise ValueError("Independent blinded reviewers and exact bundle identity required")
        rows = judgments(review.get("tasks", []))
        if set(rows) != set(tasks):
            raise ValueError("Incomplete review coverage")
        reviewers.append(reviewer)
        reviews.append(rows)
    adjudication = json.loads(Path(adjudication_path).read_text(encoding="utf-8"))
    if ("review_sha256" in adjudication
            and adjudication["review_sha256"] != [artifact_sha256(p) for p in review_paths]):
        raise ValueError("Reviews changed after the adjudication queue was prepared")
    adjudicator = adjudication.get("adjudicator", "").strip()
    if (adjudication.get("schema_version") != "action_adjudication_v1"
            or adjudication.get("bundle_sha256") != bundle["bundle_sha256"]
            or not adjudicator or adjudicator in reviewers or not adjudication.get("rubric_id", "").strip()):
        raise ValueError("A distinct adjudicator, rubric and exact bundle identity required")
    resolutions = judgments(adjudication.get("tasks", []))
    conflicts = {key for key in tasks if any(reviews[0][key][field] != reviews[1][key][field]
                 for field in ("risk_label", "acceptable_actions"))}
    if set(resolutions) != conflicts:
        raise ValueError("Adjudication must resolve every disagreement and only those disagreements")
    final = {key: resolutions.get(key, reviews[0][key]) for key in tasks}
    labels = {"schema_version": "action_labels_v1", "rubric_id": adjudication["rubric_id"],
              "bundle_sha256": bundle["bundle_sha256"],
              "provenance": {"source": "independent_human_adjudication", "blinded_to_predictions": True,
                             "annotators": reviewers, "adjudicator": adjudicator,
                             "review_sha256": [artifact_sha256(p) for p in review_paths],
                             "adjudication_sha256": artifact_sha256(adjudication_path)},
              "tasks": [{**{k: v for k, v in t.items() if k != "observation"},
                         "acceptable_actions": final[key]["acceptable_actions"]} for key, t in tasks.items()]}
    validate_labels(labels)
    frame_labels = {}
    for key, task in tasks.items():
        frame = (task["event_index"], task["recording_id"], task["frame_index"])
        label = final[key]["risk_label"]
        if frame in frame_labels and frame_labels[frame] != label:
            raise ValueError("Physical corner-case risk labels must be profile-independent")
        frame_labels[frame] = label
    output.mkdir(parents=True)
    write_artifact(output / "action_labels.json", labels)
    with (output / "frame_labels.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["dataset", "event_index", "recordingId", "frame_index", "label"])
        for (event, recording, frame), label in sorted(frame_labels.items()):
            writer.writerow([bundle["dataset"], event, recording, frame, label])
    write_artifact(output / "annotation_manifest.json", {
        "bundle_sha256": bundle["bundle_sha256"], "summary_sha256": bundle["summary_sha256"],
        "dataset": bundle["dataset"], "sources": bundle["sources"], "provenance": labels["provenance"],
        "frame_labels_sha256": artifact_sha256(output / "frame_labels.csv"),
        "action_labels_sha256": artifact_sha256(output / "action_labels.json"),
        "tasks": len(tasks), "physical_frames": len(frame_labels), "disagreements": len(conflicts),
        "pre_adjudication_exact_agreement": 1 - len(conflicts) / len(tasks),
    })
    return labels


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("--dataset", choices=["highd", "ind", "round"], required=True)
    prepare.add_argument("--summary_csv", required=True)
    prepare.add_argument("--sequence_root", required=True)
    prepare.add_argument("--output_dir", required=True)
    prepare.add_argument("--interval_frames", type=int, default=25)
    prepare.add_argument("--max_events", type=int, default=0)
    prepare.add_argument("--profiles", nargs="+", default=["aggressive", "balanced", "conservative"])
    finalize = sub.add_parser("finalize")
    finalize.add_argument("--bundle_path", required=True)
    finalize.add_argument("--review_paths", nargs=2, required=True)
    finalize.add_argument("--adjudication_path", required=True)
    finalize.add_argument("--output_dir", required=True)
    args = vars(parser.parse_args())
    operation = args.pop("operation")
    result = prepare_tasks(**args) if operation == "prepare" else finalize_annotations(**args)
    print(json.dumps({"operation": operation, "tasks": len(result["tasks"]), "output_dir": args["output_dir"]}))


if __name__ == "__main__":
    main()
