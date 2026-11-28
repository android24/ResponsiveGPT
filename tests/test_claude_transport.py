"""Recorded HTTP fixtures only; never a live provider compatibility claim."""

from copy import deepcopy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import httpx
from openai import APIStatusError

from responsivegpt.application.action_contract import action_generation_settings
from responsivegpt.infrastructure.anthropic_messages import AnthropicMessagesClient
from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel, LLMBudgetExceeded


MODEL = "claude-sonnet-4-5-20250929"


def response():
    return {"model": MODEL, "content": [{"type": "text", "text": "#### 1"}],
            "usage": {"input_tokens": 5, "output_tokens": 3, "cache_read_input_tokens": 2,
                      "cache_creation_input_tokens": 4}}


class ClaudeTransportTests(unittest.TestCase):
    def model(self, body=None, status=200):
        llm = JiekouChatModel(api_key="offline-fixture", base_url="https://api.jiekou.ai/openai",
            primary_model=MODEL, transport="anthropic_messages", anthropic_base_url="https://api.jiekou.ai/anthropic",
            max_retries=0, cache_enabled=False, seed=123)
        self.addCleanup(llm.client.close)
        self.addCleanup(llm.anthropic_client.client.close)
        calls = []
        def handle(request):
            calls.append(request)
            return httpx.Response(status, json=deepcopy(response() if body is None else body))
        client = httpx.Client(transport=httpx.MockTransport(handle))
        self.addCleanup(client.close)
        llm.anthropic_client.client = client
        return llm, calls

    def test_fewshot_roles_and_explicit_thinking_control(self):
        llm, calls = self.model()
        messages = [{"role": "system", "content": "original system"},
                    {"role": "user", "content": "historical question"},
                    {"role": "assistant", "content": "historical answer #### 4"},
                    {"role": "user", "content": "current question"}]
        self.assertEqual("#### 1", llm.complete_messages(messages))
        request = calls[0]
        payload = json.loads(request.content)
        self.assertEqual("https://api.jiekou.ai/anthropic/v1/messages", str(request.url))
        self.assertEqual(messages[1:], payload["messages"])
        self.assertEqual(messages[0]["content"], payload["system"])
        self.assertEqual({"type": "disabled"}, payload["thinking"])
        self.assertFalse(payload["stream"])
        self.assertEqual(2000, payload["max_tokens"])
        self.assertNotIn("seed", payload)
        self.assertNotIn("max_completion_tokens", payload)

    def test_usage_includes_cache_reads_and_writes_and_survives_resume(self):
        llm, _ = self.model()
        with llm.usage_context("reactive"):
            llm.complete_messages([{"role": "user", "content": "fixture"}])
        usage = llm.usage_summary()["reactive"]
        self.assertEqual(14, usage["total_tokens"])
        self.assertEqual(11, usage["prompt_tokens"])
        self.assertEqual(2, usage["cached_tokens"])
        self.assertEqual({MODEL: 1}, usage["reported_models"])
        state = llm.export_usage_state()
        llm.import_usage_state(state)
        self.assertEqual(usage, llm.usage_summary()["reactive"])

    def test_budget_blocks_before_next_native_http_request(self):
        llm, calls = self.model()
        llm.configure_budget("reactive", max_attempts=1)
        with llm.usage_context("reactive"):
            llm.complete_messages([{"role": "user", "content": "fixture"}])
            with self.assertRaises(LLMBudgetExceeded):
                llm.complete_messages([{"role": "user", "content": "next"}])
        self.assertEqual(1, len(calls))

    def test_failed_provider_call_never_retries_or_changes_model(self):
        llm, calls = self.model({"error": {"type": "not_found_error", "message": "MODEL_NOT_FOUND"}}, 404)
        with self.assertRaises(APIStatusError):
            llm.complete_messages([{"role": "user", "content": "fixture"}])
        self.assertEqual(1, len(calls))
        self.assertEqual(1, llm.usage_summary()["unclassified"]["failures"])

    def test_protocol_violations_keep_spent_usage_and_stop_without_json_repair(self):
        for mutation in ("thinking", "model", "usage"):
            body = response()
            if mutation == "thinking":
                body["content"].insert(0, {"type": "thinking", "thinking": "fixture"})
            elif mutation == "model":
                body["model"] = "unexpected-alias"
            else:
                del body["usage"]
            with self.subTest(mutation=mutation):
                llm, calls = self.model(body)
                with self.assertRaisesRegex(ValueError, "protocol checks"):
                    llm.complete_json("system", "user")
                usage = llm.usage_summary()["unclassified"]
                self.assertEqual(1, usage["attempts"])
                self.assertEqual(1, usage["protocol_failures"])
                if mutation != "usage":
                    self.assertEqual(14, usage["total_tokens"])
                self.assertEqual(1, len(calls))

    def test_json_repair_is_counted_as_an_additional_native_request(self):
        """W2 preserves invalid raw output and forbids unrequested repair calls."""
        llm, calls = self.model()
        reply = response()
        reply["content"][0]["text"] = '{"action_id":1}'
        responses = iter([response(), reply])
        client = httpx.Client(transport=httpx.MockTransport(lambda request: (
            calls.append(request) or httpx.Response(200, json=next(responses)))))
        self.addCleanup(client.close)
        llm.anthropic_client.client.close()
        llm.anthropic_client.client = client
        with self.assertRaises(ValueError):llm.complete_json("system", "user")
        self.assertEqual(1, len(calls))
        self.assertEqual(14, llm.usage_summary()["unclassified"]["total_tokens"])
        self.assertEqual('invalid_response',llm.request_ledger.rows()[0]['state'])

    def test_wrong_route_fallback_or_retry_configuration_fails_before_requests(self):
        for options in ({}, {"transport": "anthropic_messages", "max_retries": 1},
                        {"transport": "anthropic_messages", "max_retries": 0, "fallback_model": "gpt-4.1-mini"},
                        {"transport": "anthropic_messages", "max_retries": 0,
                         "anthropic_base_url": "https://unapproved.example/anthropic"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                JiekouChatModel(api_key="fixture", base_url="https://api.jiekou.ai/openai",
                                primary_model=MODEL, **options)

    def test_generation_metadata_does_not_claim_claude_sampling_seed(self):
        llm, _ = self.model()
        generation = action_generation_settings(llm, dilu=True)
        self.assertIsNone(generation["seed"])
        self.assertFalse(generation["seed_supported"])
        self.assertEqual("disabled", generation["thinking_mode_requested"])
        self.assertEqual("/anthropic", generation["endpoint_path"])


if __name__ == "__main__":
    unittest.main()
