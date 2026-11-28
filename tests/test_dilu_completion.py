"""Engineering fixtures only: no synthetic outcome is a paper result."""

from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from responsivegpt.application.dilu_memory import DiLuMemory
from responsivegpt.application.dilu_protocol import DiLuAgent, UPSTREAM_COMMIT, DILU_CANDIDATE_SCHEMA
from responsivegpt.application.dilu_closed_loop import run_episode, candidate_batch
from responsivegpt.experiments.build_dilu_memory import reembed_memory, promote_memory
from responsivegpt.experiments.import_dilu_seed import git_blob_sha, write_artifact, import_official_memory
from responsivegpt.experiments.run_dilu_closed_loop import ScriptedSmokeAgent, official_environment_config, verify_upstream
from responsivegpt.evaluation.action_benchmark import evaluate_actions, validate_labels


def memory_payload():
    return {"schema_version": "dilu_memory_v1", "upstream_commit": UPSTREAM_COMMIT,
            "embedding": {"provider": "openai", "model": "fixture", "dimension": 2, "metric": "squared_l2"},
            "entries": [{"id": "a", "scenario_description": "training scene", "human_question": "question",
                         "llm_response": "#### 1", "action": 1, "embedding": [1., 0.],
                         "provenance": {"dataset": "highway_env", "recording_id": "seed:9", "split": "train"}}]}


class TextModel:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.context = None
        self.calls = []

    @contextmanager
    def usage_context(self, name):
        old, self.context = self.context, name
        try:
            yield
        finally:
            self.context = old

    def complete_messages(self, messages, **kwargs):
        self.calls.append((self.context, kwargs))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


class FakeEnv:
    def __init__(self, *, collision_at=None, early_truncation=False, terminate=False):
        self.unwrapped = self
        self.time = 0.
        self.config = {"duration": 3}
        self.actions = []
        self.collision_at = collision_at
        self.early_truncation = early_truncation
        self.terminate = terminate
        self.vehicle = SimpleNamespace(position=[0., 0.], speed=10., lane_index=("0", "1", 1),
                                       crashed=False, on_road=True)

    def get_available_actions(self):
        return [0, 1, 2, 3, 4]

    def step(self, action):
        self.actions.append(action)
        self.time += 1
        self.vehicle.position[0] += 10
        self.vehicle.crashed = self.time == self.collision_at
        return None, 1., self.vehicle.crashed or self.terminate, self.early_truncation or self.time == 3, {}


def scenario():
    return SimpleNamespace(describe=lambda i: f"current scene {i}")


class ControlledLoopTests(unittest.TestCase):
    def test_success_uses_environment_horizon_and_executes_actions(self):
        llm = TextModel(["#### 0", "#### 3", "#### 1"])
        agent = DiLuAgent(llm, None, few_shot_num=0)
        env = FakeEnv()
        result = run_episode(agent, env, scenario(), seed=10, max_steps=3,
                             reflection_enabled=True, split="train")
        self.assertEqual("success", result["outcome"])
        self.assertEqual([0, 3, 1], env.actions)
        self.assertEqual(["reactive"] * 3, [c[0] for c in llm.calls])
        candidate = result["reflection"]["candidates"][0]
        self.assertEqual(1, candidate["decision_index"])
        self.assertEqual("seed:10", candidate["provenance"]["recording_id"])
        self.assertEqual([], agent.updated_experiences)
        self.assertEqual(30., result["steps"][-1]["after"]["position"][0])

    def test_collision_uses_separate_reflection_model_and_context(self):
        driver = TextModel(["#### 3", "#### 4"])
        reflector = TextModel(["#### What should ChatGPT do to avoid such errors in the future:\nBrake early.\n"
                               "#### Corrected version of ChatGPT response:\n#### 4"])
        agent = DiLuAgent(driver, None, few_shot_num=0, reflection_llm=reflector)
        result = run_episode(agent, FakeEnv(collision_at=2), scenario(), seed=12, reflection_enabled=True)
        self.assertEqual("collision", result["outcome"])
        self.assertEqual("reflection", reflector.calls[0][0])
        self.assertEqual(0, result["reflection"]["candidates"][0]["decision_index"])
        self.assertEqual(1000, reflector.calls[0][1]["max_completion_tokens"])

    def test_early_stop_and_noncollision_termination_are_not_success(self):
        for env, max_steps in ((FakeEnv(), 1), (FakeEnv(early_truncation=True), 3), (FakeEnv(terminate=True), 3)):
            llm = TextModel(["#### 1"] * 3)
            result = run_episode(DiLuAgent(llm, None, few_shot_num=0), env, scenario(), seed=1,
                                 max_steps=max_steps, reflection_enabled=True)
            self.assertEqual("unknown", result["outcome"])
            self.assertEqual("incomplete", result["status"])
            self.assertEqual([], result["reflection"]["candidates"])

    def test_model_failure_preserves_trace_and_does_not_create_memory(self):
        llm = TextModel(["#### 1", TimeoutError("fixture timeout")])
        result = run_episode(DiLuAgent(llm, None, few_shot_num=0), FakeEnv(), scenario(), seed=1)
        self.assertEqual("failed", result["status"])
        self.assertEqual(1, result["decision_count"])
        self.assertEqual(2, len(llm.calls))
        self.assertEqual("TimeoutError", result["error"]["type"])
        batch = candidate_batch([result], memory_sha256="base", split="train", controller="llm", environment={})
        self.assertEqual([], batch["candidates"])

    def test_repaired_success_keeps_repair_for_promotion(self):
        llm = TextModel(["#### 1", "invalid", "#### 4", "#### 1"])
        result = run_episode(DiLuAgent(llm, None, few_shot_num=0), FakeEnv(), scenario(), seed=1,
                             reflection_enabled=True)
        candidate = result["reflection"]["candidates"][0]
        self.assertEqual("invalid", candidate["llm_response"])
        self.assertEqual("#### 4", candidate["action_repair_response"])

    def test_smoke_cannot_generate_training_candidates(self):
        with self.assertRaisesRegex(ValueError, "Scripted"):
            run_episode(ScriptedSmokeAgent(), FakeEnv(), scenario(), seed=1, controller="smoke", reflection_enabled=True)

    def test_upstream_hash_and_config_guards(self):
        self.assertEqual("e69de29bb2d1d6434b8b29ae775ad8c2e48c5391", git_blob_sha(b""))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "source"
            path.write_bytes(b"changed")
            with patch("responsivegpt.experiments.run_dilu_closed_loop.UPSTREAM_FILES", {"source": git_blob_sha(b"expected")}):
                with self.assertRaisesRegex(ValueError, "differs"):
                    verify_upstream(folder)
        config = official_environment_config()
        self.assertEqual([5., 8.375, 11.75, 15.125, 18.5, 21.875, 25.25, 28.625, 32.], config["action"]["target_speeds"])
        self.assertEqual(20, config["duration"])
        self.assertEqual(15, config["observation"]["vehicles_count"])


