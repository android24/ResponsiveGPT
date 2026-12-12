import gzip
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts import run_g6_profile_transfer as study


class TransferTests(unittest.TestCase):
    def test_uniform_edit_is_independent_and_bounded(self):
        initial = study.PreferenceState.create("a").values
        initial["progress_speed_mps"] = 29.8
        updated = dict(initial, following_margin_s=2.1)
        states = study.profiles("a",{"0":initial,"1":updated})
        self.assertEqual(states["initial"].values,initial)
        self.assertEqual(states["adapted"].values,updated)
        self.assertEqual(states["uniform_step"].values,dict(initial,progress_speed_mps=30.))

    def test_same_coordinates_give_same_physics_without_model(self):
        cfg = dict(user_id="a",episode_id="episode:2",program="pulse",source_offset=600,
                   initial=dict(gap_m=60.,ego_speed_mps=20.,lead_speed_mps=20.,previous_accel_mps2=0.))
        paths = []
        for version in (0,1):
            trace = study.simulate(study.PreferenceState.create("a",version=version),cfg)
            self.assertTrue(all(r["execution"]["bias_mps2"]==0. for r in trace))
            self.assertEqual([r["source_frame"] for r in trace],list(range(600,900)))
            paths.append([r["execution"]["outcome"] for r in trace])
        self.assertEqual(*paths)
        with self.assertRaisesRegex(ValueError,"owner mismatch"):
            study.simulate(study.PreferenceState.create("foreign"),cfg)

    def test_missing_or_partially_identified_not_imputed(self):
        left = dict(score=dict(value=None, identification_interval=[0.,2.]))
        right = dict(score=dict(value=.4, identification_interval=[.4,.4]))
        diff = study.compare(left,right)
        self.assertEqual(diff["interval"],[-.4,1.6])
        self.assertIsNone(diff["delta"])
        result = study.summary([{"comparisons":{"d":diff}},{"reason":"no_phase"}],"d")
        self.assertEqual((result["paired"],result["observed"],result["unavailable"]),(1,0,1))
        self.assertIsNone(result["mean_complete_pair_delta"])

    @unittest.skipUnless(os.environ.get("G6_PROBE_ARCHIVE"),"requires sealed local archive")
    def test_real_run_reproduces_and_retains_whole_cohort(self):
        with TemporaryDirectory() as tmp:
            a,b = Path(tmp)/"first",Path(tmp)/"second"
            for dest in (a,b):
                study.main(["--archive",os.environ["G6_PROBE_ARCHIVE"],"--output",str(dest)])
            for name in ("results.json","frames.jsonl.gz"):
                self.assertEqual(study.probe.digest(a/name),study.probe.digest(b/name))
            result = json.loads((a/"results.json").read_bytes())
            self.assertEqual((len(result["units"]),result["model_calls"]),(7,0))
            done = [u for u in result["units"] if "arms" in u]
            self.assertEqual(len(done),6)
            for u in done:
                self.assertNotIn(u["frozen_context"],u["adaptation_contexts"])
                self.assertEqual(set(u["arms"]),set(study.ARMS))
            with gzip.open(a/"frames.jsonl.gz","rt") as f:
                self.assertEqual(sum(1 for _ in f),sum(a["safety"]["frames"] for u in done for a in u["arms"].values()))
