"""Offline engineering checks; all model calls are synthetic and mocked."""

from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import test_action_workflow as workflow
from test_strong_baselines import _scene, _RiskFrame
from responsivegpt.application.budget_governor import BudgetGovernor
from responsivegpt.application.case_memory import case_memory_hint_text
from responsivegpt.application.planning_memory import PlanningMemory
from responsivegpt.application.planning_policy import (
    hint_metadata_is_fresh, planning_refresh_decision,
)
from responsivegpt.application.planning_schema import default_planning_output, validate_planning_output
from responsivegpt.application.service import ResponsiveGPTService
from responsivegpt.evaluation.planning_freshness import compute_planning_freshness_metrics
from responsivegpt.experiments.validate_runs import validate_run_dir
from responsivegpt.infrastructure.null_modules import NullRetriever, NullTriggerManager, NullProfileLearner
from responsivegpt.rag import RAGOrchestrator


def plan(ttl=10):
    return {"confidence":0.8,"recommended_strategy":{"strategy":"yield"},"risk_forecast": {"risk_level": "high"},
            "staleness_control": {"valid_for_frames": ttl},
            "reactive_guidance": {"fast_rule_hint": "FRESH_PLANNING_SENTINEL"},
            "diagnostics": {"fallback": False}}


def refresh(**overrides):
    settings = dict(enabled=True, runnable=True, mode="interval_risk", current_frame=11,
                    last_attempt_frame=0, interval=100, min_gap=100, risk_due=False,
                    stale_due=True, phase_changed=False, risk_phase="low",
                    call_budget_exhausted=False, api_budget_exhausted=False)
    return planning_refresh_decision(**{**settings, **overrides})


class PlanningMemoryTests(unittest.TestCase):
    def test_inclusive_boundary_and_unknown_clock(self):
        memory = PlanningMemory()
        self.assertEqual("missing", memory.freshness(10)["state"])
        self.assertTrue(memory.update(plan(), 10))
        self.assertTrue(memory.to_reactive_hint(20))
        self.assertEqual("", memory.to_reactive_hint(21))
        self.assertEqual("", memory.to_reactive_hint())
        self.assertEqual("invalid_clock", memory.freshness(9)["state"])
        self.assertTrue(hint_metadata_is_fresh(memory.admission(20), 20))
        self.assertFalse(hint_metadata_is_fresh(memory.admission(20), 21))

    def test_missing_or_invalid_validity_is_never_repaired_into_permission(self):
        for ttl in (None, -1, True, "bad", float("nan"), float("inf"), 1.5):
            with self.subTest(ttl=ttl):
                memory = PlanningMemory()
                if isinstance(ttl,float) and not __import__("math").isfinite(ttl):
                    with self.assertRaises(ValueError):validate_planning_output(plan(ttl))
                    self.assertEqual("missing",memory.freshness(0)["state"])
                    continue
                validated = validate_planning_output(plan(ttl))
                self.assertIsNone(validated["staleness_control"]["valid_for_frames"])
                memory.update(validated, 0)
                self.assertEqual("invalid_validity", memory.freshness(0)["state"])
                self.assertEqual("", memory.to_reactive_hint(0))
        missing = plan()
        del missing["staleness_control"]
        self.assertIsNone(validate_planning_output(missing)["staleness_control"]["valid_for_frames"])

    def test_zero_validity_is_current_frame_only(self):
        memory = PlanningMemory()
        memory.update(plan(0), 0)
        self.assertTrue(memory.to_reactive_hint(0))
        self.assertEqual("", memory.to_reactive_hint(1))

    def test_failed_or_backdated_update_does_not_rejuvenate_memory(self):
        memory = PlanningMemory()
        memory.update(plan(), 10)
        for output, frame in ((default_planning_output("timeout"), 19), (plan(), 9), (plan(), None)):
            self.assertFalse(memory.update(output, frame))
        self.assertEqual(10, memory.last_update_frame)
        self.assertEqual(1, len(memory.history))
        self.assertTrue(memory.to_reactive_hint(20))
        self.assertEqual("", memory.to_reactive_hint(21))

    def test_compact_hint_keeps_valid_json_and_expiration_fields(self):
        memory = PlanningMemory()
        output = plan()
        output["reactive_guidance"]["fast_rule_hint"] *= 1000
        memory.update(output, 10)
        before = deepcopy(memory.get())
        hint = memory.to_reactive_hint(11, max_chars=450)
        self.assertLessEqual(len(hint), 450)
        self.assertEqual(10, json.loads(hint)["valid_for_frames"])
        self.assertEqual(1, json.loads(hint)["planning_age_frames"])
        self.assertEqual("", memory.to_reactive_hint(11, max_chars=1))
        self.assertEqual(before, memory.get())

    def test_peek_off_and_disabled_are_not_fresh_hint_admissions(self):
        memory = PlanningMemory()
        memory.update(plan(), 0)
        self.assertFalse(hint_metadata_is_fresh(memory.admission(0, peek=False), 0))
        self.assertFalse(hint_metadata_is_fresh(memory.admission(0, enabled=False), 0))


