import unittest
from copy import deepcopy

from scripts.review_g6_write_context import compare_requests


class InputIsolationTests(unittest.TestCase):
    def setUp(self):
        self.wire = [("preference","preference",{"messages":[{"role":"user","content":"owner-bound digest A"}]}),
                     ("retrieval","retrieval",{"prompt":"same observation"})]

    def test_identical_payloads(self):
        result=compare_requests(self.wire,deepcopy(self.wire))
        self.assertEqual(result["status"],"MATCH")
        self.assertIsNone(result["first_difference_zero_based"])

    def test_changed_digest_is_visible_even_if_other_fields_match(self):
        other=deepcopy(self.wire)
        other[0][2]["messages"][0]["content"]="owner-bound digest B"
        result=compare_requests(self.wire,other)
        self.assertEqual((result["status"],result["by_left_context"]),("STOP_INPUT_MISMATCH",{"preference":1}))

    def test_trailing_request_cannot_disappear_in_zip(self):
        for a,b in ((self.wire,self.wire[:1]),(self.wire[:1],self.wire)):
            result=compare_requests(a,b)
            self.assertEqual((result["status"],result["first_difference_zero_based"]),("STOP_INPUT_MISMATCH",1))

    def test_same_set_but_reordered_is_not_the_same_history(self):
        self.assertEqual(compare_requests(self.wire,self.wire[::-1])["changed_aligned"],2)


if __name__=="__main__":
    unittest.main()
