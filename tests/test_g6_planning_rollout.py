import gzip
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts import run_g6_planning_rollout as rollout
from responsivegpt.domain.preference_state import PreferenceState
from responsivegpt.application.effective_snapshot import materialize


class BranchTests(unittest.TestCase):
    def setUp(self):
        self.args = dict(user_id="fixture",episode_id="episode:0",program="constant",source_offset=0,
            initial=dict(gap_m=60.,ego_speed_mps=20.,lead_speed_mps=20.,previous_accel_mps2=0.))
        env = rollout.LongitudinalEnv(**self.args)
        for _ in range(5):
            env.step(0.)
        self.start = env.state.to_dict()
        self.snap = materialize(PreferenceState.create("fixture"), [], intent_version=0,source_time_s=1.,
                                context_group_id=env.context_group_id)

    def steps(self,bias,end=20):
        env = rollout.LongitudinalEnv(**self.args,state=self.start)
        accel = rollout.probe.controller(env.observation(),self.snap.values,bias=bias)["final_accel_mps2"]
        return list(rollout.branch(env,self.snap,5,end,dict(bias=bias,accel=accel)))

    def test_only_first_step_uses_treatment(self):
        a,b = self.steps(1.),self.steps(-1.)
        self.assertEqual(a[0]["execution"]["outcome"]["before"],b[0]["execution"]["outcome"]["before"])
        self.assertNotEqual(a[0]["execution"]["outcome"]["after"],b[0]["execution"]["outcome"]["after"])
        for branch in (a,b):
            self.assertTrue(all(r["execution"]["bias_mps2"]==0. for r in branch[1:]))
            self.assertEqual([r["source_frame"] for r in branch],list(range(5,20)))
            self.assertEqual(rollout.safety(branch)["frames"],15)
        self.assertEqual([r["execution"]["outcome"] for r in a],
                         [r["execution"]["outcome"] for r in self.steps(1.)])

    def test_does_not_extend_source_or_cross_terminal(self):
        self.assertEqual(len(self.steps(.2,6)),1)
        self.start.update(lead_x_m=self.start["ego_x_m"]+0.001,lead_speed_mps=0.)
        short = self.steps(1.)
        self.assertEqual(len(short),1)
        self.assertTrue(short[-1]["execution"]["outcome"]["collision"])
        self.assertEqual(rollout.safety(short)["collision_frames"],1)

    def test_foreign_clock_and_wrong_command_rejected(self):
        env = rollout.LongitudinalEnv(**self.args,state=self.start)
        with self.assertRaisesRegex(ValueError,"unsupported fork"):
            list(rollout.branch(env,self.snap,6,20,dict(bias=0.,accel=0.)))
        with self.assertRaisesRegex(ValueError,"command differs"):
            list(rollout.branch(env,self.snap,5,20,dict(bias=1.,accel=42.)))

    def test_unknown_is_not_a_zero_and_units_are_equally_weighted(self):
        bounded = dict(score=dict(value=None,identification_interval=[0.,8.]),safety={"frames":5})
        point = dict(score=dict(value=.2,identification_interval=[.2,.2]),safety={"frames":5})
        missing = rollout.contrast(bounded,point)
        self.assertEqual((missing["loss_delta"],missing["direction"],missing["identification_interval"]),
                         (None,"unidentified",[-.2,7.8]))
        rows = [dict(unit=unit,phase=phase,on_minus_off=d,repeat_minus_original=d) for unit,phase,d in
                [("A","adaptation",rollout.contrast(point,point)),("A","frozen",rollout.contrast(point,point)),
                 ("B","adaptation",missing)]]
        result = rollout.aggregate(rows)["on_minus_off"]
        self.assertIsNone(result["unit_weighted_point"])
        self.assertEqual(result["unit_weighted_interval"],[-.1,3.9])

    @unittest.skipUnless(os.environ.get("G6_PROBE_ARCHIVE"),"requires the sealed local development archives")
    def test_real_panel_has_reproducible_trace_and_scored_denominators(self):
        with TemporaryDirectory() as tmp:
            a,b = Path(tmp)/"a",Path(tmp)/"b"
            for directory in (a,b):
                rollout.main(["--archive",os.environ["G6_PROBE_ARCHIVE"],"--output",str(directory)])
            for name in ("analysis.json","frames.jsonl.gz"):
                self.assertEqual(rollout.probe.digest(a/name),rollout.probe.digest(b/name))
            result = json.loads((a/"analysis.json").read_bytes())
            cases = {c["key"]:c for c in result["cases"]}
            self.assertEqual((len(cases),len(result["unavailable"]),result["external_requests"]),(13,1,0))
            prior = {}
            with gzip.open(a/"frames.jsonl.gz","rt") as stream:
                for row in map(json.loads,stream):
                    case = cases[row["key"]]
                    branch = case["arms"][row["arm"]]
                    pair = row["key"],row["arm"]
                    prev = prior.get(pair)
                    if prev is None:
                        self.assertEqual((row["frame"],row["accel"]),(case["fork"],branch["first_command"]))
                    else:
                        self.assertEqual((row["frame"],row["bias"]),(prev["frame"]+1,0.))
                        self.assertEqual(row["observation"]["ego_speed_mps"],prev["after"]["ego_speed_mps"])
                    self.assertEqual(row["state_hash"],rollout.probe.content_hash(row["after"]))
                    prior[pair] = row
            self.assertEqual(len(prior),39)
            for (key,arm),last in prior.items():
                c = cases[key]
                self.assertEqual(c["arms"][arm]["safety"]["frames"],last["frame"]-c["fork"]+1)
                self.assertEqual(len(c["arms"][arm]["score"]["windows"]),2)
                self.assertLessEqual(last["after"]["local_frame"],c["source_episode_frames"])
