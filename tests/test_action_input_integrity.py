from response_fixtures import planning_fixture
"""Offline causal-input and RAG attribution regression tests."""

from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import test_action_workflow as workflow
from test_strong_baselines import _scene, _RiskFrame
from responsivegpt.application.action_contract import (
    ACTION_INPUT_PROTOCOL, current_action_metadata, current_action_scene, observation_snapshot,
)
from responsivegpt.application.planning_schema import validate_planning_output
from responsivegpt.application.service import ResponsiveGPTService
from responsivegpt.domain.evidence import KnowledgeDoc
from responsivegpt.evaluation.run_logger import RunLogger
from responsivegpt.experiments.audit_action_inputs import audit_runs
from responsivegpt.infrastructure.hybrid_retriever import HybridRetriever
from responsivegpt.infrastructure.null_modules import NullRetriever, NullProfileLearner, NullTriggerManager
from responsivegpt.rag.rag_metrics import compute_rag_metrics
from responsivegpt.rag.rag_orchestrator import RAGOrchestrator


class CurrentInputTests(unittest.TestCase):
    def test_retrospective_changes_leave_online_input_and_hash_unchanged(self):
        scene = replace(_scene(), frame_index=1)
        poisoned = replace(scene, event_type="FUTURE_COLLISION", duration_s=99,
                           min_ttc_raw=0.0001, min_thw_raw=0.0002, min_dhw_raw=0.0003,
                           lane_change=True, lane_change_direction="future_left", vrus_present=True)
        clean = current_action_scene(scene)
        self.assertEqual(clean, current_action_scene(poisoned))
        self.assertIsNone(clean.lane_change)
        self.assertFalse(clean.vrus_present)
        self.assertEqual(observation_snapshot(scene), observation_snapshot(clean))
        metadata = {"recording_prefix": "01", "eventType": "FUTURE_COLLISION",
                    "pair_type": "vehicle_pedestrian", "peak_frame": 999, "scene_score": 100,
                    "minTTC": 0.0001, "clipPath": "FUTURE_COLLISION.csv"}
        self.assertEqual({"recordingId": "1"}, current_action_metadata(metadata))
        self.assertEqual({}, current_action_metadata({"eventType": "collision"}))
        self.assertEqual("FUTURE_COLLISION", metadata["eventType"])
        observation = deepcopy(scene.traffic_observation)
        observation["vehicles"][0]["class"] = "pedestrian"
        observation["event_summary"] = "should never enter the prompt"
        observed = current_action_scene(replace(scene, traffic_observation=observation, vrus_present=False))
        self.assertTrue(observed.vrus_present)
        self.assertNotIn("event_summary", observed.traffic_observation)

    def test_direct_service_prompt_is_invariant_and_retrospective_mode_is_explicit(self):
        repo = Mock()
        repo.load.return_value = {"global": {"risk_sensitivity": .5}}
        llm = Mock()
        llm.complete_json.side_effect = lambda *a: {"confidence": 0.8, 
            "is_potential_violation": False, "risk_level": "low",
            "recommended_action": "maintain", "action_id": 1,
        }
        service = ResponsiveGPTService(NullRetriever(), llm, repo, NullTriggerManager(), NullProfileLearner())
        scene = replace(_scene(), frame_index=1)
        poisoned = replace(scene, event_type="FUTURE_COLLISION", min_ttc_raw=.0001,
                           duration_s=91, lane_change=True, lane_change_direction="future_left")
        service.action_output = True
        for item in (scene, poisoned):
            service.step(item, "balanced", "", frame_safety=_RiskFrame())
        self.assertEqual(llm.complete_json.call_args_list[0], llm.complete_json.call_args_list[1])
        service.action_output = False
        service.step(poisoned, "balanced", "", frame_safety=_RiskFrame())
        self.assertNotIn("FUTURE_COLLISION", llm.complete_json.call_args.args[1])
        service.allow_retrospective_inputs = True
        service.step(poisoned, "balanced", "", frame_safety=_RiskFrame())
        self.assertIn("FUTURE_COLLISION", llm.complete_json.call_args.args[1])

    def test_runner_sanitizes_all_consumers_but_preserves_log_metadata(self):
        runner = "responsivegpt.interface.runner_core"
        planning_output = validate_planning_output(planning_fixture())
        from responsivegpt.application.case_memory import build_case_memory_query
        from responsivegpt.rag.rag_orchestrator import RAGOrchestrator

        seen_rag = []
        original_run = RAGOrchestrator.run

        def capture_rag(instance, **kwargs):
            seen_rag.append(deepcopy(kwargs))
            return original_run(instance, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary, clip, adapter, sequence, _, _ = workflow.fixture(root)
            original_metadata = adapter.row_metadata
            adapter.row_metadata = lambda row: {
                **original_metadata(row), "eventType": "FUTURE_COLLISION",
                "pair_type": "vehicle_pedestrian", "peak_frame": 999, "max_drac": 999,
            }
            with patch(runner + ".PlanningService.plan", return_value=planning_output) as planner, \
                    patch(runner + ".build_case_memory_query", wraps=build_case_memory_query) as query, \
                    patch.object(RAGOrchestrator, "_retrieve", return_value=[{
                        "chunk_id": "fixture", "doc_type": "law", "text": "Fixture evidence",
                    }]), \
                    patch.object(RAGOrchestrator, "run", capture_rag):
                workflow.NativeRunWorkflowTests()._run(root / "run", "responsivegpt_full", summary, clip,
                                                       adapter, sequence, input_audit=True)
            self.assertGreater(planner.call_count, 0)
            for call in planner.call_args_list:
                self.assertEqual("", call.kwargs["event_type"])
                self.assertEqual("", call.kwargs["pair_type"])
                self.assertNotIn("FUTURE_COLLISION", json.dumps(call.kwargs))
            self.assertEqual(6, len(seen_rag))
            for inputs in [*seen_rag, *(call.kwargs for call in query.call_args_list)]:
                self.assertEqual({"recordingId"}, set(inputs["metadata"]))
                self.assertIsNone(inputs["scene"].event_type)
                self.assertIsNone(inputs["scene"].lane_change)
            frames = [json.loads(line) for line in (root / "run" / "decisions.jsonl").read_text().splitlines()]
            for frame in frames:
                self.assertEqual("FUTURE_COLLISION", frame["metadata"]["eventType"])
                self.assertEqual(ACTION_INPUT_PROTOCOL, frame["action_input_protocol"])
                self.assertEqual("", frame["rag_query"]["event_type"])
                if frame["decision_source"] in {"llm", "llm_cache_hit"}:
                    snapshot = root / "run" / frame["evidence_pack_ref"]["path"]
                    self.assertTrue(snapshot.exists())
                    self.assertIn("Fixture evidence", snapshot.read_text())
                else:
                    self.assertNotIn("evidence_pack_ref", frame)
            episodes = [json.loads(line) for line in (root / "run" / "episode_summary.jsonl").read_text().splitlines()]
            for episode in episodes:
                record = episode["case_memory_record"]
                self.assertEqual("", record["event_type"])
                self.assertEqual("", record["pair_type"])
                self.assertIsNotNone(record["recording_id"])


class QueryAndAttributionTests(unittest.TestCase):
    def test_rag_query_reaches_actual_embedding_and_does_not_reuse_v1_cache(self):
        doc = KnowledgeDoc("fixture", "law", "Fixture", "Fixture evidence", scene_type="inD")
        kb = SimpleNamespace(docs=[doc], filter_docs=lambda **kw: [doc] if kw["kb_type"] == "law" else [])
        embedder = Mock()
        embedder.embed.return_value = [1., 0.]
        retriever = HybridRetriever(kb, embedder)
        rag = RAGOrchestrator(retriever, cache_enabled=False)
        scene = current_action_scene(replace(_scene(), frame_index=1))
        result = rag.run(dataset="ind", scene=scene, frame_safety=_RiskFrame(), feedback="prefer space")
        texts = [call.args[0] for call in embedder.embed.call_args_list]
        self.assertIn(result["rag_query"]["query_text"], texts)
        self.assertTrue(result["retrieved"])
        safety = _RiskFrame()
        safety.unsafe_ttc = True
        changed = rag.run(dataset="ind", scene=scene, frame_safety=safety, feedback="prefer space")
        self.assertNotEqual(result["rag_query"]["query_text"], changed["rag_query"]["query_text"])
        self.assertIn(changed["rag_query"]["query_text"], [c.args[0] for c in embedder.embed.call_args_list])
        with patch("responsivegpt.rag.rag_orchestrator.JsonDiskCache.stable_hash", wraps=lambda value: value):
            key = rag._cache_key(dataset="ind", scene=scene, rag_query=result["rag_query"])
        self.assertEqual("rag_evidence_v4_private_scope", key["cache_version"])

    def test_observed_pedestrian_is_not_relabelled_as_cyclist(self):
        observation = deepcopy(_scene().traffic_observation)
        observation["vehicles"][0]["class"] = "pedestrian"
        retriever = HybridRetriever(SimpleNamespace(docs=[]), Mock())
        for dataset in ("inD", "rounD"):
            scene = current_action_scene(replace(_scene(), scene_type=dataset, frame_index=1,
                                                  traffic_observation=observation))
            self.assertEqual("vehicle_pedestrian", retriever.normalize_scene(scene)[2])

    def test_native_and_reused_citation_denominators_are_distinct(self):
        valid = {"used_evidence_ids": ["a"], "valid_used_evidence_ids": ["a"], "is_grounded": True}
        rows = [
            {"decision_source": "llm", "grounding": valid},
            {"decision_source": "llm_cache_hit", "grounding": {}},
            {"decision_source": "reused_last_decision", "grounding": {"hallucinated_evidence_ids": ["a"]},
             "output_grounding": {}},
            {"grounding": {}},
        ]
        result = compute_rag_metrics(rows)
        self.assertEqual(.25, result["raw_invalid_citation_attempt_rate"])
        self.assertEqual(2, result["native_decisions"]["count"])
        self.assertEqual(0, result["native_decisions"]["raw_invalid_count"])
        self.assertEqual(.5, result["native_decisions"]["rates"]["evidence_usage_rate"])
        self.assertEqual(1, result["reused_decision_frames"]["raw_invalid_count"])
        self.assertEqual(1, result["other_or_unclassified_frame_count"])
        self.assertIsNone(compute_rag_metrics([])["native_decisions"]["rates"])

    def test_native_rag_metrics_reach_aggregate_csv_columns(self):
        from responsivegpt.experiments.aggregate_runs import AGGREGATE_FIELDS, _row_from_status
        metrics = compute_rag_metrics([{"decision_source": "llm", "grounding": {}}])
        module = "responsivegpt.experiments.aggregate_runs"
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "summary.json").write_text(json.dumps({"global_rag": metrics}))
            with patch(module + ".validate_run_dir", return_value={"execution_valid": True}), \
                    patch(module + "._decision_episode_metrics", return_value={}):
                row = _row_from_status({"run_dir": tmp})
        self.assertEqual(1, row["native_rag_decision_count"])
        self.assertEqual(0., row["native_raw_invalid_citation_rate"])
        for key in ("native_rag_decision_count", "native_evidence_usage_rate", "reused_raw_invalid_citation_count"):
            self.assertIn(key, AGGREGATE_FIELDS)


