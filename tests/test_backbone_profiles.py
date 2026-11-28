"""Offline preparation must never grant execution consent or mutate private settings."""

from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from responsivegpt.experiments.action_pilot import run_acceptance
from responsivegpt.experiments.backbone_profiles import (
    acceptance_config, applied_profile, load_backbone_profile, profile_environment,
)
from responsivegpt.experiments.config_loader import load_config
from responsivegpt.experiments.experiment_fingerprint import METHOD_VERSION
from responsivegpt.experiments.experiment_matrix import expand_jobs
from responsivegpt.interface.experiment_builder import build_service


BASE = "src/responsivegpt/experiments/configs/pilots/action_native_acceptance_gpt41mini_v25.json"
GPT = "config/action_backbone_gpt_v1.json"
CLAUDE = "config/action_backbone_claude_v1.json"


class BackboneProfileTests(unittest.TestCase):
    def test_profiles_freeze_one_seed_but_two_explicit_model_families(self):
        gpt, claude = load_backbone_profile(GPT), load_backbone_profile(CLAUDE)
        self.assertEqual(gpt["memory_sha256"], claude["memory_sha256"])
        self.assertEqual(gpt["embedding_model_digest"], claude["embedding_model_digest"])
        self.assertNotEqual(gpt["family"], claude["family"])
        self.assertEqual("0", profile_environment(claude)["LLM_MAX_RETRIES"])

    def test_floating_claude_alias_or_changed_memory_fails_before_execution(self):
        source = json.loads(Path(CLAUDE).read_bytes())
        for changes in ({"model": "claude-sonnet-latest"}, {"memory_sha256": "a" * 64},
                        {"thinking_mode": "adaptive"}, {"anthropic_base_url": "https://other.example/anthropic"}):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "profile.json"
                path.write_text(json.dumps({**source, **changes}))
                with self.assertRaises(ValueError):
                    load_backbone_profile(path)

    def test_environment_is_restored_even_when_preflight_raises(self):
        profile = load_backbone_profile(CLAUDE)
        keys = profile_environment(profile)
        before = {key: os.environ.get(key) for key in keys}
        with self.assertRaises(RuntimeError):
            with applied_profile(profile):
                self.assertEqual(profile["model"], os.environ["CHEAP_MODEL"])
                raise RuntimeError("fixture failure")
        self.assertEqual(before, {key: os.environ.get(key) for key in keys})

    def test_new_config_retains_six_bounded_jobs_and_does_not_relabel_source(self):
        source = load_config(BASE)
        before = deepcopy(source)
        config = acceptance_config(source, load_backbone_profile(CLAUDE))
        self.assertEqual(before, source)
        self.assertEqual(METHOD_VERSION, config["acceptance"]["method_version"])
        self.assertNotEqual(source["name"], config["name"])
        self.assertEqual(6, len(expand_jobs(config)))
        self.assertTrue(config["defaults"]["stop_on_failure"])

    def test_offline_profile_preflight_cannot_launch_paid_jobs(self):
        def preflight(config_path, bundle_paths):
            self.assertEqual("claude-sonnet-4-5-20250929", os.environ["CHEAP_MODEL"])
            self.assertEqual("anthropic_messages", load_config(config_path)["acceptance"]["transport"])
            return {"offline_ready": True, "paid_execution_authorized": False}, {}
        with tempfile.TemporaryDirectory() as tmp, \
                patch("responsivegpt.experiments.action_pilot.preflight", side_effect=preflight), \
                patch("responsivegpt.experiments.action_pilot.run_matrix") as execute:
            output = Path(tmp) / "offline"
            report = run_acceptance(BASE, [], output, backbone_profile=CLAUDE)
            self.assertFalse(report["paid_execution_authorized"])
            self.assertTrue((output / "prepared_config.json").is_file())
            self.assertTrue((output / "backbone_profile.json").is_file())
            execute.assert_not_called()

    def test_existing_service_builder_uses_claude_for_both_replay_method_interfaces(self):
        profile = load_backbone_profile(CLAUDE)
        with tempfile.TemporaryDirectory() as tmp:
            service = build_service(env={**profile_environment(profile), "JIEKOU_API_KEY": "fixture"},
                template_profile_path="src/responsivegpt/data/profiles/balanced.json",
                runtime_profile_path=str(Path(tmp) / "profile.json"), model_role="cheap",
                use_trigger=False, use_profile_learner=False, use_retriever=False, dataset="ind")
            try:
                self.assertEqual(profile["model"], service.llm.primary_model)
                self.assertEqual("anthropic_messages", service.llm.transport)
                self.assertIsNone(service.llm.fallback_model)
                self.assertTrue(callable(service.llm.complete_json))
                self.assertTrue(callable(service.llm.complete_messages))
            finally:
                service.llm.client.close()
                service.llm.anthropic_client.client.close()


if __name__ == "__main__":
    unittest.main()
