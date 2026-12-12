import unittest

from scipy.stats import binom

from scripts.audit_g6_mainline_calibration import compare, group_units, risk_upper, safety_event


def row(unit, arm, loss=None, interval=(0, 15), frames=400):
    observed = loss is not None
    return dict(unit_id=unit, arm=arm, slot_id=f"{unit}_{arm}",
                loss_interval=(loss, loss) if observed else interval,
                frozen_loss=loss, frames=900 if observed else frames, observed=observed,
                batch_status="COMPLETED" if observed else "FAILED")


class TestMainlineCalibration(unittest.TestCase):
    def test_censoring_keeps_unit_and_does_not_impute(self):
        units = group_units([row(1, "f", 1), row(2, "c", 2), row(3, "f"),
                             row(1, "c", 2), row(2, "f", 3), row(3, "c", 4)], ["f", "c"])
        r = compare(units, "c", "f", {"3_c"}, 256, .00625, .0125, .0175)
        self.assertEqual((r["complete_pairs"], r["mean_complete"]), (2, 0))
        self.assertEqual(r["identification_interval_all_declared"], [-4 / 3, 11 / 3])
        self.assertEqual(r["single_censor_exceeds_total_width_budget"], 1)
        self.assertEqual((r["possible_full_only"], r["certain_control_only"]), (0, 0))

    def test_missing_is_not_certainly_event_free(self):
        failed = row(1, "f", frames=900)
        self.assertEqual(safety_event(failed, set()), (0, 1))
        self.assertEqual(safety_event(failed, {"1_f"}), (1, 1))
        self.assertEqual(safety_event(row(1, "f", 2), set()), (0, 0))

    def test_exact_boundary_via_binomial_tail(self):
        n, a = 256, .003125
        upper = risk_upper(0, 0, n, a)
        self.assertAlmostEqual(upper, 1 - a ** (1 / n))
        # Invert the comparator-only lower confidence limit at the Full-only upper.
        k = next(k for k in range(1, n + 1) if binom.sf(k - 1, n, upper) <= a)
        self.assertLessEqual(risk_upper(0, k, n, a), 0)
        self.assertGreater(risk_upper(0, k - 1, n, a), 0)
        with self.assertRaises(ValueError):
            risk_upper(7, 3, 9, a)

    def test_reject_silent_slot_replacement(self):
        f = row(1, "f", 0)
        for rows in ([f, f], [f], [f, dict(row(1, "c"), frozen_loss=0)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                group_units(rows, ["f", "c"])
