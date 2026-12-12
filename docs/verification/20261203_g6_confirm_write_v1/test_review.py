import unittest
from copy import deepcopy
from review import analyze,decision


class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=analyze()["jobs"]

    def test_unexercised_is_not_benefit(self):
        self.assertEqual(decision(self.data)["joint"],"INCONCLUSIVE")
        x=deepcopy(self.data);x["slow_lead__r4"]["final"]["following_margin_s"]=2.1
        self.assertEqual(decision(x)["joint"],"PASS")
        x["low_goal__cw1"]["final"]["progress_speed_mps"]=21
        self.assertEqual(decision(x)["joint"],"FAIL")

    def test_question_is_a_substitution_not_an_extra_feedback(self):
        self.assertEqual(sum(j["question_count"] for j in self.data.values()),3)
        for j in self.data.values():
            self.assertEqual(j["p1_count"]+j["question_count"],8)
            self.assertEqual(j["withheld"],4)
        slow=self.data["slow_lead__cw1"]
        self.assertEqual(slow["answer"]["sign"],0)
        self.assertFalse(slow["commits"])
        self.assertGreater(slow["frozen_loss"],self.data["slow_lead__r4"]["frozen_loss"])


if __name__=="__main__": unittest.main()
