import unittest

from audit import HERE, H, V, J, differences, read
from visibility import visibility


class TraceTests(unittest.TestCase):
    def test_jerk_penalty_one_sided_speed_error_two_sided(self):
        residual,norm=differences({H:2.,V:16.,J:1.},{H:2.,V:18.,J:1.5})
        self.assertEqual((residual[V],norm[V],norm[J]),(-2.,4.,0.))

    def test_visibility_ignores_late_messages_and_hidden_goal(self):
        d=read(HERE/"audit.json")
        msgs=[{k:w[k] for k in ("arrival_s","delivered_dimension","delivered_direction","observed")}
              for w in d["windows"] if w["feedback_id"].startswith("P1:")]
        t=d["request"]["at_s"]
        prefix=[w for w in msgs if w["arrival_s"]<=t]
        self.assertEqual(len(prefix),6)
        cert=visibility(d["profile"],msgs,t,87.2,0)
        self.assertEqual(visibility(d["profile"],prefix,t,87.2,0),cert)
        self.assertGreater(cert["compatible_faster_target_before_answer"][V],d["profile"][V]+.5)
        self.assertLess(cert["conditional_speed_target_upper_after_answer"],d["profile"][V]-.5)
        with self.assertRaises(ValueError):
            visibility(d["profile"],msgs,t,t,0)
        with self.assertRaises(ValueError):
            visibility(d["profile"],msgs,99.2,100.,0)


if __name__=="__main__":
    unittest.main()
