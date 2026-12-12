"""Non-protocol micro-fixtures only; no runner dispatch or model calls."""
from dataclasses import replace
from unittest import TestCase

from responsivegpt.application.effective_snapshot import materialize
from responsivegpt.application.execution_service import ExecutionService
from responsivegpt.application.g6_sc1 import (ARRIVAL, Binding, FIRST, HEADWAY, OfflineSC1,
                                               R4_METHOD, RoadSample, SPEED, WINDOW, public_samples, road_direction)
from responsivegpt.domain.preference_state import PreferenceState, SCHEMA_VERSION, content_hash
from responsivegpt.simulation.g6_sc1_score import (Cell, audit_window_actions, judge_coordinate,
                                                  joint_recommendation, score_window)
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv


class Fixture:
    def __init__(self, arm="B", coordinate=SPEED):
        self.env = LongitudinalEnv(user_id="fixture", episode_id="episode:0", program="constant",
            initial=dict(gap_m=36. if coordinate == HEADWAY else 70., ego_speed_mps=18.,
                         lead_speed_mps=18., previous_accel_mps2=0.))
        self.state = PreferenceState.create("fixture", {HEADWAY:2., SPEED:18., "comfort_jerk_mps3":1.5})
        self.binding = Binding("unittest", "fixture", "episode:0", "lead", self.env.context_group_id,
                               self.state.version, self.state.content_hash)
        self.adapter = OfflineSC1(arm, coordinate, self.binding, self.state.values[coordinate])
        self.executor = ExecutionService()
        self.prefix = [self.step() for _ in range(ARRIVAL)]

    def checked(self, unknown=False):
        obs = self.env.observation()
        snap = materialize(self.state, [], intent_version=0, source_time_s=obs["source_time_s"],
                           context_group_id=self.env.context_group_id)
        raw = dict(schema_version=SCHEMA_VERSION, decision_id="tick", user_id="fixture",
                   snapshot_hash=snap.effective_hash, longitudinal_bias_mps2=0.)
        if unknown:
            obs["gap_m"] = None
        return self.executor.check(obs, snap, decision_id="tick", episode_id="episode:0", raw_proposal=raw)

    def step(self, *, binding=None, frozen=False, veto=False, unknown=False):
        return self.adapter.execute(self.env, self.checked(unknown), binding=binding or self.binding,
                                    frozen=frozen, veto=veto)

    def signal(self, sign=1):
        e = dict(schema_version=SCHEMA_VERSION, user_id="fixture", target_decision_id=FIRST,
                 feedback_id="P1:"+FIRST, source="controlled_simulation", kind="behavior_comparison",
                 scope="persistent", direction=sign, dimension=self.adapter.coordinate, raw_text="test",
                 observed_at_time_s=3., arrived_at_time_s=3.2, expires_at_time_s=None)
        result = dict(status="informative", coordinate=e["dimension"], direction=sign, exact_frames=15)
        inputs = dict(owner={"run_id":"unittest"}, feedback=e, window=[{"source_frame":i} for i in range(WINDOW)],
                      capsule=dict(run_id="unittest", user="fixture", context=self.binding.context_group_id,
                                   episode="episode:0", start=0, decision=FIRST, persistent=self.state.to_dict()))
        receipt = dict(method_hash=R4_METHOD, input_hash=content_hash(inputs), result=result,
                       result_hash=content_hash(result))
        return e, inputs, receipt

    def offer(self, sign=1):
        e, inputs, receipt = self.signal(sign)
        self.adapter.offer_personal(ARRIVAL, self.binding, e, inputs=inputs, receipt=receipt)
        return e