class MemoryBuildTests(unittest.TestCase):
    def test_import_rejects_unpinned_parquet_before_deserialization(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "chroma-collections.parquet").write_bytes(b"untrusted")
            with self.assertRaisesRegex(ValueError, "pinned"):
                import_official_memory(root, root / "out.json")
            self.assertFalse((root / "out.json").exists())

    def test_reembed_preserves_texts_actions_and_freezes_original(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            payload = memory_payload()
            payload["embedding"]["identity_status"] = "unverified_legacy"
            write_artifact(root / "base.json", payload)
            before = (root / "base.json").read_bytes()
            embedder = SimpleNamespace(embed=lambda s: [2., 3., 4.], requests=1, total_tokens=5)
            with self.assertRaisesRegex(ValueError, "unverified"):
                DiLuMemory.load(root / "base.json", embedder).retrieve("query", 1)
            result = reembed_memory(root / "base.json", root / "new.json", embedder=embedder, provider="openai", model="new")
            self.assertEqual(3, result["embedding"]["dimension"])
            self.assertEqual("#### 1", result["entries"][0]["llm_response"])
            self.assertEqual(before, (root / "base.json").read_bytes())
            self.assertEqual(1, len(DiLuMemory.load(root / "new.json", embedder).retrieve("query", 1)))
            with self.assertRaises(FileExistsError):
                reembed_memory(root / "base.json", root / "new.json", embedder=embedder, provider="openai", model="new")

    def _fixture(self, root, *, split="train", controller="llm", matching=False):
        write_artifact(root / "base.json", memory_payload())
        candidate = {"candidate_id": "candidate", "scenario_description": "training scene" if matching else "new scene",
                     "human_question": "question", "llm_response": "#### 4", "action": 1,
                     "original_action": 1, "corrected_action": 4,
                     "available_actions": [1, 4], "controlled_outcome": "collision",
                     "provenance": {"dataset": "highway_env", "split": split, "simulation_seed": 20, "recording_id": "seed:20"}}
        write_artifact(root / "batch.json", {"schema_version": DILU_CANDIDATE_SCHEMA, "upstream_commit": UPSTREAM_COMMIT,
                       "source_memory_sha256": DiLuMemory.load(root / "base.json").artifact_sha256,
                       "closed_loop": True, "split": split, "controller": controller, "candidates": [candidate]})
        write_artifact(root / "approval.json", {"batch_sha256": hashlib.sha256((root / "batch.json").read_bytes()).hexdigest(),
                       "reviewer": "fixture reviewer", "approved_candidate_ids": ["candidate"]})

    def test_promotion_appends_approved_train_only_and_preserves_parent(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self._fixture(root)
            embedder = SimpleNamespace(embed=lambda s: [2., 3.])
            result = promote_memory(root / "base.json", root / "batch.json", root / "approval.json", root / "new.json", embedder=embedder)
            self.assertEqual(2, len(result["entries"]))
            self.assertEqual(1, len(DiLuMemory.load(root / "base.json").entries))
            with self.assertRaisesRegex(ValueError, "overlaps"):
                DiLuMemory.load(root / "new.json").validate_evaluation_recordings(["seed:20"], dataset="highway_env")

    def test_exact_scene_upsert_reuses_embedding_but_retains_old_origin(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self._fixture(root, matching=True)
            embedder = Mock()
            result = promote_memory(root / "base.json", root / "batch.json", root / "approval.json", root / "new.json", embedder=embedder)
            self.assertEqual(1, len(result["entries"]))
            self.assertEqual(1, result["entries"][0]["action"])
            self.assertEqual(4, result["entries"][0]["corrected_action"])
            self.assertEqual("seed:9", result["entries"][0]["previous_provenance"]["recording_id"])
            with self.assertRaisesRegex(ValueError, "overlaps"):
                DiLuMemory.load(root / "new.json").validate_evaluation_recordings(["seed:9"], dataset="highway_env")
            embedder.embed.assert_not_called()

    def test_evaluation_or_smoke_promotion_is_rejected_before_api(self):
        for split, controller in (("evaluation", "llm"), ("train", "smoke")):
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                self._fixture(root, split=split, controller=controller)
                embedder = Mock()
                with self.assertRaisesRegex(ValueError, "training"):
                    promote_memory(root / "base.json", root / "batch.json", root / "approval.json", root / "new.json", embedder=embedder)
                embedder.embed.assert_not_called()

    def test_approval_hash_and_response_consistency_fail_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self._fixture(root)
            approval = json.loads((root / "approval.json").read_text())
            approval["batch_sha256"] = "wrong"
            (root / "approval.json").write_text(json.dumps(approval))
            with self.assertRaisesRegex(ValueError, "exact candidate"):
                promote_memory(root / "base.json", root / "batch.json", root / "approval.json", root / "new.json", embedder=Mock())


def action_fixtures():
    labels = {"schema_version": "action_labels_v1", "rubric_id": "fixture-rubric",
              "provenance": {"source": "independent_human_adjudication", "blinded_to_predictions": True,
                             "annotators": ["fixture1", "fixture2"], "adjudicator": "fixture3"},
              "tasks": [{"task_id": str(i), "dataset": "highd", "recording_id": str(i // 2),
                         "event_index": i, "frame_index": 1, "profile": "balanced", "observation_sha256": "a" * 64,
                         "available_actions": [1, 3, 4], "acceptable_actions": [1, 4]} for i in range(4)]}
    preds = {"schema_version": "action_predictions_v1", "methods": {method: {
        "run_fingerprint": method + "_fixture", "output_contract": "explicit_discrete_action",
        "predictions": [{"task_id": str(i), "observation_sha256": "a" * 64, "action_id": action} for i in range(4)]
    } for method, action in (("dilu", 3), ("full", 4))}}
    return labels, preds


class ActionEvaluationTests(unittest.TestCase):
    def test_shared_endpoint_and_recording_cluster_ci(self):
        labels, preds = action_fixtures()
        result = evaluate_actions(labels, preds, reference_method="dilu", bootstrap_samples=100)
        paired = result["conditions"][0]["paired"][0]
        self.assertEqual(2, paired["recordings"])
        self.assertEqual(1., paired["recording_macro_difference"])
        self.assertEqual([1., 1.], paired["recording_cluster_bootstrap_ci95"])

    def test_missing_predictions_do_not_silently_improve_comparison(self):
        labels, preds = action_fixtures()
        preds["methods"]["full"]["predictions"] = []
        result = evaluate_actions(labels, preds, reference_method="dilu", bootstrap_samples=100)
        self.assertFalse(result["all_methods_full_coverage"])
        full = result["conditions"][0]["methods"]["full"]
        self.assertIsNone(full["acceptable_action_rate_observed"])
        self.assertEqual(0., full["acceptable_action_rate_all_tasks"])
        self.assertIsNone(result["conditions"][0]["paired"][0]["recording_cluster_bootstrap_ci95"])

    def test_risk_labels_or_different_observations_are_not_action_evidence(self):
        labels, predictions = action_fixtures()
        for mutate in ("risk", "observation", "duplicate", "bool"):
            preds = deepcopy(predictions)
            row = preds["methods"]["full"]["predictions"][0]
            if mutate == "risk":
                del row["action_id"]
                row["risk_level"] = "high"
            elif mutate == "observation":
                row["observation_sha256"] = "b" * 64
            elif mutate == "bool":
                row["action_id"] = True
            else:
                preds["methods"]["full"]["predictions"].append(row)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                evaluate_actions(labels, preds, reference_method="dilu", bootstrap_samples=100)

    def test_annotations_must_be_blinded_independent_and_legal(self):
        labels, _ = action_fixtures()
        for mutate in ("source", "blinded", "actions", "duplicate"):
            value = deepcopy(labels)
            if mutate == "source":
                value["provenance"]["source"] = "physical_proxy"
            elif mutate == "blinded":
                value["provenance"]["blinded_to_predictions"] = False
            elif mutate == "duplicate":
                value["tasks"].append(value["tasks"][0])
            else:
                value["tasks"][0]["acceptable_actions"] = [0]
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                validate_labels(value)


if __name__ == "__main__":
    unittest.main()
