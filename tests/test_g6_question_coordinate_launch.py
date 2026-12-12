import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import run_g6_question_coordinate as launch, review_g6_question_coordinate as rev


class AdjudicationTests(unittest.TestCase):
    def test_identical_speed_question_and_neutral_p2_use_real_evaluator(self):
        values={"following_margin_s":2.,"comfort_jerk_mps3":1.5,rev.SPEED:20.}
        for offset in (-1.,0.,1.):
            model=rev.ControlledEvaluator({"u":{**values,rev.SPEED:20.+offset}},program="P2")
            e=model.feedback(user_id="u",decision_id="episode:1:frame:360",source_snapshot={"values":values},
                             observed_at_s=75.,window_score=None,query_index=sorted(values).index(rev.SPEED))
            i,_=rev.information({},e)
            a=dict(cell="c01",question_arm="native",run_id="a",matched={"cut":900,"frames":"all"},answer=e,
                   versions={0:values},I=i,loss=.1,windows=["same"])
            r=rev.pair(a,dict(a,question_arm="speed",run_id="b"))
            self.assertEqual((r["native_I"],r["delta_I"],r["D"]),(int(offset!=0),0,0))

    def test_neutral_other_missing_and_both_signs(self):
        self.assertEqual(rev.information(None,None),(0,"NO_RESERVATION"))
        self.assertEqual(rev.information({"slot":None},None),(0,"NO_DUE_QUESTION"))
        for sign in (-1,0,1):
            self.assertEqual(rev.information({},dict(dimension=rev.SPEED,direction=sign))[0],int(sign!=0))
            self.assertEqual(rev.information({},dict(dimension="following_margin_s",direction=sign))[0],0)
        for ds,status in [((0,0),"PREDICTION_NOT_MET"),((1,0),"PREDICTION_MET"),
                          ((1,-1),"PREDICTION_NOT_MET"),((1,None),"INCOMPLETE")]:
            result=rev.joint({k:None if d is None else {"delta_I":d} for k,d in zip(("c01","c02"),ds)})
            self.assertEqual((result["enrolled"],result["status"]),(2,status))

    def test_same_question_must_match_full_trace_missing_loss_not_zero(self):
        a=dict(run_id="a",question_arm="native",matched={"cut":900,"frames":"same"},cell="c01",I=0,
               answer=None,versions={},windows=[],loss=None)
        b=dict(a,run_id="b",question_arm="speed")
        self.assertIsNone(rev.pair(a,b)["D"])
        for bad in (dict(b,versions={1:{}}),dict(b,matched={"cut":900,"frames":"other"}),dict(b,run_id="a")):
            with self.assertRaises(ValueError):
                rev.pair(a,bad)

    def test_old_approval_is_rejected_before_opening_any_workspace(self):
        with patch.object(launch,"release_check"),patch.object(launch,"preflight",side_effect=AssertionError("ran preflight")):
            with self.assertRaisesRegex(ValueError,"authorization"):
                launch.run("registered","a"*64,"批准按清单 965711ed 和运行包 e32e5e62 顺序执行 4 个 G6 离线开发槽位")


class StopTests(unittest.TestCase):
    def test_second_slot_pair_mismatch_stops_before_third(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()/"batch"
            entries=launch.manifest()["slots"]
            start={"scope":"fixture","release":"test","design":"test"}
            calls=[]
            def invoke(slot,deadline):
                calls.append(slot)
                e=entries[len(calls)-1]
                (root/slot).mkdir()
                launch.exclusive_json(root/(slot+"-review.json"),
                    dict(**start,slot=slot,run_id="fixture-"+slot,cell=e["evaluator_cell"],question_arm=e["question_arm"],
                         I=0,loss=None,raw={},matched={"cut":900,"frames":slot}))
            with self.assertRaisesRegex(ValueError,"unmatched histories"):
                launch.serial(root,entries,start,invoke,slot_seconds=5,batch_seconds=20)
            b=launch.read(root/"batch.json")
            self.assertEqual(calls,["s01","s02"])
            self.assertEqual([v["status"] for v in b["slots"].values()],["VERIFIED","FAILED","NOT_STARTED","NOT_STARTED"])
            self.assertIsNone(b["joint"]["cells"]["c01"])

    def test_no_next_worker_after_failure_and_no_rerun(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()/"batch"
            calls=[]
            def fault(slot,deadline):
                calls.append(slot)
                raise ValueError("independent score mismatch")
            args=(root,launch.manifest()["slots"],{"scope":"fixture"},fault)
            with self.assertRaisesRegex(ValueError,"score mismatch"):
                launch.serial(*args,slot_seconds=5,batch_seconds=20)
            b=launch.read(root/"batch.json")
            self.assertEqual((calls,b["status"],b["joint"]["status"]),(["s01"],"STOPPED","INCOMPLETE"))
            self.assertIsNone(b["slots"]["s01"]["I"])
            self.assertEqual([v["status"] for v in b["slots"].values()],["FAILED"]+["NOT_STARTED"]*3)
            with self.assertRaises((FileExistsError,ValueError)):
                launch.serial(*args,slot_seconds=5,batch_seconds=20)

    def test_empty_slot_deadline_does_not_spawn(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()/"batch"
            with self.assertRaisesRegex(ValueError,"time exhausted"):
                launch.serial(root,launch.manifest()["slots"],{},lambda *_:self.fail("worker spawned"),
                              slot_seconds=0,batch_seconds=5)
            self.assertEqual(launch.read(root/"batch.json")["slots"]["s02"]["status"],"NOT_STARTED")


class RawEvidenceTests(unittest.TestCase):
    def review_with(self,mode):
        from scripts import g6_question_coordinate_fixture as fixture
        real_read,real_rows=rev.read,rev.rows
        def changed(path):
            obj=real_read(path)
            if mode=="freeze" and path.name=="freeze-capsule.json":
                obj["preference_store_sha256"]="0"*64
            if mode=="owner" and path.name=="question.json":
                obj["run_id"]="foreign"
            return obj
        def rows(path,sql):
            data=real_rows(path,sql)
            if path.name=="scores.sqlite" and sql=="SELECT * FROM deliveries" and mode in ("delivery","orphan","unknown"):
                data=[dict(r) for r in data]
                row=next(r for r in data if r["feedback_id"].startswith("P2:"))
                row["result"]=json.dumps(dict(status="queued",task_id="missing") if mode=="orphan"
                      else dict(status="wrong") if mode=="unknown" else dict(status="withheld_frozen_evaluation"))
            return data
        with patch.object(rev,"read",changed),patch.object(rev,"rows",rows):
            return rev.review(fixture.RAW/"speed",dict(evaluator_cell="c01",slot="s02",question_arm="speed"),
                       real_read(fixture.BASE/"config.json"),real_read(fixture.BASE/"study.json")["evaluation_initial"],
                       real_read(fixture.BASE/"evaluation/targets.json")["targets"],launch.manifest()["source_tree_sha256"])

    def test_drift_is_not_a_scientific_zero(self):
        for case,reason in (("freeze","frozen-state drift"),("owner","owner or method drift"),
                            ("delivery","delivery withheld"),("orphan","no native task"),("unknown","unexplained pending")):
            with self.subTest(case=case),self.assertRaisesRegex(ValueError,reason):
                self.review_with(case)
