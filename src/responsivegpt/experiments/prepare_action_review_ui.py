"""Local blinded review packets; no sampling, predictions or generated judgments."""

import argparse
import hashlib
import json
from pathlib import Path

from .import_dilu_seed import write_artifact
from .prepare_action_annotations import load_bundle, validate_judgment


TEMPLATE = Path(__file__).with_name("templates") / "action_review.html"
OBSERVATION_FIELDS = ("schema_version", "dataset", "frame_index", "ego", "vehicles", "available_actions", "scope")
ACTOR_FIELDS = ("id", "class", "lane_id", "x", "y", "vx", "vy", "ax", "ay")


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prepare_review_ui(bundle_path, output_dir, *, rubric_path="docs/ACTION_ANNOTATION_RUBRIC_DRAFT.md",
                      rubric_manifest=None):
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError(output)
    bundle = load_bundle(bundle_path)
    rubric = Path(rubric_path).read_text(encoding="utf-8")
    approval = json.loads(Path(rubric_manifest).read_bytes()) if rubric_manifest else None
    if approval is not None and (
        approval.get("schema_version") != "action_rubric_approval_v1"
        or approval.get("approved_for_annotation") is not True
        or not isinstance(approval.get("reviewer"), str) or not approval["reviewer"].strip()
        or not isinstance(approval.get("rubric_id"), str) or not approval["rubric_id"].strip()
        or approval.get("rubric_sha256") != _sha(rubric_path)
        or not isinstance(approval.get("risk_definition"), str) or not approval["risk_definition"].strip()
        or not isinstance(approval.get("profile_preferences"), dict)
        or any(not isinstance(approval["profile_preferences"].get(profile), str)
               or not approval["profile_preferences"][profile].strip() for profile in bundle["profiles"])
        or approval.get("unratable_policy") != "pending_not_negative"
    ):
        raise ValueError("Formal review requires a named human-approved exact rubric artifact")
    if approval:
        rubric += "\n\nFrozen current-frame risk definition:\n" + approval["risk_definition"]
        rubric += "\n\nFrozen profile preferences:\n" + json.dumps(approval["profile_preferences"], ensure_ascii=False)
        rubric += "\n\nUnratable judgments remain pending, never negative labels.\n"
    tasks = []
    for task in bundle["tasks"]:
        observation = {key: task["observation"][key] for key in OBSERVATION_FIELDS}
        observation["ego"] = {key: observation["ego"][key] for key in ACTOR_FIELDS}
        observation["vehicles"] = [{key: actor[key] for key in ACTOR_FIELDS} for actor in observation["vehicles"]]
        tasks.append({**{key: task[key] for key in ("task_id", "dataset", "profile", "recording_id", "event_index", "frame_index")},
                      "observation": observation})
    packet = {"schema_version": "blinded_action_review_packet_v1", "bundle_sha256": bundle["bundle_sha256"],
              "dataset": bundle["dataset"], "tasks": tasks}
    write_artifact(output / "tasks.review.json", packet)
    config = {"packet_sha256": _sha(output / "tasks.review.json"), "bundle_sha256": bundle["bundle_sha256"],
              "dataset": bundle["dataset"], "rubric_id": approval["rubric_id"] if approval else "unapproved-calibration",
              "rubric_status": "human_approved" if approval else "draft_calibration_only", "rubric_text": rubric}
    template = TEMPLATE.read_text(encoding="utf-8")
    # Escape script terminators even if an approved rubric contains arbitrary text.
    rendered = template.replace("__REVIEW_CONFIG__", json.dumps(config, ensure_ascii=True).replace("<", "\\u003c"))
    with (output / "review.html").open("x", encoding="utf-8") as stream:
        stream.write(rendered)
    manifest = {"schema_version": "blinded_action_review_ui_v1", "bundle_path": str(Path(bundle_path).resolve()),
                "bundle_file_sha256": _sha(bundle_path), "bundle_sha256": bundle["bundle_sha256"],
                "packet_sha256": config["packet_sha256"], "viewer_sha256": _sha(output / "review.html"),
                "template_sha256": _sha(TEMPLATE), "tool_sha256": _sha(__file__), "tasks": len(tasks),
                "rubric_path": str(Path(rubric_path).resolve()), "rubric_sha256": _sha(rubric_path),
                "rubric_status": config["rubric_status"], "rubric_id": config["rubric_id"],
                "rubric_approval": approval, "rubric_approval_path": str(Path(rubric_manifest).resolve()) if approval else None,
                "rubric_approval_sha256": _sha(rubric_manifest) if approval else None,
                "predictions_included": False, "labels_prefilled": False, "tasks_sampled_or_dropped": False}
    write_artifact(output / "manifest.json", manifest)
    return manifest


