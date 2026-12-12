import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from scripts import prepare_g6_commit_permission as plan

spec = importlib.util.spec_from_file_location("commit_permission_score", plan.ROOT / plan.PLAN / "score.py")
score = importlib.util.module_from_spec(spec)
spec.loader.exec_module(score)


def windows(a, b):
    return [dict(episode_id="episode:2", window_s=list(w), score=dict(status="observed", value=v,
            valid_count=n, total_count=n, losses=dict.fromkeys(score.PARAMETERS,v)))
            for w,n,v in zip(score.WINDOWS,(45,75),(a,b))]


class FrozenPlanTests(TestCase):
    def test_selection_only_rejects_collision_and_keeps_pair_symmetric(self):
        rules = plan.audit.read(plan.ROOT/plan.PLAN/"protocol.json")["selection"]
        bounds = plan.audit.read(plan.ROOT/plan.audit.POOL/"pool.json")["initial_prior_bounds"]
        a = plan.select(rules,bounds,set(),set())
        for t,c in [({a["target_fingerprints"]["c02"]},set()), (set(),{a["context_fingerprints"][0]})]:
            b = plan.select(rules,bounds,t,c)
            self.assertEqual((a["index"],b["index"]), (1,2))
            self.assertEqual(len(b["rejected"]), 1)
            self.assertEqual(b, plan.select(rules,bounds,t,c))
            for k in ("following_margin_s","comfort_jerk_mps3"):
                self.assertEqual(b["goals"]["c01"][k],b["goals"]["c02"][k])
            speeds = [b["goals"][cell][plan.SPEED] for cell in ("c01","c02")]
            self.assertAlmostEqual(sum(speeds)/2, b["profile"][plan.SPEED])
            self.assertAlmostEqual(speeds[1]-speeds[0], 5.0)

    def test_exclusive_freeze_digest_drift_and_occupied_output(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            folder = root/"freeze"
            files = {"payload.json":{}, "manifest.json":{"status":"NOT_AUTHORIZED"}}
            plan.save_or_check(files,folder,"prepare")
            h = plan.audit.sha(folder/"manifest.json")
            plan.save_or_check(files,folder,"check",h)
            with self.assertRaises(FileExistsError):
                plan.save_or_check(files,folder,"prepare")
            for changed, expected in [(files,"0"*64), ({**files,"payload.json":{"extra":1}}, h)]:
                with self.assertRaises(ValueError):
                    plan.save_or_check(changed,folder,"check",expected)
            with self.assertRaises(ValueError):
                plan.check_empty_batch(root,"freeze")
            (root/"alias").symlink_to(root/"missing")
            with self.assertRaises(ValueError):
                plan.check_empty_batch(root,"alias")

    def test_equal_window_weight_and_sign_not_gated_by_performance(self):
        for a,sign in [((0.0,0.0),"LOWER"),((0.0,1.0),"TIE"),((0.5,1.0),"HIGHER")]:
            r=score.pair(windows(*a),windows(.5,.5),expected_sign=-1,
                         first_proposal={"dimension":plan.SPEED,"delta":-.5},integrity_verified=True)
            self.assertEqual((r["exercise"],r["loss_direction"]),("EXPECTED_SPEED_DIRECTION",sign))
            self.assertEqual(r["delta"],sum(a)/2-.5)

    def test_nonactivation_wrong_direction_and_off_axis_remain_observed(self):
        w = windows(.1,.1)
        for prop, status in [(None,"NO_WRITE"), (dict(dimension=plan.SPEED,delta=.5),"WRONG_SPEED_DIRECTION"),
                             (dict(dimension="following_margin_s",delta=.1),"OTHER_COORDINATE")]:
            r=score.pair(w,w,first_proposal=prop,expected_sign=-1,integrity_verified=True)
            self.assertEqual((r["exercise"],r["delta"]),(status,0))
        for intact,control in [(False,w),(True,windows(.0,.1))]:
            with self.assertRaises(ValueError):
                score.pair(w,control,first_proposal=None,expected_sign=-1,integrity_verified=intact)

    def test_missing_not_zero_wrong_owner_or_nonfinite_invalid(self):
        w = windows(.0,.25)
        self.assertIsNone(score.frozen_loss(w[:1]))
        w[1]["score"].update(status="censored",value=None,valid_count=5)
        self.assertIsNone(score.frozen_loss(w))
        for rows in ([w[0],w[0]], [{**w[0],"episode_id":"episode:0"}], windows(1,float("nan"))):
            with self.assertRaises(ValueError):
                score.frozen_loss(rows)

    def test_read_only_known_fixture_not_used_for_selection(self):
        raw=plan.audit.read(plan.ROOT/plan.ENGINEERING/"engineering-review.json")["arms"]
        r=score.pair(raw["allow"]["frozen_windows"],raw["block"]["frozen_windows"],
                     first_proposal=dict(dimension=plan.SPEED,delta=-.5),expected_sign=-1,integrity_verified=True)
        self.assertEqual(r["loss_direction"],"HIGHER")
        self.assertAlmostEqual(r["delta"],.006719934591500332)

    def test_joint_keeps_two_pairs_and_refuses_credit_for_off_axis_gain(self):
        better = dict(delta=-.01, exercise="EXPECTED_SPEED_DIRECTION")
        for other, label, observed in ((better,"CONSISTENT_IN_FIXTURE",2),
                                      ({**better,"exercise":"OTHER_COORDINATE"},"JOINT_PREDICTION_NOT_MET",2),
                                      ({**better,"delta":.01},"JOINT_PREDICTION_NOT_MET",2),
                                      (None,"INCOMPLETE",1)):
            r = score.joint({"c01":better,"c02":other})
            self.assertEqual((r["enrolled"],r["status"],r["observed_pairs"]),(2,label,observed))
        with self.assertRaises(ValueError):
            score.joint({"c01":better})
