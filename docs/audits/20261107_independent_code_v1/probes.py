"""Synthetic counterexamples exercising current code, never a real provider."""
import contextlib
from copy import deepcopy
import csv
from dataclasses import asdict, replace
from datetime import datetime
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

from run_checks import HERE, ROOT, block_network, write

from responsivegpt.application.layered_profile_learner import LayeredProfileLearner
from responsivegpt.application.planning_service import PlanningService
from responsivegpt.application.service import ResponsiveGPTService
from responsivegpt.application.trigger_manager import TriggerManager
from responsivegpt.domain.logic import validate_decision_json
from responsivegpt.domain.models import SceneState
from responsivegpt.evaluation.planning_quality import compute_planning_quality
from responsivegpt.evaluation.run_logger import RunLogger
from responsivegpt.evaluation.safety_metrics import compute_frame_safety_metrics, thresholds_for_dataset
from responsivegpt.evaluation.safety_metrics.alignment import compute_llm_physics_alignment
from responsivegpt.evaluation.safety_metrics.behavior_metrics import compute_behavior_safety_metrics
from responsivegpt.evaluation.safety_metrics.episode_metrics import aggregate_episode_safety_metrics
from responsivegpt.experiments.experiment_fingerprint import _selected_sequence_rows
from responsivegpt.experiments.validate_runs import _expected_event_count
from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel
from responsivegpt.infrastructure.null_modules import NullProfileLearner, NullRetriever, NullTriggerManager
from responsivegpt.infrastructure.profile_loader import materialize_profile_for_scene
from responsivegpt.infrastructure.profile_repo import JsonProfileRepository, default_profile
from responsivegpt.interface.experiment_builder import _prepare_resume_run_dir
from responsivegpt.interface.runner_core import run_interaction_experiment


class Repo:
    def __init__(self, value=None):
        self.value = deepcopy(value or default_profile())

    def load(self):
        return deepcopy(self.value)

    def save(self, value):
        self.value = deepcopy(value)


def scene(**changes):
    value = SceneState(scene_type="highD", ego_speed_mps=20., headway_m=50.,
                       lane_change=False, dist_to_intersection_m=9999., traffic_light="none",
                       vrus_present=False, lead_speed_mps=20., rel_speed_mps=0., frame_index=0)
    return replace(value, **changes)


def service(repo, answer, trigger=True, learner=True):
    chat = SimpleNamespace(complete_json=lambda *_: deepcopy(answer))
    return ResponsiveGPTService(None, chat, repo, TriggerManager() if trigger else None,
                                LayeredProfileLearner() if learner else NullProfileLearner())


def runner(root, *, options=None, frames=None):
    root.mkdir()
    summary_csv = root / "events.csv"
    summary_csv.write_text("recordingId,minTTC\n0,1\n1,1\n2,1\n3,1\n")
    clip = root / "clip.csv"
    clip.write_text("synthetic clip placeholder; adapter is explicitly stubbed\n")
    template = root / "template.json"
    template.write_text(json.dumps(default_profile()))
    repo = JsonProfileRepository(str(template), str(root / "runtime_profile.json"))
    llm = JiekouChatModel(api_key="synthetic-not-a-key", base_url="http://audit.invalid", cache_enabled=False)
    llm.client.chat.completions.create = Mock(return_value=SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=6, completion_tokens=4, total_tokens=10),
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"risk_level":"low","is_potential_violation":false}'))]))
    svc = ResponsiveGPTService(NullRetriever(), llm, repo, NullTriggerManager(), NullProfileLearner())
    adapter = SimpleNamespace(iter_rows=lambda: iter([{"recordingId": i, "minTTC": "1"} for i in range(4)]),
                              row_metadata=lambda row: dict(row))
    sequence = SimpleNamespace(iter_scenes=lambda: iter(frames or [scene()]), validate_schema=lambda: None)
    args = SimpleNamespace(dataset="highd", mode="episode", summary_csv=str(summary_csv),
        profile_name="balanced", use_trigger=0, use_profile_learner=0, use_retriever=0,
        history_window=10, use_planning_thread=0, inspect_only=False, dry_run=False,
        limit=0, feedback="", ttc_threshold=3., distance_threshold=2., drac_threshold=8.,
        baseline_variant="responsivegpt_full", llm_policy="always", use_case_memory=0,
        rag_mode="none", use_budget_governor=0, disable_rag_cache=True, action_output=0,
        planning_time_horizon_s=3., planning_max_history=8)
    for key, value in (options or {}).items():
        setattr(args, key, value)
    logger = RunLogger(run_dir=str(root))
    logger.write_config({"synthetic_fixture": True, "dataset": args.dataset})
    ctx = dict(logger=logger, service=svc, effective_driver_type="balanced",
               template_profile_path=str(template), baseline_variant="responsivegpt_full")
    with patch("responsivegpt.interface.runner_core.build_event_adapter", return_value=adapter), \
            patch("responsivegpt.interface.runner_core.build_sequence_adapter", return_value=(sequence, str(clip), None)), \
            patch("responsivegpt.interface.runner_core.TriggerPlotter"):
        result = run_interaction_experiment(args, ctx)
    return result, args


