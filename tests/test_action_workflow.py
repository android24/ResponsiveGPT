from response_fixtures import planning_fixture
"""Synthetic engineering fixtures only; no human judgments or paper outcomes."""

from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import asdict, replace
import csv
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import httpx
from openai import NotFoundError

from test_strong_baselines import _scene, _memory, _RiskFrame
from responsivegpt.application.action_contract import (
    observation_snapshot, canonical_hash, attach_action_contract, current_action_scene,
)
from responsivegpt.application.service import ResponsiveGPTService
from responsivegpt.application.planning_memory import PlanningMemory
from responsivegpt.application.planning_policy import planning_policy
from responsivegpt.application.dilu_baseline import DiLuBaselineService
from responsivegpt.evaluation.run_logger import RunLogger
from responsivegpt.evaluation.action_benchmark import evaluate_actions
from responsivegpt.experiments.config_loader import load_config
from responsivegpt.experiments.experiment_matrix import expand_jobs
from responsivegpt.experiments.experiment_content_audit import audit_config
from responsivegpt.experiments.experiment_fingerprint import _model_environment
from responsivegpt.experiments.prepare_action_annotations import prepare_tasks, finalize_annotations, load_bundle
from responsivegpt.experiments.export_action_predictions import export_predictions
from responsivegpt.experiments.validate_runs import validate_run_dir
from responsivegpt.experiments.prepare_baseline_features import prepare
from responsivegpt.infrastructure.account_config import compatible_api_settings
from responsivegpt.infrastructure.dilu_embedder import make_memory_embedder
from responsivegpt.infrastructure.embed_ollama import EmbeddingError
from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel
from responsivegpt.infrastructure.profile_repo import JsonProfileRepository
from responsivegpt.infrastructure.null_modules import NullRetriever, NullTriggerManager, NullProfileLearner
from responsivegpt.interface.adapters.round_clip_sequence_adapter import RoundClipSequenceAdapter
from responsivegpt.interface.runner_core import run_interaction_experiment


def write_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def fixture(root, profiles=("balanced",)):
    summary = root / "events.csv"
    summary.write_text("recordingId,minTTC\n0,1\n1,1\n")
    clip = root / "clip.csv"
    clip.write_text("frame\n0\n1\n2\n3\n")
    rows = [{"recordingId": i, "minTTC": "1"} for i in range(2)]
    adapter = SimpleNamespace(iter_rows=lambda: iter(rows), row_metadata=lambda row: dict(row))
    scenes = [replace(_scene(), frame_index=i, min_ttc_raw=0.01, event_type="retrospective") for i in range(3)]
    sequence = SimpleNamespace(iter_scenes=lambda: iter(scenes), validate_schema=lambda: None)
    bundle_dir = root / "tasks"
    module = "responsivegpt.experiments.prepare_action_annotations"
    with patch(module + ".build_event_adapter", return_value=adapter), \
            patch(module + ".build_sequence_adapter", return_value=(sequence, str(clip), None)):
        bundle = prepare_tasks(dataset="ind", summary_csv=summary, sequence_root=root,
                               output_dir=bundle_dir, profiles=profiles, interval_frames=2)
    return summary, clip, adapter, sequence, bundle_dir, bundle


def complete_fixture_reviews(folder):
    for index in (1, 2):
        path = folder / f"reviewer_{index}.json"
        review = json.loads(path.read_text())
        review["annotator"] = f"synthetic_test_reviewer_{index}"
        for task in review["tasks"]:
            task.update(acceptable_actions=[1, 4], risk_label=0, rationale="Synthetic unit-test judgment")
        write_json(path, review)
    path = folder / "adjudication.json"
    final = json.loads(path.read_text())
    final.update(adjudicator="synthetic_test_adjudicator", rubric_id="fixture-v1")
    write_json(path, final)


def finalize(folder, output):
    return finalize_annotations(folder / "tasks.json", [folder / "reviewer_1.json", folder / "reviewer_2.json"],
                                folder / "adjudication.json", output)


