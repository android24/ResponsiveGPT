import unittest
from copy import deepcopy
from experiment import inputs, protocol
from review import analyze, contrasts


class ContrastTests(unittest.TestCase):
    def test_only_one_factor_moves_in_each_pair(self):
        p=protocol()
        (a,x),(b,y),(c,z),(d,w)=[inputs(p,cell) for cell in p["cells"]]
        self.assertEqual(x,y)
        b=deepcopy(b)
        self.assertNotEqual(a["initial"]["lead_speed_mps"],b["initial"]["lead_speed_mps"])
        b["initial"]["lead_speed_mps"]=a["initial"]["lead_speed_mps"]
        self.assertEqual(a,b)
        self.assertEqual(c,d)
        self.assertNotEqual(z[p["user"]]["progress_speed_mps"],w[p["user"]]["progress_speed_mps"])
        w=deepcopy(w);w[p["user"]]["progress_speed_mps"]=z[p["user"]]["progress_speed_mps"]
        self.assertEqual(w,z)

    def test_common_drift_and_one_sided_order_do_not_pass(self):
        names=("env_reference","env_slow_lead","target_low","target_high")
        def score(*x):
            return contrasts({n:{"final":{"progress_speed_mps":v}} for n,v in zip(names,x,strict=True)})
        bad=score(20.5,20.5,20,20.5)
        self.assertTrue(bad["environment_equal"] and bad["target_ordered"])
        self.assertFalse(bad["environment_pass"] or bad["target_bidirectional_pass"])
        self.assertFalse(score(20,19.5,19.5,20.5)["environment_equal"])
        self.assertFalse(score(20,20,20-1e-10,20+1e-10)["target_bidirectional_pass"])

    def test_local_duplicates_occur_in_both_kinds_of_commits(self):
        cells=analyze()["cells"]
        self.assertFalse(cells["env_reference"]["commits"])
        for k,n in (("env_slow_lead",2),("target_low",5),("target_high",5)):
            es=[e for e in cells[k]["adaptation_events"] if e["consumed_version"]==1]
            self.assertEqual(len(es),n)
            self.assertEqual(len({e["context"] for e in es}),2)
            self.assertEqual(len({e["local_window_hash"] for e in es}),1)


if __name__=="__main__":
    unittest.main()
