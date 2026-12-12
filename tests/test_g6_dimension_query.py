import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from scripts import run_g6_dimension_query as study


class DimensionTests(unittest.TestCase):
    def test_same_budget_and_fixed_allocation(self):
        self.assertEqual(study.STARTS,(0,60,120,180,300,360,420,480))
        self.assertEqual(study.ORDER,(study.GAP,study.SPEED,study.JERK,study.SPEED))
        self.assertEqual(min(b-a for a,b in zip(study.STARTS,study.STARTS[1:])),60)

    def test_signed_with_deadzones_and_one_sided_comfort(self):
        for value,want in ((18,1),(19.5,0),(20,0),(20.5,0),(21,-1)):
            self.assertEqual(study.signed_answer(study.SPEED,value,20),want)
        for value,want in ((0,0),(1.6,0),(1.7,-1)):
            self.assertEqual(study.signed_answer(study.JERK,value,1.5),want)
        self.assertEqual(study.signed_answer(study.GAP,1.9,2),0)
        self.assertEqual(study.signed_answer(study.GAP,1.7,2),1)

    def test_censored_opportunity_returns_no_replacement_vote(self):
        judge=study.SimulationJudge({"a":{study.SPEED:20.,study.JERK:1.5,study.GAP:2.}})
        snap=Mock(user_id="a")
        for arm in ("P1","DQ1"):
            self.assertIsNone(judge.answer(arm,60,snap,[]))
        with self.assertRaises((ValueError,AssertionError,RuntimeError)):
            judge.answer("DQ1",65,snap,[])

    @unittest.skipUnless(os.environ.get("G6_PROBE_ARCHIVE"),"requires sealed local archive")
    def test_archive_replay_and_readonly_freeze(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/"run"
            args=["--archive",os.environ["G6_PROBE_ARCHIVE"],"--output",str(out)]
            study.main(args)
            report=json.loads((out/"results.json").read_bytes())
            self.assertEqual(report["external_calls"],0)
            self.assertEqual(set(report["units"]),{"0002","0003","0007"})
            for u in report["units"].values():
                p,d=u["arms"]["P1"],u["arms"]["DQ1"]
                self.assertEqual(p["bias_schedule_sha256"],d["bias_schedule_sha256"])
                for a in (p,d):
                    self.assertEqual([e["start"] for e in a["events"]],list(study.STARTS))
                    self.assertEqual(sum(v["reported"] for v in a["coverage"].values()),a["responses"])
                    self.assertEqual(a["score"]["window_count"],2)
                    for e in a["events"]:
                        self.assertEqual(e["event"]["arrived_at_time_s"],(e["start"]+16)/5)
                        self.assertNotIn("targets",e["event"])
                        if e["review"] and e["review"]["receipt"].get("persistent_changed"):
                            self.assertGreaterEqual(len(e["review"]["contexts"]),2)
                self.assertEqual([e["event"]["dimension"] for e in d["events"]],list(study.ORDER)*2)
            with self.assertRaises(FileExistsError):
                study.main(args)
