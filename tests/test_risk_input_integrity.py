from response_fixtures import planning_fixture
"""Synthetic offline tests, never publication labels or model calls."""

from copy import deepcopy
from dataclasses import asdict, replace
import csv
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_action_workflow as workflow
import test_strong_baselines as baseline_tests
from responsivegpt.application.baselines import BASELINE_PROTOCOL_VERSION, BaselineController, SimpleRiskModel
from responsivegpt.application.online_inputs import RISK_INPUT_PROTOCOL, current_risk_scene, replay_input_policy
from responsivegpt.application.planning_schema import validate_planning_output
from responsivegpt.application.trigger_manager import TriggerManager
from responsivegpt.evaluation.safety_metrics import compute_frame_safety_metrics, thresholds_for_dataset
from responsivegpt.experiments.aggregate_runs import _is_formal_performance_row
from responsivegpt.experiments.prepare_baseline_features import prepare
from responsivegpt.experiments.train_simple_risk_model import train
from responsivegpt.interface.experiment_builder import build_experiment_context
from responsivegpt.rag.rag_orchestrator import RAGOrchestrator


class RiskInputTests(unittest.TestCase):
    def test_unknown_values_are_not_retrospective_observations(self):
        scene = replace(baseline_tests._scene(), traffic_observation=None, event_type="FUTURE_CRASH",
                        lane_change=True, lane_change_direction="left", vrus_present=True, min_ttc_raw=.001)
        clean = current_risk_scene(scene)
        self.assertIsNone(clean.vrus_present)
        self.assertIsNone(clean.lane_change)
        self.assertIsNone(clean.event_type)
        self.assertEqual(scene.headway_m, clean.headway_m)
        self.assertEqual(clean, current_risk_scene(clean))
        thresholds = thresholds_for_dataset("ind")
        self.assertEqual(asdict(compute_frame_safety_metrics(scene, thresholds)),
                         asdict(compute_frame_safety_metrics(clean, thresholds)))

    def test_full_risk_runner_routes_only_current_inputs_and_rejects_old_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary, clip, adapter, sequence, _, _ = workflow.fixture(root)
            original = adapter.row_metadata
            adapter.row_metadata = lambda row: {**original(row), "eventType": "FUTURE_CRASH",
                                                "pair_type": "vehicle_pedestrian", "peak_frame": 99999}
            captured = []
            original_run = RAGOrchestrator.run

            def capture(instance, **kwargs):
                captured.append(deepcopy(kwargs))
                return original_run(instance, **kwargs)

            with patch("responsivegpt.interface.runner_core.PlanningService.plan",
                       return_value=validate_planning_output(planning_fixture())) as planning, \
                    patch.object(RAGOrchestrator, "run", capture):
                result = workflow.NativeRunWorkflowTests()._run(
                    root / "risk", "responsivegpt_full", summary, clip, adapter, sequence,
                    input_audit=True, risk_only=True)
            self.assertEqual(6, len(captured))
            self.assertTrue(result["input_policy"]["current_frame_input_eligible"])
            for call in planning.call_args_list:
                self.assertEqual("", call.kwargs["event_type"])
                self.assertEqual("", call.kwargs["pair_type"])
            for item in captured:
                self.assertEqual({"recordingId"}, set(item["metadata"]))
                self.assertIsNone(item["scene"].min_ttc_raw)
                self.assertIsNone(item["scene"].event_type)
            rows = [json.loads(line) for line in (root / "risk/decisions.jsonl").read_text().splitlines()]
            self.assertEqual(6, len(rows))
            self.assertTrue(all(r["metadata"]["eventType"] == "FUTURE_CRASH" for r in rows))
            self.assertTrue(all("_action_contract" not in r["decision"] for r in rows))
            episodes = [json.loads(line) for line in (root / "risk/episode_summary.jsonl").read_text().splitlines()]
            self.assertTrue(all(r["case_memory_record"]["event_type"] == "" for r in episodes))

    def test_baselines_and_features_ignore_event_annotations(self):
        scene = baseline_tests._scene()
        poisoned = replace(scene, lane_change=True, lane_change_direction="future_left",
                           event_type="FUTURE_CRASH", vrus_present=True, min_ttc_raw=.0001, duration_s=999)
        safety = baseline_tests._RiskFrame()
        self.assertEqual(SimpleRiskModel.extract_features(scene, safety), SimpleRiskModel.extract_features(poisoned, safety))
        for variant in ("rule_only", "trigger_only"):
            outputs = []
            for item in (scene, poisoned):
                controller = BaselineController(variant, trigger_manager=TriggerManager())
                outputs.append(controller.decide(scene=item, frame_safety=safety, profile={}, recent_decisions=[]))
            self.assertEqual(outputs[0], outputs[1])

    def test_feature_export_and_model_require_new_protocol(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary, clip, adapter, sequence, _, _ = workflow.fixture(root)
            labels = root / "labels.csv"
            labels.write_text("event_index,recordingId,frame_index,label\n0,0,0,0\n1,1,0,1\n")
            with patch("responsivegpt.experiments.prepare_baseline_features.build_event_adapter", return_value=adapter), \
                    patch("responsivegpt.experiments.prepare_baseline_features.build_sequence_adapter",
                          return_value=(sequence, str(clip), None)):
                manifest = prepare(dataset="ind", summary_csv=summary, sequence_root=root,
                                   output_csv=root / "features.csv", labels_csv=labels)
            self.assertEqual(RISK_INPUT_PROTOCOL, manifest["input_protocol"])
            kwargs = dict(dataset="ind", label_column="label", recording_column="recordingId", split_id="fixture",
                          epochs=2, learning_rate=.01, l2=.001)
            payload = train(root / "features.csv", **kwargs)
            model = SimpleRiskModel(payload, "fixture")
            self.assertEqual(RISK_INPUT_PROTOCOL, model.training_metadata["input_protocol"])
            old = deepcopy(payload)
            old["schema_version"] = "simple_risk_model_v2"
            with self.assertRaisesRegex(ValueError, "Regenerate isolated features"):
                SimpleRiskModel(old, "fixture")
            old = deepcopy(payload)
            old["training_metadata"].pop("input_protocol")
            with self.assertRaisesRegex(ValueError, "input protocol"):
                SimpleRiskModel(old, "fixture")
            with (root / "features.csv").open(newline="") as stream:
                rows = list(csv.DictReader(stream))
            for row in rows:
                row.pop("input_protocol")
            with (root / "old.csv").open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            with self.assertRaisesRegex(ValueError, "Feature input protocol"):
                train(root / "old.csv", **kwargs)
            with self.assertRaisesRegex(ValueError, "Feature input protocol"):
                train(root / "features.csv", validation_csv=root / "old.csv", **kwargs)

    def test_retrospective_modes_are_excluded_from_current_frame_primary_rows(self):
        for mode, selection, eligible in (("episode", "all", True), ("episode", "critical", False), ("batch", "all", False)):
            policy = replay_input_policy(SimpleNamespace(mode=mode, frame_selection=selection))
            self.assertEqual(eligible, policy["current_frame_input_eligible"])
            self.assertEqual(eligible, _is_formal_performance_row({"current_frame_input_eligible": eligible,
                                                                  "input_protocol": policy["protocol"]}))
        self.assertFalse(_is_formal_performance_row({}))
        self.assertFalse(_is_formal_performance_row({"current_frame_input_eligible": True}))

    def test_bounded_real_adapter_audit_refuses_overwrite_and_empty_selection(self):
        from responsivegpt.experiments.audit_risk_inputs import audit
        module = "responsivegpt.experiments.audit_risk_inputs"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary, clip, adapter, sequence, _, _ = workflow.fixture(root)
            config = root / "config.json"
            config.write_text("{}")
            job = SimpleNamespace(mode="episode", dataset="ind", limit=2, summary_csv=str(summary), sequence_root=tmp)
            with patch(module + ".load_config", return_value={}), \
                    patch(module + ".expand_jobs", return_value=[job]), \
                    patch(module + ".build_event_adapter", return_value=adapter), \
                    patch(module + ".build_sequence_adapter", return_value=(sequence, str(clip), None)):
                result = audit(config, root / "audit")
                self.assertTrue(result["passed"])
                self.assertEqual(6, result["reports"][0]["frames"])
                with self.assertRaises(FileExistsError):
                    audit(config, root / "audit")
            with patch(module + ".load_config", return_value={}), patch(module + ".expand_jobs", return_value=[]):
                with self.assertRaisesRegex(ValueError, "No configured jobs"):
                    audit(config, root / "empty")

    def test_builder_rejects_old_input_checkpoint_before_overwriting_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkpoint = {"baseline_protocol_version": BASELINE_PROTOCOL_VERSION}
            (root / "episode_checkpoint.json").write_text(json.dumps(checkpoint))
            config = root / "config.json"
            config.write_text('{"historical": true}')
            args = SimpleNamespace(baseline_variant="rule_only", mode="episode", resume_run_dir=tmp)
            with patch("responsivegpt.interface.experiment_builder.load_private_env", return_value={}):
                with self.assertRaisesRegex(ValueError, "input policy changed"):
                    build_experiment_context(args)
            self.assertEqual('{"historical": true}', config.read_text())


if __name__ == "__main__":
    unittest.main()
