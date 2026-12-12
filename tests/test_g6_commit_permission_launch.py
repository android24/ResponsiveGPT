import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts import review_g6_commit_permission as review, run_g6_commit_permission as launch


class SerialTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()/"batch"
        self.start=dict(scope="fixture",design="unit",release="unit")
        self.entries=launch.manifest()["slots"]
        self.calls=[]

    def invoke(self,slot,stage,deadline):
        b=launch.read(self.root/"batch.json")
        entry=next(r for r in self.entries if r["slot"]==slot)
        self.assertEqual(b["slots"][slot]["status"],stage)
        self.assertTrue(all(b["slots"][r["slot"]]["status"]=="VERIFIED" for r in self.entries if r["slot"]<slot))
        self.calls.append((slot,stage))
        if stage=="REVIEWING":
            rep=dict(**self.start,slot=slot,cell=entry["evaluator_cell"],permission=entry["permission"],run_id="fixture-"+slot)
            if slot in ("s02","s04"):
                rep["pair"]=dict(delta=.01 if slot=="s02" else None, exercise="EXPECTED_SPEED_DIRECTION")
            launch.exclusive_json(self.root/(slot+"-review.json"),rep)

    def sequence(self,fn,**kwargs):
        return launch.serial(self.root,self.entries,self.start,invoke=fn,**dict(dict(slot_seconds=5,batch_seconds=20),**kwargs))

    def test_committed_review_before_handoff_null_and_negative_not_stop(self):
        b=self.sequence(self.invoke)
        self.assertEqual((len(self.calls),b["status"],b["joint"]["status"]),(8,"COMPLETED","INCOMPLETE"))
        self.assertGreater(b["joint"]["cells"]["c01"]["delta"],0)
        with self.assertRaises((ValueError,FileExistsError)):
            self.sequence(self.invoke)

    def test_review_failure_stops_without_other_children(self):
        def fault(slot,stage,end):
            if (slot,stage)==("s02","REVIEWING"):
                raise ValueError("tampered prefix")
            self.invoke(slot,stage,end)
        with self.assertRaisesRegex(ValueError,"prefix"):
            self.sequence(fault)
        b=launch.read(self.root/"batch.json")
        self.assertEqual([v["status"] for v in b["slots"].values()],["VERIFIED","FAILED","NOT_STARTED","NOT_STARTED"])
        self.assertEqual(b["joint"]["enrolled"],2)
        self.assertFalse((self.root/"s03").exists())

    def test_batch_clock_includes_slot_review(self):
        clock=[0.]
        def step(slot,stage,deadline):
            self.assertLessEqual(deadline,3.)
            self.invoke(slot,stage,deadline)
            clock[0]+=1.
        with patch.object(launch.time,"monotonic",side_effect=lambda:clock[0]):
            with self.assertRaises(TimeoutError):
                self.sequence(step,slot_seconds=10,batch_seconds=3)
        self.assertNotIn(("s02","REVIEWING"),self.calls)
        self.assertEqual(launch.read(self.root/"batch.json")["slots"]["s03"]["status"],"NOT_STARTED")

    def test_real_review_timeout_kills_descendant_and_preserves_partial(self):
        parent=self.root.parent
        marker=parent/"should-not-exist"
        started=parent/"child-started"
        code=("import subprocess,sys,time; from pathlib import Path; "
              "subprocess.Popen([sys.executable,'-c',sys.argv[1]]); "
              "Path(sys.argv[2]).touch();time.sleep(10)")
        descendant=f"import time;from pathlib import Path;time.sleep(1.0);Path({str(marker)!r}).touch()"
        def timeout(slot,stage,deadline):
            if stage=="EXECUTING":
                self.invoke(slot,stage,deadline)
                (self.root/slot).mkdir()
                return
            launch.supervised([sys.executable,"-c",code,descendant,str(started)],deadline,self.root/"timeout.log")
        with self.assertRaises(TimeoutError):
            self.sequence(timeout,slot_seconds=.6)
        self.assertTrue(started.exists())
        time.sleep(.75)
        self.assertFalse(marker.exists())
        self.assertTrue((self.root/"s01").is_dir())
        b=launch.read(self.root/"batch.json")
        self.assertEqual(b["slots"]["s01"]["stopped_during"],"REVIEWING")
        self.assertEqual(b["slots"]["s02"]["status"],"NOT_STARTED")

    def test_no_authorization_from_old_or_fixture_text(self):
        with self.assertRaises(ValueError):
            launch.approval("0"*64,"批准清单 e53318fe")
        with (patch.object(launch,"AUTH",self.root),patch.object(launch,"ROOT",self.root.parent),
              patch.object(launch,"registered_release")):
            with self.assertRaises((ValueError,FileNotFoundError)):
                launch.check_auth("0"*64)
            launch.exclusive_json(self.root,{"status":"AUTHORIZED","statement":"previous batch"})
            with self.assertRaises(ValueError):
                launch.check_auth("0"*64)

    def test_cross_owner_or_changed_prefix_is_not_a_scientific_null(self):
        a=dict(permission="allow",run_id="a",prefix={"cut":900},first_proposal=None,frozen_windows=[])
        b=dict(a,permission="block",run_id="b")
        self.assertEqual(review.pair(dict(allow=a,block=b),1)["loss_direction"],"MISSING")
        for bad in (dict(b,run_id="a"),dict(b,prefix={"cut":899})):
            with self.assertRaises(ValueError):
                review.pair(dict(allow=a,block=bad),1)

    def test_missing_pair_review_cannot_start_third_slot(self):
        def drop(slot,stage,end):
            self.invoke(slot,stage,end)
            if (slot,stage)==("s02","REVIEWING"):
                p=self.root/"s02-review.json"
                r=launch.read(p)
                r.pop("pair")
                launch.atomic_json(p,r)
        with self.assertRaisesRegex(ValueError,"missing or premature"):
            self.sequence(drop)
        self.assertEqual(launch.read(self.root/"batch.json")["slots"]["s03"]["status"],"NOT_STARTED")

    def test_partial_collision_kept_unreadable_not_scored_zero(self):
        self.root.mkdir()
        self.assertIsNone(review.partial(self.root)["observed_safety"])
        body={"execution":{"outcome":{"collision":True},"decision_result":{"compliance":"violation"},
              "risk":{"feasibility":"known_infeasible","validity":"valid"},"controller":{"intervention_reasons":[]}}}
        with sqlite3.connect(self.root/"execution.sqlite") as db:
            db.execute("CREATE TABLE phases(frame_id,phase,body,body_hash)")
            db.execute("INSERT INTO phases VALUES (0,'outcome',?,?)",(json.dumps(body),review.content_hash(body)))
        r=review.partial(self.root)
        self.assertEqual(r["observed_safety"]["observed"],1)
        self.assertEqual(r["observed_safety"]["collision"],1)
        self.assertIsNone(r["complete_pair_loss"])
