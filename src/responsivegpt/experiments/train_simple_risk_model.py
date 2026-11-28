"""Train the lightweight supervised risk baseline from a frozen train split.

The runner never trains this model.  This script consumes a user-prepared,
recording-disjoint *training* CSV and saves a portable JSON artifact consumed
by ``--baseline_variant simple_risk_model``.  Keeping training separate from
episode evaluation prevents accidental fitting on the core evaluation sample.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

from ..application.baselines import (
    SimpleRiskModel,
    canonical_recording_ids,
    recording_ids_sha256,
    finite_number,
)
from ..application.online_inputs import RISK_INPUT_PROTOCOL


def validate_feature_input_protocol(rows):
    if not rows or any(row.get("input_protocol") != RISK_INPUT_PROTOCOL for row in rows):
        raise ValueError("Feature input protocol missing or incompatible; regenerate features, do not relabel old CSVs")


def _number(value, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return float(value)
    text = str(value or "").strip().lower()
    if text in {"true", "yes", "y"}:
        return 1.0
    if text in {"false", "no", "n"}:
        return 0.0
    return finite_number(text, default=default)


def _label(value) -> int:
    text = str(value if value is not None else "").strip().lower()
    if text in {"1", "true", "yes", "y", "high", "risk"}:
        return 1
    if text in {"0", "false", "no", "n", "low", "normal"}:
        return 0
    raise ValueError(f"Unsupported binary label: {value!r}")


def _sigmoid(value: float) -> float:
    finite_number(value)
    value = max(-50.0, min(50.0, value))
    return 1.0 / (1.0 + math.exp(-value))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _f1_threshold(probabilities: list[float], labels: list[int]) -> float:
    candidates = sorted(set([0.05, 0.5, 0.95] + probabilities))
    ordered = sorted(zip(probabilities, labels), reverse=True)
    best = (float("-inf"), 0.5)
    tp = fp = position = 0
    positives = sum(labels)
    for threshold in reversed(candidates):
        while position < len(ordered) and ordered[position][0] >= threshold:
            label = ordered[position][1]
            tp += label
            fp += 1 - label
            position += 1
        fn = positives - tp
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        candidate = (f1, threshold)
        if candidate > best:
            best = candidate
    return float(best[1])


def train(
    train_csv: str | Path,
    *,
    label_column: str,
    recording_column: str,
    split_id: str,
    epochs: int,
    learning_rate: float,
    l2: float,
    dataset: str,
    validation_csv: str | Path | None = None,
) -> dict:
    if dataset.lower() not in {"highd", "ind", "round"}:
        raise ValueError("dataset must be highd, ind or round")
    if epochs <= 0 or finite_number(learning_rate) <= 0 or finite_number(l2) < 0:
        raise ValueError("Invalid training hyperparameters")
    path = Path(train_csv)
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if not rows:
        raise ValueError("Training CSV is empty")
    validate_feature_input_protocol(rows)
    if any(row.get("dataset", dataset).lower() != dataset.lower() for row in rows):
        raise ValueError("Feature CSV contains a different dataset")
    required = set(SimpleRiskModel.REQUIRED_FEATURES)
    missing = sorted(required - set(rows[0]))
    if missing:
        raise ValueError(f"Training CSV is missing feature columns: {missing}")
    if label_column not in rows[0]:
        raise ValueError(f"Training CSV is missing label column: {label_column}")
    if recording_column not in rows[0]:
        raise ValueError(
            f"Training CSV is missing recording column: {recording_column}"
        )
    if any(not str(row.get(recording_column, "")).strip() for row in rows):
        raise ValueError("Every training row must identify its source recording")

    feature_names = SimpleRiskModel.REQUIRED_FEATURES
    training_recording_ids = canonical_recording_ids(
        row[recording_column] for row in rows
    )
    x = [[_number(row.get(name)) for name in feature_names] for row in rows]
    y = [_label(row.get(label_column)) for row in rows]
    if len(set(y)) < 2:
        raise ValueError("Training labels must contain both positive and negative rows")

    means = [sum(row[index] for row in x) / len(x) for index in range(len(feature_names))]
    scales = []
    for index, mean in enumerate(means):
        variance = sum((row[index] - mean) ** 2 for row in x) / max(1, len(x) - 1)
        scales.append(max(1e-8, math.sqrt(variance)))
    normalized = [
        [(value - means[index]) / scales[index] for index, value in enumerate(row)]
        for row in x
    ]

    weights = [0.0] * len(feature_names)
    prevalence = sum(y) / len(y)
    intercept = math.log(prevalence / (1.0 - prevalence))
    for _ in range(max(1, int(epochs))):
        gradient = [0.0] * len(weights)
        intercept_gradient = 0.0
        for row, label in zip(normalized, y):
            probability = _sigmoid(intercept + sum(w * value for w, value in zip(weights, row)))
            error = probability - label
            intercept_gradient += error
            for index, value in enumerate(row):
                gradient[index] += error * value
        n = len(normalized)
        intercept -= learning_rate * intercept_gradient / n
        for index in range(len(weights)):
            weights[index] -= learning_rate * (
                gradient[index] / n + l2 * weights[index]
            )

    threshold = 0.5
    validation_ids = []
    if validation_csv is not None:
        with Path(validation_csv).open("r", encoding="utf-8-sig", newline="") as stream:
            validation = list(csv.DictReader(stream))
        if not validation:
            raise ValueError("Validation CSV is empty")
        validate_feature_input_protocol(validation)
        if any(row.get("dataset", dataset).lower() != dataset.lower() for row in validation):
            raise ValueError("Validation CSV contains a different dataset")
        validation_ids = canonical_recording_ids(row[recording_column] for row in validation)
        if set(validation_ids) & set(training_recording_ids):
            raise ValueError("Training/validation recording overlap detected")
        validation_y = [_label(row[label_column]) for row in validation]
        if len(set(validation_y)) != 2:
            raise ValueError("Validation labels must contain both classes")
        probabilities = [
            _sigmoid(intercept + sum(
                weight * ((_number(row[name]) - mean) / scale)
                for name, weight, mean, scale in zip(feature_names, weights, means, scales)
            )) for row in validation
        ]
        threshold = _f1_threshold(probabilities, validation_y)
    return {
        "schema_version": "simple_risk_model_v3",
        "features": list(feature_names),
        "means": means,
        "scales": scales,
        "weights": weights,
        "intercept": intercept,
        "threshold": threshold,
        "training_metadata": {
            "input_protocol": RISK_INPUT_PROTOCOL,
            "dataset": dataset.lower(),
            "label_sources": sorted({row.get("label_source", "external_unspecified") for row in rows}),
            "validation_recording_ids": validation_ids,
            "validation_recording_ids_sha256": recording_ids_sha256(validation_ids),
            "validation_csv_sha256": _sha256(Path(validation_csv)) if validation_csv else None,
            "threshold_selection": "held_out_validation_f1" if validation_csv else "fixed_0.5_no_tuning",
            "split_id": split_id,
            "train_csv": str(path),
            "train_csv_sha256": _sha256(path),
            "recording_column": recording_column,
            "label_column": label_column,
            "num_rows": len(rows),
            "num_recordings": len(training_recording_ids),
            "training_recording_ids": training_recording_ids,
            "training_recording_ids_sha256": recording_ids_sha256(
                training_recording_ids
            ),
            "positive_rate": prevalence,
            "epochs": int(epochs),
            "learning_rate": float(learning_rate),
            "l2": float(l2),
            "feature_scope": "current_observation_only",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Train the recording-disjoint simple logistic risk baseline."
    )
    parser.add_argument("--train_csv", required=True)
    parser.add_argument("--validation_csv")
    parser.add_argument("--dataset", required=True, choices=["highd", "ind", "round"])
    parser.add_argument("--output_path", required=True)
    parser.add_argument("--split_id", required=True)
    parser.add_argument("--label_column", default="label")
    parser.add_argument("--recording_column", default="recordingId")
    parser.add_argument("--epochs", type=int, default=500)
    parser.add_argument("--learning_rate", type=float, default=0.05)
    parser.add_argument("--l2", type=float, default=0.001)
    args = parser.parse_args()

    model = train(
        args.train_csv,
        label_column=args.label_column,
        recording_column=args.recording_column,
        split_id=args.split_id,
        epochs=args.epochs,
        learning_rate=args.learning_rate,
        l2=args.l2,
        dataset=args.dataset,
        validation_csv=args.validation_csv,
    )
    output_path = Path(args.output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(model, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Saved simple_risk_model to: {output_path}")


if __name__ == "__main__":
    main()
