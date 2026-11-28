"""Synthetic provenance fixtures only, never native policy-performance evidence."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from responsivegpt.application.dilu_protocol import DILU_CANDIDATE_SCHEMA, UPSTREAM_COMMIT
from responsivegpt.evaluation.dilu_native_comparison import evaluate_native_pair
from responsivegpt.experiments.import_dilu_seed import write_artifact
from tests.test_dilu_completion import memory_payload


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class NativeComparisonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.base = self.root / "base.json"
        write_artifact(self.base, memory_payload())
        self.training = self.run_fixture("train", self.base, [9], "train")
        batch_sha = sha(self.training / "candidate_batch.json")
        self.approval = self.root / "approval.json"
        write_artifact(self.approval, {"batch_sha256": batch_sha, "reviewer": "fixture",
                                     "approved_candidate_ids": ["candidate"]})
        self.after_memory = self.root / "after.json"
        payload = memory_payload()
        entry = deepcopy(payload["entries"][0])
        entry.update(id="new", candidate_id="candidate", approval={"batch_sha256": batch_sha, "reviewer": "fixture"})
        payload["entries"].append(entry)
        payload["promotion"] = {"parent_memory_sha256": sha(self.base), "batch_sha256": batch_sha,
            "approved_candidate_ids": ["candidate"], "reviewer": "fixture", "within_run_promotion": False}
        write_artifact(self.after_memory, payload)
        self.before = self.run_fixture("before", self.base, [1, 2], "evaluation")
        self.after = self.run_fixture("after", self.after_memory, [1, 2], "evaluation")

    def run_fixture(self, name, memory, seeds, split):
        folder = self.root / name
        recipe = self.root / (name + "_recipe.json")
        embedding = json.loads(memory.read_text())["embedding"]
        write_artifact(recipe, {"driver_model": "gpt-fixture", "memory_sha256": sha(memory), "embedding": embedding})
        config = {"protocol": "dilu_native_model_substitution_v1", "upstream_commit": UPSTREAM_COMMIT,
            "native_reference_execution": True, "retrieval_backend": "chromadb_0.3.29",
            "chat_model": "gpt-fixture", "reflection_model": "gpt-fixture" if split == "train" else None,
            "source_blobs": {"fixture": "hash"}, "dependencies": {"fixture": "1"}, "wrapper_sha256": "fixed-wrapper",
            "memory_sha256": sha(memory), "embedding_identity": embedding,
            "model_substitution": {"driver_model": "gpt-fixture", "memory_sha256": sha(memory),
                                    "embedding": embedding, "recipe_sha256": sha(recipe)},
            "arguments": {"mode": "llm", "split": split, "seeds": seeds, "reflection": split == "train",
                "memory_path": str(memory), "model_substitution": str(recipe), "output_dir": str(folder)}}
        write_artifact(folder / "config.json", config)
        episodes = []
        for seed in seeds:
            step = {"after": {"crashed": True, "on_road": True, "time": 1.}, "truncated": False, "terminated": True}
            (folder / f"seed_{seed}.steps.jsonl").write_text(json.dumps(step) + "\n")
            episodes.append({"seed": seed, "status": "completed", "outcome": "collision", "decision_count": 1, "steps": [step]})
        write_artifact(folder / "summary.json", {"completed": True, "episodes": episodes,
                                                "reflection_usage": {} if split == "train" else None})
        write_artifact(folder / "candidate_batch.json", {"schema_version": DILU_CANDIDATE_SCHEMA,
            "source_memory_sha256": sha(memory), "split": split, "controller": "llm", "closed_loop": True,
            "upstream_commit": UPSTREAM_COMMIT, "candidates": [{"candidate_id": "candidate"}] if split == "train" else []})
        return folder

    def evaluate(self):
        return evaluate_native_pair(self.before, self.after, self.training, self.approval)

    def change(self, path, mutate):
        value = json.loads(path.read_text())
        mutate(value)
        path.write_text(json.dumps(value))

    def test_complete_pair_reports_observed_effect_without_formal_claim(self):
        result = self.evaluate()
        self.assertTrue(result["validation_passed"])
        self.assertEqual([1, 2], result["paired_seeds"])
        self.assertEqual(0., result["after_minus_before_collision_rate"])
        self.assertFalse(result["formal_reflection_benefit_established"])

    def test_missing_or_failed_seed_is_not_an_intersection_only_success(self):
        self.change(self.after / "summary.json", lambda x: x["episodes"].pop())
        with self.assertRaisesRegex(ValueError, "exact seed coverage"):
            self.evaluate()

    def test_changed_source_or_budget_is_rejected(self):
        self.change(self.after / "config.json", lambda x: x.update(wrapper_sha256="changed"))
        with self.assertRaisesRegex(ValueError, "source"):
            self.evaluate()

    def test_outcome_must_match_persisted_simulator_state(self):
        self.change(self.after / "summary.json", lambda x: x["episodes"][0].update(outcome="success"))
        with self.assertRaisesRegex(ValueError, "simulator state"):
            self.evaluate()

    def test_changed_trace_and_memory_are_rejected(self):
        (self.after / "seed_1.steps.jsonl").write_text("{}\n")
        with self.assertRaisesRegex(ValueError, "decision trace"):
            self.evaluate()

    def test_approval_chain_cannot_be_relabelled(self):
        self.change(self.approval, lambda x: x.update(batch_sha256="changed"))
        with self.assertRaisesRegex(ValueError, "reviewed training-batch"):
            self.evaluate()

    def test_evaluation_reflection_is_forbidden(self):
        self.change(self.after / "config.json", lambda x: x["arguments"].update(reflection=True))
        with self.assertRaisesRegex(ValueError, "must not reflect"):
            self.evaluate()

    def test_training_seed_overlap_fails_before_reporting_effect(self):
        self.before = self.run_fixture("overlap_before", self.base, [9, 2], "evaluation")
        self.after = self.run_fixture("overlap_after", self.after_memory, [9, 2], "evaluation")
        with self.assertRaisesRegex(ValueError, "overlap training"):
            self.evaluate()

    def test_budget_drift_fails_even_with_identical_model_and_memory(self):
        self.change(self.after / "config.json", lambda x: x["arguments"].update(max_driver_calls=43))
        with self.assertRaisesRegex(ValueError, "budgets"):
            self.evaluate()

    def test_changed_frozen_memory_cannot_reuse_a_run(self):
        self.change(self.after_memory, lambda x: x["entries"][0].update(comments="changed"))
        with self.assertRaisesRegex(ValueError, "identity changed"):
            self.evaluate()

    def test_observed_collision_effect_is_computed_per_paired_seed(self):
        summary_path = self.after / "summary.json"
        summary = json.loads(summary_path.read_text())
        episode = summary["episodes"][0]
        episode["outcome"] = "success"
        step = episode["steps"][0]
        step.update(truncated=True, terminated=False)
        step["after"].update(crashed=False, time=20.)
        (self.after / "seed_1.steps.jsonl").write_text(json.dumps(step) + "\n")
        summary_path.write_text(json.dumps(summary))
        result = self.evaluate()
        self.assertEqual({"before": 1., "after": .5}, result["collision_rate"])
        self.assertEqual(-.5, result["after_minus_before_collision_rate"])


if __name__ == "__main__":
    unittest.main()
