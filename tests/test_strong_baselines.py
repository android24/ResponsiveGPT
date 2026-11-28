import csv
import json
import tempfile
import unittest
from dataclasses import replace
from contextlib import redirect_stdout
import io
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from responsivegpt.application.baselines import (
    BaselineController,
    SimpleRiskModel,
    baseline_protocol,
    canonical_recording_ids,
    recording_id_from_metadata,
    artifact_sha256,
    model_artifact_sha256,
)
from responsivegpt.application.trigger_manager import TriggerManager
from responsivegpt.application.case_memory import CausalCaseMemory, build_case_memory_record, case_memory_hint_text
from responsivegpt.application.dilu_baseline import DiLuBaselineService
from responsivegpt.application.dilu_memory import DiLuMemory
from responsivegpt.application.dilu_protocol import UPSTREAM_COMMIT
from responsivegpt.application.service import ResponsiveGPTService
from responsivegpt.infrastructure.null_modules import NullProfileLearner, NullTriggerManager, NullRetriever
from responsivegpt.domain.models import SceneState
from responsivegpt.experiments.config_loader import load_config
from responsivegpt.experiments.experiment_matrix import expand_jobs
from responsivegpt.experiments.train_simple_risk_model import train
from responsivegpt.experiments.train_grouped_risk_model import train_grouped
from responsivegpt.application.online_inputs import RISK_INPUT_PROTOCOL
from responsivegpt.experiments.statistical_tests import _paired_observation_rows
from responsivegpt.experiments.experiment_fingerprint import _file_sha256, build_job_fingerprint
from responsivegpt.experiments.experiment_content_audit import audit_config
from responsivegpt.evaluation.run_logger import RunLogger
from responsivegpt.infrastructure.profile_repo import JsonProfileRepository
from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel
from responsivegpt.interface.runner_core import run_interaction_experiment
from responsivegpt.experiments.prepare_baseline_features import prepare
from responsivegpt.evaluation.safety_metrics import compute_frame_safety_metrics, thresholds_for_dataset


class _RiskFrame:
    physical_risk_index = 0.2
    unsafe_ttc = False
    unsafe_drac = False
    unsafe_dcpa = False
    unsafe_future_distance = False


def _scene():
    return SceneState(
        scene_type="inD",
        ego_speed_mps=8.0,
        headway_m=12.0,
        lane_change=False,
        dist_to_intersection_m=15.0,
        traffic_light="unknown",
        vrus_present=False,
        rel_speed_mps=1.0,
        traffic_observation={
            "ego": {"id": "ego", "x": 0.0, "y": 0.0, "vx": 8.0, "vy": 0.0},
            "vehicles": [{"id": "other", "x": 12.0, "y": 0.0, "vx": 7.0, "vy": 0.0}],
            "available_actions": [1, 3, 4],
        },
    )


def _memory():
    payload = {
        "schema_version": "dilu_memory_v1", "upstream_commit": UPSTREAM_COMMIT,
        "embedding": {"provider": "openai", "model": "test-embedding", "metric": "squared_l2", "dimension": 2},
        "entries": [{"id": "seed", "scenario_description": "Synthetic training scene",
                     "human_question": "Synthetic training question", "llm_response": "Training answer #### 1",
                     "action": 1, "embedding": [1.0, 0.0],
                     "provenance": {"dataset": "synthetic", "recording_id": "train", "split": "train"}}],
    }
    return DiLuMemory(payload, SimpleNamespace(embed=lambda text: [1.0, 0.0]))


