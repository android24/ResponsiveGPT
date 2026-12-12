import copy
import json
import unittest

from design_check import CELLS, HERE, describe, validate


class DesignTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((HERE / "protocol.json").read_text())
        self.cells = {k: {"delta": -0.02, "exercise": "EXPECTED_SPEED_DIRECTION"} for k in CELLS}

    def test_complete_design(self):
        validate(self.plan)

    def test_allocation_arms_and_context_cannot_be_duplicated(self):
        self.plan["design"]["order"][1][3] = "allow"
        with self.assertRaises(ValueError):
            validate(self.plan)

    def test_no_moving_condition_window_or_budget(self):
        for section, key, value in (("design","evaluation_lead_offset_mps",{"limited":-2,"room":0}),
                                    ("design","public_speed_range_mps",[18,21]),
                                    ("comparison","windows",[[3,12],[43,57]]),
                                    ("comparison","feedback_opportunities",9),
                                    ("proposed_caps","cloud_calls",1)):
            with self.subTest(key=key):
                modified = copy.deepcopy(self.plan)
                modified[section][key] = value
                with self.assertRaises(ValueError):
                    validate(modified)

    def test_modulation_sign_and_fixture_only(self):
        self.cells["low","room"]["delta"] = -0.03
        r = describe(self.cells)
        self.assertEqual(r["joint"], "CONSISTENT_IN_FIXTURE")
        self.assertAlmostEqual(r["modulation"]["low"], -0.01)

    def test_unknown_context_never_fills_in_from_other_goal(self):
        self.cells["low","limited"] = None
        r = describe(self.cells)
        self.assertEqual((r["observed"],r["enrolled"],r["joint"]), (3,4,"INCOMPLETE"))
        self.assertIsNone(r["modulation"]["low"])
        self.assertEqual(r["modulation"]["high"], 0)
        del self.cells["low","limited"]
        with self.assertRaises(ValueError):
            describe(self.cells)

    def test_counterexample_not_hidden_by_missing_or_average(self):
        for cause, delta in (("NO_WRITE",0), ("WRONG_SPEED_DIRECTION",-0.02),
                             ("OTHER_COORDINATE",-0.02), ("EXPECTED_SPEED_DIRECTION",0.01)):
            with self.subTest(cause=cause):
                self.cells["low","room"] = {"exercise":cause,"delta":delta}
                self.cells["high","room"] = {"exercise":"OTHER_COORDINATE","delta":None}
                self.assertEqual(describe(self.cells)["joint"], "PREDICTION_NOT_MET")

    def test_no_write_divergence_or_nonfinite_is_not_a_result(self):
        for d in (0.02,float("nan"),True):
            self.cells["low","room"] = {"exercise":"NO_WRITE","delta":d}
            with self.assertRaises(ValueError):
                describe(self.cells)


if __name__ == "__main__":
    unittest.main()
