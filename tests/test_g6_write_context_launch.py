import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import run_g6_write_context as launch


class SerialTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()/"batch"
        self.entries=launch.manifest()["slots"]
        self.start=dict(scope="fixture",design="unit",release="unit")
        self.calls=[]

    def invoke(self,s,deadline):
        del deadline
        i=len(self.calls)
        e=self.entries[i]
        self.assertEqual(s,e["slot"])
        self.calls.append(s)
        state=launch.read(self.root/"batch.json")
        self.assertEqual([v["status"] for v in state["slots"].values()],
                         ["VERIFIED"]*i+["EXECUTING"]+["NOT_STARTED"]*(7-i))
        comparisons={k:dict(partner=p["slot"]) for k,p in launch.review.partners(e,self.entries[:i]).items()}
        if "permission" in comparisons:
            d={"s02":.2,"s04":0,"s06":None,"s08":-.1}[s]
            comparisons["permission"]["pair"]=dict(exercise="NO_WRITE" if d==0 else "EXPECTED_SPEED_DIRECTION",delta=d)
        (self.root/s).mkdir()
        launch.old.exclusive_json(self.root/(s+"-review.json"),dict(launch.tags(self.start,e),raw={},
                report=dict(slot=s,permission=e["permission"],run_id=s),comparisons=comparisons))

    def sequence(self,fn,slot=5,batch=20):
        return launch.serial(self.root,self.entries,self.start,fn,slot_seconds=slot,batch_seconds=batch)

    def test_counterexamples_and_missing_pair_are_not_stops(self):
        b=self.sequence(self.invoke)
        self.assertEqual((b["status"],b["summary"]["observed"],b["summary"]["enrolled"]),("COMPLETED",3,4))
        self.assertAlmostEqual(b["summary"]["modulation"]["low"],-.3)
        self.assertIsNone(b["summary"]["modulation"]["high"])
        self.assertEqual(b["summary"]["joint"],"PREDICTION_NOT_MET")
        with self.assertRaisesRegex(ValueError,"no resume"):
            self.sequence(self.invoke)

    def test_both_orders_and_exact_first_available_handoffs(self):
        edges={e["slot"]:{k:p["slot"] for k,p in launch.review.partners(e,self.entries[:i]).items()}
               for i,e in enumerate(self.entries)}
        self.assertEqual(edges,dict(s01={},s02={"permission":"s01"},s03={},s04={"permission":"s03"},
            s05={"context":"s04"},s06={"context":"s03","permission":"s05"},s07={"context":"s02"},
            s08={"context":"s01","permission":"s07"}))

    def test_missing_pair_prevents_third_worker(self):
        def fault(s,d):
            self.invoke(s,d)
            if s=="s02":
                p=self.root/(s+"-review.json")
                r=launch.read(p);r["comparisons"]={};launch.old.atomic_json(p,r)
        with self.assertRaisesRegex(ValueError,"missing comparison"):
            self.sequence(fault)
        b=launch.read(self.root/"batch.json")
        self.assertEqual([v["status"] for v in b["slots"].values()],["VERIFIED","FAILED"]+["NOT_STARTED"]*6)
        self.assertEqual(len(self.calls),2)

    def test_running_review_cannot_outlive_batch(self):
        clock=[0.]
        def expired(s,d):
            self.assertLessEqual(d,3.)
            self.invoke(s,d)
            clock[0]+=2.
        with patch.object(launch.time,"monotonic",side_effect=lambda:clock[0]):
            with self.assertRaisesRegex(ValueError,"wall budget"):
                self.sequence(expired,slot=10,batch=3)
        self.assertEqual(self.calls,["s01","s02"])
        self.assertFalse((self.root/"s03").exists())

    def test_previous_review_requires_unchanged_owner_raw_and_scope(self):
        b=self.sequence(self.invoke)
        e=self.entries[0]
        def check():
            launch.bound_prior(self.root,b,self.start,e)
        check()
        p=self.root/"s01-review.json"
        r=launch.read(p)
        r["scope"]="registered";launch.old.atomic_json(p,r)
        with self.assertRaises(ValueError):
            check()
        b["slots"]["s01"]["review_sha256"]=launch.sha(p)
        with self.assertRaisesRegex(ValueError,"previous slot drift"):
            check()
        r["scope"]="fixture";launch.old.atomic_json(p,r)
        b["slots"]["s01"]["review_sha256"]=launch.sha(p)
        (self.root/"s01"/"extra").touch()
        with self.assertRaisesRegex(ValueError,"previous slot drift"):
            check()

    def test_old_release_does_not_even_enter_preflight(self):
        with patch.object(launch,"release_check"),patch.object(launch,"preflight",side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError,"authorization"):
                launch.run("registered","a"*64,"批准按清单 1ae71ff1 和运行包 5b5aa9e0 顺序执行 4 个 G6 离线开发槽位")
        self.assertNotEqual(launch.root_for("registered"),launch.root_for("fixture"))


class TransportTests(unittest.TestCase):
    def test_semantically_similar_changed_wire_message_is_not_a_match(self):
        a=dict(slot="s01",wire_count=1,wire_sha256="same",history_sha256="same",capsule_sha256="same")
        b=dict(a,slot="s08")
        seq=[[("reactive","chat",{"messages":[{"content":msg}]})] for msg in ("1","1 ")]
        with patch.object(launch.review.wire,"requests",side_effect=seq):
            with self.assertRaisesRegex(ValueError,"cross-context"):
                launch.review.comparison("context",Path("/unused"),a,b,-1)

    def test_permission_cut_includes_proposal_but_not_post_treatment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            prop={"proposal_id":"slow:x"}
            def msg(payload):
                return {"messages":[dict(role="user",content=json.dumps(payload))]}
            events=[msg({"label":"slow:x"}),msg({"task":{"permitted_proposal":prop}}),msg({"after":True})]
            (root/"provider_calls.jsonl").write_text("".join(json.dumps({"request":v})+"\n" for v in events))
            self.assertEqual(launch.review.prefix(root,prop),events[:2])
            self.assertEqual(launch.review.prefix(root,None),events)
            with self.assertRaisesRegex(ValueError,"first proposal"):
                launch.review.prefix(root,{"proposal_id":"unknown"})

    def test_permission_comparison_rejects_message_drift_and_missing_event(self):
        r=dict(permission="allow",run_id="a",slot="s01",prefix={"cut":900},first_proposal=None,frozen_windows=[])
        a=dict(slot="s01",permission="allow",report=r)
        b=dict(slot="s02",permission="block",report=dict(r,permission="block",run_id="b"))
        for seq in (([1],[2]),([1,2],[1])):
            with patch.object(launch.review,"prefix",side_effect=seq):
                with self.assertRaisesRegex(ValueError,"prefix transport"):
                    launch.review.comparison("permission",Path("/unused"),a,b,-1)
        with patch.object(launch.review,"prefix",return_value=[1]):
            pair=launch.review.comparison("permission",Path("/unused"),a,b,-1)["pair"]
            self.assertIsNone(pair["delta"])
            self.assertEqual(pair["loss_direction"],"MISSING")
