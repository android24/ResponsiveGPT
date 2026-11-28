"""Blinded packet and human-review handoff fixtures; no real labels are fabricated."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from responsivegpt.experiments.prepare_action_review_ui import prepare_review_ui, import_review_ui, _sha
from responsivegpt.experiments.prepare_action_annotations import finalize_annotations
from responsivegpt.experiments.import_dilu_seed import write_artifact
from tests.test_action_workflow import fixture


class ActionReviewUiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        _, _, _, _, self.bundle_dir, self.bundle = fixture(self.root, profiles=("balanced", "aggressive"))
        self.ui = self.root / "ui"
        self.manifest = prepare_review_ui(self.bundle_dir / "tasks.json", self.ui)

    def review(self, *, complete=False):
        return {"schema_version": "action_calibration_review_v1", "annotator": "synthetic_ui_test_reviewer",
                "bundle_sha256": self.bundle["bundle_sha256"], "packet_sha256": self.manifest["packet_sha256"],
                "blinded_to_predictions": True, "rubric_id": "unapproved-calibration",
                "tasks": [{"task_id": task["task_id"], "acceptable_actions": [1] if complete else None,
                           "risk_label": 0 if complete else None,
                           "rationale": "Synthetic test fixture" if complete else ""} for task in self.bundle["tasks"]]}

    def import_value(self, value):
        path = self.root / "review.json"
        write_artifact(path, value)
        return import_review_ui(path, self.ui, self.root / "accepted.json")

    def test_packet_preserves_all_tasks_and_only_current_observation_fields(self):
        packet = json.loads((self.ui / "tasks.review.json").read_bytes())
        self.assertEqual(len(self.bundle["tasks"]), len(packet["tasks"]))
        self.assertEqual([t["task_id"] for t in self.bundle["tasks"]], [t["task_id"] for t in packet["tasks"]])
        for task in packet["tasks"]:
            self.assertEqual({"task_id", "dataset", "profile", "recording_id", "event_index", "frame_index", "observation"}, set(task))
        self.assertFalse(self.manifest["labels_prefilled"])
        self.assertFalse(self.manifest["tasks_sampled_or_dropped"])
        self.assertEqual("draft_calibration_only", self.manifest["rubric_status"])
        self.assertNotIn("__REVIEW_CONFIG__", (self.ui / "review.html").read_text())

    def test_blank_review_stays_pending_and_keeps_uncertainty_separate(self):
        value = self.review()
        value["drafts"] = {value["tasks"][0]["task_id"]: {"unratable": True, "risk_label": None, "rationale": "Missing context"}}
        imported = self.import_value(value)
        self.assertEqual(0, imported["completed_tasks"])
        self.assertTrue(all(t["risk_label"] is None for t in imported["tasks"]))
        self.assertEqual(value["drafts"], imported["drafts"])
        self.assertFalse(imported["formal_labels_released"])

    def test_real_zero_is_preserved_not_treated_as_missing(self):
        imported = self.import_value(self.review(complete=True))
        self.assertEqual(len(self.bundle["tasks"]), imported["completed_tasks"])
        self.assertTrue(all(t["risk_label"] == 0 for t in imported["tasks"]))

    def test_wrong_identity_missing_task_and_duplicate_are_rejected(self):
        for mutation in ("hash", "missing", "duplicate", "not_blind", "formal_relabel"):
            with self.subTest(mutation=mutation):
                value = self.review()
                if mutation == "hash": value["packet_sha256"] = "changed"
                if mutation == "missing": value["tasks"].pop()
                if mutation == "duplicate": value["tasks"][-1] = value["tasks"][0]
                if mutation == "not_blind": value["blinded_to_predictions"] = False
                if mutation == "formal_relabel": value["schema_version"] = "action_review_v1"
                path = self.root / (mutation + ".json")
                write_artifact(path, value)
                with self.assertRaises(ValueError):
                    import_review_ui(path, self.ui, self.root / (mutation + "_out.json"))

    def test_profile_conflicting_physical_risk_and_unavailable_actions_fail(self):
        value = self.review(complete=True)
        value["tasks"][1]["risk_label"] = 1
        with self.assertRaisesRegex(ValueError, "physical risk"):
            self.import_value(value)

    def test_changed_packet_is_rejected_before_output(self):
        path = self.ui / "tasks.review.json"
        path.write_text(path.read_text() + "\n")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.import_value(self.review())
        self.assertFalse((self.root / "accepted.json").exists())

    def test_formal_packet_requires_named_exact_human_rubric_approval(self):
        approval = self.root / "rubric_approval.json"
        rubric = self.root / "rubric.md"
        rubric.write_text("Synthetic unit-test rubric, not a real approved study protocol.\n")
        write_artifact(approval, {"schema_version": "action_rubric_approval_v1", "approved_for_annotation": True,
                       "reviewer": "synthetic_test_expert", "rubric_id": "synthetic-test-only", "rubric_sha256": _sha(rubric),
                       "risk_definition": "Synthetic fixture definition, not actual study guidance.",
                       "profile_preferences": {"balanced": "Synthetic preference", "aggressive": "Synthetic preference"},
                       "unratable_policy": "pending_not_negative"})
        target = self.root / "formal_ui"
        manifest = prepare_review_ui(self.bundle_dir / "tasks.json", target, rubric_path=rubric, rubric_manifest=approval)
        self.assertEqual("human_approved", manifest["rubric_status"])
        value = self.review()
        value.update(schema_version="action_review_v1", packet_sha256=manifest["packet_sha256"], rubric_id="synthetic-test-only")
        path = self.root / "formal_review.json"
        write_artifact(path, value)
        imported = import_review_ui(path, target, self.root / "formal_pending.json")
        self.assertEqual(0, imported["completed_tasks"])
        self.assertFalse(imported["formal_labels_released"])

    def test_calibration_cannot_be_finalized_as_formal_labels(self):
        path = self.root / "calibration.json"
        write_artifact(path, self.review(complete=True))
        with self.assertRaises(ValueError):
            finalize_annotations(self.bundle_dir / "tasks.json", [path, path], self.bundle_dir / "adjudication.json", self.root / "labels")
        self.assertFalse((self.root / "labels").exists())


if __name__ == "__main__":
    unittest.main()