class AdapterTests(TestCase):
    def test_opposite_feedback_changes_execution_not_profile(self):
        for coordinate in (HEADWAY, SPEED):
            for sign in (-1, 1):
                with self.subTest(coordinate=coordinate, sign=sign):
                    f = Fixture(coordinate=coordinate)
                    old = f.state.to_dict()
                    f.offer(sign)
                    row = f.step()
                    trace = row["sc1"]
                    actual = row["outcome"]["actual_accel_mps2"]
                    self.assertGreaterEqual(sign * (actual-trace["base_accel_mps2"]) *
                                            (-1 if coordinate == HEADWAY else 1), .01-1e-12)
                    self.assertNotEqual(trace["control_hash"], trace["base_snapshot"]["effective_hash"])
                    self.assertEqual(old, f.state.to_dict())
                    self.assertEqual(trace["base_snapshot"]["profile_hash"], f.state.content_hash)

    def test_road_has_no_feedback_port_and_same_public_window_same_action(self):
        offsets = []
        samples = tuple(RoadSample(i, 54., 17.) for i in range(WINDOW))
        for hidden_sign in (-1, 1):
            f = Fixture("C")
            with self.assertRaisesRegex(ValueError, "wrong arm"):
                f.offer(hidden_sign)
            with self.assertRaises(ValueError):
                f.adapter.observe_feedback(f.signal(hidden_sign)[0], binding=f.binding, frame=ARRIVAL)
            f.adapter.offer_road(ARRIVAL, f.binding, samples)
            row = f.step()
            offsets.append(row["outcome"]["actual_accel_mps2"])
            self.assertEqual(row["sc1"]["offset"], .5)
        self.assertEqual(offsets[0], offsets[1])
        self.assertEqual(road_direction(SPEED, 18., samples[:-1]), 0)
        self.assertEqual(road_direction(SPEED, 17., samples), 0)
        self.assertEqual(road_direction(SPEED, 16., samples), -1)

    def test_factual_road_projection_excludes_ids_goals_and_feedback(self):
        f = Fixture("C")
        rows = f.prefix[:WINDOW]
        before = public_samples(rows, f.binding)
        self.assertEqual(len(before), WINDOW)
        altered = [dict(row, hidden_target=-99, p1_direction=-1, score=0.) for row in rows]
        self.assertEqual(public_samples(altered, f.binding), before)
        self.assertEqual(public_samples(rows[:-1], f.binding), ())
        self.assertEqual(set(vars(before[0])), {"action_frame","after_gap_m","after_speed_mps"})
        with self.assertRaisesRegex(ValueError, "unbound"):
            public_samples(rows, replace(f.binding, user_id="other"))

    def test_expiry_no_rearm_no_stale_execution(self):
        f = Fixture()
        f.offer()
        for _ in range(WINDOW):
            r = f.step()
            self.assertEqual(r["sc1"]["offset"], .5)
            f.offer()
        with self.assertRaises(ValueError):
            f.adapter.execute(f.env, r, binding=f.binding, frozen=False, veto=False)
        expired = f.step()
        self.assertEqual(expired["sc1"]["offset"], 0.)
        self.assertEqual(expired["sc1"]["reason"], "expired")
        self.assertEqual(expired["controller"]["final_accel_mps2"], expired["sc1"]["base_accel_mps2"])

    def test_neutral_reverse_p2_and_common_veto(self):
        for kind, sign in (("behavior_comparison", 0), ("behavior_comparison", -1), ("explicit_preference", 0)):
            f = Fixture()
            e = f.offer()
            f.step()
            f.adapter.observe_feedback(dict(e, kind=kind, direction=sign), binding=f.binding, frame=ARRIVAL+1)
            self.assertEqual(f.step()["sc1"]["offset"], 0.)
        for flag in ("frozen", "veto", "unknown"):
            f = Fixture()
            f.offer()
            row = f.step(**{flag:True})
            self.assertEqual(row["sc1"]["offset"], 0.)
            self.assertEqual(f.step()["sc1"]["offset"], 0.)
            if flag == "unknown":
                self.assertEqual(row["decision_result"]["execution_status"], "unknown_fallback")

    def test_scope_changes_and_restart_are_fail_closed(self):
        for field, value in (("user_id","other"), ("leader_id",""), ("episode_id","new"),
                             ("profile_version",1), ("profile_hash","new"), ("context_group_id","new"),
                             ("run_id","other")):
            f = Fixture()
            f.offer()
            self.assertEqual(f.step(binding=replace(f.binding, **{field:value}))["sc1"]["offset"], 0.)
            self.assertEqual(f.step()["sc1"]["offset"], 0.)
        f = Fixture()
        f.offer()
        f.step()
        f.adapter = OfflineSC1("B", SPEED, f.binding, 18.)
        f.offer()
        self.assertEqual(f.step()["sc1"]["reason"], "restart_or_gap")

    def test_no_signal_unqualified_or_foreign_evidence(self):
        f = Fixture()
        f.adapter.offer_personal(ARRIVAL, f.binding, None, inputs=None, receipt=None)
        f.offer()
        self.assertEqual(f.step()["sc1"]["offset"], 0.)
        for corrupt in ("method_hash", "input_hash", "result_hash"):
            f = Fixture()
            e, i, r = f.signal()
            r[corrupt] = "wrong"
            with self.assertRaisesRegex(ValueError, "integrity"):
                f.adapter.offer_personal(ARRIVAL, f.binding, e, inputs=i, receipt=r)
        f = Fixture()
        e, i, r = f.signal()
        i["capsule"]["run_id"] = "other"
        with self.assertRaisesRegex(ValueError, "scope"):
            f.adapter.offer_personal(ARRIVAL, f.binding, e, inputs=i, receipt=dict(r,input_hash=content_hash(i)))

    def test_active_conflicting_replay_and_infeasible_state(self):
        f = Fixture()
        f.offer()
        with self.assertRaisesRegex(ValueError, "conflicting replay"):
            f.offer(-1)
        self.assertEqual(f.step()["sc1"]["offset"], 0.)
        f = Fixture()
        f.offer()
        f.env.state = replace(f.env.state, lead_x_m=f.env.state.ego_x_m+2.)
        row = f.step()
        self.assertEqual(row["sc1"]["offset"], 0.)
        self.assertEqual(row["risk"]["feasibility"], "known_infeasible")
        self.assertEqual(row["outcome"]["executed_accel_mps2"], row["sc1"]["base_accel_mps2"])

    def test_absent_contrast_and_original_A(self):
        f = Fixture(coordinate=HEADWAY)
        f.offer()
        f.env.state = replace(f.env.state, lead_x_m=f.env.state.ego_x_m+100.)
        self.assertEqual(f.step()["sc1"]["reason"], "no_safe_directional_contrast")
        a = Fixture("A")
        expected = a.checked()
        row = a.step()
        self.assertEqual(row["controller"], expected["controller"])
        self.assertEqual(row["effective_snapshot"], expected["effective_snapshot"])