def main():
    if (HERE / "probe-results.json").exists():
        raise RuntimeError("Existing probe evidence is immutable; use a new audit version")
    result = {}
    with tempfile.TemporaryDirectory(prefix="responsivegpt-audit-") as tmp:
        root = Path(tmp)
        # Real runner: numeric zero is converted to the disabled sentinel.
        out, args = runner(root / "shard0", options={"shard_id": 0, "num_shards": 2, "inspect_only": True})
        job = {"summary_csv": args.summary_csv, "extra_args": {"shard_id": 0, "num_shards": 2}}
        selected = _selected_sequence_rows(list(range(4)), job)
        result["shard_zero"] = {"expected_events": 2, "actual_events": out["total_events"],
            "validator_expected_events": _expected_event_count(job), "fingerprint_selected_rows": selected}
        assert out["total_events"] == 4 and selected == [0, 1, 2, 3]

        repo = Repo()
        before = repo.load()
        svc = service(repo, {"risk_level": "low"})
        svc.step(scene(), "aggressive", "", allow_profile_update=False)
        result["frozen_profile"] = {"before": before, "after": repo.load(), "allow_profile_update": False}
        assert repo.load() != before

        repo = Repo()
        svc = service(repo, {"risk_level": "high", "is_potential_violation": True})
        before = repo.load()
        svc.step(scene(), "balanced", "")
        result["risk_changes_preference"] = {"before": before, "after": repo.load(), "feedback": ""}
        assert repo.load()["global"]["risk_sensitivity"] > before["global"]["risk_sensitivity"]

        repo = Repo()
        svc = service(repo, {"risk_level": "low", "tuning_suggestion": {"risk_sensitivity": 0.}}, trigger=False)
        before = repo.load()
        svc.step(scene(), "balanced", "")
        result["model_self_tuning"] = {"before": before, "after": repo.load(), "feedback": "", "triggers": []}
        assert repo.load()["global"]["risk_sensitivity"] == 0.4

        result["empty_decision"] = validate_decision_json({})
        assert result["empty_decision"]["risk_level"] == "low"

        # Native action contract validates the action mask but never guardrails.
        ego = {"id": "ego", "class": "car", "lane_id": "0", "x": 0., "y": 0., "vx": 20., "vy": 0.}
        other = dict(ego, id="other", x=1., vx=0.)
        risky = scene(headway_m=1., rel_speed_mps=20., traffic_observation={
            "ego": ego, "vehicles": [other], "available_actions": [1, 3, 4]})
        svc = service(Repo(), {"risk_level": "high", "is_potential_violation": True,
                               "action_id": 3, "recommended_action": "accelerate"}, learner=False)
        svc.action_output = True
        step = svc.step(risky, "balanced", "")
        result["guardrails_not_enforced"] = {"decision": step.decision, "guardrails": step.guardrails}
        assert step.decision["action_id"] == 3 and step.guardrails["min_ttc_threshold"] == 3.

        repo = Repo()
        svc = service(repo, {"risk_level": "low"})
        states = [repo.load()["global"]["risk_sensitivity"]]
        for _ in range(2):
            svc.step(scene(), "balanced", "not unsafe")
            states.append(repo.load()["global"]["risk_sensitivity"])
        result["feedback_negation_and_replay"] = {"feedback": "not unsafe", "same_frame": 0, "risk_sensitivity": states}
        assert states[2] > states[1] > states[0]

        folder = root / "repo"
        folder.mkdir()
        template, runtime = folder / "template.json", folder / "runtime.json"
        template.write_text(json.dumps(default_profile()))
        repo = JsonProfileRepository(str(template), str(runtime))
        original_dump = json.dump
        def failing_dump(value, stream, **kwargs):
            stream.write('{"global":')
            raise OSError("synthetic disk write interruption")
        with patch("responsivegpt.infrastructure.profile_repo.json.dump", side_effect=failing_dump):
            try:
                repo.save(default_profile())
            except OSError:
                pass
        result["profile_interrupted_write"] = {"runtime_bytes_after_failure": runtime.read_text(),
                                                "parseable": False}
        try:
            json.loads(runtime.read_text())
            raise AssertionError("Expected broken profile")
        except json.JSONDecodeError:
            pass

        # A successful response with omitted usage is counted as zero tokens.
        llm = JiekouChatModel(api_key="synthetic-not-a-key", base_url="http://audit.invalid", cache_enabled=False)
        llm.client.chat.completions.create = Mock(return_value=SimpleNamespace(
            usage=None, choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))]))
        llm.configure_budget("unclassified", max_tokens=1)
        llm.complete_json("s", "u")
        llm.complete_json("s", "u2")
        result["missing_usage"] = llm.usage_summary()
        assert result["missing_usage"]["unclassified"]["total_tokens"] == 0
        folder = root / "precheckpoint"
        folder.mkdir()
        (folder / "decisions.jsonl").write_text('{"synthetic_returned_request":true}\n')
        (folder / "runtime_profile.json").write_text('{"synthetic_committed_state":true}')
        _prepare_resume_run_dir(str(folder))
        result["resume_without_checkpoint"] = {"surviving_files": sorted(p.name for p in folder.iterdir())}
        assert not list(folder.iterdir())

        # Service-level cache returns A's output without calling B.
        class Planner:
            def __init__(self, model):
                self.primary_model, self.calls = model, 0
            def complete_json(self, *_):
                self.calls += 1
                return {"recommended_strategy": {"strategy": "yield", "rationale": self.primary_model},
                        "diagnostics": {"fallback": False}}
        a, b = Planner("A"), Planner("B")
        kw = dict(dataset="highd", driver_type="balanced", feedback="", planning_interval=20,
                  current_frame=1, time_horizon_s=3., recent_scene_summaries="[]", recent_safety_summaries="[]",
                  recent_decision_summaries="[]", current_safety_snapshot="{}")
        PlanningService(a, cache_dir=str(root / "planning-cache")).plan(**kw)
        b_result = PlanningService(b, cache_dir=str(root / "planning-cache")).plan(**kw)
        result["planning_cache_cross_model"] = {"a_calls": a.calls, "b_calls": b.calls, "b_result": b_result}
        assert b.calls == 0 and b_result["recommended_strategy"]["rationale"] == "A"

        unknown = scene(ego_speed_mps=None, headway_m=None, lead_speed_mps=None, rel_speed_mps=None)
        metric = compute_frame_safety_metrics(unknown, thresholds_for_dataset("highd"))
        agg = aggregate_episode_safety_metrics([metric])
        alignment = compute_llm_physics_alignment([metric], [{"risk_level": "unknown", "is_potential_violation": False}])
        result["unknown_metrics"] = {"frame": asdict(metric), "episode": asdict(agg), "alignment": asdict(alignment)}
        assert agg.physical_risk_exposure == 0. and alignment.alignment_accuracy == 1.

        plan = {"risk_forecast": {"risk_level": "high"}, "diagnostics": {"fallback": False}}
        safe_metric = compute_frame_safety_metrics(scene(), thresholds_for_dataset("highd"))
        quality = compute_planning_quality([{"frame_pos": 0, "planning": plan}], [safe_metric], [{}], horizon=10)
        result["truncated_future_window"] = quality
        assert quality["planning_confusion"]["fp"] == 1

        metrics = [replace(safe_metric, frame_index=i, unsafe_ttc=(i == 100)) for i in (100, 150)]
        behavior = compute_behavior_safety_metrics(metrics, [{"is_potential_violation": False}, {"is_potential_violation": True}])
        result["reaction_clock"] = {"source_frames": [100, 150], "reported": asdict(behavior)}
        assert behavior.reaction_delay_frames == 1

        try:
            runner(root / "dry-run-unknown-vru", options={"dry_run": True})
            raise AssertionError("Expected optional VRU crash")
        except TypeError as exc:
            result["dry_run_unknown_vru"] = {"error": str(exc)}
        observed_scene = scene(traffic_observation={"ego": ego, "vehicles": [dict(other, x=50., vx=20.)]})
        out, _ = runner(root / "dry-run", options={"dry_run": True}, frames=[observed_scene])
        with (root / "dry-run/frame_metrics.csv").open() as f:
            rows = list(csv.reader(f))
        result["dry_run_csv"] = {"header_length": len(rows[0]), "row_length": len(rows[1]),
                                 "dict_row": dict(zip(rows[0], rows[1]))}
        assert len(rows[0]) - len(rows[1]) == 3

        class FixedDate:
            @staticmethod
            def now():
                return datetime(2026, 11, 7, 12, 0, 0)
        with patch("responsivegpt.evaluation.run_logger.datetime", FixedDate):
            a = RunLogger(str(root / "logs"), "same-tag")
            b = RunLogger(str(root / "logs"), "same-tag")
        a.append_decision({"owner": "A"})
        b.append_decision({"owner": "B"})
        result["run_directory_collision"] = {"same_directory": a.run_dir == b.run_dir,
            "combined_log": Path(a.decisions_path).read_text()}
        assert a.run_dir == b.run_dir

        p = default_profile()
        p["scenario_bias"] = {"highD": {"risk_sensitivity": 0.2}}
        repo = Repo(p)
        svc = service(repo, {"risk_level": "high", "is_potential_violation": True})
        svc.step(scene(), "balanced", "")
        result["overlay_hides_learning"] = {"stored": repo.load()["global"]["risk_sensitivity"],
            "effective": materialize_profile_for_scene(repo.load(), scene())["global"]["risk_sensitivity"]}
        assert result["overlay_hides_learning"]["effective"] == 0.2
        shutil.copytree(root, HERE / "synthetic-raw")
    write("probe-results.json", result)
    print(json.dumps({"counterexamples": len(result), "all_assertions_confirmed": True}))


if __name__ == "__main__":
    capture = io.StringIO()
    try:
        with patch.object(socket.socket, "connect", block_network), \
                patch.object(socket.socket, "connect_ex", block_network), \
                patch("socket.create_connection", block_network), contextlib.redirect_stdout(capture):
            main()
    finally:
        (HERE / "probes.log").write_text(capture.getvalue())
    print(capture.getvalue().splitlines()[-1])
