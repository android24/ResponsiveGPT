import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import os
from dataclasses import replace
from unittest.mock import patch

from responsivegpt.application.planning_service import PlanningService
from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel
from tests.test_remediation_cache_identity import KW
from tests.response_fixtures import planning_fixture


class RuntimeBoundaryTests(unittest.TestCase):
    def test_live_planning_memory_reuses_only_the_same_private_context(self):
        from responsivegpt.application.planning_memory import PlanningMemory

        memory = PlanningMemory()
        scope = {
            "user_id": "A",
            "profile_hash": "p0",
            "knowledge_hash": "kb0",
            "protocol": "v1",
            "temporal_hash": "none",
        }
        self.assertFalse(memory.bind_identity(scope))
        self.assertTrue(
            memory.update(
                planning_fixture({"staleness_control": {"valid_for_frames": 20}}), 100
            )
        )
        self.assertTrue(memory.to_reactive_hint(101))
        self.assertFalse(memory.bind_identity(dict(scope)))
        self.assertTrue(memory.to_reactive_hint(102))
        for change in (
            {"user_id": "B"},
            {"profile_hash": "p1"},
            {"knowledge_hash": "kb1"},
            {"protocol": "v2"},
            {"temporal_hash": "expired"},
        ):
            memory.bind_identity(scope)
            memory.update(
                planning_fixture({"staleness_control": {"valid_for_frames": 20}}), 100
            )
            self.assertTrue(memory.bind_identity({**scope, **change}))
            self.assertEqual("", memory.to_reactive_hint(101))
            self.assertEqual([], memory.history)
            self.assertFalse(memory.admission(101)["hint_admitted"])

    def test_knowledge_vector_memo_and_embedding_memory_share_the_same_budget(self):
        from responsivegpt.application.runtime_resources import RunCacheBudget
        from responsivegpt.infrastructure.embed_ollama import OllamaEmbedder
        from responsivegpt.infrastructure.hybrid_retriever import HybridRetriever
        from unittest.mock import Mock

        with tempfile.TemporaryDirectory() as tmp:
            budget = RunCacheBudget(tmp, max_entries=3)
            embedder = OllamaEmbedder(
                "http://fixture.invalid", "fixture", cache_budget=budget
            )
            embedder._request_embedding = Mock(return_value=[3.0, 4.0])
            retriever = HybridRetriever(SimpleNamespace(docs=[]), embedder)
            for i in range(10):
                doc = SimpleNamespace(id=str(i), title="public KB", text=str(i))
                retriever._embed_doc(doc)
                self.assertLessEqual(
                    len(retriever._doc_embeddings) + len(embedder._memory_cache), 3
                )
            self.assertEqual(3, budget.stats()["entries"])
            before = embedder._request_embedding.call_count
            retriever._embed_doc(doc)
            self.assertEqual(before, embedder._request_embedding.call_count)

    def test_unchanged_recovery_keeps_raw_bytes_and_creates_no_duplicate_archive(self):
        from responsivegpt.interface.runner_core import (
            _prune_jsonl_to_events,
            _prune_frame_csv_to_events,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = root / "decisions.jsonl"
            table = root / "frames.csv"
            original = b'{"event_index":0, "payload":"large unchanged raw evidence"}\n'
            log.write_bytes(original)
            csv_bytes = b"event_index,frame\r\n0,100\r\n"
            table.write_bytes(csv_bytes)
            _prune_jsonl_to_events(str(log), {0})
            _prune_frame_csv_to_events(str(table), {0})
            self.assertEqual(original, log.read_bytes())
            self.assertEqual(csv_bytes, table.read_bytes())
            self.assertFalse((root / "recovery").exists())
            log.write_bytes(original + b'{"event_index":1}\n')
            _prune_jsonl_to_events(str(log), {0})
            self.assertEqual(original, log.read_bytes())
            self.assertEqual(
                original + b'{"event_index":1}\n',
                next((root / "recovery").glob("*/decisions.jsonl")).read_bytes(),
            )

    def test_plotting_projects_large_raw_records_without_changing_trigger_results(self):
        from responsivegpt.evaluation.trigger_analysis import TriggerAnalyzer

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [
                {
                    "metadata": {"event_id": "event"},
                    "scene": {"frame_index": 100},
                    "step_metrics": {"ttc_s": 4, "is_violation": False},
                    "triggers": [{"trigger_type": "risk"}],
                    "large_evidence": "x" * 100000,
                },
                {
                    "metadata": {"event_id": "event"},
                    "scene": {"frame_index": 150},
                    "step_metrics": {"ttc_s": 1, "is_violation": True},
                    "triggers": [],
                    "large_evidence": "x" * 100000,
                },
            ]
            (root / "decisions.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in rows)
            )
            analyzer = TriggerAnalyzer(str(root))
            self.assertLess(len(json.dumps(analyzer.frames)), 1000)
            self.assertEqual({"risk": 1}, analyzer.analyze_trigger_distribution())
            self.assertEqual(
                {"risk": 4.0, "no_trigger": 1.0}, analyzer.analyze_trigger_ttc()
            )
            self.assertEqual(50, analyzer.analyze_trigger_lead_time()["avg_lead_time"])
            self.assertEqual(
                1.0,
                analyzer.analyze_trigger_vs_violation()[
                    "without_trigger_violation_rate"
                ],
            )

    def test_actual_builder_fast_service_isolates_identical_prompts_by_owner_and_protocol(
        self,
    ):
        from responsivegpt.interface.experiment_builder import build_service
        from responsivegpt.infrastructure.profile_repo import default_profile
        from responsivegpt.evaluation.run_logger import RunLogger
        from responsivegpt.domain.models import SceneState

        with tempfile.TemporaryDirectory() as tmp:
            root = (
                Path(os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE", tmp)) / "fast_cache"
            )
            root.mkdir(parents=True)
            (root / "template.json").write_text(json.dumps(default_profile()))
            logger = RunLogger(
                run_dir=str(root / "run"), identity={"fixture": "fastcache"}
            )
            try:
                service = build_service(
                    env={
                        "JIEKOU_API_KEY": "synthetic-only",
                        "JIEKOU_BASE_URL": "https://fixture.invalid",
                        "LLM_MAX_RETRIES": "0",
                    },
                    template_profile_path=str(root / "template.json"),
                    runtime_profile_path=str(root / "runtime.json"),
                    model_role="primary",
                    use_trigger=False,
                    use_profile_learner=False,
                    use_retriever=False,
                    dataset="highd",
                    llm_cache_dir=str(root / "cache"),
                    request_ledger=logger.ledger,
                )
                requests = []

                def provider(**kwargs):
                    requests.append(
                        {"request": kwargs, "identity": service.llm.call_identity()}
                    )
                    answer = {
                        "risk_level": "low",
                        "is_potential_violation": False,
                        "confidence": 0.8,
                        "recommended_action": "maintain",
                        "reason": "fixture",
                    }
                    return SimpleNamespace(
                        usage=SimpleNamespace(
                            prompt_tokens=2, completion_tokens=2, total_tokens=4
                        ),
                        choices=[
                            SimpleNamespace(
                                message=SimpleNamespace(content=json.dumps(answer))
                            )
                        ],
                    )

                service.llm.client = SimpleNamespace(
                    base_url="https://fixture.invalid",
                    chat=SimpleNamespace(completions=SimpleNamespace(create=provider)),
                )
                scene = SceneState(
                    "highD", 20, 40, False, 9999, "none", False, frame_index=0
                )
                for user in ("A", "A", "B", "B", "A"):
                    service.cache_namespace = {
                        "user_id": user,
                        "protocol": "v1",
                        "knowledge_hash": "kb1",
                    }
                    service.step(scene, "balanced", "", allow_profile_update=False)
                self.assertEqual(2, len(requests))
                self.assertEqual(requests[0]["request"], requests[1]["request"])
                self.assertNotEqual(requests[0]["identity"], requests[1]["identity"])
                for change in ({"protocol": "v2"}, {"knowledge_hash": "kb2"}):
                    service.cache_namespace.update(change)
                    service.step(scene, "balanced", "", allow_profile_update=False)
                self.assertEqual(4, len(requests))
                profile = service.repo.load()
                profile["longitudinal"]["preferred_time_headway"] = 2.1
                service.repo.save(profile)
                service.step(scene, "balanced", "", allow_profile_update=False)
                self.assertEqual(5, len(requests))
                (root / "requests.json").write_text(json.dumps(requests, indent=2))
            finally:
                logger.close()

    def test_arrival_between_calls_waits_for_delivery_and_buffer_is_bounded(self):
        from responsivegpt.application.temporal_inputs import TemporalInputGate
        from tests.remediation_runtime_fixture import feedback

        events = [feedback(str(i), scope="persistent")["feedback"] for i in range(40)]
        gate = TemporalInputGate(events, user_id="A", run_id="run")
        gate.record_decision("event:0:frame:0", 0.0)
        first = gate.advance({"source_time_s": 1.2})
        later = gate.advance({"source_time_s": 2.0})
        self.assertEqual(32, len(first["arrived_feedback"]))
        self.assertEqual(first["arrived_feedback"], later["arrived_feedback"])
        self.assertEqual(
            8, sum(r["status"] == "expired_not_delivered" for r in first["audit"])
        )
        gate.mark_delivered([e["feedback_id"] for e in later["arrived_feedback"]])
        self.assertEqual([], gate.advance({"source_time_s": 2.2})["arrived_feedback"])

    def test_embedding_and_json_share_one_cache_budget_with_legal_recent_hits(self):
        from responsivegpt.application.runtime_resources import RunCacheBudget
        from responsivegpt.infrastructure.embed_ollama import OllamaEmbedder
        from responsivegpt.infrastructure.json_disk_cache import JsonDiskCache
        from unittest.mock import Mock

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            budget = RunCacheBudget(root, max_entries=3)
            cache = JsonDiskCache(str(root / "json"), budget=budget)
            cache.set("public", {"ok": True})
            embed = OllamaEmbedder(
                "http://fixture.invalid", "fixture", cache_budget=budget
            )
            embed._request_embedding = Mock(return_value=[3.0, 4.0])
            for i in range(10):
                embed.embed(str(i))
            self.assertLessEqual(len(embed._memory_cache), 3)
            self.assertEqual(3, budget.stats()["entries"])
            embed.embed("9")
            self.assertEqual(10, embed._request_embedding.call_count)
            embed.embed("0")
            self.assertEqual(11, embed._request_embedding.call_count)
            self.assertIsNone(cache.get("public"))

    def test_ledger_telemetry_revision_cannot_refund_imported_or_new_usage(self):
        from responsivegpt.evaluation.run_logger import RunLogger
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            logger = RunLogger(
                run_dir=str(Path(tmp) / "run"), identity={"fixture": "telemetry"}
            )
            try:
                ledger = logger.ledger
                model = JiekouChatModel(
                    api_key="synthetic",
                    base_url="https://fixture.invalid",
                    cache_enabled=False,
                    request_ledger=ledger,
                )
                model.configure_budget("reactive", max_tokens=10)
                with model.usage_context("reactive"):
                    attempt = ledger.prepare(
                        logical_key="a",
                        context="reactive",
                        phase="reactive",
                        identity={},
                        request={},
                        reservation=10,
                        model="fixture",
                    )
                    self.assertEqual(
                        10, model.budget_status("reactive")["reserved_tokens"]
                    )
                    ledger.dispatch(attempt["attempt_id"])
                    ledger.record_response(
                        attempt["attempt_id"],
                        {"ok": True},
                        usage=SimpleNamespace(
                            prompt_tokens=6, completion_tokens=4, total_tokens=10
                        ),
                        latency_ms=1,
                    )
                    model.import_usage_state({"usage": {}, "phase_usage": {}})
                    self.assertEqual(
                        10, model.budget_status("reactive")["known_tokens"]
                    )
                    with patch.object(
                        ledger,
                        "usage_rows",
                        side_effect=AssertionError(
                            "unchanged revision must not scan raw requests"
                        ),
                    ):
                        self.assertTrue(model.budget_status("reactive")["exhausted"])
            finally:
                logger.close()

    def test_task_clock_sparse_gaps_and_wall_time_do_not_age_by_calls(self):
        from responsivegpt.application.temporal_inputs import TaskClock
        from responsivegpt.domain.models import SceneState

        scene = SceneState(
            "custom",
            20,
            40,
            False,
            9999,
            "none",
            False,
            frame_index=100,
            frame_rate_hz=25,
        )
        clock = TaskClock()
        with patch(
            "responsivegpt.application.temporal_inputs.time.time", return_value=1e8
        ):
            a = clock.observe(scene)
        with patch(
            "responsivegpt.application.temporal_inputs.time.time", return_value=1
        ):
            b = clock.observe(replace(scene, frame_index=150))
        self.assertEqual(2, b["source_time_s"] - a["source_time_s"])
        with self.assertRaises(ValueError):
            clock.observe(replace(scene, frame_index=150))
        with self.assertRaises(ValueError):
            clock.observe(replace(scene, frame_index=200, frame_rate_hz=5))

    def test_feedback_owner_source_target_window_and_delay_are_validated(self):
        from responsivegpt.application.temporal_inputs import feedback_timing
        from tests.remediation_runtime_fixture import feedback

        event = feedback(scope="persistent")["feedback"]
        target = {
            "user_id": "A",
            "run_id": "run",
            "source_time_s": 0.0,
            "window_end_time_s": 3.0,
        }
        for change, reason in (
            ({"user_id": "B"}, "wrong_user"),
            ({"source": "model_inference"}, "unsupported_source"),
            ({"observed_at_time_s": 2}, "invalid_time_order"),
            ({"kind": "behavior_comparison"}, "behavior_window_not_ended"),
        ):
            result = feedback_timing(
                {**event, **change}, target, user_id="A", run_id="run", now_s=2.0
            )
            self.assertEqual(("rejected", reason), (result["status"], result["reason"]))
        self.assertEqual(
            "rejected",
            feedback_timing(
                event,
                {**target, "run_id": "other"},
                user_id="A",
                run_id="run",
                now_s=2.0,
            )["status"],
        )
        delayed = feedback(arrived=1.2, expiry=2.2)["feedback"]
        self.assertEqual(
            "expired",
            feedback_timing(delayed, target, user_id="A", run_id="run", now_s=10.0)[
                "status"
            ],
        )
        behavior = {
            **event,
            "kind": "behavior_comparison",
            "observed_at_time_s": 3.0,
            "arrived_at_time_s": 3.2,
        }
        self.assertEqual(
            "arrived",
            feedback_timing(behavior, target, user_id="A", run_id="run", now_s=3.2)[
                "status"
            ],
        )

    def test_temporary_scope_missing_clock_and_nonfinite_input_refused(self):
        from responsivegpt.application.temporal_inputs import (
            TemporalInputGate,
            load_feedback_schedule,
        )
        from tests.remediation_runtime_fixture import feedback

        gate = TemporalInputGate([feedback()["feedback"]], user_id="A", run_id="run")
        with self.assertRaises(ValueError):
            gate.advance({"source_time_s": None})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "schedule.jsonl"
            for changes in (
                {"observed_at_time_s": float("nan")},
                {"hidden_target": 1},
                {"schema_version": "old"},
                {"scope": "persistent", "expires_at_time_s": 2.2},
                {"scope": "temporary", "dimension": None},
                {"kind": "environment_notice", "scope": "temporary"},
            ):
                path.write_text(json.dumps(feedback(**changes)) + "\n")
                with self.assertRaises(ValueError):
                    load_feedback_schedule(path)

    def test_real_cli_feedback_arrival_expiry_and_all_three_call_paths(self):
        from tests.remediation_runtime_fixture import make_inputs, run_runtime, feedback
        from responsivegpt.experiments.validate_runs import validate_run_dir

        with tempfile.TemporaryDirectory() as tmp:
            root = (
                Path(os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE", tmp)) / "timed_cli"
            )
            make_inputs(
                root,
                frames=12,
                schedule=[
                    feedback(),
                    feedback("wrong", user_id="B", scope="persistent"),
                ],
            )
            run_runtime(
                root,
                stride=1,
                planning_interval=1,
                extra=["--feedback_events_jsonl", str(root / "feedback.jsonl")],
            )
            trace = [
                json.loads(line)
                for line in (root / "run/temporal_trace.jsonl").read_text().splitlines()
            ]
            active = [
                r["clock"]["source_frame"]
                for r in trace
                if r["temporal"]["active_intents"]
            ]
            self.assertEqual(list(range(6, 11)), active)
            self.assertEqual(
                [6, 11],
                [
                    r["clock"]["source_frame"]
                    for r in trace
                    if r["planning_context_invalidated"]
                ],
            )
            self.assertEqual("expired", trace[11]["temporal"]["audit"][0]["status"])
            self.assertTrue(
                any(
                    a["reason"] == "wrong_user"
                    for r in trace
                    for a in r["temporal"]["audit"]
                )
            )
            calls = [
                json.loads(line)
                for line in (root / "provider_calls.jsonl").read_text().splitlines()
            ]
            self.assertEqual(
                {"planning", "reactive"},
                set(r["context"] for r in calls if r["kind"] == "chat"),
            )
            self.assertTrue(any(r["kind"] == "embedding" for r in calls))
            self.assertTrue(validate_run_dir(root / "run")["execution_valid"])
            import sqlite3

            db = sqlite3.connect(root / "run/requests.sqlite")
            records = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT request FROM attempts WHERE context='planning'"
                )
            ]
            db.close()
            texts = ["".join(m["content"] for m in r["messages"]) for r in records]
            self.assertFalse(
                any("controlled visible direction" in t for t in texts[:6])
            )
            self.assertTrue(
                all("controlled visible direction" in t for t in texts[6:11])
            )
            self.assertNotIn("controlled visible direction", texts[11])

    def test_request_scope_restores_after_nested_call_or_exception(self):
        model = JiekouChatModel(
            api_key="synthetic", base_url="https://fixture.invalid", cache_enabled=False
        )
        base = model.call_identity()
        with self.assertRaises(RuntimeError):
            with model.cache_context({"user_id": "A"}):
                a = model.call_identity()
                self.assertNotEqual(base, a)
                with model.cache_context({"user_id": "B"}):
                    self.assertNotEqual(a, model.call_identity())
                self.assertEqual(a, model.call_identity())
                raise RuntimeError("boundary")
        self.assertEqual(base, model.call_identity())

    def test_private_profile_owner_and_temporal_state_affect_scope(self):
        from responsivegpt.application.cache_scope import private_cache_scope

        kw = dict(
            user_id="A", protocol="v1", profile={"user_id": "A"}, knowledge_hash="kb"
        )
        a = private_cache_scope(**kw)
        for change in (
            {"profile": {"user_id": "A", "version": 1}},
            {"protocol": "v2"},
            {"knowledge_hash": "kb2"},
            {"temporal": {"active": ["intent"]}},
        ):
            self.assertNotEqual(a, private_cache_scope(**{**kw, **change}))
        with self.assertRaises(ValueError):
            private_cache_scope(**{**kw, "user_id": "B"})

    def test_resource_limits_match_immutable_contract_and_foreign_cache_refused(self):
        from responsivegpt.application.runtime_resources import (
            RunCacheBudget,
            HISTORY_FRAMES,
            CACHE_ENTRIES,
            MAX_RUN_FRAMES,
            RAG_TOP_K,
        )
        from responsivegpt.infrastructure.json_disk_cache import JsonDiskCache

        root = Path(__file__).resolve().parents[1]
        p = json.loads(
            (
                root
                / "docs/plans/20261028_execution/contracts/20261107_w0_v1/parameters.json"
            ).read_text()
        )
        self.assertEqual(
            (
                p["resources"]["history_frames"],
                p["resources"]["cache_entries_per_run"],
                p["simulation"]["max_run_frames"],
                p["resources"]["rag_top_k"],
            ),
            (HISTORY_FRAMES, CACHE_ENTRIES, MAX_RUN_FRAMES, RAG_TOP_K),
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            budget = RunCacheBudget(root / "owned")
            with self.assertRaises(ValueError):
                JsonDiskCache(str(root / "foreign"), budget=budget)
            self.assertFalse((root / "foreign").exists())

    def test_real_runner_refuses_source_frame_overflow_before_call(self):
        from tests.remediation_runtime_fixture import make_inputs, run_runtime

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_inputs(root, frames=2)
            with patch(
                "responsivegpt.interface.runner_core.MAX_RUN_FRAMES", 1
            ), self.assertRaises(RuntimeError):
                run_runtime(root)
            self.assertFalse((root / "provider_calls.jsonl").exists())

    def test_actual_planning_outer_scope_reaches_inner_model_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = JiekouChatModel(
                api_key="synthetic",
                base_url="https://fixture.invalid",
                primary_model="fixture",
                cache_dir=str(Path(tmp) / "model"),
            )
            calls = []

            def provider(**kwargs):
                calls.append(kwargs)
                answer = planning_fixture(
                    {
                        "recommended_strategy": {
                            "strategy": "yield",
                            "rationale": str(len(calls)),
                        }
                    }
                )
                return SimpleNamespace(
                    usage=SimpleNamespace(
                        prompt_tokens=2, completion_tokens=2, total_tokens=4
                    ),
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(content=json.dumps(answer))
                        )
                    ],
                )

            model.client = SimpleNamespace(
                base_url="https://fixture.invalid",
                chat=SimpleNamespace(completions=SimpleNamespace(create=provider)),
            )
            service = PlanningService(model, cache_dir=str(Path(tmp) / "planning"))
            for scope in (
                {"user_id": "A", "profile_hash": "p0"},
                {"user_id": "B", "profile_hash": "p0"},
                {"user_id": "B", "profile_hash": "p1"},
            ):
                service.plan(**KW, cache_context=scope)
                service.plan(**KW, cache_context=scope)
                self.assertTrue(service.last_cache_hit)
            self.assertEqual(3, len(calls))

    def test_run_cache_budget_bounds_combined_facades_without_touching_old_files(self):
        from responsivegpt.application.runtime_resources import RunCacheBudget
        from responsivegpt.infrastructure.json_disk_cache import JsonDiskCache

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old.json"
            old.write_text("unchanged")
            budget = RunCacheBudget(root / "owned", max_entries=3)
            a = JsonDiskCache(str(root / "owned/a"), budget=budget)
            b = JsonDiskCache(str(root / "owned/b"), budget=budget)
            for i in range(8):
                (a if i % 2 else b).set(str(i), i)
            self.assertEqual(3, len(list((root / "owned").rglob("*.json"))))
            self.assertEqual("unchanged", old.read_text())
            self.assertEqual(5, budget.stats()["evictions"])

    def test_task_clock_gate_uses_source_time_and_half_open_ttl(self):
        from responsivegpt.application.temporal_inputs import feedback_timing

        event = {
            "user_id": "A",
            "observed_at_time_s": 1.0,
            "arrived_at_time_s": 1.2,
            "source": "controlled_simulation",
            "kind": "explicit_preference",
            "scope": "temporary",
            "expires_at_time_s": 2.2,
        }
        target = {"user_id": "A", "source_time_s": 1.0, "run_id": "run"}
        self.assertEqual(
            "pending",
            feedback_timing(event, target, user_id="A", run_id="run", now_s=1.0)[
                "status"
            ],
        )
        self.assertEqual(
            "active",
            feedback_timing(event, target, user_id="A", run_id="run", now_s=1.2)[
                "status"
            ],
        )
        self.assertEqual(
            "expired",
            feedback_timing(event, target, user_id="A", run_id="run", now_s=2.2)[
                "status"
            ],
        )
