import unittest

from audit import H, V, J, frame, window


def evidence(gap,speed,policy):
    return dict(observation=dict(source_frame=615,gap_m=gap,ego_speed_mps=10.),
                effective_snapshot={"values":{V:12.,H:2.,J:1.5}},sc1={"offset":0},bias_mps2=0,
                controller=dict(a_policy_mps2=policy,bias_mps2=0,intervention_reasons=[]),
                risk=dict(validity="valid",feasibility="known_feasible"),outcome=dict(episode_time_s=3.,
                    actual_jerk_mps3=0,after=dict(lead_x_m=gap,ego_x_m=0,ego_speed_mps=speed,lead_speed_mps=12.)))


class AuditTests(unittest.TestCase):
    def test_headway_only_brakes_below_threshold_and_uses_pre_action_speed(self):
        for gap,expected in [(21.,-.2),(22.,0.),(32.,0.)]:
            f=frame(evidence(gap,20.,.8+expected))
            self.assertAlmostEqual(f["ah"],expected)
            self.assertEqual(f["headway"],gap/20.)
        with self.assertRaisesRegex(ValueError,"numeric evidence mismatch"):
            frame(evidence(32.,20.,2.8))

    def test_score_uses_absolute_deviation_of_window_mean_and_after_state(self):
        a=frame(evidence(32.,16.,.8))
        b=dict(a,t=3.2,speed=8.,headway=4.)
        after=dict(b,t=3.4,speed=999.)
        target={V:12.,H:2.,J:1.5}
        score=dict(status="observed",total_count=2,valid_count=2,observed={V:12.,H:3.,J:0.},
                   losses={V:0.,H:.4,J:0.},value=.4/3)
        w=dict(score=score,window_s=[3.,3.4])
        self.assertEqual(window([a,b,after],w,target)["loss"][H],.4)
        with self.assertRaisesRegex(ValueError,"incomplete native window"):
            window([a,after],w,target)

    def test_nonzero_transport_bias_cannot_be_mistaken_for_policy(self):
        ex=evidence(32.,16.,.8)
        ex["bias_mps2"]=.2
        with self.assertRaisesRegex(ValueError,"numeric evidence mismatch"):
            frame(ex)
