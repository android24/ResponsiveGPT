"""Contract tests using synthetic experiences, never paper experiment evidence."""

from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from responsivegpt.application.dilu_memory import DiLuMemory
from responsivegpt.application.dilu_protocol import (
    DiLuAgent, DiLuExperience, UPSTREAM_COMMIT, decision_messages, parse_action, PROMPTS,
)
from responsivegpt.application.dilu_baseline import describe_observation
from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel, LLMBudgetExceeded
from responsivegpt.infrastructure.dilu_embedder import OpenAICompatibleMemoryEmbedder
from responsivegpt.interface.adapters.highd_clip_sequence_adapter import HighDClipSequenceAdapter
from responsivegpt.interface.adapters.ind_scene_sequence_adapter import InDSceneSequenceAdapter
from responsivegpt.interface.adapters.round_clip_sequence_adapter import RoundClipSequenceAdapter
from responsivegpt.experiments.export_dilu_memory import export_memory
from responsivegpt.experiments.weighted_estimator import _metric_value, _metric_value_with_status
from responsivegpt.experiments.experiment_fingerprint import build_job_fingerprint
from responsivegpt.experiments.validate_runs import validate_summary


def payload():
    return {
        "schema_version": "dilu_memory_v1", "upstream_commit": UPSTREAM_COMMIT,
        "embedding": {"provider": "openai", "model": "test", "dimension": 2, "metric": "squared_l2"},
        "entries": [{
            "id": str(i), "scenario_description": f"Synthetic scenario {i}",
            "human_question": f"Synthetic question {i}", "llm_response": "Synthetic answer #### 1",
            "action": 1, "embedding": vector,
            "provenance": {"dataset": "highd", "recording_id": "01", "split": "train"},
        } for i, vector in enumerate(([10.0, 0.0], [1.0, 1.0], [2.0, 0.0]))],
    }


def experience(index, action=1):
    return DiLuExperience(f"scene {index}", f"question {index}", f"answer {index} #### {action}",
                          action, (1, 3, 4))


