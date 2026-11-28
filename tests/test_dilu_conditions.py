"""Regression checks for distinct, truthfully labelled embedding conditions."""

import json
import math
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from responsivegpt.application.baselines import baseline_protocol, normalize_baseline_variant
from responsivegpt.application.dilu_baseline import load_baseline_memory
from responsivegpt.experiments.build_dilu_memory import reembed_memory
from responsivegpt.experiments.config_loader import load_config
from responsivegpt.experiments.experiment_content_audit import audit_config
from responsivegpt.experiments.experiment_matrix import expand_jobs
from responsivegpt.interface.experiment_builder import apply_baseline_protocol, build_experiment_context
from responsivegpt.infrastructure.dilu_embedder import Ada002MemoryEmbedder, ADA002_PREPROCESSING
from tests.test_dilu_completion import memory_payload


class DiLuConditionTests(unittest.TestCase):
    def test_duplicate_conditions_are_rejected(self):
        for variant in ("dilu_style_legacy_unverified", "dilu_style_no_reflection"):
            with self.assertRaisesRegex(ValueError, "Unknown baseline"):
                normalize_baseline_variant(variant)

    def test_zero_shot_is_enforced_before_loading_memory(self):
        args = SimpleNamespace(baseline_variant="dilu_style_zero_shot", mode="episode",
                               dilu_few_shot_num=3, dilu_memory_path="unverified.json")
        apply_baseline_protocol(args)
        self.assertEqual(0, args.dilu_few_shot_num)
        self.assertEqual("", args.dilu_memory_path)
        with patch("responsivegpt.application.dilu_memory.DiLuMemory.load") as loader:
            self.assertIsNone(load_baseline_memory(args.baseline_variant, args.dilu_memory_path, args.dilu_few_shot_num))
            # Stop after memory validation, before any service/client creation.
            with patch("responsivegpt.interface.experiment_builder.load_private_env", return_value={}):
                with self.assertRaisesRegex(RuntimeError, "Missing JIEKOU"):
                    build_experiment_context(args)
            loader.assert_not_called()

    def test_named_conditions_cannot_silently_become_zero_shot_or_change_model(self):
        for variant in ("dilu_style_nomic_embed_text", "dilu_style_ada002_hypothesis"):
            with self.subTest(variant=variant):
                with self.assertRaisesRegex(ValueError, "nonempty"):
                    load_baseline_memory(variant, "unused", 0)
                memory = SimpleNamespace(entries=[{}] * 3, embedding_spec={"provider": "openai", "model": "wrong"},
                                         validate_embedding_identity=lambda: None)
                with patch("responsivegpt.application.dilu_memory.DiLuMemory.load", return_value=memory):
                    with self.assertRaises(ValueError):
                        load_baseline_memory(variant, "fixture", 3)

    def test_ada_hypothesis_is_recorded_and_validated_without_paid_requests(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.json"
            source.write_text(json.dumps(memory_payload()))
            embedder = SimpleNamespace(embed=lambda text: [0.1] * 1536, requests=1, total_tokens=1,
                                      preprocessing=ADA002_PREPROCESSING)
            output = root / "ada.json"
            reason = "Historical hypothesis only; original deployment unverified"
            payload = reembed_memory(source, output, embedder=embedder, provider="openai", model="text-embedding-ada-002",
                                     identity_status="hypothesis_substitution", identity_reason=reason)
            self.assertEqual(reason, payload["embedding"]["identity_reason"])
            self.assertEqual("hypothesis_substitution", payload["embedding"]["identity_status"])
            self.assertIsNotNone(load_baseline_memory("dilu_style_ada002_hypothesis", output, 1))
            with self.assertRaisesRegex(ValueError, "explicit identity reason"):
                reembed_memory(source, root / "invalid.json", embedder=embedder, provider="openai", model="text-embedding-ada-002",
                               identity_status="hypothesis_substitution")

    def test_ada_matches_upstream_chunk_weighting_and_normalization(self):
        import tiktoken
        from unittest.mock import Mock

        tokens = list(range(8193))
        client = SimpleNamespace(embeddings=SimpleNamespace(create=Mock(side_effect=[
            SimpleNamespace(data=[SimpleNamespace(embedding=[3., 4.] + [0.] * 1534)],
                            usage=SimpleNamespace(total_tokens=8191)),
            SimpleNamespace(data=[SimpleNamespace(embedding=[4., 3.] + [0.] * 1534)],
                            usage=SimpleNamespace(total_tokens=2)),
        ])))
        embedder = Ada002MemoryEmbedder(client, "text-embedding-ada-002")
        with patch.object(tiktoken, "get_encoding", return_value=SimpleNamespace(encode=lambda text: tokens)):
            vector = embedder.embed("long synthetic observation")
            self.assertEqual(vector, embedder.embed("long synthetic observation"))
        self.assertEqual(2, embedder.requests)
        self.assertEqual(8193, embedder.total_tokens)
        self.assertEqual([tokens[:8191]], client.embeddings.create.call_args_list[0].kwargs["input"])
        self.assertEqual([tokens[8191:]], client.embeddings.create.call_args_list[1].kwargs["input"])
        self.assertAlmostEqual(1., math.sqrt(sum(v * v for v in vector)))
        self.assertAlmostEqual((3 * 8191 + 4 * 2) / (4 * 8191 + 3 * 2), vector[0] / vector[1])

    def test_nomic_condition_requires_frozen_digest(self):
        memory = SimpleNamespace(entries=[{}] * 3, validate_embedding_identity=lambda: None,
                                 embedding_spec={"provider": "ollama", "model": "nomic-embed-text"})
        with patch("responsivegpt.application.dilu_memory.DiLuMemory.load", return_value=memory):
            with self.assertRaisesRegex(ValueError, "digest"):
                load_baseline_memory("dilu_style_nomic_embed_text", "fixture", 3)
            memory.embedding_spec["model_digest"] = "frozen-test-digest"
            self.assertIs(memory, load_baseline_memory("dilu_style_nomic_embed_text", "fixture", 3))

    def test_embedding_matrix_checks_each_arm_and_does_not_require_zero_shot_memory(self):
        path = Path("src/responsivegpt/experiments/configs/paper_dilu_embedding_hypothesis_v1.json")
        jobs = expand_jobs(load_config(path))
        self.assertEqual(27, len(jobs))
        for job in jobs:
            self.assertEqual(25, job.extra_args["dilu_decision_interval_frames"])
            self.assertEqual(0, job.use_planning_thread)
            self.assertEqual(0, job.use_retriever)
            if job.baseline_variant == "dilu_style_zero_shot":
                self.assertEqual("", job.extra_args["dilu_memory_path"])
                self.assertEqual(0, job.extra_args["dilu_few_shot_num"])
        def validate(variant, path, shots):
            if variant == "dilu_style_zero_shot":
                return None
            if variant == "dilu_style_ada002_hypothesis":
                raise FileNotFoundError("fixture missing Ada memory")
            return SimpleNamespace(validate_evaluation_recordings=lambda *a, **k: None)
        with patch("responsivegpt.application.dilu_baseline.load_baseline_memory", side_effect=validate):
            report = audit_config(path)
        self.assertEqual("fail", report["status"])
        self.assertEqual(3, report["issues"].count("fixture missing Ada memory"))
        self.assertNotIn("unapproved", report["role"])

    def test_paper_audit_rejects_physics_proxy_even_at_formal_path(self):
        model = SimpleNamespace(training_metadata={"label_sources": ["physical_proxy"]})
        with patch("responsivegpt.application.baselines.SimpleRiskModel.load", return_value=model):
            report = audit_config(Path("src/responsivegpt/experiments/configs/paper_strong_baselines_v1.json"))
        self.assertEqual("fail", report["status"])
        self.assertEqual(3, report["issues"].count("physical_proxy model is diagnostic only"))


if __name__ == "__main__":
    unittest.main()