class ScorerTests(TestCase):
    def test_independent_physics_audit_finds_missing_action_even_if_log_claims_no_opportunity(self):
        f = Fixture()
        f.offer()
        records = []
        for i in range(WINDOW):
            base = f.checked()
            row = f.step(veto=(i==3))
            records.append((ARRIVAL+i, base, row, i!=3))
        def audit():
            return audit_window_actions(records, coordinate=SPEED, source_direction=1)
        r = audit()
        self.assertTrue(r["complete"])
        self.assertEqual((r["opportunities"],r["executed_frames"]), (3,3))
        row = records[0][2]
        row["sc1"].update(offset=0., reason="no_safe_directional_contrast")
        row["outcome"]["executed_accel_mps2"] = row["sc1"]["base_accel_mps2"]
        with self.assertRaisesRegex(ValueError, "missed"):
            audit()
    def test_full_unconditional_post_state_window_and_missingness(self):
        f = Fixture()
        f.offer()
        rows = [(ARRIVAL+i, f.step(veto=(i==4))) for i in range(WINDOW)]
        def score(r):
            return score_window(r, user_id="fixture", episode_id="episode:0", targets=f.state.values, coordinate=SPEED)
        s = score(rows)
        self.assertEqual(s["valid_frames"], WINDOW)
        self.assertEqual(s["status"], "OBSERVED")
        self.assertAlmostEqual(s["loss"], abs(sum(row["outcome"]["after"]["ego_speed_mps"] for _,row in rows)/15-18.))
        self.assertAlmostEqual(s["jerk_rms_mps3"], (sum(row["outcome"]["actual_jerk_mps3"]**2 for _,row in rows)/15)**.5)
        self.assertEqual(score(rows[:-1])["status"], "UNKNOWN")
        self.assertIsNone(score(rows[4:])["loss"])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            score(rows + rows[:1])
        with self.assertRaisesRegex(ValueError, "clock"):
            score([(ARRIVAL, rows[1][1])])

    def test_preregistered_verdict_order_and_thresholds(self):
        neg = Cell(-1, 4, True, True, .15, .1, .2)
        pos = replace(neg, p1_sign=1, loss_c=.1)
        def judge(n=neg, p=pos):
            return judge_coordinate(SPEED, n, p)["status"]
        self.assertEqual(judge(), "PERSONAL_DIRECTION_SUPPORTED_IN_FIXTURE")
        self.assertEqual(judge(replace(neg,loss_c=.1)), "ROAD_CORRECTION_SUFFICIENT_IN_FIXTURE")
        self.assertEqual(judge(replace(neg,opportunity_frames=0)), "NOT_EXERCISED")
        self.assertEqual(judge(replace(neg,p1_sign=1)), "NOT_EXERCISED")
        self.assertEqual(judge(replace(neg,actions_match=False,loss_a=None)), "ENGINEERING_FAILURE")
        self.assertEqual(judge(replace(neg,opportunity_frames=0,loss_c=None)), "INCONCLUSIVE")
        self.assertEqual(judge(replace(neg,loss_a=.05)), "DIRECTIONAL_COUNTEREXAMPLE")
        self.assertEqual(judge(replace(neg,loss_a=.11),replace(pos,loss_a=.11)), "BELOW_DIAGNOSTIC_GAIN")
        self.assertEqual(judge(replace(neg,loss_a=.11)), "MIXED")
        paired = {d:judge_coordinate(d,neg,pos) for d in (HEADWAY,SPEED)}
        counts = {(d,s):dict(A=(0,0),B=(0,0),C=(0,0)) for d in (HEADWAY,SPEED) for s in (-1,1)}
        self.assertTrue(joint_recommendation(paired,safety_counts=counts))
        counts[SPEED,1]["B"] = (0,1)
        self.assertFalse(joint_recommendation(paired,safety_counts=counts))
