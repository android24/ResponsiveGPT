"""Bind formal supervised training to the frozen independent-label source chain."""

import json
from pathlib import Path

from ..application.baselines import artifact_sha256, validate_supervision_provenance
from ..application.online_inputs import RISK_INPUT_PROTOCOL


def verify_feature_source(feature_csv, manifest_path, *, dataset):
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (manifest.get("schema_version") != "supervised_feature_manifest_v1"
            or manifest.get("dataset") != dataset or manifest.get("input_protocol") != RISK_INPUT_PROTOCOL
            or manifest.get("label_source") != "frame_annotations"
            or manifest.get("feature_csv_sha256") != artifact_sha256(feature_csv)):
        raise ValueError("Formal feature manifest/dataset/protocol/hash mismatch")
    if not manifest.get("annotation_manifest") or not manifest.get("labels_csv"):
        raise ValueError("Formal features require an independent annotation manifest and label file")
    annotation_path = Path(manifest["annotation_manifest"])
    labels_path = Path(manifest["labels_csv"])
    annotation_hash = artifact_sha256(annotation_path)
    labels_hash = artifact_sha256(labels_path)
    annotation = json.loads(annotation_path.read_text(encoding="utf-8"))
    if (annotation_hash != manifest.get("annotation_manifest_sha256")
            or labels_hash != manifest.get("labels_sha256")
            or labels_hash != annotation.get("frame_labels_sha256")
            or annotation.get("dataset") != dataset
            or annotation.get("summary_sha256") != manifest.get("summary_sha256")):
        raise ValueError("Annotation source changed or does not match the feature source")
    proof = {"schema_version": "baseline_supervision_v1", "dataset": dataset,
             "input_protocol": RISK_INPUT_PROTOCOL,
             "feature_csv_sha256": artifact_sha256(feature_csv),
             "feature_manifest_sha256": artifact_sha256(manifest_path),
             "annotation_manifest_sha256": annotation_hash, "frame_labels_sha256": labels_hash,
             "bundle_sha256": annotation.get("bundle_sha256"),
             "annotation_provenance": annotation.get("provenance")}
    return validate_supervision_provenance(proof, dataset=dataset)
