import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from responsivegpt.application.control_proposal import control_context
from responsivegpt.application.execution_service import ExecutionService
from responsivegpt.application.g6_matched_controls_v2 import MatchedDevelopmentRunnerV2
from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.application.pattern_preference_baseline import pattern_view, install_pattern_policy
from responsivegpt.application.preference_session import PreferenceSession
from responsivegpt.application.slow_tasks import SlowTaskStore
from responsivegpt.domain.models import StepResult
from responsivegpt.domain.preference_state import PARAMETERS
from responsivegpt.evaluation.preference_fixed_windows import FixedWindowPreferenceEvaluator, paired_interval, WINDOWS
from responsivegpt.infrastructure.request_ledger import RequestUnresolved
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv
from tests.preference_fixture import create, target, event, retain

VALUES={k:p[2] for k,p in PARAMETERS.items()}
INITIAL=dict(ego_speed_mps=15.,lead_speed_mps=18.,gap_m=40.,previous_accel_mps2=0.)


def executed(env,*,bias=0.):
    obs=env.observation();action=controller(obs,VALUES,bias=bias);out=env.step(action['final_accel_mps2'])
    return dict(observation=obs,outcome=out,risk=action['risk'],controller=action,
                decision_result=dict(user_id=env.user_id,compliance='compliant'))