class PlanningRefreshTests(unittest.TestCase):
    def test_expiry_does_not_override_gap_or_budgets(self):
        decision = refresh()
        self.assertTrue(decision["due"])
        self.assertEqual("planning_min_gap", decision["blocked_reason"])
        for key, reason in (("call_budget_exhausted", "planning_call_budget_exhausted"),
                            ("api_budget_exhausted", "planning_api_budget_exhausted")):
            for last in (None, 0):
                decision = refresh(last_attempt_frame=last, **{key: True})
                self.assertFalse(decision["allowed"])
                self.assertEqual(reason, decision["blocked_reason"])

    def test_interval_uses_elapsed_source_frames_not_modulo_or_rows(self):
        self.assertTrue(refresh(mode="interval", current_frame=207, last_attempt_frame=103)["allowed"])
        decision = refresh(mode="interval", current_frame=200, last_attempt_frame=150)
        self.assertFalse(decision["due"])
        self.assertTrue(refresh(current_frame=200, last_attempt_frame=100)["allowed"])
        # A failed attempt at 195 still enforces a cooldown, even if the old plan is stale.
        self.assertEqual("planning_min_gap", refresh(current_frame=200, last_attempt_frame=195)["blocked_reason"])

    def test_modes_and_unavailable_source_clock(self):
        self.assertFalse(refresh(mode="risk", risk_due=False)["due"])
        self.assertFalse(refresh(mode="interval", stale_due=True)["due"])
        self.assertIn("stale_due", refresh()["refresh_reasons"])
        self.assertEqual(["first_frame"], refresh(last_attempt_frame=None)["refresh_reasons"])
        for options in ({"current_frame": None}, {"current_frame": 0, "last_attempt_frame": 1},
                        {"enabled": False}, {"runnable": False}):
            self.assertFalse(refresh(**options)["allowed"])

    def test_budget_governor_extends_gap_but_never_validity(self):
        governed = BudgetGovernor(enabled=True).govern(
            frame_pos=25, elapsed_s=0, reactive_budget={},
            planning_budget={"attempts": 19, "max_attempts": 20}, rag_top_k=4,
            llm_max_stale_frames=10, llm_risk_threshold=.45, llm_risk_delta_threshold=.1,
            planning_interval=20, planning_min_gap=20)
        self.assertEqual("critical", governed["mode"])
        memory = PlanningMemory()
        memory.update(plan(10), 0)
        decision = refresh(current_frame=25, interval=governed["planning_interval"],
                           min_gap=governed["planning_min_gap"])
        self.assertEqual("planning_min_gap", decision["blocked_reason"])
        self.assertEqual("", memory.to_reactive_hint(25))
        self.assertEqual(10, memory.get()["staleness_control"]["valid_for_frames"])


class PlanningPromptTests(unittest.TestCase):
    def test_service_defense_in_depth_preserves_independent_case_memory(self):
        llm, repo = Mock(), Mock()
        llm.complete_json.side_effect = lambda *args: dict(confidence=0.8,is_potential_violation=False, risk_level="low",
                                                        recommended_action="maintain")
        repo.load.return_value = {"global": {"risk_sensitivity": .5}}
        service = ResponsiveGPTService(NullRetriever(), llm, repo, NullTriggerManager(), NullProfileLearner())
        memory = PlanningMemory()
        memory.update(plan(0), 0)
        case_hint = case_memory_hint_text({"hit": True, "matches": [{"source_event_index": 1}]})
        for metadata in (None, memory.admission(0), memory.admission(1), {"planning_age_frames": 0}):
            service.step(scene=replace(_scene(), frame_index=1), frame_safety=_RiskFrame(),
                         driver_type="balanced", feedback="", planning_hint="EXPIRED_SENTINEL",
                         planning_metadata={**(metadata or {}), "case_memory_hint": case_hint})
            prompt = llm.complete_json.call_args.args[1]
            self.assertNotIn("EXPIRED_SENTINEL", prompt)
            self.assertNotIn("[Planning Thread Insight]", prompt)
            self.assertIn("[Causal Prior-Episode Memory]", prompt)

    def test_metric_denominators_exclude_held_decisions(self):
        memory = PlanningMemory()
        memory.update(plan(0), 0)
        native = {"scene": {"frame_index": 0}, "decision_source": "llm",
                  "decision": {"_planning_hint_used": True}, "planning_admission": memory.admission(0),
                  "planning_hint": "fresh"}
        held = {**native, "decision_source": "dilu_action_hold"}
        invalid = {**native, "scene": {"frame_index": 1}}
        result = compute_planning_freshness_metrics([native, held, invalid], enabled=True)
        self.assertEqual(3, result["evaluation_frames"])
        self.assertEqual(2, result["successful_native_decisions"])
        self.assertEqual(1, result["native_invalid_hint_injections"])
        self.assertIsNone(compute_planning_freshness_metrics([], enabled=True)["native_hint_injection_rate"])


