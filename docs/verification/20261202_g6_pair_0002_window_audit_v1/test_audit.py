"""Regression checks on trace joins and interpretation, with no dispatch."""
import csv
import io
import json
import sqlite3
from contextlib import closing
from copy import deepcopy
import unittest

from audit import DAY, analyze, read, trace, unpack_body


class WindowAudit(unittest.TestCase):
    def test_rejects_misaligned_control_or_decision(self):
        slot = read(DAY / "development-plan.json")["slots"][0]
        db = DAY / "runs" / slot["slot_id"] / "execution.sqlite"
        with closing(sqlite3.connect(db.as_uri()+"?mode=ro&immutable=1", uri=True)) as conn:
            blob, = conn.execute("SELECT body FROM phases WHERE frame_id=810 AND phase='outcome'").fetchone()
        row = unpack_body(blob)["execution"]
        trace(row)
        for component,key in (("controller","a_policy_mps2"),("decision_result","final_accel_mps2"),
                              ("outcome","executed_accel_mps2"),("effective_snapshot","values")):
            changed = deepcopy(row)
            if key == "values":
                changed[component][key]["progress_speed_mps"] -= .5
            else:
                changed[component][key] += .01
            with self.subTest(component=component), self.assertRaises(ValueError):
                trace(changed)

    def test_diagnostics_reconstruct_signed_contrast(self):
        outputs = analyze()
        s = json.loads(outputs["analysis.json"])
        first, second = s["windows"]
        self.assertGreater(first["fixed_minus_full"],0)
        self.assertLess(second["fixed_minus_full"],0)
        self.assertAlmostEqual(sum(sum(w["weighted_components"].values()) for w in s["windows"])/2,
                               s["fixed_minus_full"],places=13)
        frames = list(csv.DictReader(io.StringIO(outputs["controls.csv"])))
        self.assertEqual([int(r["frame"]) for r in frames],list(range(600,900)))
        w = [r for r in frames if 42<=float(r["episode_time_s"])<57]
        self.assertEqual(len(w),75)
        self.assertEqual(sum(float(r["full_bias"])!=float(r["fixed_bias"]) for r in w),60)


if __name__=="__main__":
    unittest.main()