class DiLuContractTests(unittest.TestCase):
    def test_templates_match_pinned_upstream_ast_snapshots(self):
        expected = {
            "driver_system_message": "170ff62b29d558fea590f234f3994a4b72100efbacdff5ccd518c24629bf764a",
            "driver_human_message": "e0cee8c0467d48ab27da03feebd3a8ac81ddd064087c5de17c9cb70e03449cb0",
            "driver_check_message": "b05a57cc2647caa129c012a1a6c5339b5ecfc94526f567c3b9e9926b447e0999",
            "reflection_system_message": "9a5abfb9092801df3f0db79caf7a5773377b69fe0ae9a3c50dc2dfc70251ba09",
            "reflection_human_message_raw": "a5155ea1688590921d2b71d73f7b491f2957193019af11818eef8a3e11e265a1",
        }
        self.assertEqual(expected, {key: hashlib.sha256(value.encode()).hexdigest()
                                    for key, value in PROMPTS.items()})

    def test_semantic_l2_ranking_without_threshold_or_summary_fields(self):
        embedder = Mock()
        embedder.embed.return_value = [1.0, 0.0]
        memory = DiLuMemory(payload(), embedder)
        results = memory.retrieve("current scene", 3)
        self.assertEqual(["1", "2", "0"], [r["id"] for r in results])
        self.assertEqual([1.0, 1.0, 81.0], [r["distance"] for r in results])
        embedder.embed.assert_called_once_with("current scene")
        results[0]["llm_response"] = "mutated"
        self.assertNotEqual("mutated", memory.entries[1]["llm_response"])

    def test_memory_validates_dimensions_provenance_and_recording_overlap(self):
        memory = DiLuMemory(payload())
        with self.assertRaisesRegex(ValueError, "overlaps"):
            memory.validate_evaluation_recordings(["1.0"], dataset="highD")
        memory.validate_evaluation_recordings([2], dataset="highd")
        memory.validate_evaluation_recordings([1], dataset="ind")
        for mutation in ("dimension", "nonfinite", "eval", "duplicate", "revision"):
            value = payload()
            if mutation == "dimension":
                value["entries"][0]["embedding"] = [1.0]
            elif mutation == "nonfinite":
                value["entries"][0]["embedding"] = [float("nan"), 1.0]
            elif mutation == "eval":
                value["entries"][0]["provenance"]["split"] = "evaluation"
            elif mutation == "duplicate":
                value["entries"][1]["id"] = "0"
            else:
                value["upstream_commit"] = "unverified"
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                DiLuMemory(value)

    def test_message_roles_and_no_implicit_history_or_profile(self):
        messages = decision_messages("current scene", [1, 4], payload()["entries"])
        self.assertEqual(["system", "user", "assistant", "user", "assistant", "user", "assistant", "user"],
                         [m["role"] for m in messages])
        self.assertIn("Action_id: 4", messages[-1]["content"])
        self.assertNotIn("Action_id: 0", messages[-1]["content"])
        self.assertEqual(payload()["entries"][0]["llm_response"], messages[2]["content"])

    def test_action_parse_and_one_format_repair(self):
        self.assertEqual(4, parse_action("explanation #### 4", [1, 4]))
        for response in ("4.0", "#### 5", "#### 4 or 1", "#### 0"):
            with self.subTest(response=response), self.assertRaises(ValueError):
                parse_action(response, [1, 4])
        llm = Mock()
        llm.complete_messages.side_effect = ["Decelerate", "#### 4"]
        agent = DiLuAgent(llm, None, few_shot_num=0)
        result, trace = agent.decide("scene", [1, 4])
        self.assertEqual(4, result.action)
        self.assertEqual("Decelerate", result.llm_response)
        self.assertEqual("#### 4", trace["action_repair_response"])
        self.assertEqual(2, llm.complete_messages.call_count)

    def test_offline_never_claims_collision_or_generates_reflection(self):
        llm = Mock()
        agent = DiLuAgent(llm, None, few_shot_num=0)
        for outcome in ("collision", "success", "unknown"):
            result = agent.finish_episode([experience(0)], outcome=outcome)
            self.assertEqual("unavailable_no_closed_loop_outcome", result["status"])
        llm.complete_messages.assert_not_called()
        self.assertEqual([], agent.updated_experiences)

    def test_collision_backtracks_and_corrects_response_not_episode_summary(self):
        llm = Mock()
        llm.complete_messages.return_value = (
            "#### Analysis of the mistake:\nToo close.\n"
            "#### What should ChatGPT do to avoid such errors in the future:\nIncrease gap.\n"
            "#### Corrected version of ChatGPT response:\nSlow. Response to user:#### 4"
        )
        memory = DiLuMemory(payload(), SimpleNamespace(embed=lambda text: [1.0, 0.0]))
        agent = DiLuAgent(llm, memory)
        original = memory.entries
        result = agent.finish_episode([experience(0), experience(1, 3), experience(2, 4)],
                                      outcome="collision", closed_loop=True, collision_index=2)
        self.assertEqual("pending_approval", result["status"])
        self.assertEqual(1, result["reflection_calls"])
        self.assertEqual(3, result["candidates"][0]["original_action"])
        self.assertEqual(3, result["candidates"][0]["action"])
        self.assertEqual(4, result["candidates"][0]["corrected_action"])
        question = llm.complete_messages.call_args.args[0][-1]["content"]
        self.assertIn("question 1", question)
        self.assertIn("answer 1 #### 3", question)
        self.assertNotIn("question 2", question)
        self.assertEqual(original, agent.updated_experiences)
        self.assertEqual(1000, llm.complete_messages.call_args.kwargs["max_completion_tokens"])
        agent.finish_episode([experience(0)], outcome="collision", closed_loop=True,
                             collision_index=0, approved=True)
        self.assertEqual(original, memory.entries)
        self.assertEqual(len(original) + 1, len(agent.updated_experiences))
        self.assertEqual(["1", "2", "0"], [m["id"] for m in memory.retrieve("scene", 3)])

    def test_success_selects_every_fifth_offset_one_without_reflection_call(self):
        llm = Mock()
        agent = DiLuAgent(llm, None, few_shot_num=0)
        samples = [experience(i) for i in range(12)]
        result = agent.finish_episode(samples, outcome="success", closed_loop=True, approved=True)
        self.assertEqual(["scene 1", "scene 6", "scene 11"],
                         [entry["scenario_description"] for entry in result["candidates"]])
        llm.complete_messages.assert_not_called()
        agent.finish_episode(samples, outcome="success", closed_loop=True, approved=True)
        self.assertEqual(3, len(agent.updated_experiences))

    def test_disabled_or_all_braking_produces_no_update(self):
        llm = Mock()
        agent = DiLuAgent(llm, None, few_shot_num=0)
        result = agent.finish_episode([experience(0)], outcome="success", closed_loop=True,
                                      approved=True, reflection_enabled=False)
        self.assertEqual("disabled", result["status"])
        result = agent.finish_episode([experience(0, 4)], outcome="collision", collision_index=0,
                                      closed_loop=True, approved=True)
        self.assertEqual([], result["candidates"])
        llm.complete_messages.assert_not_called()

    def test_text_transport_preserves_roles_cache_parameters_and_budgets(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        llm = JiekouChatModel(api_key="test", base_url="http://localhost", primary_model="test",
                             cache_dir=temporary.name)
        llm.client.chat.completions.create = Mock(return_value=SimpleNamespace(
            usage=SimpleNamespace(prompt_tokens=5, completion_tokens=3, total_tokens=8),
            choices=[SimpleNamespace(message=SimpleNamespace(content="#### 1"))],
        ))
        messages = decision_messages("scene", [1, 4], payload()["entries"][:1])
        with llm.usage_context("reactive"):
            llm.configure_budget("reactive", max_attempts=1)
            self.assertEqual("#### 1", llm.complete_messages(messages))
            self.assertEqual("#### 1", llm.complete_messages(messages))
            self.assertTrue(llm.last_cache_hit)
            for changed in (dict(temperature=0.1), dict(max_completion_tokens=1000)):
                with self.assertRaises(LLMBudgetExceeded):
                    llm.complete_messages(messages, **changed)
        kwargs = llm.client.chat.completions.create.call_args.kwargs
        self.assertEqual(messages, kwargs["messages"])
        self.assertEqual(0.0, kwargs["temperature"])
        self.assertEqual(2000, kwargs["max_completion_tokens"])
        self.assertEqual(8, llm.usage_summary()["reactive"]["total_tokens"])

    def test_embedding_adapter_uses_declared_model_and_caches(self):
        client = Mock()
        client.embeddings.create.return_value = SimpleNamespace(
            data=[SimpleNamespace(embedding=[2.0, 3.0])], usage=SimpleNamespace(total_tokens=7))
        embedder = OpenAICompatibleMemoryEmbedder(client, "test-embedding")
        self.assertEqual([2.0, 3.0], embedder.embed("scene"))
        embedder.embed("scene")
        client.embeddings.create.assert_called_once_with(model="test-embedding", input="scene")
        self.assertEqual(7, embedder.total_tokens)

    def test_all_three_adapters_keep_multi_actor_observations_and_exclude_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            for adapter_cls in (HighDClipSequenceAdapter, InDSceneSequenceAdapter, RoundClipSequenceAdapter):
                rows = [{
                    "frame": 10, "id": i, "trackId": i, "role": "ego" if i == 0 else "other",
                    "is_ego": int(i == 0), "isTargetPair": int(i < 2), "is_primary_actor": int(i == 1),
                    "x": 10 * i, "y": i, "xCenter": 10 * i, "yCenter": i,
                    "xVelocity": 8, "yVelocity": 0, "ego_xCenter": 0, "ego_yCenter": 0,
                    "ego_xVelocity": 8, "ego_yVelocity": 0, "egoTrackId": 0,
                    "event_min_ttc": "SECRET_LABEL", "risk_score_peak": "SECRET_LABEL",
                } for i in range(3)]
                path = Path(tmp) / "clip.csv"
                with path.open("w", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                    writer.writeheader()
                    writer.writerows(rows)
                scene = next(adapter_cls(str(path)).iter_scenes())
                self.assertEqual(2, len(scene.traffic_observation["vehicles"]))
                description, actions = describe_observation(scene)
                self.assertIn("id=2", description)
                self.assertNotIn("SECRET", description)
                self.assertEqual((1, 3, 4), actions)

    def test_memory_export_is_lossless_and_does_not_overwrite(self):
        entries = payload()["entries"]
        dump = {"ids": [e["id"] for e in entries],
                "documents": [e["scenario_description"] for e in entries],
                "embeddings": [e["embedding"] for e in entries],
                "metadatas": [{"human_question": e["human_question"], "LLM_response": e["llm_response"],
                               "action": e["action"]} for e in entries]}
        with tempfile.TemporaryDirectory() as tmp:
            source, provenance, out = (Path(tmp) / name for name in ("source.json", "origin.json", "out.json"))
            source.write_text(json.dumps(dump))
            provenance.write_text(json.dumps({e["id"]: e["provenance"] for e in entries}))
            export_memory(source, provenance, out, provider="openai", model="test")
            memory = DiLuMemory.load(out)
            self.assertEqual(entries[0]["llm_response"], memory.entries[0]["llm_response"])
            with self.assertRaises(FileExistsError):
                export_memory(source, provenance, out, provider="openai", model="test")
            job = {"extra_args": {"dilu_memory_path": str(out)}}
            before = build_job_fingerprint(job)["components"]["dilu_memory_sha256"]
            changed = json.loads(out.read_text())
            changed["entries"][0]["llm_response"] = "changed #### 1"
            out.write_text(json.dumps(changed))
            self.assertNotEqual(before, build_job_fingerprint(job)["components"]["dilu_memory_sha256"])

    def test_missing_risk_prediction_stays_missing_in_statistics(self):
        self.assertIsNone(_metric_value({"episode_llm_violation": None}, "episode_llm_violation"))
        self.assertEqual((None, "not_applicable"), _metric_value_with_status({
            "risk_classification_available": False,
            "episode_safety": {"max_physical_risk_index": 1.0},
        }, "reaction_success_rate"))
        result = validate_summary({
            "baseline_variant": "dilu_style_memory", "classification_skipped": True,
            "total_events": 1, "dilu": {"execution": "offline_action_replay",
                                        "risk_classification_available": False, "decision_count": 1},
        })
        self.assertNotIn("classification was skipped", str(result))


if __name__ == "__main__":
    unittest.main()
