"""Offline budget and native-adapter contracts; no model requests are issued."""

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from responsivegpt.application.dilu_protocol import DiLuExperience
from responsivegpt.experiments.build_dilu_memory import embedding_request_plan, reembed_memory
from responsivegpt.experiments.import_dilu_seed import write_artifact
from responsivegpt.experiments.run_dilu_native import LegacyCallBudget, NativeAgent
from responsivegpt.infrastructure.dilu_embedder import Ada002MemoryEmbedder, OllamaMemoryEmbedder
from responsivegpt.infrastructure.embed_ollama import EmbeddingError
from tests.test_dilu_completion import memory_payload


class EmbeddingBudgetTests(unittest.TestCase):
    def setUp(self):
        self.client = SimpleNamespace(embeddings=SimpleNamespace(create=Mock(return_value=SimpleNamespace(
            data=[SimpleNamespace(embedding=[1.] + [0.] * 1535)], usage=SimpleNamespace(total_tokens=4)))))
        self.embedder = Ada002MemoryEmbedder(self.client, "text-embedding-ada-002")
        self.tokenizer = patch("tiktoken.get_encoding", return_value=SimpleNamespace(encode=lambda text: [1, 2, 3, 4]))
        self.tokenizer.start()
        self.addCleanup(self.tokenizer.stop)

    def test_request_cap_blocks_before_extra_request_and_cached_reads_are_free(self):
        self.embedder.max_requests = 1
        vector = self.embedder.embed("scene one")
        self.assertEqual(vector, self.embedder.embed("scene one"))
        with self.assertRaisesRegex(EmbeddingError, "request budget"):
            self.embedder.embed("scene two")
        self.assertEqual(1, self.client.embeddings.create.call_count)
        self.assertEqual(1, self.embedder.requests)
        self.assertEqual(4, self.embedder.input_tokens_submitted)

    def test_input_cap_blocks_before_any_request(self):
        self.embedder.max_input_tokens = 3
        with self.assertRaisesRegex(EmbeddingError, "input-token budget"):
            self.embedder.embed("scene")
        self.client.embeddings.create.assert_not_called()
        self.assertEqual(0, self.embedder.requests)
        self.assertEqual(0, self.embedder.input_tokens_submitted)

    def test_local_request_cap_blocks_before_metadata_or_embedding_network(self):
        embedder = OllamaMemoryEmbedder("http://localhost:11434", "nomic-embed-text")
        embedder.max_requests = embedder.requests = 1
        embedder.session = Mock()
        with self.assertRaisesRegex(EmbeddingError, "local embedding request budget"):
            embedder._request_embedding("another public scene")
        embedder.session.get.assert_not_called()
        embedder.session.post.assert_not_called()

    def test_failed_rebuild_records_attempt_without_formal_artifact_or_automatic_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, output = root / "source.json", root / "rebuilt.json"
            write_artifact(source, memory_payload())
            before = source.read_bytes()
            error = RuntimeError("controlled provider failure")
            error.status_code = 404
            self.client.embeddings.create.side_effect = error
            with self.assertRaises(RuntimeError):
                reembed_memory(source, output, embedder=self.embedder, provider="openai",
                               model="text-embedding-ada-002")
            ledger = json.loads(output.with_suffix(".failed.json").read_text())
            self.assertEqual(1, ledger["requests"])
            self.assertEqual(4, ledger["input_tokens_submitted"])
            self.assertEqual([], ledger["completed_entry_ids"])
            self.assertEqual(404, ledger["http_status"])
            self.assertFalse(ledger["automatic_retry"])
            self.assertFalse(output.exists())
            self.assertEqual(before, source.read_bytes())
            with self.assertRaisesRegex(FileExistsError, "prior failed request ledger"):
                reembed_memory(source, output, embedder=self.embedder, provider="openai",
                               model="text-embedding-ada-002")
            self.assertEqual(1, self.client.embeddings.create.call_count)

    def test_plan_rejects_underfunded_token_budget_without_model_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.json"
            write_artifact(source, memory_payload())
            with self.assertRaisesRegex(ValueError, "exceeds"):
                embedding_request_plan(source, provider="openai", model="text-embedding-ada-002",
                                       max_requests=1, max_input_tokens=3)
            plan = embedding_request_plan(source, provider="openai", model="text-embedding-ada-002",
                                          max_requests=1, max_input_tokens=4)
            self.assertEqual(1, plan["expected_requests"])
            self.assertEqual(4, plan["expected_input_tokens"])
            self.assertFalse(plan["execution_authorized"])
            self.client.embeddings.create.assert_not_called()


class NativeBudgetTests(unittest.TestCase):
    def setUp(self):
        self.model = Mock(return_value=SimpleNamespace(content="#### 1"))
        self.model.max_tokens = 32
        self.model.stream.return_value = iter([SimpleNamespace(content="#### 1")])
        self.messages = [SimpleNamespace(content="scene")]
        tokenizer = patch("tiktoken.get_encoding", return_value=SimpleNamespace(encode=lambda text: [1, 2]))
        tokenizer.start()
        self.addCleanup(tokenizer.stop)

    def test_stream_and_repair_share_one_request_limit(self):
        budget = LegacyCallBudget(self.model, attempts=1, tokens=1000)
        self.assertEqual(1, len(list(budget.stream(self.messages))))
        with self.assertRaisesRegex(RuntimeError, "budget exhausted"):
            budget(self.messages)
        self.model.assert_not_called()
        self.model.stream.assert_called_once()
        self.assertEqual(0, self.model.max_retries)
        self.assertEqual(1, budget.successes)
        self.assertEqual(1, budget.attempts)

    def test_insufficient_reservation_blocks_without_request(self):
        budget = LegacyCallBudget(self.model, attempts=1, tokens=161)
        with self.assertRaisesRegex(RuntimeError, "budget exhausted"):
            list(budget.stream(self.messages))
        self.model.stream.assert_not_called()
        self.assertEqual(0, budget.attempts)
        self.assertEqual(0, budget.reserved_tokens)

    def test_transport_failure_consumes_attempt_without_retry(self):
        self.model.side_effect = TimeoutError("fixture timeout")
        budget = LegacyCallBudget(self.model, attempts=1, tokens=1000)
        with self.assertRaises(TimeoutError):
            budget(self.messages)
        with self.assertRaisesRegex(RuntimeError, "budget exhausted"):
            budget(self.messages)
        self.model.assert_called_once()
        self.assertEqual(1, budget.failures)
        self.assertEqual(162, budget.reserved_tokens)
        self.assertIsNone(budget.usage()["provider_reported_tokens"])

    def test_repeated_scenes_keep_actual_collision_decision_index(self):
        experience = DiLuExperience("identical scene", "question", "#### 1", 1, (1, 4))
        agent = NativeAgent(SimpleNamespace(llm=None), SimpleNamespace(llm=None), None, root=Path("unused"))
        candidate = {"scenario_description": "identical scene", "human_question": "question",
                     "llm_response": "#### 4", "action": 1}
        with patch("responsivegpt.experiments.run_dilu_native._runner_reflection", return_value=[candidate]):
            result = agent.finish_episode([experience, experience, experience], outcome="collision", collision_index=2)
        actual = result["candidates"][0]
        self.assertEqual(2, actual["decision_index"])
        self.assertEqual(1, actual["action"])
        self.assertEqual(1, actual["original_action"])
        self.assertEqual(4, actual["corrected_action"])


if __name__ == "__main__":
    unittest.main()
