"""Extract current-frame features using the exact episode-runner adapters."""

import argparse
import csv
import json
from pathlib import Path
from types import SimpleNamespace

from ..application.baselines import (
    SimpleRiskModel, artifact_sha256, recording_id_from_metadata, canonical_recording_id,
)
from ..evaluation.safety_metrics import thresholds_for_dataset, compute_frame_safety_metrics
from ..application.online_inputs import RISK_INPUT_PROTOCOL, current_risk_scene
from ..interface.adapters.adapter_factory import build_event_adapter, build_sequence_adapter
from .train_simple_risk_model import _label


def prepare(*, dataset, summary_csv, sequence_root, output_csv,
            label_source="frame_annotations", labels_csv=None, annotation_manifest=None):
    if label_source not in {"frame_annotations", "physical_proxy"}:
        raise ValueError("Unknown label source")
    labels = {}
    annotation = None
    if annotation_manifest:
        annotation = json.loads(Path(annotation_manifest).read_text(encoding="utf-8"))
        if (label_source != "frame_annotations" or not labels_csv
                or annotation.get("dataset") != dataset
                or annotation.get("summary_sha256") != artifact_sha256(summary_csv)
                or annotation.get("frame_labels_sha256") != artifact_sha256(labels_csv)):
            raise ValueError("Independent annotation labels/dataset/summary identity mismatch")
    if label_source == "frame_annotations":
        if not labels_csv:
            raise ValueError("Frame annotations required; episode labels must not be broadcast to padded frames")
        with Path(labels_csv).open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if row.get("dataset", dataset).lower() != dataset.lower():
                    raise ValueError("Frame annotation belongs to a different dataset")
                key = (int(row["event_index"]), canonical_recording_id(row["recordingId"]), int(row["frame_index"]))
                if key in labels:
                    raise ValueError(f"Duplicate frame annotation: {key}")
                labels[key] = _label(row["label"])
    adapter = build_event_adapter(dataset, summary_csv)
    thresholds = thresholds_for_dataset(dataset)
    output = Path(output_csv)
    output.parent.mkdir(parents=True, exist_ok=True)
    fields = ["dataset", "recordingId", "event_index", "frame_index", "label", "label_source", "input_protocol"] + list(SimpleRiskModel.REQUIRED_FEATURES)
    manifest = {"schema_version": "supervised_feature_manifest_v1", "dataset": dataset, "label_source": label_source,
                "summary_csv": str(Path(summary_csv).resolve()),
                "labels_csv": str(Path(labels_csv).resolve()) if labels_csv else None,
                "annotation_manifest": str(Path(annotation_manifest).resolve()) if annotation_manifest else None,
                "input_protocol": RISK_INPUT_PROTOCOL,
                "unknown_boolean_policy": "zero_imputation_not_observed_absence",
                "feature_scope": "current_observation_only", "missing_numeric_policy": "zero_imputation",
                "summary_sha256": artifact_sha256(summary_csv),
                "labels_sha256": artifact_sha256(labels_csv) if labels_csv else None,
                "annotation_manifest_sha256": artifact_sha256(annotation_manifest) if annotation_manifest else None,
                "clips": {}, "events": 0, "frames": 0, "unlabelled_frames": 0}
    used_labels = set()
    # Exclusive creation keeps a frozen feature artifact from being overwritten.
    if output.exists():
        raise FileExistsError(output)
    pending = output.with_suffix(output.suffix + ".partial")
    with pending.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for index, row in enumerate(adapter.iter_rows()):
            metadata = adapter.row_metadata(row)
            recording = recording_id_from_metadata(metadata)
            if recording is None:
                raise ValueError(f"Missing recording in event {index}")
            sequence, path, _ = build_sequence_adapter(dataset, metadata, SimpleNamespace(sequence_root=sequence_root))
            if sequence is None:
                raise FileNotFoundError(path)
            if hasattr(sequence, "validate_schema"):
                sequence.validate_schema()
            manifest["clips"][str(path)] = artifact_sha256(path)
            if annotation and any(key[0] == index for key in labels):
                source = next((s for s in annotation["sources"] if s["event_index"] == index), None)
                if (source is None or source["recording_id"] != recording
                        or source["clip_sha256"] != manifest["clips"][str(path)]):
                    raise ValueError("Annotated clip changed since task freeze")
            num_scenes = 0
            for scene in sequence.iter_scenes():
                scene = current_risk_scene(scene)
                num_scenes += 1
                safety = compute_frame_safety_metrics(scene, thresholds)
                key = (index, recording, int(scene.frame_index))
                if label_source == "frame_annotations" and key not in labels:
                    manifest["unlabelled_frames"] += 1
                    continue
                label = labels[key] if label_source == "frame_annotations" else int(safety.physical_risk_index >= 0.65)
                if label_source == "frame_annotations":
                    used_labels.add(key)
                writer.writerow({"dataset": dataset, "recordingId": recording, "event_index": index,
                                 "input_protocol": RISK_INPUT_PROTOCOL,
                                 "frame_index": scene.frame_index, "label": label, "label_source": label_source,
                                 **SimpleRiskModel.extract_features(scene, safety)})
                manifest["frames"] += 1
            if not num_scenes:
                raise ValueError(f"Empty clip: {path}")
            manifest["events"] += 1
    if not manifest["frames"] or set(labels) - used_labels:
        raise ValueError("No labelled frames, or annotations do not match the selected clips")
    pending.rename(output)
    manifest["feature_csv_sha256"] = artifact_sha256(output)
    output.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=["highd", "ind", "round"], required=True)
    parser.add_argument("--summary_csv", required=True)
    parser.add_argument("--sequence_root", required=True)
    parser.add_argument("--output_csv", required=True)
    parser.add_argument("--label_source", choices=["frame_annotations", "physical_proxy"], default="frame_annotations")
    parser.add_argument("--labels_csv")
    parser.add_argument("--annotation_manifest")
    result = prepare(**vars(parser.parse_args()))
    print(json.dumps({key: value for key, value in result.items() if key != "clips"}, indent=2))


if __name__ == "__main__":
    main()
