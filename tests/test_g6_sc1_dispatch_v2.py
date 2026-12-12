from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import run_g6_sc1_registered_v2 as driver
from responsivegpt.application.g6_sc1 import HEADWAY, SPEED


class DispatchTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.root=self.base/"runs/test"
        self.root.parent.mkdir()
        slots = [dict(coordinate=d,expected_sign=s,arm=a,workspace=f"runs/test/{i}")
                 for i,(d,s,a) in enumerate((d,s,a) for d in (HEADWAY,SPEED) for s in (-1,1) for a in "ABC")]
        self.plan=dict(batch_root="runs/test",slots=slots,source_tree_sha256="test",scope="nonregistered",
                       total_caps={"cloud_tokens":0})
        self.release=driver.approval(self.plan,"test","nonregistered unit fixture")
        p=patch.object(driver,"ROOT",self.base)
        p.start()
        self.addCleanup(p.stop)

    def report(self,path,entry,source):
        i=self.plan["slots"].index(entry)
        statuses=[s["status"] for s in driver.old.read(self.root/"batch.json")["slots"]]
        self.assertEqual(statuses,["VERIFIED"]*i+["STARTED"]+["NOT_STARTED"]*(11-i))
        self.assertFalse(path.exists())
        path.mkdir()
        d,s,a = (entry[k] for k in ("coordinate","expected_sign","arm"))
        return dict(arm=a,coordinate=d,run_id=path.name,prefix=["p"]*16,public_hash=d,target_hash=d+str(s),
                    first_feedback=str(s),p1_sign=s,direction=s if a=="B" else 0,first_action=0.,source_frames=900,
                    audit={"opportunities":1},metric={"loss":2. if a=="B" else 1.},safety={"collision":0,"hard_violation":0})

    def start(self):
        return driver.sequence(self.plan,"test",self.release,self.root)

    def test_negative_result_still_visits_every_slot_in_persisted_order(self):
        with patch.object(driver,"run_and_review",side_effect=self.report) as run:
            result=self.start()
        self.assertEqual(run.call_count,12)
        self.assertEqual(result["status"],"REVIEWED")
        self.assertEqual({r["status"] for r in result["verdicts"].values()},{"DIRECTIONAL_COUNTEREXAMPLE"})

    def test_failed_pair_review_preserves_first_two_and_no_third_launch_or_retry(self):
        def corrupt(path,entry,source):
            r=self.report(path,entry,source)
            if path.name=="1":
                r["prefix"]=["mismatch"]*16
            return r
        with patch.object(driver,"run_and_review",side_effect=corrupt) as run:
            with self.assertRaisesRegex(ValueError,"prefix"):
                self.start()
            with self.assertRaises(ValueError):
                self.start()
        status=driver.old.read(self.root/"batch.json")
        self.assertEqual(run.call_count,2)
        self.assertEqual([s["status"] for s in status["slots"]],["VERIFIED","ENGINEERING_FAILURE"]+["NOT_STARTED"]*10)
        self.assertTrue((self.root/"1").is_dir())
        self.assertFalse((self.root/"2").exists())

    def test_interrupt_is_single_use_and_leaves_unstarted_slots(self):
        with patch.object(driver,"run_and_review",side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.start()
        state=driver.old.read(self.root/"batch.json")
        self.assertEqual(state["status"],"INTERRUPTED")
        self.assertEqual([s["status"] for s in state["slots"]],["INTERRUPTED"]+["NOT_STARTED"]*11)

    def test_release_and_shared_path_rejected_before_claim(self):
        self.release["manifest_sha256"]="different"
        with self.assertRaisesRegex(ValueError,"release"):
            self.start()
        self.release["manifest_sha256"]="test"
        self.plan["slots"][1]["workspace"]=self.plan["slots"][0]["workspace"]
        with self.assertRaisesRegex(ValueError,"paths"):
            self.start()
        self.assertFalse(self.root.exists())

    def test_rehashed_changed_inputs_do_not_pass_live_check(self):
        path=self.base/"manifest.json"
        changed=deepcopy(self.plan)
        changed["slots"].reverse()
        path.write_text(json.dumps(changed))
        with patch.object(driver,"MANIFEST",Path(path.name)),patch.object(driver,"make_manifest",return_value=self.plan):
            with self.assertRaisesRegex(ValueError,"changed"):
                driver.checked_manifest(driver.old.sha(path))

    def test_run_without_release_cannot_construct_a_study_or_claim_root(self):
        with patch.object(sys,"argv",["cli","run","--sha256","test"]),patch.object(driver,"checked_manifest",return_value=self.plan),patch.object(driver,"sequence") as seq:
            with self.assertRaises(ValueError):
                driver.main()
            seq.assert_not_called()

    def test_source_drift_or_cloud_binding_blocked_before_construction(self):
        path=self.root.parent/"new"
        cfg=dict(users=["one"],inference_mode="offline_contract",fixture_bias=0)
        entry=dict(public_config=cfg,evaluator_target={})
        with patch.object(driver,"SC1StudyV2") as constructor:
            with self.assertRaisesRegex(ValueError,"source changed"):
                driver.run_and_review(path,entry,"not-the-source")
            cfg["cloud_binding"]={}
            with self.assertRaisesRegex(ValueError,"offline"):
                driver.run_and_review(path,entry,"not-the-source")
            constructor.assert_not_called()
        self.assertFalse(path.exists())
