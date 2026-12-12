import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts import audit_g6_speed_opportunities as s


class OpportunityTests(unittest.TestCase):
    def test_window_and_delivery_must_stay_in_the_same_episode(self):
        for offset in (0,300):
            self.assertEqual([s.timing(offset+i) for i in (280,285,290,295)],
                             ["deliverable","delivery_outside_episode","incomplete","incomplete"])

    def test_keep_budget_positive_context_and_nonoverlap(self):
        schedule=[0,60,120,180,300,360,420,480]
        self.assertIsNone(s.witness([60,120],schedule,420))
        w=s.witness([65,55],schedule,420)
        self.assertEqual((w["add"],w["remove"]),(55,60))
        self.assertEqual(len(w["schedule"]),8)
        self.assertIn(420,w["schedule"])
        self.assertEqual(schedule[1],60)
        self.assertIsNone(s.witness([425],schedule,420))

    def test_unobservable_or_unsafe_is_not_evidence(self):
        def path(**updates):
            state=dict(validity="valid",feasibility="known_feasible",projection=False,
                       collision=False,terminal=None,speed=20,jerk=0)
            state.update(updates)
            return [dict(controller=dict(risk={k:state[k] for k in ("validity","feasibility")},
                             intervention_reasons=["common_constraint_projection"] if state["projection"] else []),
                         outcome=dict(collision=state["collision"],terminal=state["terminal"],
                             after=dict(ego_speed_mps=state["speed"]), actual_jerk_mps3=state["jerk"]))]*15
        self.assertTrue(s.safe(path()))
        for change in (dict(validity="unknown"),dict(feasibility="unknown"),dict(projection=True),
                       dict(collision=True),dict(terminal="stop"),dict(speed=1),dict(speed=31),dict(jerk=9)):
            with self.subTest(change=change):
                self.assertFalse(s.safe(path(**change)))
        self.assertFalse(s.safe(path()[:-1]))

    @unittest.skipUnless(os.environ.get("G6_PROBE_ARCHIVE"),"requires sealed local archive")
    def test_real_archive_coverage_budget_and_no_new_feedback(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/"result"
            args=["--archive",os.environ["G6_PROBE_ARCHIVE"],"--output",str(out)]
            s.main(args)
            report=json.loads((out/"windows.json").read_bytes())
            self.assertEqual(report["new_feedback"],0)
            self.assertEqual({Path(p).name for p in report["archive_inputs"]},
                             {"manifest.json","config.json","trajectory.jsonl.gz"})
            for r in report["units"].values():
                self.assertEqual([w["frame"] for w in r["windows"]],list(range(0,600,5)))
                self.assertEqual(sum(w["scheduled"] for w in r["windows"]),8)
                self.assertEqual(sum(w["status"]=="incomplete" for w in r["windows"]),4)
                self.assertEqual(r["positive_window_status"],"qualifies")
                for w in r["windows"]:
                    if not w["scheduled"]:
                        self.assertIsNone(w["observed_direction"])
                self.assertEqual(len(set(r["single_swap"]["schedule"])),8)
            with self.assertRaises(FileExistsError):
                s.main(args)
