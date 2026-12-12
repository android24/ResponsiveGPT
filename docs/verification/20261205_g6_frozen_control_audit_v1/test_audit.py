import unittest
from copy import deepcopy

from audit import build, frame_row, launch, read, rows, body, window


class FrozenControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p=launch.REGISTERED/"s01"
        cls.ex=body(rows(p/"execution.sqlite","SELECT * FROM phases WHERE phase='outcome' AND frame_id=620")[0])["execution"]
        cls.state=read(p/"freeze-capsule.json")["state"]
        cls.other=read(launch.REGISTERED/"s04/freeze-capsule.json")["state"]["values"]["progress_speed_mps"]

    def test_pre_post_window_edges(self):
        self.assertEqual([window(t) for t in (2.8,3.,11.8,12.,41.8,42.,56.8,57.)],
                         ["context","3-12","3-12","context","context","42-57","42-57","context"])

    def test_reject_logged_candidate_action_or_clock_drift(self):
        for key,field in (("controller","candidate_accel_mps2"),("outcome","executed_accel_mps2"),
                          ("outcome","actual_accel_mps2"),("outcome","outcome_time_s")):
            ex=deepcopy(self.ex)
            ex[key][field]+=.01
            with self.subTest(field=field), self.assertRaises(ValueError):
                frame_row(620,ex,self.state,self.other,"pulse")

    def test_reject_wrong_profile_even_with_same_action(self):
        ex=deepcopy(self.ex)
        ex["effective_snapshot"]["profile_version"]=0
        with self.assertRaisesRegex(ValueError,"sealed values"):
            frame_row(620,ex,self.state,self.other,"pulse")

    def test_sensitivity_does_not_mutate_original_observation(self):
        before=deepcopy(self.ex)
        r=frame_row(620,self.ex,self.state,self.other,"pulse")
        self.assertEqual(before,self.ex)
        self.assertGreaterEqual(r["swap_final_hi_minus_lo"],0)
        self.assertLessEqual(r["swap_final_hi_minus_lo"],.4+1e-9)


if __name__=="__main__":
    unittest.main()
