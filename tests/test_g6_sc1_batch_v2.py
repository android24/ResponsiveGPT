from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.check_g6_sc1_v2_fixture import CONFIG, INITIAL, TARGET, UID
from scripts.review_g6_sc1_batch import review
from responsivegpt.application.g6_sc1_runner_v2 import SC1StudyV2
from responsivegpt.evaluation.g6_sc1_batch import HEADWAY, SPEED, review_grid


class CacheIdentityTests(unittest.TestCase):
    def test_real_reactive_request_key_is_stable_but_private_stores_are_not_shared(self):
        owners, keys, directories, attempts = [], [], [], []
        with tempfile.TemporaryDirectory() as tmp, patch("socket.socket.connect",side_effect=AssertionError("network")):
            for i,arm in enumerate(("B","B","C")):
                tgt = {**TARGET,HEADWAY:2.85 if i else 2.15}
                study=SC1StudyV2(Path(tmp)/str(i),CONFIG,{UID:tgt},compensation_arm=arm,
                                 coordinate=HEADWAY,evaluation_initial=INITIAL)
                try:
                    snap=study.session.committer.snapshot(UID,now_s=0.,context_group_id=study.env.context_group_id)
                    study._fast(study.env.observation(),snap)
                    owners.append(study.owned.run_id)
                    keys.append(study.session.reactive.llm.last_cache_key)
                    directories.append(study.cache.root.resolve())
                    attempts.append(study.ledger.summary()["attempts"])
                    self.assertNotIn(study.owned.run_id,str(study.session._context(snap)))
                    self.assertTrue((study.root/"provider_calls.jsonl").is_file())
                finally:
                    study.close()
        self.assertEqual(len(set(owners)),3)
        self.assertEqual(len(set(directories)),3)
        self.assertTrue(keys[0] and min(attempts)>0)
        self.assertEqual(keys[0],keys[1])
        self.assertNotEqual(keys[0],keys[2])


class GridTests(unittest.TestCase):
    grid=[(d,s,a) for d in (HEADWAY,SPEED) for s in (-1,1) for a in "ABC"]

    def record(self,key):
        d,s,a=key
        return dict(arm=a, coordinate=d, run_id=str(key), prefix=["public"]*16,public_hash=d,
                    target_hash=d+str(s), first_feedback=str(s), p1_sign=s, direction=s if a=="B" else 0,
                    first_action=0., source_frames=900, audit=dict(opportunities=1),metric=dict(loss=2. if a=="B" else 1.),
                    safety=dict(collision=0,hard_violation=0))

    def test_negative_effect_completes_grid(self):
        r=review_grid(self.grid,self.record,lambda s:None)
        self.assertFalse(r["positive_recommendation"])
        self.assertEqual({r["verdicts"][d]["status"] for d in (HEADWAY,SPEED)},{"DIRECTIONAL_COUNTEREXAMPLE"})
        self.assertEqual([v["status"] for v in r["slots"]],["VERIFIED"]*12)

    def test_no_opportunity_and_censoring_are_distinct(self):
        def obtain(key):
            r=self.record(key)
            if key==(HEADWAY,1,"B"):
                r["p1_sign"]=None
                r["audit"]["opportunities"]=0
            if key==(SPEED,-1,"A"):
                r.update(prefix=["public"]*7, source_frames=7)
                r["metric"]["loss"]=None
                r["safety"]["collision"]=1
            return r
        r=review_grid(self.grid,obtain,lambda s:None)
        self.assertEqual(r["verdicts"][HEADWAY]["status"],"NOT_EXERCISED")
        self.assertEqual(r["verdicts"][SPEED]["status"],"INCONCLUSIVE")
        self.assertEqual(len(r["slots"]),12)

    def test_hidden_target_cannot_change_C_or_the_public_prefix(self):
        for key,field,value in [((HEADWAY,1,"C"),"first_action",.25),((HEADWAY,1,"B"),"prefix",["different"]*16),
                                ((HEADWAY,-1,"B"),"target_hash","different"),((HEADWAY,-1,"C"),"run_id",str(self.grid[0]))]:
            seen,states=[],[]
            def obtain(k):
                seen.append(k)
                r=self.record(k)
                if k==key:
                    r[field]=value
                return r
            with self.subTest(key=key,field=field),self.assertRaises(ValueError):
                review_grid(self.grid,obtain,lambda state:states.append(deepcopy(state)))
            self.assertEqual(seen,self.grid[:self.grid.index(key)+1])
            self.assertEqual(states[-1]["status"],"STOPPED")
            self.assertEqual(states[-1]["slots"][-1]["status"],"NOT_STARTED")

    def test_incomplete_design_never_opens_an_input(self):
        with self.assertRaises(ValueError):
            review_grid(self.grid[:-1],lambda k:self.fail("early read"),lambda s:self.fail("early write"))

    def test_readonly_command_preserves_failure_and_refuses_reuse(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"manifest.json"
            out=Path(td).resolve()/"audit"
            entries=[dict(coordinate=d,expected_sign=s,arm=a,workspace=f"runs/nonexistent-sc1-test/{i}",
                          public_config=CONFIG,evaluator_target=TARGET) for i,(d,s,a) in enumerate(self.grid)]
            path.write_text(json.dumps(dict(slots=entries)))
            digest=hashlib.sha256(path.read_bytes()).hexdigest()
            with self.assertRaises(ValueError):
                review(path,"wrong",out)
            self.assertFalse(out.exists())
            with self.assertRaises(FileNotFoundError):
                review(path,digest,out)
            saved=(out/"review.json").read_bytes()
            states=json.loads(saved)["slots"]
            self.assertEqual([s["status"] for s in states],["ENGINEERING_FAILURE"]+["NOT_STARTED"]*11)
            with self.assertRaises(FileExistsError):
                review(path,digest,out)
            self.assertEqual(saved,(out/"review.json").read_bytes())
