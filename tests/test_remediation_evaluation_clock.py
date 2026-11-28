from types import SimpleNamespace
import unittest

from responsivegpt.evaluation.planning_quality import compute_planning_quality
from responsivegpt.evaluation.safety_metrics import compute_behavior_safety_metrics


def metric(frame, risky=False, fps=None):
    return SimpleNamespace(
        frame_index=frame,
        frame_rate_hz=fps,
        source_time_s=None,
        unsafe_ttc=risky,
        unsafe_drac=False,
        unsafe_dcpa=False,
        unsafe_future_distance=False,
        physical_risk_index=0.8 if risky else 0.1,
    )


class EvaluationClockTests(unittest.TestCase):
    def test_resampling_changes_steps_but_not_physical_delay_or_trigger_time(self):
        dense = [metric(i, i == 100, 25) for i in range(100, 151)]
        sparse = [metric(100, True, 25), metric(150, False, 25)]
        a = compute_behavior_safety_metrics(
            dense,
            [{"is_potential_violation": i == 50} for i in range(51)],
            {50: ["trigger"]},
        )
        b = compute_behavior_safety_metrics(
            sparse,
            [{"is_potential_violation": False}, {"is_potential_violation": True}],
            {1: ["trigger"]},
        )
        self.assertEqual((50, 1), (a.reaction_delay_steps, b.reaction_delay_steps))
        for result in (a, b):
            self.assertEqual(
                (50, 2), (result.reaction_delay_source_frames, result.reaction_delay_s)
            )
            self.assertEqual(
                (50, 2), (result.trigger_delay_frames, result.trigger_delay_s)
            )
            self.assertEqual(
                (50, 2),
                (
                    result.reaction_observation_window_frames,
                    result.reaction_observation_window_s,
                ),
            )

    def test_unknown_fps_never_guesses_seconds_and_episode_state_resets(self):
        result = compute_behavior_safety_metrics(
            [metric(100, True), metric(150)],
            [{"is_potential_violation": False}, {"is_potential_violation": True}],
        )
        self.assertEqual(50, result.reaction_delay_source_frames)
        self.assertIsNone(result.reaction_delay_s)
        safe = compute_behavior_safety_metrics([metric(0), metric(1)], [{}, {}])
        self.assertEqual("not_applicable", safe.reaction_status)
        self.assertIsNone(safe.reaction_delay_frames)
        censored = compute_behavior_safety_metrics(
            [metric(0, True), metric(1)], [{"is_potential_violation": False}] * 2
        )
        self.assertEqual("censored", censored.reaction_status)
        self.assertIsNone(censored.reaction_success_rate)

    def test_time_horizon_boundary_gaps_unknown_and_observed_partial_positive(self):
        from responsivegpt.evaluation.evaluation_clock import future_window

        for fps in (5, 25):
            frames = [metric(i, False, fps) for i in range(2 * fps + 2)]
            frames[-1].physical_risk_index = 0.9
            self.assertIs(future_window(frames, 0, time_horizon_s=2)["value"], False)
            frames[-2].unsafe_ttc = True
            self.assertIs(future_window(frames, 0, time_horizon_s=2)["value"], True)
            frames[-2].unsafe_ttc = False
            del frames[2]
            self.assertEqual(
                "censored", future_window(frames, 0, time_horizon_s=2)["status"]
            )
            frames[1].unsafe_ttc = True
            self.assertEqual(
                "observed", future_window(frames, 0, time_horizon_s=2)["status"]
            )
        unknown = metric(1)
        unknown.physical_risk_index = None
        self.assertEqual(
            "unknown",
            future_window([metric(0), unknown], 0, horizon_frames=1)["status"],
        )
        self.assertEqual(
            "unknown",
            future_window([metric(0), metric(1)], 0, time_horizon_s=2)["status"],
        )

    def test_duplicate_nonmonotonic_or_inconsistent_clocks_are_invalid(self):
        from responsivegpt.evaluation.evaluation_clock import future_window

        for frames in (
            [metric(1), metric(1)],
            [metric(2), metric(1)],
            [metric(0, False, 5), metric(1, False, 25)],
            [metric(0, False, -1), metric(1)],
        ):
            self.assertEqual("invalid", future_window(frames, 0)["status"])
        frames = [metric(0, False, 5), metric(1, False, 5)]
        frames[0].source_time_s = 0
        frames[1].source_time_s = 1
        self.assertEqual("invalid", future_window(frames, 0)["status"])

    def test_sparse_source_frames_are_not_list_positions(self):
        result = compute_behavior_safety_metrics(
            [metric(100, True, 25), metric(150, False, 25)],
            [{"is_potential_violation": False}, {"is_potential_violation": True}],
        )
        self.assertEqual(50, result.reaction_delay_frames)
        self.assertEqual(1, result.reaction_delay_steps)
        self.assertEqual(50, result.reaction_delay_source_frames)
        self.assertEqual(2, result.reaction_delay_s)

    def test_truncated_negative_window_is_censored(self):
        result = compute_planning_quality(
            [{"frame_pos": 0, "planning": {"risk_forecast": {"risk_level": "high"}}}],
            [metric(0), metric(1)],
            [{}, {}],
            horizon=10,
        )
        self.assertEqual(
            {"tp": 0, "fp": 0, "fn": 0, "tn": 0}, result["planning_confusion"]
        )
        self.assertEqual(1, result["censored_count"])

    def test_current_frame_is_excluded_from_strict_future_window(self):
        result = compute_planning_quality(
            [{"frame_pos": 0, "planning": {"risk_forecast": {"risk_level": "high"}}}],
            [metric(0, True), metric(1), metric(2)],
            [{}, {}, {}],
            horizon=2,
        )
        self.assertEqual(1, result["planning_confusion"]["fp"])
        self.assertEqual(0, result["planning_confusion"]["tp"])

    def test_unknown_prediction_does_not_become_negative(self):
        result = compute_planning_quality(
            [
                {
                    "frame_pos": 0,
                    "planning": {"risk_forecast": {"risk_level": "unknown"}},
                }
            ],
            [metric(0), metric(1)],
            [{}, {}],
            horizon=1,
        )
        self.assertEqual(0, sum(result["planning_confusion"].values()))
