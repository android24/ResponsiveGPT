"""Synthetic four-arm examples, not real annotations or benchmark outcomes."""

from copy import deepcopy
import unittest

from responsivegpt.application.action_contract import ACTION_INPUT_PROTOCOL
from responsivegpt.evaluation.cross_family_actions import evaluate_cross_family
from tests.test_dilu_completion import action_fixtures


def fixtures():
    labels, base = action_fixtures()
    outputs = []
    for family, model, transport in (("gpt", "gpt-4.1-mini", "openai_chat"),
                                     ("claude", "claude-sonnet-4-5-20250929", "anthropic_messages")):
        data = deepcopy(base)
        data.update(bundle_sha256=["a" * 64], action_input_protocol=ACTION_INPUT_PROTOCOL,
                    historical_unversioned_inputs=False,
                    comparison_scope="controlled_fixed_cadence_action_quality_not_trigger_efficiency")
        for method, artifact in data["methods"].items():
            artifact["baseline_variant"] = "responsivegpt_full" if method == "full" else "dilu_style_memory"
            artifact["runs"] = [{"dataset": "highd", "profile": "balanced", "method_controls_sha256": "d" * 64,
                "method_controls_version": "action_comparison_controls_v1",
                "generation": {"model": model, "endpoint_host": "api.jiekou.ai",
                "fallback_model": None, "transport": transport, "seed": 123 if family == "gpt" else None,
                "seed_supported": family == "gpt", "thinking_mode_requested": "not_requested" if family == "gpt" else "disabled"},
                "dilu_memory_sha256": "b" * 64,
                "dilu_embedding": {"model": "nomic-embed-text", "model_digest": "c" * 64}}]
        if family == "claude":
            for row in data["methods"]["dilu"]["predictions"]:
                row["action_id"] = 4
        outputs.append(data)
    return labels, *outputs


class CrossFamilyTests(unittest.TestCase):
    def test_compares_paired_method_effect_not_raw_model_accuracy(self):
        report = evaluate_cross_family(*fixtures(), bootstrap_samples=100)
        self.assertTrue(report["all_four_arms_full_coverage"])
        item = report["conditions"][0]
        self.assertEqual({"gpt": 1., "claude": 0.}, item["method_effect"])
        self.assertEqual(-1., item["claude_minus_gpt_method_effect"])
        self.assertEqual([-1., -1.], item["recording_cluster_bootstrap_ci95"])
        self.assertFalse(report["formal_model_family_generalization_proven"])

    def test_missing_predictions_block_all_inference_instead_of_improving_scores(self):
        labels, gpt, claude = fixtures()
        claude["methods"]["full"]["predictions"].pop()
        report = evaluate_cross_family(labels, gpt, claude, bootstrap_samples=100)
        self.assertFalse(report["all_four_arms_full_coverage"])
        self.assertEqual([], report["conditions"])
        for family in report["family_reports"].values():
            self.assertIsNone(family["conditions"][0]["paired"][0]["recording_cluster_bootstrap_ci95"])

    def test_single_recording_cannot_produce_a_family_interaction_interval(self):
        labels, gpt, claude = fixtures()
        for task in labels["tasks"]:
            task["recording_id"] = "0"
        item = evaluate_cross_family(labels, gpt, claude, bootstrap_samples=100)["conditions"][0]
        self.assertEqual(1, item["recordings"])
        self.assertIsNone(item["recording_cluster_bootstrap_ci95"])

    def test_changing_only_full_to_claude_is_not_cross_family_method_evidence(self):
        labels, gpt, claude = fixtures()
        claude["methods"]["dilu"]["runs"][0]["generation"]["model"] = "gpt-4.1-mini"
        with self.assertRaisesRegex(ValueError, "family"):
            evaluate_cross_family(labels, gpt, claude, bootstrap_samples=100)

    def test_changed_bundle_observation_or_input_protocol_fails(self):
        for change in ("bundle", "observation", "protocol"):
            labels, gpt, claude = fixtures()
            if change == "bundle":
                claude["bundle_sha256"] = ["d" * 64]
            elif change == "observation":
                claude["methods"]["full"]["predictions"][0]["observation_sha256"] = "e" * 64
            else:
                claude["action_input_protocol"] = "unknown"
            with self.subTest(change=change), self.assertRaises(ValueError):
                evaluate_cross_family(labels, gpt, claude, bootstrap_samples=100)

    def test_changed_memory_embedding_or_provider_is_not_a_controlled_comparison(self):
        for change in ("memory", "embedding", "provider"):
            labels, gpt, claude = fixtures()
            if change == "memory":
                claude["methods"]["dilu"]["runs"][0]["dilu_memory_sha256"] = "e" * 64
            elif change == "embedding":
                claude["methods"]["dilu"]["runs"][0]["dilu_embedding"]["model_digest"] = "f" * 64
            else:
                for artifact in claude["methods"].values():
                    artifact["runs"][0]["generation"]["endpoint_host"] = "other.example"
            with self.subTest(change=change), self.assertRaises(ValueError):
                evaluate_cross_family(labels, gpt, claude, bootstrap_samples=100)

    def test_undeclared_thinking_control_or_false_claude_seed_is_rejected(self):
        for changes in ({"thinking_mode_requested": "default"}, {"seed": 123}, {"seed_supported": True}):
            labels, gpt, claude = fixtures()
            for artifact in claude["methods"].values():
                artifact["runs"][0]["generation"].update(changes)
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "thinking/seed"):
                evaluate_cross_family(labels, gpt, claude, bootstrap_samples=100)

    def test_changed_method_or_knowledge_settings_are_not_attributed_to_the_model_family(self):
        labels, gpt, claude = fixtures()
        claude["methods"]["full"]["runs"][0]["method_controls_sha256"] = "e" * 64
        with self.assertRaisesRegex(ValueError, "method settings"):
            evaluate_cross_family(labels, gpt, claude, bootstrap_samples=100)

    def test_old_exports_cannot_gain_frozen_asset_provenance_by_reexporting_now(self):
        labels, gpt, claude = fixtures()
        del gpt["methods"]["full"]["runs"][0]["method_controls_version"]
        with self.assertRaisesRegex(ValueError, "frozen execution controls"):
            evaluate_cross_family(labels, gpt, claude, bootstrap_samples=100)


if __name__ == "__main__":
    unittest.main()
