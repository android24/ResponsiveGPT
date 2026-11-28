"""Offline protocol tests; judgments and model responses are synthetic fixtures."""

from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import httpx
from openai import APIStatusError, BadRequestError, NotFoundError

from test_action_workflow import fixture, complete_fixture_reviews, write_json, finalize
from responsivegpt.experiments.annotation_progress import inspect_reviews, prepare_adjudication
from responsivegpt.experiments.action_pilot import preflight, run_acceptance, validate_pilot_job, acceptance_results
from responsivegpt.experiments.config_loader import load_config
from responsivegpt.experiments.experiment_matrix import expand_jobs
from responsivegpt.experiments.run_matrix import run_matrix
from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel, is_fatal_api_error


CONFIG = "src/responsivegpt/experiments/configs/pilots/action_native_acceptance_v1.json"
PILOT = "responsivegpt.experiments.action_pilot"
MATRIX = "responsivegpt.experiments.run_matrix"


class ReviewProgressTests(unittest.TestCase):
    def test_blank_reviews_are_pending_not_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            *_, folder, _ = fixture(Path(tmp))
            reviews = [folder / f"reviewer_{i}.json" for i in (1, 2)]
            report = inspect_reviews(folder / "tasks.json", reviews)
            self.assertEqual(0, report["jointly_complete_tasks"])
            self.assertFalse(report["ready_for_adjudication"])
            self.assertFalse(report["final_labels_ready"])
            self.assertEqual(4, report["reviews"][0]["pending_tasks"])
            with self.assertRaisesRegex(ValueError, "incomplete"):
                prepare_adjudication(folder / "tasks.json", reviews, Path(tmp) / "queue.json")

    def test_conflict_queue_is_blank_and_bound_to_reviews(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            *_, folder, _ = fixture(root)
            complete_fixture_reviews(folder)
            reviews = [folder / f"reviewer_{i}.json" for i in (1, 2)]
            second = json.loads(reviews[1].read_text())
            second["tasks"][0]["acceptable_actions"] = [3]
            write_json(reviews[1], second)
            report = inspect_reviews(folder / "tasks.json", reviews)
            self.assertTrue(report["ready_for_adjudication"])
            self.assertEqual(1, report["disagreements"])
            queue = prepare_adjudication(folder / "tasks.json", reviews, root / "queue.json")
            self.assertIsNone(queue["tasks"][0]["acceptable_actions"])
            self.assertEqual("", queue["adjudicator"])
            queue.update(adjudicator="synthetic_third_reviewer", rubric_id="fixture-v1")
            queue["tasks"][0].update(acceptable_actions=[1], risk_label=0, rationale="Synthetic resolution")
            write_json(folder / "adjudication.json", queue)
            self.assertEqual(4, len(finalize(folder, root / "labels")["tasks"]))
            second["tasks"][1]["rationale"] = "Changed synthetic rationale"
            write_json(reviews[1], second)
            with self.assertRaisesRegex(ValueError, "Reviews changed"):
                finalize(folder, root / "stale")

    def test_duplicate_malformed_and_unblinded_reviews_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            *_, folder, _ = fixture(Path(tmp))
            complete_fixture_reviews(folder)
            reviews = [folder / f"reviewer_{i}.json" for i in (1, 2)]
            first = json.loads(reviews[0].read_text())
            first["tasks"] += [None, deepcopy(first["tasks"][0])]
            first["blinded_to_predictions"] = False
            write_json(reviews[0], first)
            report = inspect_reviews(folder / "tasks.json", reviews)
            self.assertFalse(report["ready_for_adjudication"])
            self.assertIn("malformed_task", report["reviews"][0]["issues"])
            self.assertIn("unknown_or_duplicate_task", report["reviews"][0]["issues"])

    def test_physical_risk_inconsistency_blocks_adjudication(self):
        with tempfile.TemporaryDirectory() as tmp:
            *_, folder, _ = fixture(Path(tmp), profiles=("aggressive", "balanced"))
            complete_fixture_reviews(folder)
            reviews = [folder / f"reviewer_{i}.json" for i in (1, 2)]
            first = json.loads(reviews[0].read_text())
            first["tasks"][0]["risk_label"] = 1
            write_json(reviews[0], first)
            report = inspect_reviews(folder / "tasks.json", reviews)
            self.assertFalse(report["ready_for_adjudication"])
            self.assertIn("physical_risk_changes_with_profile", report["reviews"][0]["issues"])


class BoundedAcceptanceTests(unittest.TestCase):
    def test_new_pilot_freezes_method_without_reusing_historical_directory(self):
        config_path = "src/responsivegpt/experiments/configs/pilots/action_native_acceptance_gpt41mini_v25.json"
        config = load_config(config_path)
        self.assertEqual("action_native_acceptance_gpt41mini_v25", config["name"])
        self.assertEqual(6, len(expand_jobs(config)))
        config["acceptance"]["method_version"] = "old_method"
        with patch(PILOT + ".load_config", return_value=config):
            with self.assertRaisesRegex(ValueError, "method version changed"):
                preflight(config_path, [], env={})

    def test_model_not_found_never_retries_or_switches_models(self):
        for error_type, status in ((NotFoundError, 404), (BadRequestError, 400)):
            error = error_type("MODEL_NOT_FOUND", response=httpx.Response(
                status, request=httpx.Request("POST", "http://localhost")), body={"reason": "MODEL_NOT_FOUND"})
            model = JiekouChatModel(api_key="fixture", base_url="http://localhost", fallback_model="other",
                                   max_retries=3, cache_enabled=False)
            with patch.object(model.client.chat.completions, "create", side_effect=error) as create:
                with model.usage_context("planning"), self.assertRaises(error_type):
                    model._complete_with_fallback("fixture", "fixture")
                self.assertEqual(1, create.call_count)
                self.assertEqual(1, model.usage_summary()["planning"]["attempts"])
        transient = APIStatusError("temporarily unavailable", response=httpx.Response(
            503, request=httpx.Request("POST", "http://localhost")), body=None)
        self.assertFalse(is_fatal_api_error(transient))

    def test_config_has_six_paired_jobs_and_hard_attempt_caps(self):
        jobs = expand_jobs(load_config(CONFIG))
        self.assertEqual(6, len(jobs))
        cap = 0
        for job in jobs:
            self.assertEqual("balanced", job.profile_name)
            self.assertEqual(2, job.limit)
            self.assertEqual(32, job.extra_args["max_reactive_api_attempts"])
            cap += 32
            if job.baseline_variant == "responsivegpt_full":
                self.assertTrue(job.use_planning_thread)
                self.assertTrue(job.use_retriever)
                self.assertEqual(8, job.extra_args["max_planning_api_attempts"])
                cap += 8
        self.assertEqual(216, cap)

    def test_preflight_rejects_unbounded_and_unapproved_provider(self):
        config = load_config(CONFIG)
        config["defaults"]["stop_on_failure"] = False
        with patch(PILOT + ".load_config", return_value=config):
            with self.assertRaisesRegex(ValueError, "must stop"):
                preflight(CONFIG, [], env={})
        with self.assertRaisesRegex(ValueError, "API host"):
            preflight(CONFIG, [], env={"JIEKOU_BASE_URL": "https://unapproved.invalid"})

    def test_without_authorization_never_starts_matrix(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch(PILOT + ".preflight", return_value=({"offline_ready": True}, {})), \
                patch(PILOT + ".run_matrix") as execute:
            report = run_acceptance(CONFIG, [], Path(tmp) / "offline")
            self.assertTrue(report["offline_ready"])
            execute.assert_not_called()

    def test_job_gate_rejects_partial_planning_failure_and_missing_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_json(root / "summary.json", {"planning_calls": 4, "planning_failures": 1,
                "llm_attempts": 25, "planning_llm_attempts": 4,
                "global_rag": {"avg_evidence_per_frame": 3}})
            with patch(PILOT + ".export_predictions", return_value={"full_coverage": False}) as export:
                failures = validate_pilot_job(root, {"baseline_variant": "responsivegpt_full"}, root / "tasks.json")
                self.assertTrue(export.call_args.kwargs["single_run_check"])
            self.assertIn("planning_did_not_complete_cleanly", failures)
            self.assertIn("native_action_coverage_incomplete", failures)

    def test_quality_failed_job_cannot_pass_final_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = {"job_id": "fixture", "status": "completed", "execution_valid": True,
                   "quality_gate_pass": False}
            with patch(PILOT + ".read_jsonl", return_value=[row]):
                result = acceptance_results(tmp, [], tmp)
            self.assertFalse(result["technical_acceptance_pass"])
            self.assertEqual(0, result["completed_jobs"])


class FailFastMatrixTests(unittest.TestCase):
    def _run(self, tmp, returncode, validator=None, fail_fast=True):
        config = load_config(CONFIG)
        config["defaults"].update(stop_on_failure=fail_fast, stop_on_quality_failure=fail_fast)

        def mkdir(path):
            path = Path(tmp) / path
            path.mkdir(parents=True, exist_ok=True)
            return path

        with patch(MATRIX + ".load_config", return_value=config), \
                patch(MATRIX + ".ensure_dir", side_effect=mkdir), \
                patch(MATRIX + ".build_job_fingerprint", return_value={"fingerprint": "f" * 64, "method_version": "fixture"}), \
                patch(MATRIX + ".validate_run_dir", return_value={"execution_valid": True, "quality_gate_pass": True}), \
                patch(MATRIX + ".aggregate_experiment"), \
                patch(MATRIX + "._run_job_streaming", return_value=(returncode, False)) as execute, \
                redirect_stdout(io.StringIO()):
            output = run_matrix(CONFIG, job_validator=validator)
        return execute.call_count, json.loads((output / "matrix_execution.json").read_text())

    def test_execution_failure_stops_five_remaining_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls, report = self._run(tmp, 1)
            self.assertEqual(1, calls)
            self.assertEqual(5, len(report["unstarted_job_ids"]))
            self.assertIsNotNone(report["stop_reason"])

    def test_strict_technical_failure_stops_before_next_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls, report = self._run(tmp, 0, lambda *args: ["partial_planning_failure"])
            self.assertEqual(1, calls)
            self.assertFalse(report["stop_reason"]["quality_gate_pass"])

    def test_validator_exception_fails_closed(self):
        def broken(*args):
            raise ValueError("synthetic corrupt trace")
        with tempfile.TemporaryDirectory() as tmp:
            calls, report = self._run(tmp, 0, broken)
            self.assertEqual(1, calls)
            self.assertFalse(report["stop_reason"]["quality_gate_pass"])

    def test_legacy_continue_behavior_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls, report = self._run(tmp, 1, fail_fast=False)
            self.assertEqual(6, calls)
            self.assertIsNone(report["stop_reason"])


if __name__ == "__main__":
    unittest.main()
