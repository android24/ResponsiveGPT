from copy import deepcopy
from fractions import Fraction as F
import json
import unittest

from proof_check import HERE,active_coefficients,closer_high,leader_increment_columns,verify,width_slack


class ReverseProofTests(unittest.TestCase):
    def setUp(self):
        self.r=json.loads((HERE/"decision.json").read_text())
        self.d,self.k,self.c=F(1,5),F(2,5),F(1,5)

    def test_native_rounded_obstruction(self):
        r=verify(self.r)
        self.assertEqual(r["prefix_accel_span"],F(6,5))
        self.assertEqual(r["lambda_min"],F(31,250))
        self.assertLess(r["rounding_only_speed_bound"],F(2,10**11))

    def test_prefix_difference_not_final_leader_travel(self):
        # Difference columns for +epsilon in increment 4 and -epsilon in increment 5.
        for h in (F(1),F(2),F(7,2)):
            fourth,last=leader_increment_columns(self.d,self.k,self.c,h,5)[-2:]
            self.assertEqual(tuple(a-b for a,b in zip(fourth,last)),(F(1,250),F(1,25),0))

    def test_second_step_width_both_preference_bounds(self):
        for h in (F(1),F(7,2)):
            a,l=active_coefficients(self.d,self.k,self.c,h)
            self.assertEqual(a,-self.k*self.d-self.c*(self.d**2/2+h*self.d))
            self.assertGreater(-a,0)
            self.assertEqual(l,self.c)
        self.assertLess(width_slack(self.d,self.c,30,F(3,2)),0)
        self.assertEqual(width_slack(self.d,self.c,30,F(3)),0)

    def test_rank_midpoint_and_ties(self):
        # Dimensionless ordered scalars, not vehicle observations or menus.
        for lo,hi in ((F(-2),F(3)),(F(0),F(1)),(F(1),F(1))):
            for floor in (F(1,10),F(1),F(5)):
                boundary=(lo+hi+floor)/2
                for ref in (lo-2,lo,boundary-F(1,1000),boundary,boundary+F(1,1000),hi,hi+2):
                    self.assertEqual(closer_high(lo,hi,ref,floor),abs(lo-ref)-abs(hi-ref)>floor)

    def test_single_remaining_step_cannot_clear_floor(self):
        self.assertEqual(2*3*self.d**2,F(6,25))
        self.assertLess(F(6,25),F(1,2))

    def test_no_upgrade_or_dispatch(self):
        for section,key,val in (("findings","mixed_or_limited_native_pair","IMPOSSIBLE"),
                                ("findings","opposite_physical_order","PASS"),
                                ("execution","registered_slots",1),("horizon","steps",6)):
            with self.subTest(key=key):
                rec=deepcopy(self.r); rec[section][key]=val
                with self.assertRaises(ValueError):
                    verify(rec)
