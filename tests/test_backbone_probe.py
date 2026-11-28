"""Public bounded probes and their paid-pilot gate, with recorded HTTP only."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx

from responsivegpt.experiments.action_pilot import run_acceptance
from responsivegpt.experiments.probe_action_backbone import run_probe, validate_probe
from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel


PROFILE = {"family": "claude", "model": "claude-sonnet-4-5-20250929", "transport": "anthropic_messages",
           "base_url": "https://api.jiekou.ai/openai", "anthropic_base_url": "https://api.jiekou.ai/anthropic",
           "profile_sha256": "fixed-profile"}


class BackboneProbeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = Path(self.tmp.name) / "probe"
        self.profile_patch = patch("responsivegpt.experiments.probe_action_backbone.load_backbone_profile",
                                   return_value=deepcopy(PROFILE))
        self.profile_patch.start()
        self.addCleanup(self.profile_patch.stop)
        env = patch("responsivegpt.experiments.probe_action_backbone.load_private_env",
                    return_value={"JIEKOU_API_KEY": "recorded-fixture-not-a-secret"})
        env.start()
        self.addCleanup(env.stop)
        self.requests = []

    def factory(self, *, status=200, invalid=False):
        def create(**kwargs):
            model = JiekouChatModel(**kwargs)
            def handler(request):
                self.requests.append(request)
                text = "invalid fixture output" if invalid else ('{"action_id":4}' if len(self.requests) == 1 else "Slow down. #### 4")
                return httpx.Response(status, json={"model": PROFILE["model"],
                    "content": [{"type": "text", "text": text}],
                    "usage": {"input_tokens": 30, "output_tokens": 5}})
            model.anthropic_client.client.close()
            model.anthropic_client.client = httpx.Client(transport=httpx.MockTransport(handler))
            return model
        return create

    def test_offline_never_constructs_model_or_loads_credentials(self):
        with patch("responsivegpt.experiments.probe_action_backbone.load_private_env") as env:
            self.assertEqual("offline_only", run_probe("profile", self.output)["status"])
            env.assert_not_called()
        self.assertFalse((self.output / "result.json").exists())

    def test_two_wire_requests_preserve_caps_and_pass_live_artifact_validation(self):
        result = run_probe("profile", self.output, allow_model_requests=True, model_factory=self.factory())
        self.assertEqual("passed", result["status"])
        self.assertEqual(2, result["wire_requests"])
        for request in self.requests:
            payload = json.loads(request.content)
            self.assertLessEqual(len(request.content), 4096)
            self.assertEqual(256, payload["max_tokens"])
            self.assertEqual({"type": "disabled"}, payload["thinking"])
            self.assertNotIn("seed", payload)
        self.assertEqual("passed", validate_probe(self.output / "result.json", "profile")["status"])
        self.assertFalse(result["formal_evaluation_completed"])

    def test_http_error_stops_after_first_attempt_and_preserves_ledger(self):
        result = run_probe("profile", self.output, allow_model_requests=True, model_factory=self.factory(status=404))
        self.assertEqual("failed", result["status"])
        self.assertEqual(1, len(self.requests))
        self.assertTrue((self.output / "request_01.json").exists())
        self.assertFalse((self.output / "request_02.json").exists())
        self.assertEqual(404, result["error"]["http_status"])
        with self.assertRaises(ValueError):
            validate_probe(self.output / "result.json", "profile")

    def test_invalid_action_output_does_not_request_repair(self):
        result = run_probe("profile", self.output, allow_model_requests=True, model_factory=self.factory(invalid=True))
        self.assertEqual("failed", result["status"])
        self.assertEqual(1, len(self.requests))
        self.assertEqual(35, result["usage"]["protocol_probe"]["total_tokens"])

    def test_wire_budget_fails_before_transport(self):
        with patch("responsivegpt.experiments.probe_action_backbone.MAX_BODY_BYTES", 10):
            result = run_probe("profile", self.output, allow_model_requests=True, model_factory=self.factory())
        self.assertEqual("failed", result["status"])
        self.assertEqual([], self.requests)
        self.assertEqual(0, result["wire_requests"])

    def test_rerun_and_stale_or_modified_evidence_are_rejected(self):
        run_probe("profile", self.output, allow_model_requests=True, model_factory=self.factory())
        with self.assertRaises(FileExistsError):
            run_probe("profile", self.output, allow_model_requests=True, model_factory=self.factory())
        with patch("responsivegpt.experiments.probe_action_backbone.transport_sources", return_value={}):
            with self.assertRaises(ValueError):
                validate_probe(self.output / "result.json", "profile")
        path = self.output / "result.json"
        result = json.loads(path.read_text())
        result["usage"]["protocol_probe"]["protocol_failures"] = 1
        path.write_text(json.dumps(result))
        with self.assertRaises(ValueError):
            validate_probe(path, "profile")

    def test_paid_claude_pilot_requires_probe_before_output_or_execution(self):
        with patch("responsivegpt.experiments.backbone_profiles.load_backbone_profile", return_value=PROFILE):
            with self.assertRaisesRegex(ValueError, "compatibility probe"):
                run_acceptance("missing", [], self.output, allow_model_requests=True, backbone_profile="profile")
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