def trajectory(*,oscillating=False):
    rows=[]
    for episode,program in enumerate(('constant','brake_recover')):
        env=LongitudinalEnv(user_id='A',episode_id='episode:'+str(episode),program=program,
                            initial=dict(ego_speed_mps=20.,lead_speed_mps=22.,gap_m=120.,previous_accel_mps2=0.) if oscillating else INITIAL,
                            source_offset=300*episode)
        for _ in range(300):
            frame=env.observation()['source_frame']
            bias=(1. if (env.state.local_frame//5)%2==0 else -1.) if oscillating else 0.
            rows.append(dict(source_frame=frame,episode_id=env.episode_id,execution=executed(env,bias=bias)))
    return rows


class FixedWindowTests(unittest.TestCase):
    def test_original_window_and_physical_formula_exactly_preserved(self):
        rows=trajectory();scorer=FixedWindowPreferenceEvaluator({'A':VALUES},initial_gap_m=40.)
        result=scorer.score_run('A',rows);legacy=ControlledEvaluator({'A':VALUES});scores=[]
        for episode in range(2):
            for low,high in WINDOWS:
                selected=[r['execution'] for r in rows if r['episode_id']=='episode:'+str(episode)
                    and low<=r['execution']['outcome']['episode_time_s']<high]
                scores.append(legacy.score('A',selected,required_frames=round((high-low)*5))['value'])
        self.assertEqual('observed',result['status']);self.assertEqual(sum(scores)/4,result['value'])
        self.assertEqual([45,75,45,75],[w['total_count'] for w in result['windows']])
        altered=copy.deepcopy(rows)
        for r in altered:r['execution']['effective_snapshot']={'values':{k:999 for k in VALUES}}
        self.assertEqual(result,scorer.score_run('A',altered))
        retain('g6_v2_original_windows.json',result)

    def test_emergency_safety_and_unqualified_preference_are_separate(self):
        rows=trajectory();rows[80]['execution']['risk']['validity']='unknown'
        result=FixedWindowPreferenceEvaluator({'A':VALUES},initial_gap_m=40.).score_run('A',rows)
        self.assertEqual('observed',result['status']);self.assertEqual(1,result['safety']['unknown_risk_frames'])
        rows[20]['execution']['risk']['validity']='unknown'
        missing=FixedWindowPreferenceEvaluator({'A':VALUES},initial_gap_m=40.).score_run('A',rows)
        self.assertEqual('partially_identified',missing['status']);self.assertIsNone(missing['value'])
        self.assertEqual(4,missing['window_count']);self.assertGreater(missing['identification_interval'][1],missing['identification_interval'][0])
        self.assertIsNotNone(paired_interval(missing,result))

    def test_actual_necessary_braking_is_not_labelled_preference_failure(self):
        initial=dict(ego_speed_mps=20.,lead_speed_mps=20.,gap_m=18.,previous_accel_mps2=0.)
        env=LongitudinalEnv(user_id='A',episode_id='episode:0',program='constant',initial=initial,
            state=dict(ego_x_m=0.,ego_speed_mps=20.,previous_accel_mps2=0.,lead_x_m=18.,lead_speed_mps=20.,local_frame=14,terminal=None))
        rows=[executed(env) for _ in range(45)]
        result=FixedWindowPreferenceEvaluator({'A':dict(VALUES,comfort_jerk_mps3=.5)},initial_gap_m=18.).score_window('A',rows,window=WINDOWS[0])
        self.assertEqual('constraint_limited',result['status']);self.assertIsNone(result['value'])
        self.assertGreater(result['constraint_limited_frame_count'],0)
        self.assertEqual(0.,result['identification_interval'][0]);self.assertGreater(result['identification_interval'][1],0.)
        retain('g6_v2_forced_window.json',result)

    def test_missing_episode_or_corrupt_record_never_becomes_a_complete_case(self):
        rows=trajectory();scorer=FixedWindowPreferenceEvaluator({'A':VALUES},initial_gap_m=40.)
        short=scorer.score_run('A',rows[:300]);self.assertEqual('censored',short['status']);self.assertEqual(4,short['window_count'])
        self.assertIsNone(short['value']);self.assertIsNotNone(short['identification_interval'])
        bad=copy.deepcopy(rows);bad[20]['execution']['outcome']['actual_jerk_mps3']=float('nan')
        invalid=scorer.score_run('A',bad);self.assertEqual('invalid',invalid['status']);self.assertIsNone(invalid['identification_interval'])

    def test_all_three_independent_physical_targets_change_the_score(self):
        # Independent positive control with actual admissible oscillating bias.
        # Quiet trajectories below both comfort caps cannot distinguish the caps.
        rows=trajectory(oscillating=True);base=FixedWindowPreferenceEvaluator({'A':VALUES},initial_gap_m=120.).score_run('A',rows)['value']
        for key,value in [('following_margin_s',3.5),('comfort_jerk_mps3',.5),('progress_speed_mps',10.)]:
            score=FixedWindowPreferenceEvaluator({'A':dict(VALUES,**{key:value})},initial_gap_m=120.).score_run('A',rows)['value']
            self.assertNotEqual(base,score,key)

    def test_quiet_comfort_caps_remain_an_explicit_nonidentifiability_case(self):
        rows=trajectory();a=FixedWindowPreferenceEvaluator({'A':VALUES},initial_gap_m=40.).score_run('A',rows)
        b=FixedWindowPreferenceEvaluator({'A':dict(VALUES,comfort_jerk_mps3=.5)},initial_gap_m=40.).score_run('A',rows)
        self.assertEqual(a['value'],b['value'])
        retain('g6_v2_quiet_comfort_no_discrimination.json',dict(first=a,second=b,
            limitation='Both comfort caps are met; equal behavior loss does not prove target recovery.'))


class MatchedTimingTests(unittest.TestCase):
    def test_experimental_resume_rejected_before_any_owned_file_is_touched(self):
        with TemporaryDirectory() as tmp:
            marker=Path(tmp)/'preferences.sqlite';marker.write_bytes(b'preserve-unknown-and-known-response')
            with self.assertRaises(PermissionError):
                MatchedDevelopmentRunnerV2(tmp,{}, {},arm='respond_pattern_plus_transparent',resume=True)
            self.assertEqual(b'preserve-unknown-and-known-response',marker.read_bytes())

    def test_transparent_approval_waits_for_same_later_collection_boundary(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp,protocol='online_predict_then_feedback',rule='transparent');target(w)
            w.record_score('A','d0',scored_at_time_s=3.)
            inbox=SlowTaskStore(Path(tmp)/'slow.sqlite',run_id=store.run_id,method_identity={'fixture':'g6_v2'},create=True)
            session=PreferenceSession(w,SimpleNamespace(cache_namespace={}),None,None,slow_tasks=inbox)
            session.submit_queued_feedback('A',event(kind='behavior_comparison'),now_s=3.2,context_group_id='context-1')
            task=inbox.active('A');runner=SimpleNamespace(arm='transparent_update',session=session,root=Path(tmp),fault=lambda _:None)
            MatchedDevelopmentRunnerV2._postwork(runner,task['task_id'])
            with store.connection() as db:self.assertEqual(0,store.load('A',db).version)
            snap=w.snapshot('A',now_s=4.,context_group_id='context-1');inbox.observe(snap)
            result=inbox.collect(task['task_id'],w,cache_context=session._context(snap))
            self.assertTrue(result['persistent_changed'])
            with store.connection() as db:self.assertEqual(1,store.load('A',db).version)
            self.assertEqual(1,len((Path(tmp)/'g6-local-approvals.jsonl').read_text().splitlines()))

    def test_unresolved_local_task_is_not_automatically_redispatched(self):
        inbox=SimpleNamespace(get=lambda _:dict(kind='preference',status='unresolved'))
        runner=SimpleNamespace(arm='transparent_update',session=SimpleNamespace(slow_tasks=inbox))
        with self.assertRaises(RequestUnresolved):MatchedDevelopmentRunnerV2._postwork(runner,'task')


class PatternBaselineTests(unittest.TestCase):
    def history(self,tmp,*,dimension='following_margin_s',direction=1,origin=None):
        store,w=create(tmp,rule='transparent');snap=w.snapshot('A',now_s=0.,context_group_id='g')
        obs=dict(user_id='A',source_frame=0,source_time_s=0.,gap_m=42.,ego_speed_mps=20.,lead_speed_mps=20.,previous_accel_mps2=0.)
        if origin:obs.update(origin)
        w.record_decision(snap,decision_id='d0',window_end_time_s=3.,longitudinal_observation=obs,controller_bias=0.)
        w.ingest('A',event(dimension=dimension,direction=direction,kind='behavior_comparison'),now_s=3.2)
        return store,w

    def test_owned_low_risk_pattern_changes_actual_shared_execution_and_preserves_native(self):
        with TemporaryDirectory() as tmp:
            store,w=self.history(tmp);snap=w.snapshot('A',now_s=3.2,context_group_id='g')
            initial=dict(ego_speed_mps=20.,lead_speed_mps=20.,gap_m=42.,previous_accel_mps2=0.)
            env=LongitudinalEnv(user_id='A',episode_id='episode:0',program='constant',initial=initial,source_offset=16)
            native=dict(**control_context(snap,'current'),longitudinal_bias_mps2=0.)
            reactive=SimpleNamespace(step=lambda *a,**k:StepResult(profile={},rules=[],decision=dict(native_status='valid',control_proposal=native)))
            session=PreferenceSession(w,reactive,None,None);install_pattern_policy(session,env.observation)
            step=session.reactive.step(None,'typed','',effective_snapshot=snap)
            self.assertEqual(native,step.decision['native_control_proposal'])
            self.assertLess(step.decision['control_proposal']['longitudinal_bias_mps2'],0.)
            service=ExecutionService();checked=service.check(env.observation(),snap,decision_id='current',
                raw_proposal=step.decision['control_proposal'],episode_id=env.episode_id)
            executed_row=service.execute(env,checked)
            self.assertLess(executed_row['outcome']['actual_accel_mps2'],0.)
            with store.connection() as db:self.assertEqual(0,store.load('A',db).version)
            retain('g6_v2_pattern_actual_execution.json',dict(decision=step.decision,execution=executed_row))

    def test_high_risk_foreign_and_future_pattern_are_not_deployed(self):
        with TemporaryDirectory() as tmp:
            store,w=self.history(tmp);snap=w.snapshot('A',now_s=3.2,context_group_id='g')
            obs=dict(user_id='A',source_frame=16,source_time_s=3.2,gap_m=4.,ego_speed_mps=20.,lead_speed_mps=5.,previous_accel_mps2=0.)
            self.assertIsNone(pattern_view(store,snap,obs)['selected'])
            obs.update(user_id='B',gap_m=42.,lead_speed_mps=20.)
            b=w.snapshot('B',now_s=3.2,context_group_id='g');self.assertIsNone(pattern_view(store,b,obs)['selected'])
            with self.assertRaises(ValueError):pattern_view(store,snap,obs)

    def test_comfort_correction_recomputed_after_acceleration_direction_reverses(self):
        with TemporaryDirectory() as tmp:
            store,w=self.history(tmp,dimension='comfort_jerk_mps3',direction=-1,
                origin=dict(ego_speed_mps=15.,lead_speed_mps=18.,gap_m=80.))
            snap=w.snapshot('A',now_s=3.2,context_group_id='g')
            obs=dict(user_id='A',source_frame=16,source_time_s=3.2,gap_m=100.,ego_speed_mps=25.,lead_speed_mps=28.,previous_accel_mps2=0.)
            selected=pattern_view(store,snap,obs)['selected'];self.assertIsNotNone(selected)
            self.assertLess(selected['derived_correction_mps2'],0.);self.assertGreater(selected['current_correction_mps2'],0.)
