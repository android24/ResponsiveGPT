import contextlib
from copy import deepcopy
import gzip
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

from scripts import report_g6_frozen_preference as app

OLD = app.ROOT / "docs/verification/20261205_g6_dev03_calibration_v1"
spec = importlib.util.spec_from_file_location("sealed_dev03_challenges", OLD / "check.py")
cal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cal)


def invoke(*argv):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        app.main(list(map(str,argv)))
    return json.loads(output.getvalue())


def fixture_slot(folder, rows, target, initial):
    speed, lead, gap = initial
    state = dict(ego_speed_mps=speed, lead_speed_mps=lead, gap_m=gap, previous_accel_mps2=0.)
    cfg = {"users":["audit"], "feedback_program":"P1","programs":["constant","brake_recover","constant"]}
    frozen = dict(name="frozen_evaluation", source_frames=[600,900], episode_ids=["episode:2"], learning=False,
                  context_groups=[app.context_group_id("constant",state)])
    study = dict(protocol="online_adaptation_then_frozen_evaluation",evaluation_initial=state,phases=[{}, frozen])
    identity = dict(config=cfg, study=study)
    goals = dict(targets={"audit":target},program="P1")
    target_id = app.content_hash(goals)
    (folder / "evaluation").mkdir()
    for path, obj in {
        "config.json":cfg, "study.json":study, "run_identity.json":dict(run_id="test-run", identity=identity,
                                                                         identity_hash=app.content_hash(identity)),
        "evaluation/targets.json":dict(goals, identity=target_id, source="independent_controlled_simulation"),
        "evaluation/scores.owner.json":dict(run_id="test-run", target_identity=target_id),
    }.items():
        (folder/path).write_text(json.dumps(obj))
    with gzip.open(folder/"trajectory.jsonl.gz", "wt") as stream:
        for row in rows:
            stream.write(json.dumps(row)+"\n")


def challenge(initial, *, rows=None, target=None, oscillate=False):
    if rows is None:
        rows = cal.physical(initial, oscillate=oscillate)
    with tempfile.TemporaryDirectory() as tmp:
        fixture_slot(Path(tmp), rows, target or cal.BASE, initial)
        return invoke("slot", tmp)


class QualifiedReportTests(unittest.TestCase):
    def test_forced_braking_retains_raw_diagnostic_and_bounds(self):
        r = challenge((20,12,58))
        self.assertEqual(r["windows"][0]["constraint_limited_frames"],18)
        self.assertEqual(r["windows"][0]["eligible_frames"],45)
        self.assertIsNone(r["windows"][0]["preference_loss"])
        self.assertIsNone(r["preference_loss"])
        self.assertAlmostEqual(r["raw_behavior_loss"],0.23662273789026933)
        self.assertLess(*r["identification_interval"])
        self.assertEqual((r["safety"]["observed_frames"],r["safety"]["declared_frames"]),(300,300))
        self.assertGreaterEqual(r["safety"]["intervention_frames"],18)

    def test_mixed_low_speed_counts_eligible_frames_without_imputation(self):
        r = challenge((20,8,60))
        w = r["windows"][0]
        self.assertEqual((w["eligible_frames"],w["declared_frames"]),(37,45))
        self.assertIsNone(w["raw_behavior"]["value"])
        self.assertIsNone(r["preference_loss"])

    def test_unknown_risk_does_not_erase_other_eligible_frames(self):
        rows = cal.physical((20,20,40))
        rows[20]["execution"]["risk"]["validity"] = "unknown"
        r = challenge((20,20,40),rows=rows)
        self.assertEqual((r["windows"][0]["eligible_frames"], r["safety"]["unknown_risk_frames"]),(44,1))
        self.assertIsNone(r["preference_loss"])

    def test_boundaries_empty_tail_and_duplicate_are_not_zero_losses(self):
        init = (20,20,40)
        rows = cal.physical(init)
        for subset, status, coverage in (([], "censored",0), (rows[:-40],"censored",51),
                                         ([rows[0], *rows], "invalid",None)):
            with self.subTest(status=status, n=len(subset)):
                r = challenge(init,rows=subset)
                self.assertEqual(r["status"],status)
                self.assertEqual(r["windows"][1]["eligible_frames"],coverage)
                self.assertIsNone(r["preference_loss"])
                self.assertEqual(len(r["windows"]),2)

    def test_qualification_not_raw_drives_matched_contrast(self):
        a = challenge((20,12,58))
        b = dict(a,run_id="other-run")
        delta = app.contrast(a,b)
        self.assertIsNone(delta["delta"])
        lo,hi = delta["identification_interval"]
        self.assertLess(lo,0)
        self.assertGreater(hi,0)
        b.update(status="observed", preference_loss=.1, identification_interval=[.1,.1])
        one_sided = app.contrast(a,b)
        self.assertIsNone(one_sided["delta"])
        self.assertEqual(one_sided["identification_interval"],[v-.1 for v in a["identification_interval"]])
        with self.assertRaises(ValueError):
            app.contrast(dict(a,preference_loss=a["raw_behavior_loss"]),b)
        for key in ("target_identity","evaluation_context"):
            with self.assertRaises(ValueError):
                app.contrast(a,dict(b,**{key:"unmatched"}))

    def test_case_with_wrong_evaluator_or_wrong_owner_refused(self):
        init = (20,20,40)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            fixture_slot(p, cal.physical(init), cal.BASE, init)
            owner = p/"evaluation/scores.owner.json"
            original = json.loads(owner.read_bytes())
            for change in ({"run_id":"foreign"},{"target_identity":"unbound"}):
                owner.write_text(json.dumps(dict(original,**change)))
                with self.assertRaisesRegex(ValueError,"target or run mismatch"):
                    invoke("slot",p)

    def test_hand_calculated_controls_and_profile_independence(self):
        init = (20,20,40)
        for key,delta,scale in ((cal.H,-.5,2.5),(cal.H,.5,2.5),(cal.V,-2.,20.),(cal.V,2.,20.)):
            z = dict(cal.BASE); z[key] += delta
            r = challenge(init,target=z)
            self.assertAlmostEqual(r["preference_loss"],abs(delta)/scale/3)
        rows = cal.physical(init)
        contaminated = deepcopy(rows)
        for row in contaminated:
            row["execution"]["effective_snapshot"] = {"values":{k:999 for k in cal.BASE}}
        r = challenge(init,rows=contaminated)
        self.assertEqual(r["preference_loss"],0.)
        self.assertEqual(r["windows"],challenge(init,rows=rows)["windows"])
        for cap in (.5,1.5,3.):
            init=(20,22,120)
            z=dict(cal.BASE,comfort_jerk_mps3=cap)
            rough=cal.physical(init,oscillate=True)
            r=challenge(init,target=z,rows=rough)
            for w,win in zip(r["windows"],cal.windows(rough)):
                self.assertAlmostEqual(w["raw_behavior"]["losses"][cal.J],cal.oracle(win,z)[1][cal.J])


if __name__ == "__main__":
    unittest.main()