class ActionContractTests(unittest.TestCase):
    def test_whitelist_hash_and_action_validation(self):
        scene = replace(_scene(), frame_index=0, min_ttc_raw=0.01)
        snapshot = observation_snapshot(scene)
        self.assertNotIn("min_ttc_raw", json.dumps(snapshot))
        self.assertEqual(snapshot, observation_snapshot(asdict(scene)))
        self.assertEqual(canonical_hash(snapshot), attach_action_contract({"action_id": 1}, snapshot)
                         ["_action_contract"]["observation_sha256"])
        for bad in (None, "1", True, 0, 2, 9):
            with self.assertRaisesRegex(ValueError, "native action"):
                attach_action_contract({"action_id": bad}, snapshot)
        changed = deepcopy(asdict(scene))
        changed["traffic_observation"]["ego"]["x"] = float("nan")
        with self.assertRaisesRegex(ValueError, "actor x"):
            observation_snapshot(changed)
        clean = current_action_scene(replace(scene, event_type="collision", duration_s=10))
        self.assertIsNone(clean.min_ttc_raw)
        self.assertIsNone(clean.event_type)
        self.assertEqual(snapshot, observation_snapshot(clean))

    def test_full_opt_in_keeps_planning_and_evidence(self):
        llm, repo = Mock(), Mock()
        repo.load.return_value = {"global": {"risk_sensitivity": 0.5}}
        answer = dict(confidence=0.8,is_potential_violation=False, risk_level="low", recommended_action="maintain", action_id=1)
        llm.complete_json.side_effect = lambda *a: dict(answer)
        service = ResponsiveGPTService(NullRetriever(), llm, repo, NullTriggerManager(), NullProfileLearner())
        service.action_output = True
        planning = PlanningMemory()
        planning.update(planning_fixture({"staleness_control": {"valid_for_frames": 10}, "diagnostics": {"fallback": False}}), 1)
        result = service.step(scene=replace(_scene(), frame_index=1), frame_safety=_RiskFrame(),
                              driver_type="balanced", feedback="", planning_hint="current planning insight",
                              planning_metadata=planning.admission(1),
                              evidence_pack={"items": [{"evidence_id": "law:1"}], "evidence_text": "fixture law"})
        self.assertEqual(1, result.decision["action_id"])
        prompt = llm.complete_json.call_args.args[1]
        for text in ("Explicit Action Output", "Planning Thread Insight", "current planning insight", "fixture law"):
            self.assertIn(text, prompt)
        del answer["action_id"]
        with self.assertRaisesRegex(ValueError, "native action"):
            service.step(scene=replace(_scene(), frame_index=1), driver_type="balanced", feedback="")
        service.action_output = False
        result = service.step(scene=_scene(), driver_type="balanced", feedback="")
        self.assertNotIn("_action_contract", result.decision)
        self.assertNotIn("Explicit Action Output", llm.complete_json.call_args.args[1])

    def test_invalid_dilu_observation_fails_before_embedding_or_chat(self):
        llm, repo = Mock(), Mock()
        memory = _memory()
        memory.embedder = Mock()
        service = DiLuBaselineService(llm=llm, repo=repo, memory=memory, few_shot_num=1)
        with self.assertRaisesRegex(ValueError, "source frames"):
            service.step(scene=_scene(), driver_type="balanced", feedback="")
        llm.complete_messages.assert_not_called()
        memory.embedder.embed.assert_not_called()


