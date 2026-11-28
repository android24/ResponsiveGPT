import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from responsivegpt.application.g6_matched_controls import full_feedback_history, install_control, MatchedDevelopmentRunner
from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.application.preference_session import PreferenceSession
from responsivegpt.domain.preference_state import PARAMETERS
from responsivegpt.evaluation.preference_development import FeasibleTargetEvaluator
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv
from tests.preference_fixture import create, target, event, apply, retain


VALUES = {k: p[2] for k, p in PARAMETERS.items()}


def executed(values=None, *, initial=None):
    env = LongitudinalEnv(user_id='A', episode_id='calibration', program='constant',
        initial=initial or dict(ego_speed_mps=15., lead_speed_mps=18., gap_m=60., previous_accel_mps2=0.))
    obs = env.observation(); checked = controller(obs, values or VALUES)
    out = env.step(checked['final_accel_mps2'])
    return dict(observation=obs, outcome=out, risk=checked['risk'],
                decision_result=dict(user_id='A', compliance='compliant'))


class G6MetricTests(unittest.TestCase):
    def test_hidden_targets_distinguish_executed_actions_without_reading_learned_profile(self):
        row = executed()
        matching = FeasibleTargetEvaluator({'A': VALUES}).score('A', [row], required_frames=1)
        different = dict(VALUES, comfort_jerk_mps3=.5)
        other = FeasibleTargetEvaluator({'A': different}).score('A', [row], required_frames=1)
        self.assertEqual('observed', matching['status']); self.assertAlmostEqual(0., matching['value'])
        self.assertGreater(other['value'], matching['value'])
        changed = copy.deepcopy(row); changed['effective_snapshot'] = {'values': different, 'invented_score': 0.}
        self.assertEqual(other, FeasibleTargetEvaluator({'A': different}).score('A', [changed], required_frames=1))
        retain('g6_target_discrimination.json', dict(matching=matching, different=other))

    def test_necessary_safety_braking_is_not_a_preference_penalty(self):
        # Initially feasible, but hard safety requires braking beyond the soft
        # comfort limit. Two different comfort targets project to the same action.
        row = executed(initial=dict(ego_speed_mps=20., lead_speed_mps=20., gap_m=18., previous_accel_mps2=0.))
        a = FeasibleTargetEvaluator({'A': dict(VALUES, comfort_jerk_mps3=.5)}).score('A', [row], required_frames=1)
        b = FeasibleTargetEvaluator({'A': dict(VALUES, comfort_jerk_mps3=3.)}).score('A', [row], required_frames=1)
        self.assertEqual('observed', a['status']); self.assertEqual(1, a['necessary_projection_count'])
        self.assertAlmostEqual(0., a['value']); self.assertAlmostEqual(0., b['value'])
        self.assertGreater(abs(row['outcome']['actual_jerk_mps3']), .5)
        retain('g6_necessary_braking.json', dict(execution=row, first=a, second=b))

    def test_unknown_censored_and_empty_feasible_sets_are_not_zero_loss(self):
        scorer = FeasibleTargetEvaluator({'A': VALUES}); row = executed()
        for change in ('risk', 'time', 'actual', 'owner'):
            bad = copy.deepcopy(row)
            if change == 'risk': bad['risk']['validity'] = 'unknown'
            if change == 'time': bad['outcome']['outcome_time_s'] = .4
            if change == 'actual': bad['outcome']['actual_accel_mps2'] = float('nan')
            if change == 'owner': bad['outcome']['user_id'] = 'B'
            result = scorer.score('A', [bad], required_frames=1)
            self.assertEqual('unknown', result['status']); self.assertIsNone(result['value'])
        self.assertEqual('censored', scorer.score('A', [row], required_frames=2)['status'])
        dangerous = executed(initial=dict(ego_speed_mps=25., lead_speed_mps=5., gap_m=4., previous_accel_mps2=0.))
        result = scorer.score('A', [dangerous], required_frames=1)
        self.assertIsNone(result['value']); self.assertEqual(1, result['safety']['infeasible_frames'])
        with self.assertRaises(ValueError): scorer.score('A', [row, row], required_frames=1)


