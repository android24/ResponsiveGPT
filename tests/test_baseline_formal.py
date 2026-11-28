"""Temporary synthetic supervision fixtures, never real human annotations."""

import csv
import json
from pathlib import Path
import tempfile
import unittest

from responsivegpt.application.baselines import SimpleRiskModel, artifact_sha256
from responsivegpt.application.online_inputs import RISK_INPUT_PROTOCOL
from responsivegpt.experiments.train_grouped_risk_model import train_grouped
from responsivegpt.experiments.baseline_supervision import verify_feature_source


def _write(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def fixture(root, *, both_classes=True):
    features = root / "features.csv"
    fields = ["dataset", "recordingId", "event_index", "frame_index", "label", "label_source", "input_protocol",
              *SimpleRiskModel.REQUIRED_FEATURES]
    with features.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for recording in range(6):
            for frame, label in enumerate((0, 1) if both_classes else (0, 0)):
                writer.writerow({**{key: 0. for key in SimpleRiskModel.REQUIRED_FEATURES},
                                 "physical_risk_index": 0.1 + 0.8 * label,
                                 "dataset": "ind", "recordingId": recording, "event_index": recording,
                                 "frame_index": frame, "label": label, "label_source": "frame_annotations",
                                 "input_protocol": RISK_INPUT_PROTOCOL})
    labels = root / "labels.csv"
    labels.write_text("unit-test synthetic annotation fixture only\n")
    annotation = root / "annotation.json"
    _write(annotation, {"dataset": "ind", "summary_sha256": "a" * 64,
                        "frame_labels_sha256": artifact_sha256(labels), "bundle_sha256": "b" * 64,
                        "provenance": {"source": "independent_human_adjudication", "blinded_to_predictions": True,
                                       "annotators": ["unit_fixture_1", "unit_fixture_2"],
                                       "adjudicator": "unit_fixture_3", "review_sha256": ["c" * 64, "d" * 64],
                                       "adjudication_sha256": "e" * 64}})
    manifest = root / "features.manifest.json"
    _write(manifest, {"schema_version": "supervised_feature_manifest_v1", "dataset": "ind",
                      "input_protocol": RISK_INPUT_PROTOCOL, "label_source": "frame_annotations",
                      "feature_csv_sha256": artifact_sha256(features), "labels_csv": str(labels),
                      "labels_sha256": artifact_sha256(labels), "annotation_manifest": str(annotation),
                      "annotation_manifest_sha256": artifact_sha256(annotation), "summary_sha256": "a" * 64})
    return features, manifest, labels, annotation


class FormalBaselineTests(unittest.TestCase):
    def test_formal_grouped_training_preserves_provenance_and_disjoint_routes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            features, manifest, _, _ = fixture(root)
            output = train_grouped(features, root / "model", dataset="ind", folds=3, epochs=3,
                                   formal=True, feature_manifest=manifest)
            model = SimpleRiskModel.load(output)
            proof = model.validate_formal_supervision()
            self.assertEqual(artifact_sha256(features), proof["feature_csv_sha256"])
            for recording, fold in model.routes.items():
                heldout = model.models[fold]
                self.assertNotIn(recording, heldout.training_recording_ids | heldout.validation_recording_ids)
            index = json.loads(output.read_text())
            self.assertEqual(3, len(index["fold_class_counts"]))

    def test_changed_feature_or_label_sources_fail_before_output_creation(self):
        for changed in ("features", "labels", "annotation"):
            with self.subTest(changed=changed), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                features, manifest, labels, annotation = fixture(root)
                target = {"features": features, "labels": labels, "annotation": annotation}[changed]
                target.write_text(target.read_text() + " ")
                with self.assertRaises(ValueError):
                    train_grouped(features, root / "model", dataset="ind", folds=3, epochs=3,
                                  formal=True, feature_manifest=manifest)
                self.assertFalse((root / "model").exists())

    def test_missing_class_fails_before_any_partial_fold_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            features, _, _, _ = fixture(root, both_classes=False)
            with self.assertRaisesRegex(ValueError, "before training"):
                train_grouped(features, root / "model", dataset="ind", folds=3, epochs=3)
            self.assertFalse((root / "model").exists())

    def test_diagnostic_training_cannot_be_promoted_by_label_source_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            features, _, _, _ = fixture(root)
            output = train_grouped(features, root / "model", dataset="ind", folds=3, epochs=3)
            with self.assertRaisesRegex(ValueError, "annotation provenance"):
                SimpleRiskModel.load(output).validate_formal_supervision()

    def test_independence_is_required_even_when_hash_chain_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            features, manifest, _, annotation = fixture(root)
            payload = json.loads(annotation.read_text())
            payload["provenance"]["adjudicator"] = payload["provenance"]["annotators"][0]
            _write(annotation, payload)
            data = json.loads(manifest.read_text())
            data["annotation_manifest_sha256"] = artifact_sha256(annotation)
            _write(manifest, data)
            with self.assertRaisesRegex(ValueError, "distinct adjudication"):
                verify_feature_source(features, manifest, dataset="ind")

    def test_whitespace_aliases_and_nonstring_adjudicators_are_not_distinct_reviewers(self):
        for changes in ({"annotators": ["reviewer", " REVIEWER "]},
                        {"adjudicator": " UNIT_FIXTURE_1 "}, {"adjudicator": 123}):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                features, manifest, _, annotation = fixture(root)
                payload = json.loads(annotation.read_text())
                payload["provenance"].update(changes)
                _write(annotation, payload)
                data = json.loads(manifest.read_text())
                data["annotation_manifest_sha256"] = artifact_sha256(annotation)
                _write(manifest, data)
                with self.assertRaisesRegex(ValueError, "distinct adjudication"):
                    verify_feature_source(features, manifest, dataset="ind")


if __name__ == "__main__":
    unittest.main()
