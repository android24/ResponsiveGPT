"""Synthetic, non-registered contract cases. Never steps a simulator."""
import unittest
from copy import deepcopy
from importlib import import_module

from contrast import SingleQuestion, SPEED
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator

Confirmation = import_module("docs.verification.20261203_g6_confirm_write_v1.write_gate").Confirmation
HEADWAY = "following_margin_s"
VALUES = {HEADWAY: 2., SPEED: 20., "comfort_jerk_mps3": 1.5}
SNAP = dict(user_id="fixture", profile_hash="h", profile_version=0, values=VALUES)


def fixture(arm, dim, at=63.2, delta=.5):
    gate = Confirmation("test")
    gate.arm("fixture", 0, "h", dim, delta, ["a", "b"], at)
    return SingleQuestion(arm, gate)


def reply(q, offset):
    target = {**VALUES, SPEED: VALUES[SPEED] + offset}
    return ControlledEvaluator({"fixture": target}, program="P2").feedback(
        user_id="fixture", decision_id=f"episode:{q.start//300}:frame:{q.start}",
        source_snapshot=SNAP, window_score=None, observed_at_s=(q.start+15)/5,
        query_index=sorted(VALUES).index(q.asked))


def permitted(p, event, dim, delta):
    return p.gate.permits("fixture", 0, "h", [event["feedback_id"]], content_hash(event),
                          dim, delta, event["arrived_at_time_s"])


class ContractTests(unittest.TestCase):
    def test_same_slot_different_question_not_a_new_candidate(self):
        for offset in (-2.5, 2.5):
            for arm in ("native", "speed"):
                with self.subTest(arm=arm, offset=offset):
                    p = fixture(arm, HEADWAY)
                    original = deepcopy(p.gate.request)
                    q = p.issue(360, SNAP)
                    self.assertEqual(q.asked, HEADWAY if arm == "native" else SPEED)
                    event = reply(q, offset)
                    self.assertEqual(event["direction"], 0 if arm == "native" else (1 if offset > 0 else -1))
                    self.assertEqual(p.accept(360, SNAP, event),
                                     "native_attestation" if arm == "native" else "information_only")
                    self.assertEqual(p.gate.request, original)
                    for dim in (SPEED, HEADWAY):
                        self.assertFalse(permitted(p, event, dim, .5))
                        self.assertFalse(permitted(p, event, dim, -.5))
                    self.assertIsNone(p.issue(360, SNAP))
                    self.assertIsNone(p.issue(420, SNAP))
                    with self.assertRaises(ValueError):
                        p.accept(360, SNAP, event)

    def test_same_coordinate_preserves_native_gate_for_both_arms(self):
        for arm in ("native", "speed"):
            for delta in (-.5, .5):
                for offset in (-2.5, -.5, .5, 2.5):
                    p = fixture(arm, SPEED, delta=delta)
                    e = reply(p.issue(360, SNAP), offset)
                    self.assertEqual(p.accept(360, SNAP, e), "native_attestation")
                    self.assertEqual(permitted(p, e, SPEED, delta), abs(offset) > .5 and offset*delta > 0)
                    self.assertFalse(permitted(p, e, SPEED, -delta))

    def test_opportunity_is_not_created(self):
        for arm in ("native", "speed"):
            p = SingleQuestion(arm, Confirmation("empty"))
            self.assertIsNone(p.issue(360, SNAP))
            self.assertIsNone(fixture(arm, HEADWAY, at=99.2).issue(480, SNAP))
            p = fixture(arm, HEADWAY)
            for frame, snap in ((300, SNAP), (420, SNAP), (360, {**SNAP, "profile_version": 1})):
                self.assertIsNone(p.issue(frame, snap))

    def test_off_coordinate_receipt_still_requires_binding(self):
        for key, value in (("dimension", HEADWAY), ("user_id", "foreign"),
                           ("source", "model_inference"), ("arrived_at_time_s", 75.4),
                           ("feedback_id", "P2:other"), ("target_decision_id", "other")):
            p = fixture("speed", HEADWAY)
            e = reply(p.issue(360, SNAP), -2.5)
            with self.assertRaises(ValueError):
                p.accept(360, SNAP, {**e, key: value})
            self.assertFalse(p.received)
            self.assertIsNone(p.gate.answer)


if __name__ == "__main__":
    unittest.main()