class G6ControlTests(unittest.TestCase):
    def test_complete_history_keeps_more_than_four_without_foreign_future_or_raw_text(self):
        with TemporaryDirectory() as tmp:
            store, writer = create(tmp, rule='transparent')
            target(writer)
            for index in range(7):
                writer.ingest('A', event('h'+str(index), text='PRIVATE TEXT MUST NOT APPEAR'), now_s=3.2)
            target(writer, user='B', decision_id='b')
            writer.ingest('B', event('foreign', user='B', target_id='b'), now_s=3.2)
            writer.ingest('A', event('future', observed=4., arrived=4.2), now_s=3.2)
            snap = writer.snapshot('A', now_s=3.2, context_group_id='context-1')
            view = full_feedback_history(store, snap)
            self.assertEqual(7, view['item_count']); self.assertFalse(view['truncated'])
            encoded = json.dumps(view)
            for excluded in ('foreign', 'future', 'PRIVATE TEXT MUST NOT APPEAR'):
                self.assertNotIn(excluded, encoded)
            # A real atomic commit makes old events historical, not new votes.
            proposal = writer.prepare('A', ['h0'], now_s=3.2, proposal_id='commit-once')
            writer.commit('A', proposal, now_s=3.2)
            snap = writer.snapshot('A', now_s=3.2, context_group_id='context-1')
            after = full_feedback_history(store, snap)
            self.assertEqual(7, after['item_count'])
            self.assertFalse(any(item['currently_pending'] for item in after['items']))
            retain('g6_complete_history.json', dict(before=view, after=after))

    def test_fixed_and_transparent_have_same_valid_feedback_but_different_updates(self):
        results = {}
        for arm in ('fixed_profile', 'transparent_update'):
            with TemporaryDirectory() as tmp:
                store, writer = create(tmp, protocol='online_predict_then_feedback', rule='transparent')
                target(writer); writer.record_score('A', 'd0', scored_at_time_s=3.)
                session = PreferenceSession(writer, None, None, None)
                install_control(session, arm)
                session.submit_queued_feedback('A', event(kind='behavior_comparison'), now_s=3.2, context_group_id='context-1')
                with store.connection() as db:
                    results[arm] = dict(state=store.load('A', db).to_dict(),
                        event_count=db.execute('SELECT count(*) FROM feedback').fetchone()[0])
                session._queue_pending_feedback(writer.snapshot('A', now_s=3.2, context_group_id='context-1'))
        self.assertEqual(1, results['fixed_profile']['event_count'])
        self.assertEqual(1, results['transparent_update']['event_count'])
        self.assertEqual(0, results['fixed_profile']['state']['version'])
        self.assertEqual(1, results['transparent_update']['state']['version'])
        self.assertEqual(2.1, results['transparent_update']['state']['values']['following_margin_s'])

    def test_full_history_reaches_both_real_inference_ports(self):
        with TemporaryDirectory() as tmp:
            store, writer = create(tmp, rule='transparent'); target(writer)
            writer.ingest('A', event(), now_s=3.2)
            snap = writer.snapshot('A', now_s=3.2, context_group_id='context-1')
            captured = {}
            def complete(system, user): captured['fast'] = user; return 'sentinel'
            model = SimpleNamespace(complete_json=complete)
            def step(scene, driver, feedback, **kwargs):
                return model.complete_json('system', 'base prompt\n[Control Output Contract]\n{}')
            def enqueue(**kwargs): captured['slow'] = kwargs; return kwargs
            session = PreferenceSession(writer, SimpleNamespace(step=step, llm=model), None, None,
                                        slow_tasks=SimpleNamespace(enqueue=enqueue))
            install_control(session, 'full_history_direct')
            self.assertEqual('sentinel', session.reactive.step(None, 'typed', '', effective_snapshot=snap))
            session.slow_tasks.enqueue(task_id='t', kind='preference', snapshot=snap, payload={}, cache_context={})
            self.assertIn('f0', captured['fast'])
            self.assertGreater(len(captured['fast']), 500)
            self.assertIn('"truncated": false', captured['fast'])
            self.assertIs(model.complete_json, complete)
            self.assertEqual(1, captured['slow']['payload']['complete_feedback_history']['item_count'])

    def test_history_provenance_tampering_fails_closed(self):
        with TemporaryDirectory() as tmp:
            store, writer = create(tmp, rule='transparent'); target(writer)
            writer.ingest('A', event(), now_s=3.2)
            with writer._write() as db: db.execute("UPDATE feedback SET body_hash='tampered'")
            with self.assertRaises(ValueError):
                full_feedback_history(store, writer.snapshot('A', now_s=3.2, context_group_id='context-1'))

    def test_wrong_resume_arm_rejected_before_opening_execution_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp); (root/'g6-study-binding.json').write_text('{}')
            marker = root/'preferences.sqlite'; marker.write_bytes(b'untouched')
            with self.assertRaises(PermissionError):
                MatchedDevelopmentRunner(root, dict(max_frames=600, users=['A'], programs=['constant','brake_recover'],
                    update_rule='transparent', reasoning_mode='direct'), {'A': VALUES}, arm='fixed_profile', resume=True)
            self.assertEqual(b'untouched', marker.read_bytes())
