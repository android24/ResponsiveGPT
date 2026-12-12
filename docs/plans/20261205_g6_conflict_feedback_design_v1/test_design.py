import json
import unittest
from copy import deepcopy
from design_check import HERE, SPEED, HEADWAY, UNKNOWN, compare_twins, disposition, transparent, validate


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.p=json.loads((HERE/"protocol.json").read_text())
        self.menu=(SPEED,HEADWAY)
        self.view=dict(calibration=self.menu,probe=self.menu,reply={"choice":"undisclosed"})

    def test_complete_counterbalancing(self):
        self.assertEqual(validate(self.p),16)
        self.assertEqual(transparent(self.menu,"A",self.menu[::-1]),"Y")

    def test_masked_twins_are_indistinguishable(self):
        compare_twins((self.view,deepcopy(self.view)),"withheld")
        self.assertEqual(transparent(self.menu,"undisclosed",self.menu),UNKNOWN)
        other=deepcopy(self.view); other["probe"]=self.menu[::-1]
        with self.assertRaisesRegex(ValueError,"non-reply"):
            compare_twins((self.view,other),"withheld")

    def test_foreign_or_extra_fields_not_a_signal(self):
        for v in (dict(self.view,owner="other"),dict(self.view,reply={"choice":"undisclosed","digest":"private"})):
            with self.assertRaisesRegex(ValueError,"private field"):
                compare_twins((self.view,v),"withheld")
        with self.assertRaisesRegex(ValueError,"stale"):
            transparent(self.menu,"X",self.menu)

    def test_uninformative_tie_or_dominance(self):
        for m in (((0,0),(1,1)),((0,0),(0,1)),(SPEED,SPEED)):
            self.assertEqual(transparent(m,"A",self.menu),UNKNOWN)
            self.assertEqual(transparent(self.menu,"B",m),UNKNOWN)

    def test_identical_revealed_responses_do_not_identify(self):
        v=dict(self.view,reply={"choice":"B"})
        with self.assertRaisesRegex(ValueError,"unidentified"):
            compare_twins((v,v),"revealed")

    def test_ineligible_opportunity_is_not_a_missing_preference(self):
        flags=dict(provenance=True,known=True,both_feasible=True,jerk_matched=True,rank_agrees=True)
        self.assertEqual(disposition(self.menu,**flags),"DIAGNOSTIC")
        for key in flags:
            with self.subTest(key=key):
                result=disposition(self.menu,**{**flags,key:False})
                self.assertEqual(result,"STOP_INTEGRITY" if key=="provenance" else "NOT_EXERCISED")

    def test_no_new_input_files_can_be_registered_by_the_checker(self):
        self.p["basis"]["data/new-input"]="0"*64
        with self.assertRaisesRegex(ValueError,"unapproved"):
            validate(self.p)

    def test_unfunded_query_or_changed_scoring_not_allowed(self):
        for section,key,value in (("budget","extra_feedback",1),("endpoint","window_weights",[.2,.8]),
                                  ("offer","priority_write_authority",True),("execution","authorized_slots",1)):
            p=deepcopy(self.p);p[section][key]=value
            with self.assertRaises(ValueError):
                validate(p)
