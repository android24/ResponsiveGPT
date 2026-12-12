from fractions import Fraction as F
import json
import unittest

from design_check import HERE,coefficients,distinct_claim,error_extrema,robust_order,validate


class DesignTests(unittest.TestCase):
    def test_bounds_from_pinned_sources(self):
        bound,s,b=validate(json.loads((HERE/"contract.json").read_text()))
        self.assertEqual(bound,F(6,25))
        self.assertEqual(s,F("0.852296192"))
        self.assertGreater(b,0)

    def test_sums_independent_of_closed_form(self):
        d=F(1,5); k=F(2,5); q=1-k*d
        for n in range(1,6):
            speed=sum(d*q**i for i in range(n))
            distance=sum((F(n-i)-F(1,2))*d**2*q**i for i in range(n))
            self.assertEqual(coefficients(d,k,n),(speed,distance))

    def test_kink_not_just_endpoints(self):
        bounds=error_extrema((F(0),F(1)),(F(1),F(2)),F(3),F(0),F(4))
        self.assertEqual(bounds,(-5,2))
        self.assertEqual(robust_order(bounds,F(1,10)),0)

    def test_common_not_independent_nuisance(self):
        a=(F(2),F(1)); b=(F(1),F(1))
        pos=error_extrema(a,b,F(0),F(0),F(10))
        neg=error_extrema(a,b,F(20),F(0),F(10))
        self.assertEqual(pos,(1,1))
        self.assertEqual(neg,(-1,-1))
        self.assertEqual(robust_order(pos,F(1)),0)

    def test_swapping_labels_negates_both_bounds(self):
        a=(F(0),F(1)); b=(F(1),F(2))
        lo,hi=error_extrema(a,b,F(3),F(0),F(4))
        self.assertEqual(error_extrema(b,a,F(3),F(0),F(4)),(-hi,-lo))

    def test_speed_and_headway_must_differ_in_opposite_directions(self):
        for speed,gap,admit in ((-1,1,True),(1,-1,True),(0,1,False),(1,0,False),(1,1,False)):
            self.assertEqual(robust_order((speed,speed),F(1,2))*robust_order((gap,gap),F(1,10))==-1,admit)

    def test_physical_order_not_screen_order(self):
        self.assertFalse(distinct_claim(-1,-1))
        self.assertFalse(distinct_claim(0,1))
        self.assertTrue(distinct_claim(-1,1))

    def test_no_relaxation_or_hidden_sources(self):
        for field,key,val in (("eligibility","min_speed_error_difference_mps","1/100"),
                              ("sources","runs/not-allowed","0"*64),("prediction","steps",6),
                              ("execution","registered_slots",1),("gates","opposite_physical_order","PASS"),
                              ("isolation","public_only",["future_outcome"])):
            p=json.loads((HERE/"contract.json").read_text());p[field][key]=val
            with self.subTest(key=key),self.assertRaises(ValueError):
                validate(p)
