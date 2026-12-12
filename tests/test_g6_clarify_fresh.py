import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import run_g6_clarify_fresh as fresh


def arm(v,score,commit=False):
    return dict(status="complete",values=dict(speed=v),score=dict(value=score),
                reviews=[dict(reconsider=True,receipt=dict(persistent_changed=True))] if commit else [])


class FreshTests(unittest.TestCase):
    def test_rescue_requires_incremental_benefit_and_new_commit(self):
        initial=arm(20,.2)
        native=arm(20.5,.1)
        args=dict(ASK=arm(20.5,.1,True),DEFER=initial,DQ1=native)
        self.assertTrue(fresh.classify(args,initial)["rescued"])
        for a in (arm(20.5,.1),arm(19.5,.1,True),arm(20.5,.2,True)):
            self.assertFalse(fresh.classify(dict(args,ASK=a),initial)["rescued"])
        self.assertTrue(fresh.classify(dict(args,ASK=arm(20.5,.3,True)),initial)["harmful_release"])
        self.assertFalse(fresh.classify(dict(args,DEFER=native),initial)["rescued"])

    def test_unidentified_is_not_a_tie_or_a_rescue(self):
        initial=arm(20,.2)
        for missing in (dict(status="adaptation_terminated"),arm(20,None)):
            result=fresh.classify(dict(ASK=missing,DEFER=initial,DQ1=initial),initial)
            self.assertEqual(result["status"],"unidentified")
            report=fresh.summary([dict(audit=result,arms=dict(ASK=missing))])
            self.assertEqual((report["enrolled"],report["observed_primary"],report["directions"]),(1,0,{}))

    @unittest.skipUnless(os.environ.get("G6_PROBE_ARCHIVE"),"requires sealed exclusion indexes")
    def test_public_manifest_is_reproducible_and_no_reserved_units_are_opened(self):
        archive=Path(os.environ["G6_PROBE_ARCHIVE"])
        plan,targets,biases=fresh.assignment(archive)
        self.assertEqual((len(plan["units"]),len(targets)),(9,9))
        self.assertEqual(len({c for u in plan["units"] for c in u["contexts"]}),27)
        self.assertEqual(len({u["target_fingerprint"] for u in plan["units"]}),9)
        self.assertFalse(any("holdout_pool" in path for path in plan["archive_inputs"]))
        for i,u in enumerate(plan["units"]):
            self.assertEqual(u["donor"],fresh.DONORS[i%3])
            self.assertTrue(set(fresh.dq.PARAMETERS).isdisjoint(u))
            self.assertEqual(len(biases[u["donor"]]),600)
        self.assertEqual(plan["target_file_identity"],fresh.probe.content_hash(targets))
        self.assertEqual(fresh.assignment(archive)[0],plan)

    @unittest.skipUnless(os.environ.get("G6_PROBE_ARCHIVE"),"requires sealed exclusion indexes")
    def test_changed_plan_fails_even_if_file_lock_is_rehashed(self):
        with TemporaryDirectory() as tmp, patch.object(fresh,"evaluate") as evaluate:
            plan=Path(tmp)/"plan"
            out=Path(tmp)/"run"
            args=["--archive",os.environ["G6_PROBE_ARCHIVE"],"--plan",str(plan)]
            fresh.main(["prepare",*args])
            public=fresh.load_json(plan/"public.json")
            public["units"].reverse()
            (plan/"public.json").write_text(json.dumps(public))
            (plan/"lock.json").write_text(json.dumps({n:fresh.probe.digest(plan/n) for n in ("public.json","evaluator-only.json")}))
            with self.assertRaisesRegex(ValueError,"identity mismatch"):
                fresh.main(["run",*args,"--output",str(out)])
            evaluate.assert_not_called()
            self.assertFalse(out.exists())
