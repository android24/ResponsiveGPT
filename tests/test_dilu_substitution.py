"""Explicit backend substitution without weakening original DiLu contracts."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from responsivegpt.application.dilu_memory import DiLuMemory
from responsivegpt.experiments.run_dilu_native import (
    ORIGINAL_CHAT_MODEL, NativeChromaMemory, bind_original_chat_models,
    load_model_substitution, make_substitution_embedder,
)


RECIPE = Path("config/dilu_native_substitution_v1.json")


class ModelSubstitutionTests(unittest.TestCase):
    def test_frozen_recipe_matches_existing_21_entry_local_seed(self):
        recipe = load_model_substitution(RECIPE)
        memory = DiLuMemory.load(recipe["memory_path"])
        self.assertEqual(21, len(memory.entries))
        self.assertEqual(recipe["memory_sha256"], memory.artifact_sha256)
        self.assertEqual(recipe["embedding"], memory.embedding_spec)
        self.assertEqual("gpt-4.1-mini", recipe["driver_model"])
        self.assertEqual(recipe["driver_model"], recipe["reflection_model"])
        self.assertFalse(recipe["official_reproduction"])
        self.assertEqual(64, len(recipe["recipe_sha256"]))

    def test_incomplete_or_mislabelled_substitution_recipe_fails(self):
        source = json.loads(RECIPE.read_text())
        for change in ({"official_reproduction": True}, {"driver_model": ""},
                       {"memory_sha256": "changed"}, {"upstream_commit": "other"},
                       {"embedding": {**source["embedding"], "model_digest": ""}}):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "recipe.json"
                path.write_text(json.dumps({**source, **change}))
                with self.assertRaises(ValueError):
                    load_model_substitution(path)

    def test_original_mode_never_silently_accepts_nomic(self):
        recipe = load_model_substitution(RECIPE)
        with self.assertRaisesRegex(ValueError, "Ada002"):
            NativeChromaMemory(recipe["memory_path"], "unused", Mock(), max_queries=1)

    def test_changed_memory_or_embedding_is_rejected_before_backend_initialization(self):
        for field, value in (("memory_sha256", "a" * 64), ("embedding", {"model": "wrong"})):
            with self.subTest(field=field):
                recipe = load_model_substitution(RECIPE)
                recipe[field] = value
                embedder = Mock()
                with self.assertRaisesRegex(ValueError, "differs from the frozen recipe"):
                    NativeChromaMemory(recipe["memory_path"], "unused", embedder,
                                       max_queries=1, substitution=recipe)
                embedder.embed.assert_not_called()

    def test_local_embedder_preserves_digest_and_preprocessing_without_requests(self):
        recipe = load_model_substitution(RECIPE)
        with patch("requests.Session") as session:
            embedder = make_substitution_embedder(recipe, {})
            self.assertEqual(recipe["embedding"]["model_digest"], embedder.expected_digest)
            self.assertEqual("nomic-embed-text", embedder.model)
            self.assertEqual(0, embedder.max_retries)
            self.assertEqual(0, embedder.max_chars)
            self.assertFalse(embedder.normalize)
            session.return_value.get.assert_not_called()
            session.return_value.post.assert_not_called()

    def test_substitution_cannot_upload_embeddings_to_a_remote_host(self):
        recipe = load_model_substitution(RECIPE)
        with patch("responsivegpt.experiments.run_dilu_native.make_memory_embedder") as factory:
            with self.assertRaisesRegex(ValueError, "local embeddings only"):
                make_substitution_embedder(recipe, {"OLLAMA_BASE_URL": "https://remote.example"})
            factory.assert_not_called()

    def test_driver_and_hardcoded_reflector_are_both_rebound_without_other_parameter_changes(self):
        driver = SimpleNamespace(llm=SimpleNamespace(model_name=ORIGINAL_CHAT_MODEL, temperature=0.,
                                                    max_tokens=2000, request_timeout=60, streaming=True))
        reflector = SimpleNamespace(llm=SimpleNamespace(model_name=ORIGINAL_CHAT_MODEL, temperature=0.,
                                                       max_tokens=1000, request_timeout=60, streaming=False))
        before = [deepcopy(vars(a.llm)) for a in (driver, reflector)]
        recipe = load_model_substitution(RECIPE)
        bind_original_chat_models(driver, reflector, recipe)
        for agent, original in zip((driver, reflector), before):
            self.assertEqual({**original, "model_name": "gpt-4.1-mini"}, vars(agent.llm))

    def test_original_binding_stays_explicit_when_no_recipe_is_selected(self):
        driver = SimpleNamespace(llm=SimpleNamespace(model_name="different"))
        bind_original_chat_models(driver, None)
        self.assertEqual(ORIGINAL_CHAT_MODEL, driver.llm.model_name)


if __name__ == "__main__":
    unittest.main()
