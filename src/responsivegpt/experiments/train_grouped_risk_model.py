"""Train recording-grouped outer folds with an inner held-out validation fold."""

import argparse
import csv
import json
import random
from pathlib import Path

from ..application.baselines import canonical_recording_id, artifact_sha256, SimpleRiskModel
from .train_simple_risk_model import train, validate_feature_input_protocol, _label
from .baseline_supervision import verify_feature_source


def train_grouped(train_csv, output_dir, *, dataset, folds=5, seed=20261018,
                  label_column="label", recording_column="recordingId", epochs=500,
                  formal=False, feature_manifest=None):
    with Path(train_csv).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        rows = list(reader)
    validate_feature_input_protocol(rows)
    if any(row.get("dataset", dataset).lower() != dataset.lower() for row in rows):
        raise ValueError("Feature CSV contains a different dataset")
    proof = verify_feature_source(train_csv, feature_manifest or Path(train_csv).with_suffix(".manifest.json"),
                                  dataset=dataset) if formal else None
    if formal and any(row.get("label_source") != "frame_annotations" for row in rows):
        raise ValueError("Formal training rejects proxy or unspecified labels")
    recordings = sorted({canonical_recording_id(row[recording_column]) for row in rows})
    if not 3 <= folds <= len(recordings):
        raise ValueError("Need at least 3 folds with distinct recordings for train/validation/test")
    random.Random(seed).shuffle(recordings)
    routes = {recording: str(i % folds) for i, recording in enumerate(recordings)}
    split_counts = {}
    # Validate every fold before creating an output directory or fitting a model.
    for fold in range(folds):
        test, validation = str(fold), str((fold + 1) % folds)
        counts = {}
        for partition in ("train", "validation", "test"):
            selected = [row for row in rows if (
                routes[canonical_recording_id(row[recording_column])] == test if partition == "test" else
                routes[canonical_recording_id(row[recording_column])] == validation if partition == "validation" else
                routes[canonical_recording_id(row[recording_column])] not in {test, validation})]
            labels = [_label(row[label_column]) for row in selected]
            counts[partition] = {"rows": len(labels), "positive": sum(labels), "negative": len(labels) - sum(labels)}
            if partition != "test" and set(labels) != {0, 1}:
                raise ValueError(f"Fold {fold} {partition} must contain both classes before training")
        split_counts[test] = counts
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    manifest = {"schema_version": "grouped_risk_model_v1", "dataset": dataset,
                "split_id": f"grouped_{folds}_seed{seed}", "seed": seed,
                "source_csv_sha256": artifact_sha256(train_csv), "recording_folds": routes, "models": {}}
    manifest.update(formal_supervision=formal, supervision_provenance=proof, fold_class_counts=split_counts)
    for fold in range(folds):
        test = str(fold)
        validation = str((fold + 1) % folds)
        paths = {}
        for partition in ("train", "validation"):
            path = output / f"fold_{fold}_{partition}.csv"
            selected = [row for row in rows if (
                routes[canonical_recording_id(row[recording_column])] == validation
                if partition == "validation" else
                routes[canonical_recording_id(row[recording_column])] not in {test, validation}
            )]
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                writer.writerows(selected)
            paths[partition] = path
        payload = train(paths["train"], validation_csv=paths["validation"], dataset=dataset,
                        label_column=label_column, recording_column=recording_column,
                        split_id=f"{manifest['split_id']}_fold{fold}", epochs=epochs,
                        learning_rate=0.05, l2=0.001)
        if proof is not None:
            payload["training_metadata"]["supervision_provenance"] = proof
        path = output / f"fold_{fold}.json"
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        manifest["models"][test] = {"path": path.name, "sha256": artifact_sha256(path)}
    path = output / "model.json"
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    model = SimpleRiskModel.load(str(path))
    if formal:
        model.validate_formal_supervision()
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train_csv", required=True)
    parser.add_argument("--output_dir", required=True)
    parser.add_argument("--dataset", required=True, choices=["highd", "ind", "round"])
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--seed", type=int, default=20261018)
    parser.add_argument("--label_column", default="label")
    parser.add_argument("--recording_column", default="recordingId")
    parser.add_argument("--epochs", type=int, default=500)
    parser.add_argument("--formal", action="store_true")
    parser.add_argument("--feature_manifest")
    args = vars(parser.parse_args())
    print(train_grouped(**args))


if __name__ == "__main__":
    main()