class TraceAuditTests(unittest.TestCase):
    def test_audit_is_read_only_excludes_adaptation_and_keeps_reviews_blank(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / "run"
            logger = RunLogger(run_dir=str(run))
            logger.write_config({"dataset": "ind"})
            pack = {"num_evidence": 1, "evidence_text": "Fixture evidence", "items": [{"evidence_id": "a"}]}
            reference = logger.write_evidence_snapshot(pack)
            row = {"event_index": 0, "scene": {"frame_index": 1}, "decision": {"action_id": 1},
                   "decision_source": "llm", "experiment_phase": "evaluation", "rag_mode": "full",
                   "metadata": {"eventType": "future"}, "rag_query": {"event_type": "future"},
                   "evidence_pack": {"num_evidence": 1, "evidence_text": ""}, "grounding": {},
                   "evidence_pack_ref": reference}
            for phase in ("evaluation", "adaptation"):
                logger.append_decision({**row, "experiment_phase": phase})
            manifest = root / "runs.json"
            manifest.write_text(json.dumps({"runs": [{"method": "full", "run_dir": str(run)}]}))
            before = {path.name: path.read_bytes() for path in run.iterdir() if path.is_file()}
            report = audit_runs(manifest, root / "audit")
            self.assertEqual(before, {path.name: path.read_bytes() for path in run.iterdir() if path.is_file()})
            result = report["runs"][0]
            self.assertEqual(1, result["evaluation_frames"])
            self.assertEqual(1, result["excluded_non_evaluation_frames"])
            self.assertEqual({"event_type": 1}, result["query_matches_source_annotation_counts"])
            packet = json.loads((root / "audit" / "rag_review_packet.json").read_text())
            self.assertEqual("model_output_audit_not_blind_action_annotation", packet["purpose"])
            self.assertEqual(1, len(packet["tasks"]))
            task = packet["tasks"][0]
            self.assertEqual(pack, task["evidence_pack"])
            self.assertEqual("verified_native_snapshot", task["evidence_text_status"])
            self.assertTrue(all(v is None for v in task["review"].values()))
            with self.assertRaises(FileExistsError):
                audit_runs(manifest, root / "audit")
            (run / reference["path"]).write_text("{}")
            with self.assertRaisesRegex(ValueError, "snapshot hash mismatch"):
                audit_runs(manifest, root / "tampered")
            self.assertFalse((root / "tampered").exists())
            with self.assertRaisesRegex(ValueError, "snapshot hash mismatch"):
                logger.write_evidence_snapshot(pack)

    def test_historical_compact_trace_is_not_reconstructed_from_current_kb(self):
        from responsivegpt.experiments.audit_action_inputs import _evidence_snapshot
        pack = {"num_evidence": 1, "evidence_text": "", "items": [{"evidence_id": "a"}]}
        actual, status = _evidence_snapshot(Path("."), {"evidence_pack": pack})
        self.assertEqual(pack, actual)
        self.assertEqual("compact_trace_text_unavailable", status)


if __name__ == "__main__":
    unittest.main()