def import_review_ui(review_path, ui_dir, output_json):
    root = Path(ui_dir)
    manifest = json.loads((root / "manifest.json").read_bytes())
    review = json.loads(Path(review_path).read_bytes())
    bundle = load_bundle(manifest["bundle_path"])
    if (manifest.get("schema_version") != "blinded_action_review_ui_v1"
            or manifest.get("bundle_file_sha256") != _sha(manifest["bundle_path"])
            or manifest.get("bundle_sha256") != bundle["bundle_sha256"]
            or manifest.get("packet_sha256") != _sha(root / "tasks.review.json")
            or manifest.get("viewer_sha256") != _sha(root / "review.html")
            or manifest.get("rubric_sha256") != _sha(manifest["rubric_path"])):
        raise ValueError("Review packet, frozen source, viewer or rubric changed")
    formal = manifest["rubric_status"] == "human_approved"
    if formal and (not manifest.get("rubric_approval_path")
                   or manifest["rubric_approval_sha256"] != _sha(manifest["rubric_approval_path"])):
        raise ValueError("Rubric approval changed after review preparation")
    expected = "action_review_v1" if formal else "action_calibration_review_v1"
    if (review.get("schema_version") != expected or review.get("bundle_sha256") != bundle["bundle_sha256"]
            or review.get("packet_sha256") != manifest["packet_sha256"]
            or review.get("rubric_id") != manifest["rubric_id"]
            or not isinstance(review.get("annotator"), str) or not review["annotator"].strip()
            or review.get("blinded_to_predictions") is not True):
        raise ValueError("Review identity, rubric, schema or explicit blinding declaration is invalid")
    tasks = {task["task_id"]: task for task in bundle["tasks"]}
    completed, physical, seen = 0, {}, set()
    for row in review.get("tasks", []):
        key = row.get("task_id")
        if key not in tasks or key in seen:
            raise ValueError("Unknown or duplicate task; no dropping or importing model predictions")
        seen.add(key)
        if row.get("acceptable_actions") is None and row.get("risk_label") is None and not row.get("rationale"):
            continue
        validate_judgment(row, tasks[key])
        task = tasks[key]
        identity = (task["recording_id"], task["event_index"], task["frame_index"])
        if identity in physical and physical[identity] != row["risk_label"]:
            raise ValueError("Current physical risk may not change solely with driver profile")
        physical[identity] = row["risk_label"]
        completed += 1
    if seen != set(tasks):
        raise ValueError("Review must retain every task; pending tasks remain null")
    # Whitelist the accepted fields; drafts/uncertainty notes never become labels.
    accepted = {"schema_version": expected, "annotator": review["annotator"].strip(),
                "blinded_to_predictions": True, "bundle_sha256": bundle["bundle_sha256"],
                "rubric_id": manifest["rubric_id"], "packet_sha256": manifest["packet_sha256"],
                "source_review_sha256": _sha(review_path), "source_ui_manifest_sha256": _sha(root / "manifest.json"),
                "tasks": [{key: row.get(key) for key in ("task_id", "acceptable_actions", "risk_label", "rationale")}
                          for row in review["tasks"]],
                "drafts": review.get("drafts", {}), "completed_tasks": completed,
                "formal_labels_released": False}
    write_artifact(output_json, accepted)
    return accepted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--bundle_path", required=True)
    prepare.add_argument("--output_dir", required=True)
    prepare.add_argument("--rubric_path", default="docs/ACTION_ANNOTATION_RUBRIC_DRAFT.md")
    prepare.add_argument("--rubric_manifest")
    restore = commands.add_parser("import")
    restore.add_argument("--review_path", required=True)
    restore.add_argument("--ui_dir", required=True)
    restore.add_argument("--output_json", required=True)
    args = vars(parser.parse_args())
    operation = args.pop("operation")
    result = prepare_review_ui(**args) if operation == "prepare" else import_review_ui(**args)
    print(json.dumps({key: result.get(key) for key in ("rubric_status", "tasks", "completed_tasks") if key != "tasks" or operation == "prepare"}))


if __name__ == "__main__":
    main()
