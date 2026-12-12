import unittest
from contextlib import ExitStack
from copy import deepcopy
from audit import DAY, analyze, body, db, read, rederive, ControlledEvaluator, unpack_body


class FeedbackProvenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.arms=analyze()["arms"]

    def test_behavioral_votes_are_not_direct_setting_votes(self):
        rows=self.arms["full"]["records"]
        votes=[r for r in rows if r["consumed_version"]==1]
        self.assertEqual([r["source_frames"][0] for r in votes],[0,180,300])
        self.assertEqual(len({r["context"] for r in votes}),2)
        for r in votes:
            self.assertEqual((r["dimension"],r["direction"],r["kind"]),("progress_speed_mps",1,"behavior_comparison"))
            self.assertLess(r["observed"]["progress_speed_mps"],r["evaluator_only_target"]-.5)
            self.assertGreater(r["source_setting"],r["evaluator_only_target"]+.5)
        a,_,b=votes
        for k in ("ego_speed_mps","lead_speed_mps","gap_m","previous_accel_mps2"):
            self.assertEqual(a["initial_observation"][k],b["initial_observation"][k])
        self.assertEqual(a["lead_speed_series"],b["lead_speed_series"])
        self.assertEqual(sum(r.get("proposal_result")=="committed" for r in rows),1)
        self.assertEqual(self.arms["full"]["first_frame_by_state"],[[0,0],[320,1]])

    def test_fixed_and_frozen_denominators(self):
        fixed=self.arms["fixed_profile"]
        self.assertEqual(fixed["first_frame_by_state"],[[0,0]])
        self.assertEqual(sorted(r["final_status"] for r in fixed["records"]),["no_change"]+["pending"]*7)
        self.assertFalse(any("task_id" in r for r in fixed["records"]))
        for arm in self.arms.values():
            self.assertEqual(len(arm["records"]),8)
            self.assertEqual(len(set(arm["withheld_frozen"])),4)
            self.assertFalse(set(arm["withheld_frozen"]) & {r["id"] for r in arm["records"]})

    def test_rejects_wrong_direction_window_and_snapshot(self):
        plan=read(DAY/"development-plan.json"); slot=plan["slots"][0]
        user,=slot["public_execution"]["users"]; folder=DAY/"runs"/slot["slot_id"]
        ev=ControlledEvaluator(read(DAY/plan["targets"])["targets_by_unit"][slot["unit_id"]])
        did="episode:0:frame:0"
        with ExitStack() as stack:
            exe,sc,pref=(db(folder/n,stack) for n in ("execution.sqlite","evaluation/scores.sqlite","preferences.sqlite"))
            rows=[unpack_body(r[0])["execution"] for r in exe.execute(
                "SELECT body FROM phases WHERE phase='outcome' AND frame_id<15 ORDER BY frame_id")]
            event=body(sc.execute("SELECT * FROM deliveries WHERE decision_id=?",(did,)).fetchone())
            receipt=body(sc.execute("SELECT * FROM receipts WHERE decision_id=?",(did,)).fetchone())
            decision=body(pref.execute("SELECT * FROM decisions WHERE decision_id=?",(did,)).fetchone())
        cases=[(rows,receipt,{**event,"direction":-1}), (rows[1:],receipt,event),
               (rows,{**receipt,"source_snapshot_hash":"wrong"},event)]
        wrong=deepcopy(receipt);wrong["score"]["value"]+=.01
        for r,score,e in cases+[(rows,wrong,event)]:
            with self.assertRaises(ValueError):
                rederive(ev,user,0,r,decision,score,e)


if __name__=="__main__":
    unittest.main()
