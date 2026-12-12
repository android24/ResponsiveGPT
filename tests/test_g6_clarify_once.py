import gzip
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import run_g6_clarify_once as study


class ClarificationTests(unittest.TestCase):
    def test_first_eligible_tick_uses_one_existing_slot(self):
        policy=study.Policy("ASK")
        policy.lock=0
        with patch.object(study,"selectable",side_effect=lambda o,v,b:dict(eligible=b>0)):
            self.assertIsNone(policy.slot(375,6,360,0,{}, {},1))
            self.assertIsNone(policy.slot(380,6,360,0,{}, {},0))
            self.assertEqual(policy.slot(385,6,360,0,{}, {},1),(420,study.GAP,True))
            self.assertIsNone(policy.slot(420,7,385,0,{}, {},1))
            self.assertEqual(policy.slot(480,7,385,0,{}, {},1),(480,study.SPEED,False))
            self.assertIsNone(policy.slot(500,8,480,0,{}, {},1))
        self.assertEqual([s["frame"] for s in policy.scans],[380,385])

    def test_no_eligible_window_or_budget_does_not_force_a_question(self):
        policy=study.Policy("ASK")
        policy.lock=0
        with patch.object(study,"selectable",return_value=dict(eligible=False)):
            self.assertEqual(policy.slot(420,6,360,0,{}, {},0),(420,study.dq.JERK,False))
            self.assertEqual(policy.slot(480,7,420,0,{}, {},0),(480,study.SPEED,False))
            self.assertIsNone(policy.slot(500,8,480,0,{}, {},0))
            self.assertIsNone(policy.slot(380,6,360,1,{}, {},0))
        self.assertFalse(policy.used)
        self.assertFalse(study.qualify(None,[],{},0)["eligible"])

    def test_lost_benefit_is_distinct_from_absent_or_different_proposal(self):
        a,b,c=({"speed":v} for v in (19.,20.,21.))
        self.assertEqual(study.disposition(a,b,b,-.1),"missed_benefit")
        self.assertEqual(study.disposition(a,b,b,.1),"avoided_harm")
        self.assertEqual(study.disposition(a,b,c,.1),"different_profile")
        self.assertEqual(study.disposition(a,a,a,0.),"no_original_update")

    @unittest.skipUnless(os.environ.get("G6_PROBE_ARCHIVE"),"needs the local sealed archive")
    def test_real_run_preserves_feedback_budget_and_fresh_review(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/"run"
            args=["--archive",os.environ["G6_PROBE_ARCHIVE"],"--output",str(out)]
            study.main(args)
            r=json.loads((out/"results.json").read_bytes())
            self.assertEqual(r["model_calls"],0)
            for u in r["units"].values():
                for arm,a in u["arms"].items():
                    self.assertEqual(a["opportunities"],8)
                    self.assertEqual(a["score"]["observed_window_count"],2)
                    if arm!="DQ1":
                        self.assertEqual([e["reserved"] for e in a["events"]],list(study.dq.STARTS))
                        for v in a["reviews"]:
                            self.assertTrue(all(int(k.rsplit(":",1)[-1])+16<=v["frame"] for k in v["headway_ids"]))
            ask=r["units"]["0002"]["arms"]["ASK"]
            original,confirmed=[v for v in ask["reviews"] if v["frame"] in (376,406) and v["dimension"]==study.SPEED]
            self.assertEqual((original["signal"],confirmed["signal"]),("abstain","warn"))
            self.assertNotEqual(original["task_sha256"],confirmed["task_sha256"])
            self.assertEqual(original["permitted"]["feedback_ids"],confirmed["permitted"]["feedback_ids"])
            self.assertFalse(set(confirmed["headway_ids"]) & set(confirmed["permitted"]["feedback_ids"]))
            self.assertEqual(ask["clarification_status"],"confirmed_conflict")
            with self.assertRaises(FileExistsError):
                study.main(args)

    @unittest.skipUnless(os.environ.get("G6_PROBE_ARCHIVE"),"needs the local sealed archive")
    def test_synthetic_clear_rebuilds_gate_and_can_release(self):
        # Boundary test only: invert the forecast after a qualifying answer, not its evidence.
        root=study.probe.ROOT
        m=json.loads((root/study.warning.SOURCE).read_bytes())
        def cfgfile(name):
            path,=(p for p in m["archive_inputs"] if "0002__full__" in p and p.endswith("/"+name))
            return json.loads((Path(os.environ["G6_PROBE_ARCHIVE"])/path).read_bytes())
        with gzip.open(root/"runs/g6_dimension_query_v1/frames.jsonl.gz","rt") as f:
            rows=[r for r in map(json.loads,f) if r["unit"]=="0002" and r["arm"]=="DQ1" and r["frame"]<600]
        cfg=cfgfile("config.json")
        judge=study.Judge(cfgfile("evaluation/targets.json")["targets"])
        spec=study.spec_from_file_location("qa_replay",root/study.physical.R3)
        module=study.module_from_spec(spec)
        spec.loader.exec_module(module)
        with TemporaryDirectory() as tmp, patch.object(study.warning,"predict",
                side_effect=lambda p:dict(signal="lower" if p["gaps"] else "abstain")):
            state,_,_,notes=study.intervention("ASK",cfg["users"][0],rows[0]["snapshot"]["values"],
                cfg,[r["bias"] for r in rows],judge.dimension_answer,Path(tmp)/"qa.sqlite",module)
        self.assertEqual(notes["clarification_status"],"cleared")
        fresh,=[r for r in notes["reviews"] if r["reconsider"]]
        self.assertEqual((fresh["eligibility"],fresh["receipt"]["status"]),("permitted","committed"))
        self.assertEqual(state.version,1)
