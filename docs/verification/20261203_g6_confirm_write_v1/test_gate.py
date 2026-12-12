import unittest
from experiment import Confirmation
from responsivegpt.domain.preference_state import content_hash


class GateTests(unittest.TestCase):
    def setUp(self):
        self.g=Confirmation("fixture")
        self.g.arm("u",0,"h","progress_speed_mps",.5,["p1-a","p1-b"],63.2)
        self.snap=dict(user_id="u",profile_version=0,profile_hash="h")
        self.event=dict(user_id="u",dimension="progress_speed_mps",kind="explicit_preference",scope="persistent",
                        source="controlled_simulation",direction=1,observed_at_time_s=75.,arrived_at_time_s=75.2,
                        target_decision_id="episode:1:frame:360",feedback_id="P2:episode:1:frame:360")

    def authorize(self,**kw):
        args=dict(user="u",version=0,profile_hash="h",ids=[self.event["feedback_id"]],row_hash=content_hash(self.event),
                  dim=self.event["dimension"],delta=.5,now=76.)
        return self.g.permits(**{**args,**kw})

    def test_matching_current_answer_only(self):
        self.assertFalse(self.authorize())
        self.g.attest(360,self.snap,self.event)
        self.assertTrue(self.authorize())
        for args in (dict(version=1),dict(user="other"),dict(row_hash="bad"),dict(dim="comfort_jerk_mps3"),
                     dict(delta=-.5),dict(now=74),dict(now=120),dict(ids=["P1:episode:1:frame:360"])):
            self.assertFalse(self.authorize(**args))
        with self.assertRaises(ValueError): self.g.attest(360,self.snap,self.event)

    def test_zero_or_opposite_never_authorizes(self):
        for sign in (0,-1):
            self.setUp()
            self.event["direction"]=sign
            self.g.attest(360,self.snap,self.event)
            self.assertFalse(self.authorize(delta=sign*.5))

    def test_wrong_window_owner_or_state_rejected(self):
        for start,snap in ((300,self.snap),(600,self.snap),(360,{**self.snap,"user_id":"x"}),
                           (360,{**self.snap,"profile_hash":"later"})):
            self.assertFalse(self.g.due(start,snap))
        with self.assertRaises(ValueError):
            self.g.attest(360,self.snap,{**self.event,"target_decision_id":"foreign"})
        self.g.arm("another",1,"v1","following_margin_s",.1,["x"],80.)
        self.assertEqual(self.g.request["evidence"],["p1-a","p1-b"])
        late=Confirmation("other")
        late.arm("u",0,"h","progress_speed_mps",.5,["a","b"],99.2)
        self.assertIsNone(late.request["slot"])


if __name__=="__main__": unittest.main()
