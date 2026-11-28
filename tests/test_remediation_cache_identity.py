from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from responsivegpt.application.planning_service import PlanningService
from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel

KW = dict(
    dataset="highd",
    driver_type="balanced",
    feedback="",
    planning_interval=20,
    current_frame=1,
    time_horizon_s=3,
    recent_scene_summaries="[]",
    recent_safety_summaries="[]",
    recent_decision_summaries="[]",
    current_safety_snapshot="{}",
)


class Chat:
    def __init__(self, name):
        self.name = name
        self.calls = 0

    def call_identity(self, **kw):
        return dict(model=self.name, protocol="stub_v1", **kw)

    def complete_json(self, *args):
        self.calls += 1
        return {
            "risk_forecast":{"risk_level":"low"}, "confidence":0.8,
            "recommended_strategy": {"strategy": "yield", "rationale": self.name},
            "diagnostics": {"fallback": False},
        }


class CacheTests(unittest.TestCase):
    def test_embedding_endpoint_and_normalization_isolate_vector_and_rag_caches(self):
        from responsivegpt.infrastructure.embed_ollama import OllamaEmbedder
        from responsivegpt.infrastructure.hybrid_retriever import HybridRetriever

        with tempfile.TemporaryDirectory() as tmp:
            a = OllamaEmbedder("http://audit.invalid/A", "fixture", cache_dir=tmp)
            b = OllamaEmbedder("http://audit.invalid/B", "fixture", cache_dir=tmp)
            a._request_embedding = Mock(return_value=[3.0, 4.0])
            b._request_embedding = Mock(return_value=[4.0, 3.0])
            self.assertEqual([0.6, 0.8], a.embed("text"))
            a.embed("text")
            self.assertEqual([0.8, 0.6], b.embed("text"))
            b.embed("text")
            self.assertEqual(1, a._request_embedding.call_count)
            self.assertEqual(1, b._request_embedding.call_count)
            kb = SimpleNamespace(docs=[])
            self.assertNotEqual(
                HybridRetriever(kb, a).retrieval_fingerprint,
                HybridRetriever(kb, b).retrieval_fingerprint,
            )
            old = a._cache_key("text")
            a.normalize = False
            self.assertNotEqual(old, a._cache_key("text"))

    def test_planning_outer_cache_does_not_cross_model_and_preserves_same_identity_hits(
        self,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Chat("A"), Chat("B")
            PlanningService(a, cache_dir=tmp).plan(**KW)
            service = PlanningService(b, cache_dir=tmp)
            result = service.plan(**KW)
            self.assertEqual("B", result["recommended_strategy"]["rationale"])
            service.plan(**KW)
            self.assertTrue(service.last_cache_hit)
            self.assertEqual((1, 1), (a.calls, b.calls))

    def test_unidentified_custom_chat_cannot_share_persistent_cache(self):
        class Anonymous:
            def __init__(self):
                self.calls = 0

            def complete_json(self, *args):
                self.calls += 1
                return {"diagnostics": {"fallback": False}}

        with tempfile.TemporaryDirectory() as tmp:
            x = Anonymous()
            s = PlanningService(x, cache_dir=tmp)
            s.plan(**KW)
            s.plan(**KW)
            self.assertEqual(2, x.calls)

    def test_generation_endpoint_scope_are_part_of_both_llm_cache_interfaces(self):
        a = JiekouChatModel(
            api_key="synthetic-only",
            base_url="https://audit.invalid/routeA",
            primary_model="test",
            cache_enabled=False,
        )
        b = JiekouChatModel(
            api_key="synthetic-only",
            base_url="https://audit.invalid/routeB",
            primary_model="test",
            cache_enabled=False,
        )
        self.assertNotEqual(a._cache_key("s", "u"), b._cache_key("s", "u"))
        before = a._cache_key("s", "u")
        a.seed = 1
        self.assertNotEqual(before, a._cache_key("s", "u"))
        before = a._cache_key("s", "u")
        a.max_completion_tokens += 1
        self.assertNotEqual(before, a._cache_key("s", "u"))
        before = a._cache_key("s", "u")
        a.cache_scope = {"user_id": "B", "profile_version": 2}
        self.assertNotEqual(before, a._cache_key("s", "u"))

    def test_real_json_and_messages_cache_interfaces_isolate_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            clients = []
            for endpoint, label in (("A", "A"), ("B", "B")):
                c = JiekouChatModel(
                    api_key="synthetic-only",
                    base_url="https://audit.invalid/" + endpoint,
                    primary_model="test",
                    cache_dir=tmp,
                )
                response = SimpleNamespace(
                    usage=SimpleNamespace(
                        prompt_tokens=2, completion_tokens=2, total_tokens=4
                    ),
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(
                                content='{"origin":"' + label + '"}'
                            )
                        )
                    ],
                )
                c.client.chat.completions.create = Mock(return_value=response)
                clients.append(c)
            for index, c in enumerate(clients):
                self.assertEqual("AB"[index], c.complete_json("s", "u")["origin"])
                self.assertEqual("AB"[index], c.complete_json("s", "u")["origin"])
                self.assertTrue(c.last_cache_hit)
                messages = [{"role": "user", "content": "fixture"}]
                self.assertIn("AB"[index], c.complete_messages(messages))
                c.complete_messages(messages)
                self.assertTrue(c.last_cache_hit)
                self.assertEqual(2, c.client.chat.completions.create.call_count)

    def test_rag_complete_profile_and_knowledge_identity_retain_legal_hits(self):
        from responsivegpt.rag.rag_orchestrator import RAGOrchestrator
        from responsivegpt.domain.models import SceneState

        retriever = SimpleNamespace(
            retrieval_fingerprint="kb1", retrieve_docs_for_rag=Mock(return_value=[])
        )
        scene = SceneState("highD", 20, 50, False, 9999, "none", False, frame_index=1)
        with tempfile.TemporaryDirectory() as tmp:
            rag = RAGOrchestrator(retriever, cache_dir=tmp)
            profile = {
                "user_id": "A",
                "global": {"risk_sensitivity": 0.5},
                "longitudinal": {"preferred_time_headway": 2},
            }
            kwargs = dict(dataset="highd", scene=scene, profile=profile)
            rag.run(**kwargs)
            rag.run(**kwargs)
            self.assertTrue(rag.last_cache_hit)
            profile["longitudinal"]["preferred_time_headway"] = 2.1
            rag.run(**kwargs)
            retriever.retrieval_fingerprint = "kb2"
            rag.run(**kwargs)
            profile["user_id"] = "B"
            rag.run(**kwargs)
            self.assertEqual(4, retriever.retrieve_docs_for_rag.call_count)

    def test_endpoint_identity_does_not_expose_credentials_but_keeps_route(self):
        from responsivegpt.application.call_identity import endpoint_identity

        x = endpoint_identity(
            "https://name:password@EXAMPLE.com:8443/v1/?api_key=private&route=A#fragment"
        )
        self.assertNotIn("private", str(x))
        self.assertNotIn("password", str(x))
        self.assertIn("A", str(x))
        self.assertEqual("example.com", x["host"])

    def test_private_context_and_protocol_change_invalidate_planning_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            x = Chat("A")
            s = PlanningService(x, cache_dir=tmp)
            for scope in (
                {"user_id": "A", "profile_version": 0},
                {"user_id": "B", "profile_version": 0},
                {"user_id": "B", "profile_version": 1},
                {"user_id": "B", "profile_version": 1, "protocol": "next"},
            ):
                s.plan(**KW, cache_context=scope)
            self.assertEqual(4, x.calls)
