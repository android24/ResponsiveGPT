from copy import deepcopy
import unittest
from compare import analyze, behavior, classify


class KnownFaultTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=analyze()

    def test_correct_final_setting_alone_is_not_a_pass(self):
        old=self.data["historical"];new=deepcopy(self.data["candidate"])
        self.assertEqual(classify(old,new,False),"NOT_EXERCISED")
        new["request"]["evidence"].pop()
        self.assertEqual(classify(old,new,True),"NOT_EXERCISED")

    def test_exposed_fault_requires_real_clarification_and_no_margin_write(self):
        old=self.data["historical"];new=deepcopy(self.data["candidate"])
        self.assertEqual(classify(old,new,True),"PASS")
        new["question_count"]=0
        self.assertEqual(classify(old,new,True),"FAIL")
        new["question_count"]=1;new["commits"]=[{"dim":"following_margin_s"}]
        self.assertEqual(classify(old,new,True),"FAIL")

    def test_loss_orientation_and_censoring(self):
        a=self.data["historical"]["frozen"];b=deepcopy(self.data["candidate_frozen"])
        self.assertEqual(behavior(a,b)["status"],"LOWER")
        self.assertEqual(behavior(b,a)["status"],"WORSE")
        self.assertEqual(behavior(b,b)["status"],"EQUAL")
        b["safety"]["observed_frames"]=299
        self.assertEqual(behavior(a,b),dict(status="NOT_COMPARABLE",delta=None))


if __name__=="__main__": unittest.main()
