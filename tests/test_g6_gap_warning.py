import copy
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import audit_g6_gap_warning as scan


class WarningTests(unittest.TestCase):
    def test_absolute_loss_extrema_include_interior_and_balance_contexts(self):
        windows=[("a",1.,2.),("a",1.,2.),("b",3.,2.)]
        lo,hi=scan.bounds(windows,1.,3.)
        self.assertEqual((lo,hi),(-.4,0.))
        self.assertEqual(scan.classify(lo,hi),"abstain")
        self.assertEqual(scan.bounds(windows[1:],1.,3.),(lo,hi))
        for old,new,want in ((1.8,2.1,"warn"),(2.1,1.8,"lower"),(1.8,1.8,"neutral")):
            self.assertEqual(scan.classify(*scan.bounds([("a",old,new)],1.,1.5)),want)

    def test_only_admissible_direction_can_narrow_target(self):
        p=dict(user="a",cutoff=120,delta=.5,speed=[dict(context="a",start=0),dict(context="b",start=80)],
               gaps=[dict(start=0,direction=-1)])
        with patch.object(scan,"physical",side_effect=lambda w,u,s:2. if not s else 2.2):
            forecast=scan.predict(p)
            self.assertEqual(forecast["range_s"],[1.,1.9])
            self.assertEqual(forecast["signal"],"warn")
            self.assertEqual(scan.predict(dict(p,gaps=[]))["signal"],"abstain")
        with patch.object(scan,"physical",return_value=None):
            self.assertEqual(scan.predict(p)["signal"],"abstain")
        with self.assertRaises((ValueError,RuntimeError,AssertionError)):
            scan.predict(dict(p,cutoff=95))

    @unittest.skipUnless((scan.probe.ROOT/"runs/g6_dimension_query_v1/frames.jsonl.gz").exists(),"needs sealed DQ1 artifacts")
    def test_prefix_does_not_read_post_commit_physics_or_rejected_signs(self):
        root=scan.probe.ROOT/"runs/g6_dimension_query_v1"
        events=json.loads((root/"results.json").read_bytes())["units"]["0002"]["arms"]["DQ1"]["events"]
        rows={}
        with gzip.open(root/"frames.jsonl.gz","rt") as stream:
            for x in map(json.loads,stream):
                if x["arm"]=="DQ1" and x["unit"]=="0002" and x["frame"]<376:
                    rows[x["frame"]]=x
        touched=set()
        def frame(i):
            touched.add(i)
            return rows[i]
        packet,=scan.project(events,frame)
        self.assertEqual(touched,{i for start in (60,180,360) for i in range(start,start+15)})
        changed=copy.deepcopy(events)
        for e in changed:
            if e["review"]:
                e["review"]["receipt"]={"status":"fabricated"}
            if e["ingress"]["status"]!="pending":
                e["event"]["direction"]=1
            if e["start"]>376:
                e["event"]=None
        self.assertEqual(scan.project(changed,frame),[packet])
        self.assertEqual(packet["gaps"],[])
        packet["speed"][0]["frames"][1]["before"]["ego_x_m"]+=1
        with self.assertRaises((ValueError,RuntimeError,AssertionError)):
            scan.predict(packet)

    @unittest.skipUnless((scan.probe.ROOT/"runs/g6_dimension_query_v1/frames.jsonl.gz").exists(),"needs sealed DQ1 artifacts")
    def test_predictions_persist_even_if_outcome_readback_fails(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/"run"
            with patch.object(scan,"readback",side_effect=ValueError("invalid freeze")):
                with self.assertRaisesRegex(ValueError,"invalid freeze"):
                    scan.main(["--output",str(out)])
            predictions=json.loads((out/"predictions.json").read_bytes())
            self.assertEqual([len(v) for v in predictions.values()],[1,1,0])
            self.assertFalse((out/"evaluation.json").exists())
            source=json.loads((scan.probe.ROOT/"runs/g6_dimension_query_v1/results.json").read_bytes())
            u=source["units"]["0002"]
            for dq,p1 in zip(u["arms"]["DQ1"]["score"]["windows"],u["arms"]["P1"]["score"]["windows"]):
                dq["raw_behavior"]["losses"][scan.GAP]=p1["raw_behavior"]["losses"][scan.GAP]
            u["dq1_minus_p1"]["dimension_delta"][scan.GAP]=0.
            altered=scan.readback(source,predictions)["units"]["0002"]
            self.assertEqual((altered["actual"],altered["signal"]),("neutral","abstain"))
            self.assertEqual(predictions,json.loads((out/"predictions.json").read_bytes()))
            with self.assertRaises(FileExistsError):
                scan.main(["--output",str(out)])