class PlanningRunnerTests(unittest.TestCase):
    def run_fixture(self, root, *, options, planner, scenes=None, risk_only=False):
        summary, clip, adapter, sequence, *_ = workflow.fixture(root)
        if scenes is not None:
            sequence = SimpleNamespace(iter_scenes=lambda: iter(scenes), validate_schema=lambda: None)
        run_dir = root / "run"
        module = "responsivegpt.interface.runner_core"
        prompts = []
        original = ResponsiveGPTService.step
        original_rag = RAGOrchestrator.run
        rag_hints = []

        def capture_rag(rag, *args, **kwargs):
            rag_hints.append(kwargs.get("planning_hint"))
            return original_rag(rag, *args, **kwargs)

        def capture(service, *args, **kwargs):
            result = original(service, *args, **kwargs)
            prompts.append(service.llm.client.chat.completions.create.call_args.kwargs["messages"])
            return result

        with patch(module + ".PlanningService.plan", side_effect=planner) as planning, \
                patch(module + ".planning_reactive_conflict", return_value=(True, {})) as conflict, \
                patch.object(RAGOrchestrator, "run", capture_rag), \
                patch.object(ResponsiveGPTService, "step", capture):
            result = workflow.NativeRunWorkflowTests()._run(
                run_dir, "responsivegpt_full", summary, clip, adapter, sequence, risk_only=risk_only,
                planning_options={"use_planning_thread": 1, **options})
        records = [json.loads(line) for line in (run_dir / "decisions.jsonl").read_text().splitlines()]
        self.assertEqual([row["planning_hint"] for row in records], rag_hints)
        return result, records, planning, conflict, prompts

    def test_expired_hints_do_not_reach_prompts_rag_or_conflict_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, records, planning, conflict, prompts = self.run_fixture(
                Path(tmp), options={"planning_min_gap": 100}, planner=lambda **kw: plan(0))
            self.assertEqual(2, planning.call_count)
            self.assertEqual(2, conflict.call_count)
            self.assertEqual(2, sum("FRESH_PLANNING_SENTINEL" in json.dumps(prompt) for prompt in prompts))
            for row in records:
                if row["scene"]["frame_index"] > 0:
                    self.assertEqual("", row["planning_hint"])
                    self.assertFalse(row["planning_reactive_conflict"])
                    self.assertNotIn("planning_hint_updated", row["llm_call_reasons"])
            metrics = result["global_planning_freshness"]
            self.assertEqual(4, metrics["expired_hint_suppressed_frames"])
            self.assertEqual(4, metrics["successful_native_decisions"])
            self.assertEqual(2, metrics["native_hint_injected_decisions"])
            self.assertEqual(0, metrics["native_invalid_hint_injections"])
            self.assertEqual({"planning_min_gap": 4}, metrics["refresh_blocked_reason_distribution"])
            self.assertFalse(validate_run_dir(Path(tmp) / "run")["execution_failure_reasons"])

    def test_source_frame_gaps_and_source_zero_are_scheduled_correctly(self):
        with tempfile.TemporaryDirectory() as tmp:
            scenes = [replace(_scene(), frame_index=i) for i in (0, 25, 101)]
            _, records, planning, _, _ = self.run_fixture(
                Path(tmp), options={"planning_min_gap": 100, "planning_interval": 100},
                planner=lambda **kw: plan(10), scenes=scenes, risk_only=True)
            self.assertEqual([0, 101, 0, 101], [call.kwargs["current_frame"] for call in planning.call_args_list])
            self.assertEqual(["fresh", "stale", "fresh"] * 2,
                             [row["planning_admission"]["state"] for row in records])

    def test_call_cap_never_authorizes_stale_hint_or_extra_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, _, planning, _, _ = self.run_fixture(
                Path(tmp), options={"planning_min_gap": 0, "max_planning_calls": 1},
                planner=lambda **kw: plan(0))
            self.assertEqual(1, planning.call_count)
            self.assertEqual(1, result["planning_calls"])
            metrics = result["global_planning_freshness"]
            self.assertEqual(1, metrics["native_hint_injected_decisions"])
            self.assertEqual({"planning_call_budget_exhausted": 5}, metrics["refresh_blocked_reason_distribution"])

    def test_api_budget_exhaustion_blocks_first_attempt_but_not_reactive(self):
        with tempfile.TemporaryDirectory() as tmp, patch(
            "responsivegpt.infrastructure.llm_jiekou.JiekouChatModel.budget_exhausted",
            side_effect=lambda scope: scope == "planning",
        ):
            result, _, planning, _, _ = self.run_fixture(
                Path(tmp), options={}, planner=lambda **kw: plan(0))
            self.assertEqual(0, planning.call_count)
            metrics = result["global_planning_freshness"]
            self.assertEqual(4, metrics["successful_native_decisions"])
            self.assertEqual(0, metrics["native_hint_injected_decisions"])
            self.assertEqual({"planning_api_budget_exhausted": 6}, metrics["refresh_blocked_reason_distribution"])

    def test_validation_rejects_mixed_policy_without_discarding_legacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.run_fixture(Path(tmp), options={}, planner=lambda **kw: plan())
            run_dir = Path(tmp) / "run"
            config_path = run_dir / "config.json"
            config = json.loads(config_path.read_text())
            config.pop("planning_policy")
            workflow.write_json(config_path, config)
            self.assertIn("config planning policy != final summary",
                          validate_run_dir(run_dir)["execution_failure_reasons"])
            for filename in ("summary.json", "episode_checkpoint.json"):
                path = run_dir / filename
                obj = json.loads(path.read_text())
                obj.pop("planning_policy")
                if "summary" in obj:
                    obj["summary"].pop("planning_policy")
                workflow.write_json(path, obj)
            self.assertFalse(any("planning policy" in reason
                                 for reason in validate_run_dir(run_dir)["execution_failure_reasons"]))

    def test_validation_rejects_recorded_freshness_contract_violation(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.run_fixture(Path(tmp), options={}, planner=lambda **kw: plan())
            run_dir = Path(tmp) / "run"
            path = run_dir / "summary.json"
            summary = json.loads(path.read_text())
            summary["global_planning_freshness"]["native_invalid_hint_injections"] = 1
            workflow.write_json(path, summary)
            self.assertIn("Planning freshness contract violated at native decisions",
                          validate_run_dir(run_dir)["execution_failure_reasons"])

    def test_failed_refresh_keeps_original_issue_frame_and_expires_normally(self):
        with tempfile.TemporaryDirectory() as tmp:
            def planner(**kwargs):
                return plan(1) if kwargs["current_frame"] == 0 else default_planning_output("fixture timeout")
            result, records, planning, _, _ = self.run_fixture(
                Path(tmp), options={"planning_min_gap": 1, "planning_risk_threshold": 0}, planner=planner)
            self.assertEqual(6, planning.call_count)
            self.assertEqual(4, result["planning_failures"])
            self.assertEqual([0, 1, 2] * 2, [row["planning_admission"]["planning_age_frames"] for row in records])
            self.assertEqual(["fresh", "fresh", "stale"] * 2,
                             [row["planning_admission"]["state"] for row in records])

    def test_peek_off_preserves_planning_but_blocks_all_hint_side_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, records, planning, conflict, prompts = self.run_fixture(
                Path(tmp), options={"planning_peek": 0}, planner=lambda **kw: plan())
            self.assertEqual(2, planning.call_count)
            self.assertEqual(0, conflict.call_count)
            self.assertTrue(all(not row["planning_hint"] for row in records))
            self.assertFalse(any("FRESH_PLANNING_SENTINEL" in json.dumps(prompt) for prompt in prompts))
            self.assertEqual(0, result["global_planning_freshness"]["native_hint_injected_decisions"])


if __name__ == "__main__":
    unittest.main()
