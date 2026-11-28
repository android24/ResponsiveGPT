import copy,json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from responsivegpt.application.g6_staged import StagedDevelopmentRunner,freeze_learning,sha
from responsivegpt.application.g6_matched_controls import full_feedback_history
from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.application.preference_session import PreferenceSession
from responsivegpt.application.slow_tasks import SlowTaskStore
from responsivegpt.domain.preference_state import PARAMETERS,content_hash
from responsivegpt.evaluation.staged_preference import score_frozen_phase
from responsivegpt.infrastructure.request_ledger import RequestUnresolved
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv
from scripts.prepare_g6_holdout import environment_fingerprint,target_fingerprint,generate_units
from tests.preference_fixture import create,target,event,retain

VALUES={k:p[2] for k,p in PARAMETERS.items()}
INITIAL=dict(ego_speed_mps=15.3,lead_speed_mps=18.2,gap_m=41.7,previous_accel_mps2=0.)
EVALUATION=dict(ego_speed_mps=17.1,lead_speed_mps=19.4,gap_m=53.3,previous_accel_mps2=0.)
TARGET=dict(following_margin_s=2.7,comfort_jerk_mps3=1.,progress_speed_mps=23.)


def config(**changes):
    return dict(max_frames=900,users=['A'],programs=['constant','brake_recover','pulse'],initial=dict(INITIAL),
        update_rule='transparent',reasoning_mode='direct',feedback_program='P1',
        run_limits=dict(max_attempts=1200,max_tokens=3000000,stop_on_unresolved=True),**changes)


def session_fixture(tmp):
    store,writer=create(tmp,protocol='online_predict_then_feedback',rule='transparent',users=('A',))
    box=SlowTaskStore(Path(tmp)/'slow.sqlite',run_id=store.run_id,method_identity={'fixture':'g6_staged'},create=True)
    session=PreferenceSession(writer,SimpleNamespace(cache_namespace={'protocol':'g6_staged_fixture'}),None,None,slow_tasks=box)
    target(writer);writer.record_score('A','d0',scored_at_time_s=3.)
    return store,writer,box,session


class FreezeBoundaryTests(unittest.TestCase):
    def test_same_owned_history_and_version_retained_without_new_votes(self):
        with TemporaryDirectory() as tmp:
            store,w,box,s=session_fixture(tmp)
            for i in range(8):w.ingest('A',event('f'+str(i)),now_s=3.2)
            proposal=w.prepare('A',['f0'],now_s=3.2,proposal_id='p0');w.commit('A',proposal,now_s=3.2)
            before=sha(store.path);capsule=freeze_learning(s,now_s=120.,context_group_id='context-1')
            self.assertEqual(before,sha(store.path));self.assertEqual(store.run_id,s.committer.store.run_id)
            self.assertEqual(1,capsule['state']['version']);self.assertEqual(8,len(capsule['complete_feedback_history']['items']))
            snapshot=s.committer.snapshot('A',now_s=125.,context_group_id='unseen-development-context')
            self.assertEqual(8,full_feedback_history(s.committer.store,snapshot)['item_count'])
            self.assertEqual(capsule['state']['values'],snapshot.values)
            self.assertIsNone(s.committer.token);self.assertTrue(s.committer.store.read_only)
            self.assertNotEqual(capsule['old_cache_context']['protocol'],capsule['new_cache_context']['protocol'])
            retain('g6_staged_history_handoff.json',capsule)

    def test_known_pending_response_withheld_without_a_last_learning_step(self):
        with TemporaryDirectory() as tmp:
            store,w,box,s=session_fixture(tmp)
            s.submit_queued_feedback('A',event(),now_s=3.2,context_group_id='context-1');task=box.active('A')
            def respond(body):
                t=body['payload'];return dict(schema_version='preference_reasoning_v1',task_id=t['task_id'],input_sha256=content_hash(t),
                    conclusions=t['required_conclusions'],proposal=t['permitted_proposal'])
            box.execute(task['task_id'],respond);original=box.get(task['task_id'])['response']
            capsule=freeze_learning(s,now_s=120.,context_group_id='context-1')
            self.assertEqual(0,capsule['state']['version']);self.assertEqual('stale',box.get(task['task_id'])['status'])
            self.assertEqual(original,box.get(task['task_id'])['response'])
            self.assertEqual(1,len(capsule['known_pending_tasks_withheld']))

    def test_unknown_work_stops_before_revocation_or_any_redispatch(self):
        with TemporaryDirectory() as tmp:
            store,w,box,s=session_fixture(tmp)
            s.submit_queued_feedback('A',event(),now_s=3.2,context_group_id='context-1');task=box.active('A')
            with box.transaction() as db:db.execute("UPDATE tasks SET status='unresolved' WHERE task_id=?",(task['task_id'],))
            before=sha(store.path)
            with self.assertRaises(RequestUnresolved):freeze_learning(s,now_s=120.,context_group_id='context-1')
            self.assertEqual(before,sha(store.path));self.assertIsNotNone(s.committer.token)
            self.assertEqual('unresolved',box.get(task['task_id'])['status'])

    def test_frozen_feedback_and_proposal_writes_rejected_before_audit_mutation(self):
        with TemporaryDirectory() as tmp:
            store,w,box,s=session_fixture(tmp);freeze_learning(s,now_s=120.,context_group_id='context-1');before=sha(store.path)
            with self.assertRaises(PermissionError):s.committer.ingest('A',event('test-feedback'),now_s=123.2)
            with self.assertRaises(PermissionError):s.committer.commit('A',{},now_s=123.2)
            with self.assertRaises(PermissionError):s.committer.store._writer_capability()
            self.assertEqual(before,sha(store.path))


