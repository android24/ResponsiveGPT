"""Offline synthetic fixtures; no generated scientific labels or model requests."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from responsivegpt.evaluation.planning_quality import compute_planning_quality
from responsivegpt.application.online_inputs import replay_input_policy
from responsivegpt.experiments.audit_planning_quality import (
    audit, diagnose_forecast, hint_freshness, proxy_labels, summarize,
)


def row(frame, index=.1, flag=False):
    return {"event_index": 0, "scene": {"frame_index": frame}, "metadata": {"fps": 25.0},
            "frame_safety": {"frame_index": frame, "physical_risk_index": index,
                             "unsafe_ttc": flag, "unsafe_drac": False, "unsafe_dcpa": False,
                             "unsafe_future_distance": False},
            "decision": {"risk_level": "low", "recommended_action": "maintain_speed"}}


def plan(frame=100, level="high", horizon=3.):
    return {"event_index": 0, "frame_index": frame, "frame_pos": 0, "planning_success": True,
            "planning": {"risk_forecast": {"risk_level": level, "time_horizon_s": horizon},
                         "diagnostics": {"fallback": False}}}


def diagnose(record, rows):
    return diagnose_forecast(record, rows, frame_rate_hz=25, legacy_horizon_frames=10)


class PlanningAuditTests(unittest.TestCase):
    def test_seconds_source_frames_excludes_current_and_includes_end(self):
        rows = [row(i) for i in range(100, 177)]
        rows[0] = row(100, .9, True)
        rows[75] = row(175, .9, True)
        result = diagnose(plan(), rows)
        self.assertEqual(75, result["aligned_window"]["observed_frames"])
        self.assertTrue(result["observed_future_proxy_labels"]["index_ge_0_65"])
        rows[75] = row(175)
        rows[76] = row(176, .9, True)
        result = diagnose(plan(), rows)
        self.assertFalse(result["observed_future_proxy_labels"]["index_ge_0_65"])
        self.assertEqual(.36, result["legacy_window"]["last_frame_offset_s"])

    def test_source_time_not_filtered_row_position(self):
        record = plan(frame=150)
        record["frame_pos"] = 77
        result = diagnose(record, [row(i) for i in range(150, 226)])
        self.assertTrue(result["eligible"])
        self.assertFalse(result["legacy_position_matches_source"])
        self.assertEqual(225, result["aligned_window"]["end_inclusive"])

    def test_holes_and_tail_are_censored_even_when_risk_observed(self):
        rows = [row(i, .8) for i in range(100, 175) if i != 125]
        result = diagnose(plan(), rows)
        self.assertEqual(1, result["aligned_window"]["missing_internal_frames"])
        self.assertEqual(1, result["aligned_window"]["right_censored_frames"])
        self.assertTrue(result["observed_future_proxy_labels"]["index_ge_0_65"])
        self.assertFalse(result["scorable_endpoints"]["index_ge_0_65"])
        self.assertEqual(0, summarize([result])["endpoints"]["index_ge_0_65"]["scored_forecasts"])

    def test_unknown_and_fallback_are_not_negative_predictions(self):
        rows = [row(i) for i in range(100, 176)]
        for level in ("unknown", "bad", ""):
            result = diagnose(plan(level=level), rows)
            self.assertIsNone(result["predicted_high"])
            self.assertFalse(result["eligible"])
        for field in ("diagnostics", "planning_success"):
            record = plan()
            if field == "diagnostics":
                record["planning"][field]["fallback"] = True
            else:
                record[field] = False
            self.assertIn("planning_failed_or_fallback", diagnose(record, rows)["exclusion_reasons"])

    def test_invalid_horizons_never_default_to_three_seconds(self):
        for horizon in (None, 0, -1, float("nan"), float("inf"), 1e308, "3", True, .01):
            with self.subTest(horizon=horizon):
                result = diagnose(plan(horizon=horizon), [row(i) for i in range(100, 176)])
                self.assertIn("invalid_or_subframe_horizon", result["exclusion_reasons"])
                self.assertFalse(result["eligible"])

    def test_missing_metrics_are_unknown_not_false(self):
        self.assertIsNone(proxy_labels({})["index_ge_0_65"])
        self.assertIsNone(proxy_labels({})["any_unsafe_or_high_index"])
        rows = [row(i, None) for i in range(100, 176)]
        result = diagnose(plan(), rows)
        self.assertTrue(result["eligible"])
        self.assertFalse(result["scorable_endpoints"]["index_ge_0_65"])
        self.assertEqual(1, summarize([result])["endpoints"]["index_ge_0_65"]["unknown_target_windows"])

    def test_medium_threshold_proxy_is_not_high_index(self):
        result = diagnose(plan(level="medium"), [row(i, .4, True) for i in range(100, 176)])
        summary = summarize([result])
        self.assertEqual(1, summary["endpoints"]["any_unsafe_or_high_index"]["confusion"]["fn"])
        self.assertEqual(1, summary["endpoints"]["index_ge_0_65"]["confusion"]["tn"])
        self.assertIsNone(summary["endpoints"]["index_ge_0_65"]["recall"])

    def test_frame_order_identity_and_fps_fail_closed(self):
        for rows in ([row(100), row(100)], [row(101), row(100)], [row(101)], [row(None)]):
            with self.assertRaises(ValueError):
                diagnose(plan(), rows)
        bad = row(100)
        bad["frame_safety"]["frame_index"] = 101
        with self.assertRaisesRegex(ValueError, "Safety/scene"):
            diagnose(plan(), [bad])
        for fps in (0, -1, float("nan"), True):
            with self.assertRaises(ValueError):
                diagnose_forecast(plan(), [row(100)], frame_rate_hz=fps, legacy_horizon_frames=10)

    def test_summary_keeps_all_forecasts_and_defined_denominators(self):
        rows = [row(i, .8) for i in range(100, 176)]
        records = [diagnose(plan(), rows), diagnose(plan(level="low"), rows),
                   diagnose(plan(level="unknown"), rows)]
        result = summarize(records)
        self.assertEqual(3, result["forecasts"])
        self.assertEqual(2, result["eligible_forecasts"])
        self.assertEqual(.5, result["endpoints"]["index_ge_0_65"]["recall"])
        self.assertIsNone(result["endpoints"]["index_ge_0_65"]["false_alarm_rate"])

    def test_freshness_uses_native_ticks_same_episode_and_successful_updates(self):
        records = [plan(), plan(111)]
        records[0]["planning"]["staleness_control"] = {"valid_for_frames": 10}
        records[1]["planning"]["diagnostics"]["fallback"] = True
        rows = [row(110), row(111), row(112), row(113)]
        for r in rows:
            r["decision_source"] = "llm"
            r["decision"]["_planning_hint_used"] = True
        rows[2]["decision_source"] = "reuse_last_decision"
        rows[3]["event_index"] = 1
        result = hint_freshness(records, rows)
        self.assertEqual(3, result["native_decisions"])
        self.assertEqual(1, result["stale_hint_used_native_decisions"])
        self.assertEqual(1, result["unknown_freshness_used_native_decisions"])
        self.assertFalse(result["records"][0]["stale"])

    def test_audit_reproduces_legacy_preserves_sources_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / "run"
            run.mkdir()
            rows, plans = [row(i) for i in range(100, 176)], [plan()]
            prior = compute_planning_quality(plans, [SimpleNamespace(**r["frame_safety"]) for r in rows],
                                             [r["decision"] for r in rows], horizon=10)
            data = {"decisions.jsonl": rows, "planning_trace.jsonl": plans,
                    "episode_summary.jsonl": [{"event_index": 0, "planning_quality": prior}]}
            for name, records in data.items():
                (run / name).write_text("".join(json.dumps(r) + "\n" for r in records))
            config = {"baseline_variant": "responsivegpt_full", "dataset": "ind",
                      "input_policy": replay_input_policy(SimpleNamespace(mode="episode", frame_selection="all"))}
            (run / "config.json").write_text(json.dumps(config))
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"runs": [{"method": "full", "run_dir": str(run)}]}))
            before = {p: p.read_bytes() for p in run.iterdir()}
            kwargs = dict(frame_rate_hz=25, legacy_horizon_frames=10)
            report = audit(manifest, root / "audit", **kwargs)
            self.assertTrue(report["reports"][0]["legacy_episodes"][0]["matches_logged"])
            self.assertEqual(0, report["model_requests"])
            self.assertEqual(before, {p: p.read_bytes() for p in run.iterdir()})
            with self.assertRaises(FileExistsError):
                audit(manifest, root / "audit", **kwargs)
            with self.assertRaisesRegex(ValueError, "FPS contradicts"):
                audit(manifest, root / "wrong-fps", frame_rate_hz=10, legacy_horizon_frames=10)
            damaged = deepcopy(data["episode_summary.jsonl"][0])
            damaged["planning_quality"]["planning_hit_rate"] = .123
            (run / "episode_summary.jsonl").write_text(json.dumps(damaged) + "\n")
            with self.assertRaisesRegex(ValueError, "does not reproduce"):
                audit(manifest, root / "bad-score", **kwargs)
            config["input_policy"]["current_frame_input_eligible"] = False
            (run / "config.json").write_text(json.dumps(config))
            with self.assertRaisesRegex(ValueError, "episode/all"):
                audit(manifest, root / "retrospective", **kwargs)


if __name__ == "__main__":
    unittest.main()
