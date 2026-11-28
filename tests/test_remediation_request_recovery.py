import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
import os
import shutil
import subprocess
import sys
from hashlib import sha256
from responsivegpt.evaluation.run_logger import RunLogger

from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel, LLMBudgetExceeded
from responsivegpt.interface.experiment_builder import _prepare_resume_run_dir


class RequestRecoveryTests(unittest.TestCase):
    def test_four_concurrent_run_ledgers_do_not_mix_owners_responses_or_costs(self):
        from responsivegpt.infrastructure.request_ledger import RequestLedger

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            children = [
                subprocess.Popen(
                    [
                        sys.executable,
                        "tests/remediation_fault_worker.py",
                        tmp,
                        "parallel_ledger",
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                for _ in range(4)
            ]
            owners = []
            for child in children:
                out, err = child.communicate(timeout=30)
                self.assertEqual(0, child.returncode, err)
                item = json.loads(out)
                owners.append(item["run_id"])
                path = Path(item["run_dir"])
                marker = json.loads((path / "run_identity.json").read_text())
                ledger = RequestLedger(
                    path / "requests.sqlite",
                    run_id=marker["run_id"],
                    identity_hash=marker["identity_hash"],
                )
                self.assertEqual(2, ledger.summary()["known_tokens"])
                self.assertEqual(1, len(ledger.rows()))
                self.assertEqual(
                    marker["run_id"], json.loads(ledger.rows()[0]["response"])["owner"]
                )
                ledger.close()
            self.assertEqual(4, len(set(owners)))
            if os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE"):
                shutil.copytree(
                    root,
                    Path(os.environ["RESPONSIVEGPT_TEST_EVIDENCE"])
                    / "parallel_run_ledgers",
                )

    def test_actual_cli_recovers_response_before_first_episode_commit_without_duplicate_call(
        self,
    ):
        from tests.remediation_pipeline_fixture import run_cli
        from responsivegpt.infrastructure.request_ledger import RequestLedger

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child = subprocess.run(
                [
                    sys.executable,
                    "tests/remediation_fault_worker.py",
                    tmp,
                    "pipeline_response_recorded",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(81, child.returncode, child.stderr)
            self.assertEqual(
                1, len((root / "provider_calls.jsonl").read_text().splitlines())
            )
            checkpoint = root / "run/episode_checkpoint.json"
            self.assertEqual(
                [], json.loads(checkpoint.read_text())["completed_event_indices"]
            )
            checkpoint.unlink()  # Reconstruct pointer from initial immutable commit.
            run_cli(root)
            self.assertEqual(
                2, len((root / "provider_calls.jsonl").read_text().splitlines())
            )  # two unique frames, never three
            summary = json.loads((root / "run/summary.json").read_text())
            self.assertEqual(20, summary["request_ledger"]["known_tokens"])
            self.assertEqual(2, summary["request_ledger"]["attempts"])
            self.assertTrue(summary["technical_complete"])
            run_cli(root)  # completed resume is idempotent
            self.assertEqual(
                2, len((root / "provider_calls.jsonl").read_text().splitlines())
            )
            if os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE"):
                shutil.copytree(
                    root,
                    Path(os.environ["RESPONSIVEGPT_TEST_EVIDENCE"])
                    / "pipeline_first_response_recovery",
                )

    def test_matrix_lock_and_run_writer_share_exclusive_owned_ledger(self):
        from responsivegpt.experiments.run_matrix import _job_run_lock

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with _job_run_lock(root):
                a = RunLogger(run_dir=str(root), identity={"method": "A"})
                self.assertEqual(a.run_id, a.ledger.run_id)
                with self.assertRaises(RuntimeError):
                    RunLogger(
                        run_dir=str(root), mode="resume", identity={"method": "A"}
                    )
                a.close()
                with self.assertRaises(RuntimeError):
                    a.append_decision({"late": "write"})
                b = RunLogger(
                    run_dir=str(root), mode="resume", identity={"method": "A"}
                )
                self.assertEqual(b.run_id, b.ledger.run_id)
                b.close()

    def test_abrupt_process_exit_preserves_costs_and_never_redispatches(self):
        observations = []
        for stage in (
            "prepared",
            "dispatch_started",
            "provider_returned",
            "response_recorded",
            "parsed",
            "before_business_commit",
            "after_business_commit",
        ):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                child = subprocess.run(
                    [sys.executable, "tests/remediation_fault_worker.py", tmp, stage],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(81, child.returncode, child.stderr)
                calls = root / "provider_calls.jsonl"
                before = calls.read_bytes() if calls.exists() else b""
                logger = RunLogger(
                    run_dir=str(root / "run"),
                    mode="resume",
                    identity={"method": "fault_fixture_v1"},
                )
                logger.ledger.recover()
                llm = JiekouChatModel(
                    "fake",
                    "https://fixture.invalid",
                    max_retries=2,
                    cache_enabled=False,
                    request_ledger=logger.ledger,
                )
                llm.set_request_scope(event_index=0, frame_index=0)
                provider = Mock(
                    side_effect=AssertionError("duplicate provider dispatch")
                )
                llm.client = SimpleNamespace(
                    base_url="https://fixture.invalid",
                    chat=SimpleNamespace(completions=SimpleNamespace(create=provider)),
                )
                with llm.usage_context("reactive"):
                    if stage in ("prepared", "dispatch_started", "provider_returned"):
                        from responsivegpt.infrastructure.request_ledger import (
                            RequestUnresolved,
                        )

                        with self.assertRaises(RequestUnresolved):
                            llm.complete_json("system", "user")
                        costs = logger.ledger.summary()
                        self.assertEqual(1, costs["unknown_requests"])
                        self.assertGreater(costs["reserved_tokens"], 0)
                    else:
                        self.assertEqual(
                            {"ok": True}, llm.complete_json("system", "user")
                        )
                        costs = logger.ledger.summary()
                        self.assertEqual(10, costs["known_tokens"])
                        self.assertEqual(0, costs["reserved_tokens"])
                provider.assert_not_called()
                self.assertEqual(before, calls.read_bytes() if calls.exists() else b"")
                observations.append(
                    {
                        "stage": stage,
                        "child_exit_code": child.returncode,
                        "calls": len(before.splitlines()),
                        "costs": costs,
                    }
                )
                logger.close()
                if os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE"):
                    shutil.copytree(
                        root,
                        Path(os.environ["RESPONSIVEGPT_TEST_EVIDENCE"])
                        / ("request_" + stage),
                    )
        if os.environ.get("RESPONSIVEGPT_TEST_EVIDENCE"):
            (
                Path(os.environ["RESPONSIVEGPT_TEST_EVIDENCE"])
                / "request_fault_observations.json"
            ).write_text(json.dumps(observations, indent=2))

    def test_invalid_or_missing_usage_keeps_reservation_and_rejects_next_upper_bound(
        self,
    ):
        for usage in (
            None,
            SimpleNamespace(total_tokens=0),
            SimpleNamespace(prompt_tokens=-1, completion_tokens=0, total_tokens=0),
            SimpleNamespace(prompt_tokens=True, completion_tokens=0, total_tokens=1),
        ):
            with self.subTest(usage=str(usage)), tempfile.TemporaryDirectory() as tmp:
                logger = RunLogger(run_dir=str(Path(tmp) / "run"))
                model = JiekouChatModel(
                    "fake",
                    "https://fixture.invalid",
                    max_completion_tokens=10,
                    cache_enabled=False,
                    request_ledger=logger.ledger,
                )
                model.configure_budget("reactive", max_tokens=530)
                provider = Mock(
                    return_value=SimpleNamespace(
                        usage=usage,
                        choices=[
                            SimpleNamespace(message=SimpleNamespace(content="{}"))
                        ],
                    )
                )
                model.client = SimpleNamespace(
                    base_url="https://fixture.invalid",
                    chat=SimpleNamespace(completions=SimpleNamespace(create=provider)),
                )
                with model.usage_context("reactive"):
                    model.complete_json("s", "u")
                    with self.assertRaises(LLMBudgetExceeded):
                        model.complete_json("s", "v")
                self.assertEqual(1, provider.call_count)
                costs = logger.ledger.summary()
                self.assertEqual(1, costs["unknown_requests"])
                self.assertEqual(524, costs["reserved_tokens"])
                self.assertEqual(0, costs["known_tokens"])
                model.import_usage_state({})
                self.assertEqual(
                    524, model.usage_summary()["reactive"]["reserved_tokens"]
                )
                logger.close()

    def test_committed_response_can_replay_without_first_episode_checkpoint(self):
        from responsivegpt.application.run_recovery import checkpoint_commit

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkpoint = root / "episode_checkpoint.json"
            initial = {
                "completed_event_indices": [],
                "profile": {"global": {"risk_sensitivity": 0.2}},
            }
            checkpoint_commit(checkpoint, initial)
            checkpoint.unlink()
            raw = root / "decisions.jsonl"
            raw.write_text('{"returned_before_commit":true}\n')
            before = sha256(raw.read_bytes()).hexdigest()
            _prepare_resume_run_dir(tmp)
            self.assertEqual(initial, json.loads(checkpoint.read_text()))
            self.assertEqual(before, sha256(raw.read_bytes()).hexdigest())
            checkpoint.write_text("{broken pointer")
            _prepare_resume_run_dir(tmp)
            self.assertEqual(initial, json.loads(checkpoint.read_text()))
            self.assertTrue(
                any(
                    p.read_text() == "{broken pointer"
                    for p in (root / "recovery").glob("*/episode_checkpoint.json")
                )
            )

    def test_embedding_response_and_unknown_transport_are_durable_without_retry(self):
        from responsivegpt.infrastructure.embed_ollama import (
            OllamaEmbedder,
            EmbeddingError,
        )

        with tempfile.TemporaryDirectory() as tmp:
            logger = RunLogger(run_dir=str(Path(tmp) / "run"))
            embedder = OllamaEmbedder(
                "https://fixture.invalid",
                "local",
                normalize=False,
                request_ledger=logger.ledger,
            )
            embedder.set_request_scope(event_index=0, frame_index=0)
            embedder.session = SimpleNamespace(
                post=Mock(
                    return_value=SimpleNamespace(
                        text='{"embedding":[1,2],"prompt_eval_count":5}',
                        raise_for_status=lambda: None,
                    )
                )
            )
            self.assertEqual([1.0, 2.0], embedder.embed("query"))
            self.assertEqual(5, logger.ledger.summary()["known_tokens"])
            # A process restart without the optional vector cache still replays
            # the already saved provider body under the same logical identity.
            new = OllamaEmbedder(
                "https://fixture.invalid",
                "local",
                normalize=False,
                request_ledger=logger.ledger,
            )
            new.set_request_scope(event_index=0, frame_index=0)
            new.session = SimpleNamespace(
                post=Mock(side_effect=AssertionError("redispatch"))
            )
            self.assertEqual([1.0, 2.0], new.embed("query"))
            new.session.post.assert_not_called()
            new.set_request_scope(event_index=0, frame_index=1)
            new.session.post = Mock(side_effect=TimeoutError("unknown"))
            with self.assertRaises(EmbeddingError):
                new.embed("different")
            self.assertEqual(1, new.session.post.call_count)
            self.assertEqual(1, logger.ledger.summary()["unknown_requests"])
            logger.close()

    def test_cache_hit_keeps_source_attempt_without_a_new_network_cost(self):
        with tempfile.TemporaryDirectory() as tmp:
            logger = RunLogger(run_dir=str(Path(tmp) / "run"))
            model = JiekouChatModel(
                "fake",
                "https://fixture.invalid",
                cache_dir=str(Path(tmp) / "cache"),
                request_ledger=logger.ledger,
            )
            provider = Mock(
                return_value=SimpleNamespace(
                    usage=SimpleNamespace(
                        prompt_tokens=6, completion_tokens=4, total_tokens=10
                    ),
                    choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))],
                )
            )
            model.client = SimpleNamespace(
                base_url="https://fixture.invalid",
                chat=SimpleNamespace(completions=SimpleNamespace(create=provider)),
            )
            model.complete_json("system", "user")
            model.complete_json("system", "user")
            self.assertEqual(1, provider.call_count)
            self.assertEqual(10, logger.ledger.summary()["known_tokens"])
            cached = logger.ledger.db.execute(
                "SELECT source FROM cache_uses"
            ).fetchone()
            source = json.loads(cached[0])
            self.assertEqual(logger.run_id, source["run_id"])
            self.assertEqual(
                logger.ledger.rows()[0]["attempt_id"], source["attempt_id"]
            )
            logger.close()

    def test_bad_jsonl_tail_is_archived_before_projection_and_middle_corruption_refuses(
        self,
    ):
        from responsivegpt.interface.runner_core import _prune_jsonl_to_events

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "decisions.jsonl"
            raw = b'{"event_index":0}\n{"event_index":1}\n{"partial"'
            path.write_bytes(raw)
            _prune_jsonl_to_events(str(path), {0})
            self.assertEqual(
                [{"event_index": 0}],
                [json.loads(x) for x in path.read_text().splitlines()],
            )
            archives = list((root / "recovery").glob("*/decisions.jsonl"))
            self.assertEqual(1, len(archives))
            self.assertEqual(raw, archives[0].read_bytes())
            path.write_text('{bad}\n{"event_index":0}\n')
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                _prune_jsonl_to_events(str(path), {0})
            self.assertEqual(before, path.read_bytes())

    def test_insufficient_upper_bound_refuses_before_first_request(self):
        llm = JiekouChatModel(
            "fake",
            "https://fake.example",
            max_completion_tokens=10,
            max_retries=0,
            cache_enabled=False,
        )
        llm.client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=Mock(
                        return_value=SimpleNamespace(
                            usage=None,
                            choices=[
                                SimpleNamespace(message=SimpleNamespace(content="{}"))
                            ],
                        )
                    )
                )
            )
        )
        llm.configure_budget("reactive", max_tokens=1)
        with llm.usage_context("reactive"), self.assertRaises(LLMBudgetExceeded):
            llm.complete_json("system", "user")
        llm.client.chat.completions.create.assert_not_called()

    def test_no_checkpoint_resume_preserves_all_original_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("decisions.jsonl", "runtime_profile.json", "config.json"):
                (root / name).write_text('{"already_returned":true}\n')
            before = {p.name: p.read_bytes() for p in root.iterdir()}
            with self.assertRaises(ValueError):
                _prepare_resume_run_dir(tmp)
            self.assertEqual(
                before,
                {p.name: p.read_bytes() for p in root.iterdir() if p.name in before},
            )

    def test_ledger_owner_is_immutable(self):
        from responsivegpt.infrastructure.request_ledger import RequestLedger

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "requests.sqlite"
            RequestLedger(path, run_id="A", identity_hash="identity").close()
            with self.assertRaises(ValueError):
                RequestLedger(path, run_id="B", identity_hash="identity")