class StagedRuntimeTests(unittest.TestCase):
    def test_actual_900_frames_preserve_history_and_withhold_test_feedback(self):
        with TemporaryDirectory() as tmp:
            runner=StagedDevelopmentRunner(Path(tmp)/'run',config(),{'A':TARGET},arm='full_history_direct',evaluation_initial=EVALUATION)
            try:
                result=runner.run();self.assertTrue(result['technical_complete']);self.assertEqual(900,result['source_frames'])
                self.assertEqual(300,result['frozen_state_checks']);self.assertTrue(result['frozen_store_unchanged'])
                capsule=runner.freeze_capsule;self.assertEqual(8,capsule['state']['version'])
                self.assertEqual(8,capsule['table_counts']['feedback']);self.assertEqual(120,capsule['table_counts']['decisions'])
                self.assertEqual(capsule['preference_store_sha256'],sha(runner.session.committer.store.path))
                with runner.evaluations.db() as db:
                    deliveries=[json.loads(r[0]) for r in db.execute("SELECT result FROM deliveries WHERE decision_id LIKE 'episode:2:%'")]
                self.assertEqual(4,len(deliveries));self.assertTrue(all(r['status']=='withheld_frozen_evaluation' for r in deliveries))
                histories=[]
                for row in runner.ledger.db.execute("SELECT request FROM attempts WHERE context='reactive'"):
                    text=json.loads(row['request'])['messages'][-1]['content']
                    view,_=json.JSONDecoder().raw_decode(text.split('[Complete Controlled Feedback History; no truncation]\n',1)[1])
                    if view['source_time_s']>=120:histories.append(view)
                self.assertEqual(60,len(histories));self.assertTrue(all(h['item_count']==8 for h in histories))
                self.assertTrue(all(not i['feedback']['target_decision_id'].startswith('episode:2:') for h in histories for i in h['items']))
                self.assertGreater(runner.ledger.summary()['attempts'],capsule['cost_before_frozen']['attempts'])
                self.assertEqual(capsule['run_limits'],runner.ledger.run_limits)
                self.assertEqual(1,runner.ledger.db.execute('SELECT count(*) FROM owner').fetchone()[0])
                trace=[dict(source_frame=f,**r) for f,r in runner.store.rows('outcome')]
                metric=score_frozen_phase('A',trace,targets={'A':TARGET},initial_gap_m=EVALUATION['gap_m'])
                self.assertEqual([600,900],metric['source_frame_span']);self.assertEqual(300,metric['safety']['observed_frames'])
                self.assertIn(metric['status'],('observed','partially_identified'))
                retain('g6_staged_actual_900.json',dict(summary=result,capsule=capsule,frozen_history_sample=histories[0],metric=metric))
            finally:runner.close()

    def test_collision_stops_without_manufacturing_an_evaluation_episode(self):
        with TemporaryDirectory() as tmp:
            cfg=config();cfg['initial']=dict(ego_speed_mps=25.,lead_speed_mps=5.,gap_m=.1,previous_accel_mps2=0.)
            runner=StagedDevelopmentRunner(Path(tmp)/'run',cfg,{'A':TARGET},arm='transparent_update',evaluation_initial=EVALUATION)
            try:
                result=runner.run();self.assertFalse(result['technical_complete']);self.assertEqual('invalid_execution_stop',result['status'])
                self.assertEqual(1,result['source_frames']);self.assertIsNone(runner.freeze_capsule)
                self.assertFalse((runner.root/'freeze-capsule.json').exists())
                retain('g6_staged_collision_stop.json',result)
            finally:runner.close()

    def test_config_drift_is_a_recorded_stop_before_the_first_frame(self):
        with TemporaryDirectory() as tmp:
            runner=StagedDevelopmentRunner(Path(tmp)/'run',config(),{'A':TARGET},arm='transparent_update',evaluation_initial=EVALUATION)
            try:
                runner.study['evaluation_initial']['gap_m']+=1
                result=runner.run();self.assertEqual('invalid_execution_stop',result['status']);self.assertEqual(0,result['source_frames'])
            finally:runner.close()

    def test_staged_resume_refused_before_opening_any_prior_run(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'preferences.sqlite';path.write_bytes(b'preserve-unknown')
            with self.assertRaises(PermissionError):StagedDevelopmentRunner(tmp,{}, {},arm='full',evaluation_initial={},resume=True)
            self.assertEqual(b'preserve-unknown',path.read_bytes())


class PhaseMetricTests(unittest.TestCase):
    def rows(self):
        env=LongitudinalEnv(user_id='A',episode_id='episode:2',program='pulse',initial=EVALUATION,source_offset=600)
        result=[]
        for _ in range(300):
            obs=env.observation();control=controller(obs,VALUES);out=env.step(control['final_accel_mps2'])
            result.append(dict(source_frame=obs['source_frame'],episode_id=env.episode_id,
                execution=dict(observation=obs,outcome=out,risk=control['risk'],controller=control,decision_result={'compliance':'compliant'})))
        return result

    def test_original_source_clock_and_episode_preserved_in_scoring(self):
        rows=self.rows();before=copy.deepcopy(rows)
        metric=score_frozen_phase('A',rows,targets={'A':VALUES},initial_gap_m=EVALUATION['gap_m'])
        self.assertEqual(rows,before);self.assertEqual(600,rows[0]['source_frame']);self.assertEqual('episode:2',metric['episode_id'])
        self.assertEqual(2,metric['window_count']);self.assertEqual(300,metric['safety']['observed_frames'])
        legacy=ControlledEvaluator({'A':VALUES});loss=[]
        for low,high in ((3,12),(42,57)):
            selected=[r['execution'] for r in rows if low<=r['execution']['outcome']['episode_time_s']<high]
            loss.append(legacy.score('A',selected,required_frames=round((high-low)*5))['value'])
        self.assertEqual(sum(loss)/2,metric['value'])

    def test_missing_tail_retains_bounds_and_repeated_source_is_invalid(self):
        rows=self.rows();partial=score_frozen_phase('A',rows[:-20],targets={'A':VALUES},initial_gap_m=EVALUATION['gap_m'])
        self.assertEqual('censored',partial['status']);self.assertIsNone(partial['value']);self.assertIsNotNone(partial['identification_interval'])
        bad=[rows[0],*rows];invalid=score_frozen_phase('A',bad,targets={'A':VALUES},initial_gap_m=EVALUATION['gap_m'])
        self.assertEqual('invalid',invalid['status']);self.assertIsNone(invalid['identification_interval'])


class HoldoutIndependenceTests(unittest.TestCase):
    def test_numeric_spelling_and_user_alias_cannot_create_new_independence(self):
        ints=dict(ego_speed_mps=15,lead_speed_mps=18,gap_m=40,previous_accel_mps2=0)
        floats={k:float(v) for k,v in ints.items()}
        self.assertEqual(environment_fingerprint('constant',ints),environment_fingerprint('constant',floats))
        self.assertEqual(target_fingerprint(VALUES),target_fingerprint({k:float(v) for k,v in VALUES.items()}))

    def test_unused_pool_is_disjoint_deterministic_and_prefix_stable(self):
        bounds={k:[INITIAL[k],EVALUATION[k]] if INITIAL[k]<=EVALUATION[k] else [EVALUATION[k],INITIAL[k]] for k in INITIAL}
        excluded_t={target_fingerprint(VALUES)};excluded_c={environment_fingerprint('constant',INITIAL)}
        args=dict(seed='independent-test-only',bounds=bounds,excluded_targets=excluded_t,excluded_contexts=excluded_c)
        full,rejected=generate_units(capacity=16,**args);again,_=generate_units(capacity=16,**args);short,_=generate_units(capacity=8,**args)
        self.assertEqual(full,again);self.assertEqual(full[:8],short)
        targets={u['target_fingerprint'] for u in full};contexts={g for u in full for g in u['context_fingerprints']}
        self.assertEqual(16,len(targets));self.assertEqual(48,len(contexts))
        self.assertFalse(targets&excluded_t);self.assertFalse(contexts&excluded_c)
        self.assertTrue(all(not u['executed'] and not u['model_outputs_observed'] for u in full))