class StrongBaselineTests(unittest.TestCase):
    def test_non_llm_protocol_disables_responsivegpt_components(self):
        for variant in ("rule_only", "trigger_only", "rule_case_memory"):
            protocol = baseline_protocol(variant)
            self.assertEqual("none", protocol["llm_policy"])
            self.assertEqual(0, protocol["use_retriever"])
            self.assertEqual(0, protocol["use_planning_thread"])
            self.assertEqual(0, protocol["use_profile_learner"])
        self.assertEqual(0, baseline_protocol("dilu_style_memory")["use_case_memory"])
        self.assertEqual(0, baseline_protocol("rule_only")["use_case_memory"])
        self.assertEqual("stride", baseline_protocol("dilu_style_memory")["llm_policy"])

    def test_strong_baseline_matrix_uses_executed_component_labels(self):
        config = load_config(
            "src/responsivegpt/experiments/configs/paper_strong_baselines_v1.json"
        )
        jobs = expand_jobs(config)
        self.assertEqual(45, len(jobs))
        full = next(job for job in jobs if job.baseline_variant == "responsivegpt_full")
        self.assertEqual(1, full.extra_args["planning_peek"])
        memory = next(job for job in jobs if job.baseline_variant == "dilu_style_memory")
        self.assertEqual("baseline_stride", memory.llm_policy_variant)
        rule_job = next(job for job in jobs if job.baseline_variant == "rule_only")
        self.assertEqual("baseline_no_rag", rule_job.rag_variant)
        self.assertEqual("baseline_planning_off", rule_job.planning_variant)
        self.assertEqual("baseline_no_llm", rule_job.llm_policy_variant)
        self.assertEqual("none", rule_job.llm_policy)
        self.assertEqual(0, rule_job.use_retriever)
        self.assertEqual(0, rule_job.use_planning_thread)

    def test_rule_case_memory_uses_only_risk_phase_action(self):
        controller = BaselineController("rule_case_memory")
        risk = _RiskFrame()
        risk.physical_risk_index = 0.5
        outcome = controller.decide(
            scene=_scene(),
            frame_safety=risk,
            profile={},
            recent_decisions=[],
            case_memory_result={
                "best_similarity": 0.88,
                "leakage_guard": "only_prior_events_no_ground_truth_labels",
                "matches": [{
                    "source_event_index": 3,
                    "max_physical_risk_index": 0.85,
                    "dominant_action": "减速并让行",
                    "risk_action": "减速并让行",
                }],
            },
        )
        self.assertEqual("rule_case_memory", outcome.source)
        self.assertTrue(outcome.decision["is_potential_violation"])
        self.assertEqual("high", outcome.decision["risk_level"])
        self.assertIn("source_event=3", outcome.decision["reason"])

    def test_simple_risk_model_requires_disclosed_training_split(self):
        with tempfile.TemporaryDirectory() as tmp:
            train_path = Path(tmp) / "train.csv"
            fields = list(SimpleRiskModel.REQUIRED_FEATURES) + [
                "dataset_risk_label",
                "recordingId",
                "input_protocol",
            ]
            rows = []
            for index, label in enumerate((0, 0, 1, 1)):
                row = {name: 0.0 for name in SimpleRiskModel.REQUIRED_FEATURES}
                row["physical_risk_index"] = 0.1 if label == 0 else 0.9
                row["unsafe_ttc"] = label
                row["dataset_risk_label"] = label
                row["recordingId"] = f"recording_{index}"
                row["input_protocol"] = RISK_INPUT_PROTOCOL
                rows.append(row)
            with train_path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)

            payload = train(
                train_path,
                label_column="dataset_risk_label",
                recording_column="recordingId",
                split_id="recording_disjoint_test_v1",
                epochs=50,
                learning_rate=0.1,
                l2=0.001,
                dataset="ind",
            )
            model_path = Path(tmp) / "model.json"
            model_path.write_text(json.dumps(payload), encoding="utf-8")
            model = SimpleRiskModel.load(str(model_path))
            self.assertEqual(
                "recording_disjoint_test_v1",
                model.training_metadata["split_id"],
            )
            self.assertEqual(
                4,
                len(model.training_recording_ids),
            )
            self.assertTrue(
                model.training_metadata["training_recording_ids_sha256"]
            )
            validation = model.validate_evaluation_recordings(
                ["held_out_recording"], dataset="ind"
            )
            self.assertEqual(0, validation["overlap_count"])
            with self.assertRaisesRegex(ValueError, "must all identify"):
                model.validate_evaluation_recordings(
                    ["held_out_recording", None], dataset="ind"
                )
            with self.assertRaisesRegex(ValueError, "recording overlap"):
                model.validate_evaluation_recordings(["recording_0"], dataset="ind")

    def test_trigger_persistence_releases_after_risk_disappears(self):
        controller = BaselineController("trigger_only", trigger_manager=TriggerManager())
        history = []
        for index in range(21):
            risk = _RiskFrame()
            if index == 0:
                risk.physical_risk_index = 0.9
                risk.unsafe_ttc = True
            result = controller.decide(scene=_scene(), frame_safety=risk, profile={}, recent_decisions=history[-10:])
            history.append(result.decision)
            self.assertTrue(all(t.source != "llm" for t in result.triggers))
        self.assertTrue(history[0]["is_potential_violation"])
        self.assertTrue(all(not item["is_potential_violation"] for item in history[6:]))

    def test_canonical_recording_identity_preserves_zero(self):
        self.assertEqual(["0", "1"], canonical_recording_ids(["01", 1, "1.0", 0, "00"]))
        self.assertEqual("0", recording_id_from_metadata({"recordingId": 0, "prefix": 99}))
        with self.assertRaises(ValueError):
            canonical_recording_ids(["nan"])

    @staticmethod
    def _feature_csv(path, recordings):
        fields = list(SimpleRiskModel.REQUIRED_FEATURES) + ["label", "recordingId", "input_protocol"]
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for recording in recordings:
                for label in (0, 1):
                    row = {name: 0 for name in SimpleRiskModel.REQUIRED_FEATURES}
                    row.update(physical_risk_index=0.1 + 0.8 * label, unsafe_ttc=label, label=label, recordingId=recording)
                    row["input_protocol"] = RISK_INPUT_PROTOCOL
                    writer.writerow(row)

    def test_model_checks_dataset_validation_overlap_and_nonfinite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._feature_csv(root / "train.csv", ["01", "2"])
            self._feature_csv(root / "val.csv", ["03"])
            payload = train(root / "train.csv", dataset="highd", validation_csv=root / "val.csv",
                            label_column="label", recording_column="recordingId", split_id="test",
                            epochs=10, learning_rate=0.1, l2=0.001)
            model = SimpleRiskModel(payload, str(root / "model.json"))
            for recording in (1, "1.0", "03"):
                with self.assertRaisesRegex(ValueError, "recording overlap"):
                    model.validate_evaluation_recordings([recording], dataset="highd")
            with self.assertRaisesRegex(ValueError, "dataset"):
                model.validate_evaluation_recordings([4], dataset="ind")
            risk = _RiskFrame()
            risk.physical_risk_index = float("nan")
            with self.assertRaisesRegex(ValueError, "Non-finite"):
                model.predict_probability(_scene(), risk)
            payload["weights"][0] = float("nan")
            with self.assertRaisesRegex(ValueError, "Non-finite"):
                SimpleRiskModel(payload, "unused")

    def test_grouped_models_route_without_train_or_validation_leakage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._feature_csv(root / "features.csv", range(6))
            path = train_grouped(root / "features.csv", root / "folds", dataset="ind", folds=3, epochs=5)
            model = SimpleRiskModel.load(str(path))
            for recording in range(6):
                model.select_recording(recording)
                self.assertNotIn(str(recording), model.active_model.training_recording_ids)
                self.assertNotIn(str(recording), model.active_model.validation_recording_ids)
                self.assertTrue(0 <= model.predict_probability(_scene(), _RiskFrame()) <= 1)
            first_hash = model_artifact_sha256(path)
            fold_path = path.parent / "fold_0.json"
            fold = json.loads(fold_path.read_text())
            fold["intercept"] += 0.1
            fold_path.write_text(json.dumps(fold))
            self.assertNotEqual(first_hash, model_artifact_sha256(path))
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                SimpleRiskModel.load(str(path))

    def test_hash_cache_invalidates_in_place_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "model.json"
            path.write_text("123")
            first = _file_sha256(path)
            path.write_text("456")
            self.assertNotEqual(first, _file_sha256(path))

    def test_matrix_fingerprint_includes_model_content_not_just_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "model.json"
            path.write_text('{"weights": [1]}')
            job = {"dataset": "ind", "summary_csv": str(Path(tmp) / "missing.csv"),
                   "baseline_variant": "simple_risk_model", "extra_args": {"baseline_model_path": str(path)}}
            first = build_job_fingerprint(job)
            path.write_text('{"weights": [2]}')
            second = build_job_fingerprint(job)
            self.assertNotEqual(first["fingerprint"], second["fingerprint"])
            self.assertNotEqual(first["components"]["baseline_model_sha256"], second["components"]["baseline_model_sha256"])

    def test_profile_copies_do_not_create_independent_recordings(self):
        def inference(profiles):
            rows = []
            for profile in profiles:
                for recording, value in (("r1", 0.1), ("r2", 0.9)):
                    for method, score in (("rule", 0.5), ("full", value)):
                        rows.append(dict(dataset="ind", profile=profile, recording_cluster=recording,
                                         event_index=recording, method=method, metric="metric", value=score, design_weight=1))
            return _paired_observation_rows(rows, variant_field="method", baseline_variant="rule",
                                            treatment_variant="full", metric="metric", lower_is_better=True,
                                            cell_fields=("dataset", "profile"), estimator="test", rounds=200)
        one = inference(["balanced"])
        three = inference(["aggressive", "balanced", "conservative"])
        self.assertEqual(2, three["num_clusters"])
        self.assertAlmostEqual(one["bootstrap_ci_low"], three["bootstrap_ci_low"])
        self.assertAlmostEqual(one["bootstrap_ci_high"], three["bootstrap_ci_high"])

    def test_memory_counts_consumption_separately_and_excludes_recording(self):
        memory = CausalCaseMemory(enabled=True, min_similarity=0, exclude_same_recording=True)
        memory.records = [{"event_index": 0, "memory_order": 1, "dataset": "ind", "recording_id": "0"}]
        self.assertFalse(memory.retrieve({"dataset": "ind", "recording_id": "0"}, 2)["hit"])
        self.assertTrue(memory.retrieve({"dataset": "ind", "recording_id": "1"}, 2)["hit"])
        self.assertEqual(0, memory.used_frames)
        memory.record_usage(prompt_injected=True, accepted=True)
        restored = CausalCaseMemory()
        restored.import_counters(memory.export_counters())
        self.assertEqual(memory.export_counters(), restored.export_counters())

    def test_risk_action_is_not_padded_window_majority(self):
        high = _RiskFrame()
        high.physical_risk_index = 0.9
        record = build_case_memory_record(event_index=0, dataset="ind", metadata={"recordingId": 0},
                                         profile_name="balanced", frame_safety_metrics=[_RiskFrame(), _RiskFrame(), high],
                                         decisions=[{"recommended_action": x} for x in ("maintain", "maintain", "slow down")],
                                         planning_records=[], risk_phase_counts={"conflict": 1, "safe": 2})
        self.assertEqual("maintain", record["dominant_action"])
        self.assertEqual("slow down", record["risk_action"])

    def test_dilu_actions_use_fewshot_messages_without_risk_labels(self):
        llm = Mock()
        repo = SimpleNamespace(load=lambda: {"risk_sensitivity": 0.5})
        service = DiLuBaselineService(llm=llm, repo=repo, memory=_memory(), few_shot_num=1)
        llm.complete_messages.return_value = "Keep distance. Response to user:#### 4"
        result = service.step(scene=replace(_scene(), frame_index=0), frame_safety=_RiskFrame(),
                              planning_metadata={"case_memory": {"matches": [{"source_event_index": 7}]}},
                              feedback="SECRET_FEEDBACK", evidence_pack={"SECRET_LABEL": True})
        self.assertEqual(4, result.decision["action_id"])
        self.assertIsNone(result.decision["is_potential_violation"])
        messages = llm.complete_messages.call_args.args[0]
        self.assertEqual(["system", "user", "assistant", "user"], [m["role"] for m in messages])
        self.assertNotIn("SECRET", json.dumps(messages))
        self.assertNotIn("risk_sensitivity", json.dumps(messages))
        reflection = service.agent.finish_episode([], outcome="collision", closed_loop=False)
        self.assertEqual("unavailable_no_closed_loop_outcome", reflection["status"])
        self.assertEqual(1, llm.complete_messages.call_count)
        llm.complete_json.assert_not_called()

    def test_dilu_rejects_implicit_cold_start_and_unavailable_actions(self):
        llm = Mock()
        with self.assertRaisesRegex(ValueError, "frozen seed memory"):
            DiLuBaselineService(llm=llm, repo=SimpleNamespace(load=lambda: {}))
        service = DiLuBaselineService(llm=llm, repo=SimpleNamespace(load=lambda: {}), few_shot_num=0)
        llm.complete_messages.return_value = "#### 0"
        with self.assertRaisesRegex(ValueError, "unavailable action"):
            service.step(scene=replace(_scene(), frame_index=0), frame_safety=_RiskFrame())
        self.assertEqual(2, llm.complete_messages.call_count)

    def test_matrix_audit_fails_closed_when_models_are_absent(self):
        with patch("responsivegpt.application.baselines.SimpleRiskModel.load", side_effect=FileNotFoundError("missing model")):
            result = audit_config(Path("src/responsivegpt/experiments/configs/paper_strong_baselines_v1.json"))
        self.assertEqual("fail", result["status"])
        self.assertIn("supervised artifact not ready", result["issues"])

    def test_feature_extraction_requires_frame_labels_or_explicit_proxy(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "episode labels must not be broadcast"):
                prepare(dataset="ind", summary_csv="unused", sequence_root="unused", output_csv=str(Path(tmp) / "features.csv"))

    def test_feature_pipeline_uses_runner_features_and_frame_annotations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary = root / "summary.csv"
            summary.write_text("recordingId\n0\n")
            clip = root / "clip.csv"
            clip.write_text("synthetic clip fixture")
            annotations = root / "labels.csv"
            annotations.write_text("event_index,recordingId,frame_index,label\n0,00,1,0\n")
            scenes = [replace(_scene(), frame_index=1), replace(_scene(), frame_index=2)]
            adapter = SimpleNamespace(iter_rows=lambda: iter([{"recordingId": 0}]), row_metadata=lambda row: row)
            sequence = SimpleNamespace(iter_scenes=lambda: iter(scenes))
            output = root / "features.csv"
            with patch("responsivegpt.experiments.prepare_baseline_features.build_event_adapter", return_value=adapter), \
                 patch("responsivegpt.experiments.prepare_baseline_features.build_sequence_adapter", return_value=(sequence, str(clip), None)):
                manifest = prepare(dataset="ind", summary_csv=str(summary), sequence_root=tmp,
                                   output_csv=str(output), labels_csv=str(annotations))
            with output.open(newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(1, len(rows))
            self.assertEqual("0", rows[0]["recordingId"])
            expected = SimpleRiskModel.extract_features(scenes[0], compute_frame_safety_metrics(scenes[0], thresholds_for_dataset("ind")))
            for name, value in expected.items():
                self.assertEqual(value, float(rows[0][name]))
            self.assertEqual(1, manifest["unlabelled_frames"])
            self.assertEqual(artifact_sha256(output), manifest["feature_csv_sha256"])

    def test_dilu_runner_frozen_memory_cadence_metrics_and_resume(self):
        class EventAdapter:
            def iter_rows(self):
                return iter([{"minTTC": "1.0", "recordingId": 0}, {"minTTC": "1.0", "recordingId": 1}])

            def row_metadata(self, row):
                return {"recordingId": row["recordingId"], "eventType": "interaction"}

        class SequenceAdapter:
            def iter_scenes(self):
                return iter([replace(_scene(), scene_type="highD", frame_index=index) for index in range(2)])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            logger = RunLogger(run_dir=str(root))
            template = root / "profile.json"
            template.write_text(json.dumps({"driver_type": "balanced", "global": {"risk_sensitivity": 0.5}}))
            repo = JsonProfileRepository(str(template), str(root / "runtime.json"))
            llm = JiekouChatModel(api_key="test", base_url="http://localhost", cache_enabled=False)
            prompts = []

            def respond(**kwargs):
                prompts.append(kwargs["messages"])
                return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=6, completion_tokens=4, total_tokens=10),
                                       choices=[SimpleNamespace(message=SimpleNamespace(content="Current decision. #### 1"))])

            llm.client.chat.completions.create = Mock(side_effect=respond)
            service = DiLuBaselineService(llm=llm, repo=repo, memory=_memory(), few_shot_num=1,
                                          decision_interval_frames=2)
            (root / "events.csv").write_text("recordingId,minTTC\n0,1.0\n1,1.0\n")
            args = SimpleNamespace(dataset="highd", mode="episode", summary_csv=str(root / "events.csv"),
                                   profile_name="balanced", use_trigger=0, use_profile_learner=0, use_retriever=0,
                                   history_window=10, use_planning_thread=0, inspect_only=False, dry_run=False,
                                   limit=0, feedback="", ttc_threshold=3.0, distance_threshold=2.0,
                                   drac_threshold=8.0, planning_time_horizon_s=3, planning_max_history=8,
                                   baseline_variant="dilu_style_memory", llm_stride=1, rag_mode="none",
                                   use_case_memory=1, case_memory_min_similarity=0.1,
                                   use_budget_governor=0, llm_policy="stride", disable_rag_cache=True)
            ctx = dict(logger=logger, service=service,
                       effective_driver_type="balanced", template_profile_path=str(template),
                       baseline_variant="dilu_style_memory")
            with patch("responsivegpt.interface.runner_core.build_event_adapter", return_value=EventAdapter()), \
                 patch("responsivegpt.interface.runner_core.build_sequence_adapter", return_value=(SequenceAdapter(), "synthetic", None)), \
                 patch("responsivegpt.interface.runner_core.TriggerPlotter"), redirect_stdout(io.StringIO()):
                summary = run_interaction_experiment(args, ctx)
                resumed = run_interaction_experiment(args, ctx)
            self.assertEqual(2, llm.client.chat.completions.create.call_count)
            self.assertEqual(0, summary.get("reflection_calls", 0))
            self.assertEqual(0, summary["token_time_efficiency"]["reflection_total_tokens"])
            self.assertEqual(20, summary["token_time_efficiency"]["all_context_total_tokens"])
            self.assertEqual(0, summary["phase_costs"]["evaluation"]["rag_calls"])
            self.assertEqual(0, summary["case_memory"]["records"])
            self.assertEqual(2, summary["dilu"]["retrieved_examples"])
            self.assertEqual(summary["case_memory"], resumed["case_memory"])
            self.assertEqual(summary["dilu"], resumed["dilu"])
            self.assertTrue(summary["classification_skipped"])
            self.assertIsNone(summary["f1"])
            self.assertIsNone(summary["global_behavior"]["avg_decision_flip_rate"])
            decisions = [json.loads(line) for line in (root / "decisions.jsonl").read_text().splitlines()]
            self.assertEqual(4, len(decisions))
            self.assertTrue(all(not item["decision"]["_planning_hint_used"] for item in decisions))
            self.assertTrue(all(not item["decision"]["_case_memory_prompt_used"] for item in decisions))
            episodes = [json.loads(line) for line in (root / "episode_summary.jsonl").read_text().splitlines()]
            self.assertTrue(all(item["case_memory_record"] is None for item in episodes))
            self.assertTrue(all(item["episode_llm_violation"] is None for item in episodes))
            self.assertNotIn("dataset_risk_label", json.dumps(prompts))
            service.decision_interval_frames += 1
            with self.assertRaisesRegex(ValueError, "changed since checkpoint"):
                run_interaction_experiment(args, ctx)

    def test_dilu_failure_preserves_spent_budget_without_fallback_predictions(self):
        class EventAdapter:
            def iter_rows(self):
                return iter([{"recordingId": 2, "minTTC": "1.0"}])

            def row_metadata(self, row):
                return {"recordingId": 2}

        class SequenceAdapter:
            def iter_scenes(self):
                return iter([replace(_scene(), frame_index=0)])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            logger = RunLogger(run_dir=str(root))
            template = root / "template.json"
            template.write_text(json.dumps({"global": {"risk_sensitivity": 0.5}}))
            repo = JsonProfileRepository(str(template), str(root / "runtime.json"))
            llm = JiekouChatModel(api_key="test", base_url="http://localhost", cache_enabled=False)
            llm.client.chat.completions.create = Mock(return_value=SimpleNamespace(
                usage=SimpleNamespace(prompt_tokens=6, completion_tokens=4, total_tokens=10),
                choices=[SimpleNamespace(message=SimpleNamespace(content="#### 9"))],
            ))
            service = DiLuBaselineService(llm=llm, repo=repo, memory=_memory(), few_shot_num=1)
            args = SimpleNamespace(dataset="highd", mode="episode", summary_csv=str(root / "events.csv"),
                                   profile_name="balanced", use_trigger=0, use_profile_learner=0, use_retriever=0,
                                   history_window=10, use_planning_thread=0, inspect_only=False, dry_run=False,
                                   limit=0, feedback="", ttc_threshold=3.0, distance_threshold=2.0, drac_threshold=8.0,
                                   baseline_variant="dilu_style_memory", llm_policy="stride", use_case_memory=0,
                                   rag_mode="none", use_budget_governor=0, disable_rag_cache=True)
            ctx = dict(logger=logger, service=service,
                       effective_driver_type="balanced", template_profile_path=str(template),
                       baseline_variant="dilu_style_memory")
            with patch("responsivegpt.interface.runner_core.build_event_adapter", return_value=EventAdapter()), \
                 patch("responsivegpt.interface.runner_core.build_sequence_adapter", return_value=(SequenceAdapter(), "synthetic", None)), \
                 redirect_stdout(io.StringIO()), self.assertRaisesRegex(RuntimeError, "no physics substitution"):
                run_interaction_experiment(args, ctx)
            checkpoint = json.loads((root / "episode_checkpoint.json").read_text())
            self.assertEqual([], checkpoint["completed_event_indices"])
            self.assertEqual(0, checkpoint["summary"]["total_frames"])
            self.assertEqual(20, checkpoint["llm_usage_state"]["usage"]["reactive"]["total_tokens"])
            self.assertEqual(2, checkpoint["llm_usage_state"]["usage"]["reactive"]["attempts"])

    def test_full_service_separates_memory_from_planning_and_checks_memory_ids(self):
        llm = Mock()
        llm.complete_json.return_value = dict(confidence=0.8,is_potential_violation=False, risk_level="low",
                                             recommended_action="maintain", used_memory_ids=["1", "999"])
        repo = Mock()
        repo.load.return_value = {"global": {"risk_sensitivity": 0.5}}
        service = ResponsiveGPTService(NullRetriever(), llm, repo, NullTriggerManager(), NullProfileLearner())
        hint = case_memory_hint_text({"hit": True, "matches": [{"source_event_index": 1, "dominant_action": "maintain"}]})
        result = service.step(scene=_scene(), frame_safety=_RiskFrame(), driver_type="balanced", feedback="",
                              planning_metadata={"case_memory_hint": hint})
        prompt = llm.complete_json.call_args.args[1]
        self.assertIn("[Causal Prior-Episode Memory]", prompt)
        self.assertNotIn("[Planning Thread Insight]", prompt)
        self.assertEqual(["1"], result.decision["_used_memory_ids"])
        self.assertEqual(["999"], result.decision["_invalid_memory_ids"])
        service.step(scene=_scene(), frame_safety=_RiskFrame(), driver_type="balanced", feedback="",
                     planning_hint="increase headway", planning_metadata={"planning_age_frames": 0})
        self.assertNotIn("[Planning Thread Insight]", llm.complete_json.call_args.args[1])

    def test_memory_hint_never_truncates_json_or_claims_invisible_ids(self):
        result = {"hit": True, "matches": [{"source_event_index": 1}, {"source_event_index": 2, "reflection": "x" * 1000}]}
        hint = case_memory_hint_text(result, max_chars=200)
        self.assertEqual([{"source_event_index": 1}], json.loads(hint)["causal_case_memory"]["matches"])
        self.assertEqual(2, len(result["matches"]))
        self.assertEqual("", case_memory_hint_text(result, max_chars=1))


if __name__ == "__main__":
    unittest.main()