class AnnotationWorkflowTests(unittest.TestCase):
    def test_blind_empty_templates_and_explicit_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, _, _, folder, bundle = fixture(Path(tmp))
            self.assertEqual(4, len(bundle["tasks"]))
            self.assertEqual([3], bundle["sources"][0]["not_emitted_source_frames"])
            self.assertEqual(3, bundle["sources"][0]["usable_frame_count"])
            self.assertEqual(4, bundle["sources"][0]["raw_frame_count"])
            self.assertEqual(bundle, load_bundle(folder / "tasks.json"))
            with self.assertRaisesRegex(ValueError, "reviewers"):
                finalize(folder, Path(tmp) / "labels")
            self.assertFalse((Path(tmp) / "labels").exists())
            bundle["tasks"][0]["observation"]["ego"]["x"] = 123
            write_json(folder / "tasks.json", bundle)
            with self.assertRaisesRegex(ValueError, "hash/schema"):
                load_bundle(folder / "tasks.json")

    def test_adjudicated_labels_and_features_are_bound_to_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary, clip, adapter, sequence, folder, _ = fixture(root)
            complete_fixture_reviews(folder)
            labels_dir = root / "labels"
            labels = finalize(folder, labels_dir)
            self.assertEqual(4, len(labels["tasks"]))
            module = "responsivegpt.experiments.prepare_baseline_features"
            with patch(module + ".build_event_adapter", return_value=adapter), \
                    patch(module + ".build_sequence_adapter", return_value=(sequence, str(clip), None)):
                manifest = prepare(dataset="ind", summary_csv=summary, sequence_root=root,
                                   labels_csv=labels_dir / "frame_labels.csv", output_csv=root / "features.csv",
                                   annotation_manifest=labels_dir / "annotation_manifest.json")
                self.assertEqual(4, manifest["frames"])
                clip.write_text("frame\n0\n1\n2\n3\n4\n")
                with self.assertRaisesRegex(ValueError, "clip changed"):
                    prepare(dataset="ind", summary_csv=summary, sequence_root=root,
                            labels_csv=labels_dir / "frame_labels.csv", output_csv=root / "changed.csv",
                            annotation_manifest=labels_dir / "annotation_manifest.json")

    def test_disagreement_requires_exact_adjudication_and_distinct_humans(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            *_, folder, bundle = fixture(root)
            complete_fixture_reviews(folder)
            path = folder / "reviewer_2.json"
            review = json.loads(path.read_text())
            review["tasks"][0]["acceptable_actions"] = [3]
            write_json(path, review)
            with self.assertRaisesRegex(ValueError, "every disagreement"):
                finalize(folder, root / "labels")
            path = folder / "adjudication.json"
            adjudication = json.loads(path.read_text())
            adjudication["tasks"] = [{"task_id": bundle["tasks"][0]["task_id"],
                                      "acceptable_actions": [1], "risk_label": 0, "rationale": "Fixture resolution"}]
            write_json(path, adjudication)
            labels = finalize(folder, root / "labels")
            self.assertEqual([1], labels["tasks"][0]["acceptable_actions"])
            adjudication["adjudicator"] = "synthetic_test_reviewer_1"
            write_json(path, adjudication)
            with self.assertRaisesRegex(ValueError, "distinct adjudicator"):
                finalize(folder, root / "invalid")

    def test_physical_risk_cannot_change_with_driver_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            *_, folder, _ = fixture(root, profiles=("aggressive", "balanced"))
            complete_fixture_reviews(folder)
            for index in (1, 2):
                path = folder / f"reviewer_{index}.json"
                review = json.loads(path.read_text())
                review["tasks"][0]["risk_label"] = 1
                write_json(path, review)
            with self.assertRaisesRegex(ValueError, "profile-independent"):
                finalize(folder, root / "labels")


class NativeRunWorkflowTests(unittest.TestCase):
    def _run(self, root, variant, summary_csv, clip, adapter, sequence, *, invalid=False, planning_error=False,
             input_audit=False, risk_only=False, planning_options=None):
        root.mkdir()
        logger = RunLogger(run_dir=str(root))
        template = root / "template.json"
        write_json(template, {"driver_type": "balanced", "global": {"risk_sensitivity": 0.5}})
        repo = JsonProfileRepository(str(template), str(root / "runtime.json"))
        llm = JiekouChatModel(api_key="fixture", base_url="http://localhost", cache_enabled=False)
        full = variant == "responsivegpt_full"
        answer = {"confidence": 0.8, "is_potential_violation": False, "risk_level": "low", "recommended_action": "maintain"}
        if not invalid:
            answer["action_id"] = 1
        response = json.dumps(answer) if full else "#### 1"
        llm.client.chat.completions.create = Mock(return_value=SimpleNamespace(
            usage=SimpleNamespace(prompt_tokens=6, completion_tokens=4, total_tokens=10),
            choices=[SimpleNamespace(message=SimpleNamespace(content=response))]))
        if planning_error:
            llm.client.chat.completions.create.side_effect = NotFoundError(
                "MODEL_NOT_FOUND", response=httpx.Response(404, request=httpx.Request("POST", "http://localhost")),
                body={"reason": "MODEL_NOT_FOUND"})
        service = (ResponsiveGPTService(NullRetriever(), llm, repo, NullTriggerManager(), NullProfileLearner())
                   if full else DiLuBaselineService(llm=llm, repo=repo,
                       memory=None if variant == "dilu_style_zero_shot" else _memory(),
                       few_shot_num=0 if variant == "dilu_style_zero_shot" else 1,
                       decision_interval_frames=2, variant=variant))
        if not full and service.memory is not None:
            service.memory.embedder.requests = 0
            service.memory.embedder.total_tokens = None
        args = SimpleNamespace(dataset="ind", mode="episode", summary_csv=str(summary_csv),
                               profile_name="balanced", use_trigger=0, use_profile_learner=0, use_retriever=0,
                               history_window=10, use_planning_thread=0, inspect_only=False, dry_run=False,
                               limit=0, feedback="", ttc_threshold=3., distance_threshold=2., drac_threshold=8.,
                               baseline_variant=variant, llm_policy="none", use_case_memory=0,
                               rag_mode="none", use_budget_governor=0, disable_rag_cache=True,
                               action_output=int(full and not risk_only), action_decision_interval_frames=2,
                               planning_time_horizon_s=3., planning_max_history=8)
        if planning_error:
            args.use_planning_thread = 1
        if risk_only:
            args.llm_policy = "always"
        if input_audit:
            args.use_planning_thread = 1
            args.use_case_memory = 1
            args.rag_mode = "full"
        for key, value in (planning_options or {}).items():
            setattr(args, key, value)
        from responsivegpt.application.online_inputs import replay_input_policy

        logger.write_config({"dataset": "ind", "profile_name": "balanced", "summary_csv": str(summary_csv),
                             "input_policy": replay_input_policy(args),
                             "planning_policy": planning_policy(args),
                             "baseline_variant": variant, "baseline_protocol": {"action_output": full,
                             "action_decision_interval_frames": 2, "dilu": {"decision_interval_frames": 2}}})
        ctx = dict(logger=logger, service=service, effective_driver_type="balanced",
                   template_profile_path=str(template), baseline_variant=variant)
        with patch("responsivegpt.interface.runner_core.build_event_adapter", return_value=adapter), \
                patch("responsivegpt.interface.runner_core.build_sequence_adapter", return_value=(sequence, str(clip), None)), \
                patch("responsivegpt.interface.runner_core.TriggerPlotter"), redirect_stdout(io.StringIO()):
            if invalid or planning_error:
                with self.assertRaisesRegex(RuntimeError, "Action planning error" if planning_error else "no physics substitution"):
                    run_interaction_experiment(args, ctx)
                return json.loads((root / "episode_checkpoint.json").read_text())
            result = run_interaction_experiment(args, ctx)
            resumed = run_interaction_experiment(args, ctx)
            self.assertEqual(result["global_planning_freshness"], resumed["global_planning_freshness"])
            self.assertEqual(6 if risk_only else 4, llm.client.chat.completions.create.call_count)
            if full and not risk_only:
                args.action_decision_interval_frames = 3
                with self.assertRaisesRegex(ValueError, "cadence changed"):
                    run_interaction_experiment(args, ctx)
                args.action_decision_interval_frames = 2
            if planning_options:
                checkpoint_path = root / "episode_checkpoint.json"
                checkpoint = json.loads(checkpoint_path.read_text())
                checkpoint.pop("planning_policy")
                write_json(checkpoint_path, checkpoint)
                before = (root / "decisions.jsonl").read_bytes()
                with self.assertRaisesRegex(ValueError, "freshness policy changed"):
                    run_interaction_experiment(args, ctx)
                self.assertEqual(before, (root / "decisions.jsonl").read_bytes())
                checkpoint["planning_policy"] = planning_policy(args)
                write_json(checkpoint_path, checkpoint)
            if input_audit:
                checkpoint_path = root / "episode_checkpoint.json"
                checkpoint = json.loads(checkpoint_path.read_text())
                checkpoint.pop("input_policy" if risk_only else "action_input_protocol")
                write_json(checkpoint_path, checkpoint)
                with self.assertRaisesRegex(ValueError, "input policy changed" if risk_only else "input protocol changed"):
                    run_interaction_experiment(args, ctx)
        return result

    def test_all_dilu_conditions_validate_and_export_native_actions(self):
        for variant in ("dilu_style_zero_shot", "dilu_style_nomic_embed_text", "dilu_style_ada002_hypothesis"):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                summary, clip, adapter, sequence, folder, _ = fixture(root)
                result = self._run(root / "dilu", variant, summary, clip, adapter, sequence)
                if variant == "dilu_style_zero_shot":
                    self.assertEqual(0, result["dilu"]["embedding_requests"])
                validation = validate_run_dir(root / "dilu", {"baseline_variant": variant})
                self.assertTrue(validation["execution_valid"], validation["execution_failure_reasons"])
                write_json(root / "runs.json", {"runs": [{"method": variant, "run_dir": str(root / "dilu")}]})
                exported = export_predictions([folder / "tasks.json"], root / "runs.json",
                                              root / "predictions.json", single_run_check=True)
                self.assertTrue(exported["full_coverage"])

    def test_native_full_and_dilu_export_and_evaluate_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary, clip, adapter, sequence, folder, _ = fixture(root)
            runs = []
            for method, variant in (("full", "responsivegpt_full"), ("dilu", "dilu_style_memory")):
                result = self._run(root / method, variant, summary, clip, adapter, sequence)
                self.assertEqual(40, result["token_time_efficiency"]["all_context_total_tokens"])
                if method == "dilu":
                    self.assertIsNone(result["dilu"]["embedding_total_tokens"])
                validation = validate_run_dir(root / method, {"baseline_variant": variant})
                self.assertTrue(validation["execution_valid"], validation["execution_failure_reasons"])
                runs.append({"method": method, "run_dir": str(root / method)})
            write_json(root / "runs.json", {"runs": runs})
            predictions = export_predictions([folder / "tasks.json"], root / "runs.json", root / "predictions.json")
            self.assertTrue(predictions["full_coverage"])
            self.assertEqual(4, len(predictions["methods"]["full"]["predictions"]))
            checkpoint_path = root / "dilu" / "episode_checkpoint.json"
            checkpoint = json.loads(checkpoint_path.read_text())
            original_input_protocol = checkpoint.pop("action_input_protocol")
            write_json(checkpoint_path, checkpoint)
            with self.assertRaisesRegex(ValueError, "different or unsupported input protocols"):
                export_predictions([folder / "tasks.json"], root / "runs.json", root / "mixed_inputs.json")
            checkpoint["action_input_protocol"] = original_input_protocol
            write_json(checkpoint_path, checkpoint)
            complete_fixture_reviews(folder)
            labels = finalize(folder, root / "labels")
            result = evaluate_actions(labels, predictions, reference_method="dilu", bootstrap_samples=100)
            self.assertEqual(2, result["conditions"][0]["paired"][0]["recordings"])
            rows = [json.loads(line) for line in (root / "full" / "decisions.jsonl").read_text().splitlines()]
            self.assertEqual(6, len(rows))
            self.assertTrue(all(r["scene"]["min_ttc_raw"] is None and r["scene"]["event_type"] is None for r in rows))
            self.assertEqual(2, sum(r["decision_source"] == "reused_last_decision" for r in rows))
            trace = root / "full" / "decisions.jsonl"
            rows[0]["action_input_protocol"] = None
            trace.write_text("\n".join(json.dumps(row) for row in rows))
            with self.assertRaisesRegex(ValueError, "input protocol differs"):
                export_predictions([folder / "tasks.json"], root / "runs.json", root / "mixed_trace.json")
            rows[0]["action_input_protocol"] = original_input_protocol
            trace.write_text("\n".join(json.dumps(row) for row in rows[1:]))
            incomplete = export_predictions([folder / "tasks.json"], root / "runs.json", root / "incomplete.json")
            self.assertFalse(incomplete["full_coverage"])
            self.assertEqual(0.75, incomplete["methods"]["full"]["coverage"])
            rows[0]["sequence_sha256"] = "changed"
            (root / "full" / "decisions.jsonl").write_text("\n".join(json.dumps(row) for row in rows))
            with self.assertRaisesRegex(ValueError, "Run clip"):
                export_predictions([folder / "tasks.json"], root / "runs.json", root / "invalid.json")
            rows[0]["sequence_sha256"] = rows[1]["sequence_sha256"]
            trace.write_text("\n".join(json.dumps(row) for row in rows))
            path = root / "dilu" / "episode_checkpoint.json"
            checkpoint = json.loads(path.read_text())
            checkpoint["action_generation"]["model"] = "different-backbone"
            write_json(path, checkpoint)
            with self.assertRaisesRegex(ValueError, "different chat backbones"):
                export_predictions([folder / "tasks.json"], root / "runs.json", root / "unmatched.json")

    def test_missing_native_action_preserves_cost_and_never_completes_episode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary, clip, adapter, sequence, _, _ = fixture(root)
            checkpoint = self._run(root / "full", "responsivegpt_full", summary, clip, adapter, sequence, invalid=True)
            self.assertEqual([], checkpoint["completed_event_indices"])
            self.assertEqual(10, checkpoint["llm_usage_state"]["usage"]["reactive"]["total_tokens"])
            self.assertEqual(1, checkpoint["summary"]["action_aborted_episode_count"])

    def test_fatal_planning_error_preserves_attempt_and_prevents_reactive_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary, clip, adapter, sequence, _, _ = fixture(root)
            checkpoint = self._run(root / "full", "responsivegpt_full", summary, clip, adapter, sequence,
                                   planning_error=True)
            self.assertEqual([], checkpoint["completed_event_indices"])
            usage = checkpoint["llm_usage_state"]["usage"]
            self.assertEqual(1, usage["planning"]["attempts"])
            self.assertEqual(0, usage.get("reactive", {}).get("attempts", 0))
            self.assertIn("MODEL_NOT_FOUND", checkpoint["failed_events"]["0"])


class LocalIntegrationTests(unittest.TestCase):
    def test_round_padding_without_ego_is_not_a_valid_scene(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "clip.csv"
            target = dict(frame=0, trackId=2, is_ego="false", xCenter=10, yCenter=0, xVelocity=5, yVelocity=0,
                          ego_xCenter="", ego_yCenter="", ego_xVelocity="", ego_yVelocity="", distance_to_ego=10)
            ego = {**target, "trackId": 1, "is_ego": "true", "xCenter": 0}
            with path.open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=target.keys())
                writer.writeheader()
                writer.writerows([target, ego, {**target, "frame": 1},
                                  {**target, "frame": 2, "ego_xCenter": 1, "ego_yCenter": 0,
                                   "ego_xVelocity": 5, "ego_yVelocity": 0}])
            adapter = RoundClipSequenceAdapter(str(path))
            adapter.validate_schema()
            scenes = list(adapter.iter_scenes())
            self.assertEqual([0, 2], [s.frame_index for s in scenes])
            self.assertEqual(0., scenes[0].ego_x)
            self.assertEqual(5., scenes[0].ego_speed_mps)

    def test_local_embedding_identity_cache_and_unavailable_tokens(self):
        embedder = make_memory_embedder({"provider": "ollama", "model": "fixture", "model_digest": "digest"},
                                        client=None, env={})
        embedder.session = Mock()
        embedder.session.get.return_value.json.return_value = {"models": [{"name": "fixture:latest", "digest": "digest"}]}
        embedder.session.post.return_value.text = json.dumps({"embedding": [2., 3.]})
        self.assertEqual([2., 3.], embedder.embed("scene"))
        self.assertEqual([2., 3.], embedder.embed("scene"))
        self.assertEqual(1, embedder.requests)
        self.assertIsNone(embedder.total_tokens)
        self.assertFalse(embedder.normalize)
        self.assertEqual(0, embedder.max_chars)
        embedder.model_digest = None
        embedder.expected_digest = "changed"
        with self.assertRaisesRegex(EmbeddingError, "digest differs"):
            embedder.embed("new scene")
        self.assertEqual(1, embedder.session.post.call_count)

    def test_credentials_are_selected_as_pairs(self):
        env = {"JIEKOU_API_KEY": "project-test-key", "JIEKOU_BASE_URL": "https://project.invalid",
               "OPENAI_API_KEY": "openai-test-key", "OPENAI_BASE_URL": "https://openai.invalid"}
        self.assertEqual("https://project.invalid", compatible_api_settings(env)["base_url"])
        self.assertEqual("openai-test-key", compatible_api_settings(env, "openai")["api_key"])
        del env["JIEKOU_API_KEY"]
        with self.assertRaisesRegex(ValueError, "Missing JIEKOU"):
            compatible_api_settings(env)

    def test_fingerprint_uses_runtime_account_models_without_secrets(self):
        with patch("responsivegpt.infrastructure.account_config.load_private_env", return_value={
                "PRIMARY_MODEL": "account-selected", "JIEKOU_API_KEY": "must-not-be-exported"}):
            values = _model_environment()
        self.assertEqual("account-selected", values["PRIMARY_MODEL"])
        self.assertNotIn("JIEKOU_API_KEY", values)
        self.assertNotIn("must-not-be-exported", json.dumps(values))

    def test_supplementary_matrix_preserves_full_planning_and_matches_cadence(self):
        path = Path("src/responsivegpt/experiments/configs/paper_action_comparison_v1.json")
        jobs = expand_jobs(load_config(path))
        self.assertEqual(18, len(jobs))
        for job in jobs:
            if job.baseline_variant == "responsivegpt_full":
                self.assertEqual(1, job.use_planning_thread)
                self.assertEqual(1, job.extra_args["planning_peek"])
                self.assertEqual(1, job.extra_args["action_output"])
                self.assertEqual(25, job.extra_args["action_decision_interval_frames"])
            else:
                self.assertEqual(25, job.extra_args["dilu_decision_interval_frames"])
        with patch("responsivegpt.application.dilu_memory.DiLuMemory.load") as loader:
            loader.return_value.entries = [{}, {}, {}]
            self.assertEqual("pass", audit_config(path)["status"])

    def test_bounded_pilot_uses_same_protocol_without_disabling_planning(self):
        path = "src/responsivegpt/experiments/configs/pilots/action_native_pilot_v1.json"
        config = load_config(path)
        jobs = expand_jobs(config)
        self.assertEqual(18, len(jobs))
        self.assertTrue(all(job.limit == 2 for job in jobs))
        self.assertEqual(1800, config["defaults"]["job_timeout_s"])
        full = [job for job in jobs if job.baseline_variant == "responsivegpt_full"]
        self.assertTrue(all(job.use_planning_thread and job.extra_args["planning_peek"] for job in full))


if __name__ == "__main__":
    unittest.main()
