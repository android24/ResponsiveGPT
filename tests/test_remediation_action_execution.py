import gzip,json,math,hashlib,sqlite3,subprocess,sys,os,time
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock,patch
from responsivegpt.application.control_proposal import control_context,validate_control_proposal,legacy_bias
from responsivegpt.application.execution_service import ExecutionService
from responsivegpt.application.longitudinal_risk import controller
from responsivegpt.simulation.longitudinal_env import LongitudinalEnv,bounded_travel,lead_acceleration
from responsivegpt.simulation.feedback_evaluator import ControlledEvaluator
from responsivegpt.domain.preference_state import PARAMETERS,content_hash
from responsivegpt.infrastructure.execution_store import ExecutionStore
from responsivegpt.infrastructure.request_ledger import RequestLedger,ReservationExceeded,RequestUnresolved
from responsivegpt.application.execution_config import execution_config
from responsivegpt.application.execution_runner import ExecutionRunner
from tests.preference_fixture import create,retain

ROOT=Path(__file__).resolve().parents[1]
INITIAL=dict(ego_speed_mps=15.,lead_speed_mps=18.,gap_m=40.,previous_accel_mps2=0.)
TARGETS={'sim-A':dict(following_margin_s=2.731927,comfort_jerk_mps3=.913512,progress_speed_mps=23.48129),
         'sim-B':dict(following_margin_s=1.618033,comfort_jerk_mps3=2.131415,progress_speed_mps=17.314159)}


def retain_tree(source,name):
    import shutil
    base=os.environ.get('RESPONSIVEGPT_TEST_EVIDENCE')
    if base:
        target=Path(base)/'w6_raw'/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copytree(source,target)


def env(*,initial=None,user='A',program='constant',episode='e0'):
    return LongitudinalEnv(user_id=user,episode_id=episode,program=program,initial=initial or INITIAL)


def proposal(snap,did='d0',bias=0):return {**control_context(snap,did),'longitudinal_bias_mps2':bias}


def trajectory(path):
    with gzip.open(path/'trajectory.jsonl.gz','rt',encoding='utf-8') as stream:return [json.loads(line) for line in stream]


def semantic_trajectory(rows):
    # Separate executions have different measured wall timestamps. Preserve all
    # source clocks, costs, actions, state transitions and contract fields.
    result=json.loads(json.dumps(rows))
    for row in result:
        outcome=row['execution']['contract_outcome']
        start=outcome['before']['clock'].pop('wall_arrival_s');end=outcome['after']['clock'].pop('wall_arrival_s')
        if not 0<start<=end:raise AssertionError('Invalid actual execution wall clocks')
    return result


class ActionExecutionTests(unittest.TestCase):
    def test_original_one_meter_closing_faster_is_projected_before_actual_env_step(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);values=w.store.load('A').values
            # Frozen preference bounds still allow a positive native candidate;
            # the common checker must enforce the conflicting physical state.
            values.update(following_margin_s=1.,progress_speed_mps=30.)
            w.initialize('C',values=values);snap=w.snapshot('C',now_s=0,context_group_id='g')
            e=env(user='C',initial=dict(INITIAL,ego_speed_mps=20.,lead_speed_mps=0.,gap_m=1.))
            checker=ExecutionService();checked=checker.check(e.observation(),snap,decision_id='d0',
                raw_proposal=proposal(snap,bias=legacy_bias(3)),episode_id=e.episode_id)
            self.assertGreater(checked['decision_result']['candidate_accel_mps2'],0)
            self.assertEqual(-1.6,checked['decision_result']['final_accel_mps2'])
            actual=checker.execute(e,checked)
            self.assertEqual(-1.6,actual['outcome']['executed_accel_mps2'])
            self.assertLess(e.state.ego_speed_mps,20);self.assertTrue(actual['outcome']['collision'])
            self.assertEqual('best_effort_infeasible',actual['decision_result']['execution_status']);self.assertFalse(actual['normal_success'])
            retain('w6_original_conflict_execution.json',actual)

    def test_normal_candidate_accelerates_and_executed_action_equals_trace(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);snap=w.snapshot('A',now_s=0,context_group_id='g');e=env();service=ExecutionService()
            checked=service.check(e.observation(),snap,decision_id='d0',raw_proposal=proposal(snap),episode_id=e.episode_id)
            actual=service.execute(e,checked)
            self.assertAlmostEqual(.3,actual['outcome']['executed_accel_mps2']);self.assertAlmostEqual(15.06,e.state.ego_speed_mps)
            self.assertAlmostEqual(3.006,e.state.ego_x_m);self.assertTrue(actual['normal_success'])
            self.assertEqual('executed',actual['decision_result']['execution_status'])

    def test_held_bias_expires_at_one_second_and_cannot_cross_user_episode_or_version(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);s0=w.snapshot('A',now_s=0,context_group_id='g');service=ExecutionService();o=env().observation()
            valid=service.check(o,s0,decision_id='d0',raw_proposal=proposal(s0,bias=1),episode_id='e0')['bias_origin']
            for now,episode,user,expected in ((1.,'e0','A',1),(1.000001,'e0','A',0),(.2,'e1','A',0),(.2,'e0','B',0)):
                s=w.snapshot(user,now_s=now,context_group_id='g');obs={**o,'user_id':user,'source_time_s':now}
                value=service.check(obs,s,decision_id='held',held_bias=valid,episode_id=episode,is_decision_tick=False)
                self.assertEqual(expected,value['bias_mps2'])

    def test_unknown_missing_observation_brakes_but_missing_previous_acceleration_refuses_step(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);snap=w.snapshot('A',now_s=0,context_group_id='g');e=env();service=ExecutionService()
            o=e.observation();o['gap_m']=None
            checked=service.check(o,snap,decision_id='d0',raw_proposal=proposal(snap),episode_id=e.episode_id)
            actual=service.execute(e,checked);self.assertEqual('unknown_fallback',actual['decision_result']['execution_status'])
            self.assertEqual('unknown',actual['decision_result']['compliance']);self.assertFalse(actual['normal_success'])
            e=env();o=e.observation();o['previous_accel_mps2']=None
            checked=service.check(o,snap,decision_id='d0',raw_proposal=proposal(snap),episode_id=e.episode_id)
            before=e.state;actual=service.execute(e,checked);self.assertIsNone(actual['outcome']);self.assertEqual(before,e.state)
            self.assertEqual('invalid',actual['decision_result']['execution_status'])
            retain('w6_unknown_refused.json',actual)

    def test_modified_final_action_or_observation_never_reaches_step(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);s=w.snapshot('A',now_s=0,context_group_id='g');e=env();service=ExecutionService()
            c=service.check(e.observation(),s,decision_id='d0',raw_proposal=proposal(s),episode_id=e.episode_id)
            c['decision_result']['final_accel_mps2']=2.
            with self.assertRaises(ValueError):service.execute(e,c)
            self.assertEqual(0,e.state.local_frame)
            c=service.check({**e.observation(),'gap_m':1000},s,decision_id='d0',raw_proposal=proposal(s),episode_id=e.episode_id)
            with self.assertRaises(ValueError):service.execute(e,c)
            self.assertEqual(0,e.state.local_frame)

    def test_control_fields_reject_invalid_values(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);s=w.snapshot('A',now_s=0,context_group_id='g');expected=control_context(s,'d0')
            for bad in ({},None,[],proposal(s,bias=True),proposal(s,bias=float('nan')),proposal(s,bias=2),dict(proposal(s),user_id='B'),dict(proposal(s),snapshot_hash='0'*64)):
                with self.assertRaises(ValueError):validate_control_proposal(bad,expected)
            for action in (0,2,True,'3',None):
                with self.assertRaises(ValueError):legacy_bias(action)
    def test_independent_stop_and_speed_cap_integrals_and_program_boundaries(self):
        d,v=bounded_travel(.05,-8);self.assertAlmostEqual(.05**2/16,d);self.assertEqual(0,v)
        d,v=bounded_travel(29.9,1);self.assertAlmostEqual(29.9*.1+.5*.1**2+30*.1,d);self.assertEqual(30,v)
        self.assertEqual([0,-3,-3,0,0,1,1,0],[lead_acceleration('brake_recover',f) for f in (74,75,84,85,124,125,154,155)])
        self.assertEqual([-1,-1,1,1,0],[lead_acceleration('pulse',f) for f in (75,94,95,114,115)])

    def test_three_preference_dimensions_change_real_trajectories_with_same_initial_state(self):
        rows=[]
        with TemporaryDirectory() as tmp:
            store,w=create(tmp)
            for dim,lower,upper in (('following_margin_s',1.,3.),('comfort_jerk_mps3',.5,3.),('progress_speed_mps',16.,24.)):
                cases=[]
                for index,value in enumerate((lower,upper)):
                    values={k:v[2] for k,v in PARAMETERS.items()};values[dim]=value
                    user=dim+str(index);w.initialize(user,values=values);e=env(user=user);frames=[]
                    for i in range(300):
                        s=w.snapshot(user,now_s=i/5,context_group_id=e.context_group_id)
                        c=ExecutionService().check(e.observation(),s,decision_id='d'+str(i),raw_proposal=proposal(s,'d'+str(i)),episode_id=e.episode_id)
                        actual=ExecutionService().execute(e,c);frames.append(actual['outcome'])
                    cases.append({'value':value,'final':e.state.to_dict(),'first_accelerations':[r['actual_accel_mps2'] for r in frames[:10]],
                                  'mean_speed':sum(r['after']['ego_speed_mps'] for r in frames)/300,'jerk_rms':math.sqrt(sum(r['actual_jerk_mps3']**2 for r in frames)/300),'raw_outcomes':frames})
                if dim=='comfort_jerk_mps3':self.assertNotEqual(cases[0]['first_accelerations'],cases[1]['first_accelerations'])
                else:self.assertNotAlmostEqual(cases[0]['final']['ego_x_m'],cases[1]['final']['ego_x_m'])
                rows.append({'dimension':dim,'initial':INITIAL,'cases':cases})
        retain('w6_real_dimension_trajectories.json',rows)


class RunCostBoundaryTests(unittest.TestCase):
    def test_bound_limits_inherit_across_handles_and_unknown_usage_reserves_budget(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'requests.sqlite';limits=dict(max_attempts=4,max_tokens=100,stop_on_unresolved=True)
            a=RequestLedger(path,run_id='r',identity_hash='i',run_limits=limits);b=RequestLedger(path,run_id='r',identity_hash='i')
            self.assertEqual(limits,b.run_limits)
            row=a.prepare(logical_key='a',context='retrieval',phase='retrieval',identity={'v':1},request={'prompt':'x'},reservation=50,model='embed')
            a.dispatch(row['attempt_id']);a.record_response(row['attempt_id'],{'vector':[1]},usage=None)
            with self.assertRaises(ReservationExceeded):b.prepare(logical_key='b',context='planning',phase='slow',identity={'v':1},request={},reservation=51,model='chat')
            self.assertEqual(1,len(a.rows()));self.assertEqual(50,b.summary()['reserved_tokens']);self.assertEqual(1,b.summary()['unknown_requests'])
            self.assertEqual(row['attempt_id'],b.prepare(logical_key='a',context='retrieval',phase='retrieval',identity={'v':1},request={'prompt':'x'},reservation=50,model='embed')['attempt_id'])
            with self.assertRaises(ValueError):RequestLedger(path,run_id='r',identity_hash='i',run_limits={**limits,'max_tokens':101})
            a.close();b.close()

    def test_explicit_prepared_recovery_dispatches_original_attempt_once_unknown_cannot(self):
        with TemporaryDirectory() as tmp:
            l=RequestLedger(Path(tmp)/'requests.sqlite',run_id='r',identity_hash='i')
            args=dict(logical_key='x',context='reactive',phase='fast',identity={'v':1},request={},reservation=30,model='chat',request_scope={'decision_id':'d'})
            a=l.prepare(**args)
            with self.assertRaises(RequestUnresolved):l.prepare(**args)
            l.authorize_unsent_resume(a['attempt_id']);self.assertEqual(a['attempt_id'],l.prepare(**args)['attempt_id'])
            l.dispatch(a['attempt_id'])
            with self.assertRaises(RequestUnresolved):l.dispatch(a['attempt_id'])
            with self.assertRaises(RequestUnresolved):l.authorize_unsent_resume(a['attempt_id'])
            self.assertEqual(1,len(l.scoped_attempts({'decision_id':'d'})));self.assertEqual(30,l.summary()['reserved_tokens']);l.close()

    def test_immutable_phase_conflict_and_no_checkpoint_preserves_original_evidence(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'execution.sqlite';s=ExecutionStore(p,run_id='r',identity_hash='i',create=True)
            s.put(0,'checked',{'a':1});before=p.read_bytes();self.assertIsNone(s.checkpoint())
            with self.assertRaises(ValueError):s.put(0,'checked',{'a':2})
            self.assertEqual({'a':1},s.get(0,'checked'))
            with self.assertRaises(ValueError):ExecutionStore(p,run_id='other',identity_hash='i')
            self.assertEqual(before,p.read_bytes())


class IndependentFeedbackTests(unittest.TestCase):
    def _outcomes(self):
        e=env(user='sim-A');values={k:v[2] for k,v in PARAMETERS.items()};rows=[]
        for i in range(15):
            c=controller(e.observation(),values);out=e.step(c['final_accel_mps2']);rows.append({'outcome':out,'risk':c['risk']})
        return rows

    def test_P1_uses_executed_metrics_and_P2_queries_public_coordinate_only(self):
        rows=self._outcomes();ev=ControlledEvaluator(TARGETS,program='P1');score=ev.score('sim-A',rows,required_frames=15)
        self.assertEqual('observed',score['status']);self.assertGreater(score['value'],0)
        public={'values':{k:v[2] for k,v in PARAMETERS.items()}}
        event=ev.feedback(user_id='sim-A',decision_id='d0',source_snapshot=public,window_score=score,observed_at_s=3.,query_index=0)
        self.assertEqual('behavior_comparison',event['kind']);self.assertEqual(3.2,event['arrived_at_time_s'])
        p2=ControlledEvaluator(TARGETS,program='P2').feedback(user_id='sim-A',decision_id='d0',source_snapshot=public,window_score=score,observed_at_s=3.,query_index=0)
        self.assertEqual('comfort_jerk_mps3',p2['dimension']);self.assertEqual(-1,p2['direction'])
        self.assertNotIn('2.731927',json.dumps(event));self.assertNotIn('23.48129',json.dumps(p2))
        retain('w6_independent_feedback.json',{'score':score,'P1':event,'P2':p2})

    def test_missing_window_is_censored_and_missing_observation_is_unknown_not_zero(self):
        ev=ControlledEvaluator(TARGETS);rows=self._outcomes()
        self.assertEqual('censored',ev.score('sim-A',rows[:-1],required_frames=15)['status'])
        rows[4]['risk']['validity']='unknown';value=ev.score('sim-A',rows,required_frames=15)
        self.assertEqual('unknown',value['status']);self.assertIsNone(value['value'])

    def test_hidden_target_change_does_not_change_fixed_visible_control_inputs(self):
        # Evaluation objects receive hidden values; model/committer ports do not.
        rows=self._outcomes();a=ControlledEvaluator(TARGETS);other={**TARGETS,'sim-A':dict(following_margin_s=1.1,comfort_jerk_mps3=2.9,progress_speed_mps=10.)};b=ControlledEvaluator(other)
        self.assertNotEqual(a.score('sim-A',rows,required_frames=15)['value'],b.score('sim-A',rows,required_frames=15)['value'])
        self.assertEqual(rows,self._outcomes())


class FullExecutionIntegrationTests(unittest.TestCase):
    def test_actual_service_control_env_feedback_and_private_target_isolation(self):
        with TemporaryDirectory() as tmp:
            config=execution_config(max_frames=300,feedback_program='P2')
            runner=ExecutionRunner(tmp,config,TARGETS)
            try:
                result=runner.run();rows=list(runner.store.rows('outcome'));version=runner.session.committer.store.load('sim-A').version
                self.assertTrue(result['technical_complete']);self.assertEqual(300,len(rows));self.assertGreater(version,0)
                self.assertTrue(result['evaluation_valid']);self.assertFalse(result['claim_supported']);self.assertEqual('ENGINEERING_ONLY',result['formal_result_eligibility'])
                self.assertEqual(2,len(result['declared_preference_windows']))
                self.assertTrue(all(row['execution']['outcome']['executed_accel_mps2']==row['execution']['decision_result']['final_accel_mps2'] for _,row in rows))
                self.assertEqual(60,sum(row['execution']['is_decision_tick'] for _,row in rows))
                self.assertNotEqual(rows[0][1]['execution']['outcome']['before'],rows[-1][1]['execution']['outcome']['after'])
                receipts=list(runner.evaluations.receipt_rows());self.assertEqual(58,len(receipts))
                requests=[json.loads(line) for line in (Path(tmp)/'provider_calls.jsonl').read_text().splitlines()]
                bodies=json.dumps([r['request'] for r in requests])
                for canary in ('2.731927','.913512','23.48129','1.618033','2.131415','17.314159'):self.assertNotIn(canary,bodies)
                self.assertIn('[Control Output Contract]',bodies);self.assertIn('preference_reasoning_v1',bodies)
                self.assertGreater(result['cost']['attempts'],60)
                self.assertEqual(0,result['cost']['unresolved_requests']);self.assertLessEqual(result['fast_cache']['entries']+result['slow_cache']['entries'],256)
                state=runner.session.committer.store
                audit=[r['action'] for r in state.records('audits','sim-A')]
                self.assertLess(audit.index('score_recorded'),audit.index('feedback_pending'))
                self.assertEqual(0,state.load('sim-B').version)
                retain('w6_full_actual_chain.json',{'summary':result,'first_execution':rows[0][1],'last_execution':rows[-1][1],
                    'first_score_receipt':receipts[0],'profile':state.load('sim-A').to_dict(),'requests':requests[:6]})
            finally:
                runner.close();retain_tree(tmp,'full_actual_chain')

    def test_completed_resume_adds_no_provider_calls_or_user_updates(self):
        with TemporaryDirectory() as tmp:
            config=execution_config(max_frames=100,feedback_program='P2')
            r=ExecutionRunner(tmp,config,TARGETS)
            try:a=r.run();profile=r.session.committer.store.load('sim-A').to_dict()
            finally:r.close()
            calls=(Path(tmp)/'provider_calls.jsonl').read_bytes();trace=(Path(tmp)/'trajectory.jsonl.gz').read_bytes()
            r=ExecutionRunner(tmp,config,TARGETS,resume=True)
            try:
                b=r.run();self.assertEqual(profile,r.session.committer.store.load('sim-A').to_dict())
                self.assertEqual(a['cost'],b['cost']);self.assertEqual(0,b['source_frames_this_invocation'])
            finally:r.close()
            self.assertEqual(calls,(Path(tmp)/'provider_calls.jsonl').read_bytes());self.assertEqual(trace,(Path(tmp)/'trajectory.jsonl.gz').read_bytes())

    def test_partial_run_and_budget_stop_do_not_become_primary_or_complete(self):
        with TemporaryDirectory() as tmp:
            config=execution_config(max_frames=100,run_limits=dict(max_attempts=1,max_tokens=1000000,stop_on_unresolved=True))
            r=ExecutionRunner(tmp,config,TARGETS)
            try:
                out=r.run();self.assertEqual('budget_stop',out['status']);self.assertFalse(out['technical_complete'])
                self.assertEqual(1,out['cost']['attempts']);self.assertEqual(0,out['source_frames']);self.assertFalse(out['claim_supported'])
                retain('w6_budget_stop.json',out)
            finally:r.close()
            with self.assertRaises(ValueError):ExecutionRunner(tmp,{**config,'max_frames':101},TARGETS,resume=True)

    def test_frozen_evaluation_executes_without_profile_or_memory_writes(self):
        with TemporaryDirectory() as tmp:
            config=execution_config(max_frames=100,feedback_program='P2',protocol='frozen_evaluation')
            r=ExecutionRunner(tmp,config,TARGETS)
            before=r.session.committer.store.path.read_bytes()
            try:
                out=r.run();self.assertTrue(out['technical_complete']);self.assertEqual(before,r.session.committer.store.path.read_bytes())
                self.assertEqual([],r.session.committer.store.records('feedback','sim-A'))
                self.assertEqual(18,len(list(r.evaluations.receipt_rows())))
            finally:r.close()

    def test_config_rejects_implicit_paid_calls_hidden_targets_and_oversized_scope(self):
        for value in ({'inference_mode':'paid'},{'hidden_targets':TARGETS},{'max_frames':10001},{'run_limits':{'max_attempts':0,'max_tokens':0,'stop_on_unresolved':True}}):
            with self.assertRaises((ValueError,PermissionError)):execution_config(**value)


class RealExecutionCrashTests(unittest.TestCase):
    def _child(self,root,spec,mode='create'):
        cmd=[sys.executable,str(ROOT/'tests/w6_execution_fault_worker.py'),str(root),json.dumps(spec),mode]
        return subprocess.run(cmd,capture_output=True,text=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':str(ROOT/'src')},timeout=60)

    def test_actual_process_death_replays_known_results_and_preserves_unknown(self):
        stages=[('before_retrieval',None,False),('prepared','reactive',False),('response_recorded','retrieval',False),
            ('response_recorded','reactive',False),('parsed','reactive',False),('checked',None,False),('after_env_step',None,False),
            ('outcome',None,False),('after_score_receipt',None,False),('after_commit',None,False),
            ('response_recorded','planning',True),('response_recorded','preference',True),
            ('dispatch_started','reactive',False),('provider_returned','reactive',False)]
        results=[]
        with TemporaryDirectory() as tmp:
            root=Path(tmp);baseline=root/'continuous';normal=self._child(baseline,{'phase':'unused'})
            self.assertEqual(0,normal.returncode,normal.stderr)
            expected=semantic_trajectory(trajectory(baseline))
            with sqlite3.connect(baseline/'preferences.sqlite') as db:expected_profiles=list(db.execute('SELECT user_id,version,body FROM profiles ORDER BY user_id'))
            for stage,context,worker in stages:
                with self.subTest(stage=stage,context=context,worker=worker):
                    name=stage+'_'+str(context)+'_'+str(worker);path=root/name;spec={'phase':stage,'context':context,'worker':worker,'name':name}
                    first=self._child(path,spec)
                    # A worker crash stops the parent conservatively; its raw
                    # recorded response remains available for explicit resume.
                    self.assertEqual(2 if worker else 84,first.returncode,first.stderr)
                    unknown=stage in ('dispatch_started','provider_returned')
                    calls_before=[json.loads(s) for s in (path/'provider_calls.jsonl').read_text().splitlines()] if (path/'provider_calls.jsonl').exists() else []
                    retain_tree(path,'crashes/'+name+'/before_resume')
                    second=self._child(path,spec,'resume')
                    retain_tree(path,'crashes/'+name+'/after_resume')
                    self.assertEqual(2 if unknown else 0,second.returncode,second.stderr)
                    out=json.loads((path/'summary.json').read_text())
                    if unknown:
                        self.assertEqual('unresolved_request_stop',out['status']);self.assertGreater(out['cost']['reserved_tokens'],0)
                        calls_after=[json.loads(s) for s in (path/'provider_calls.jsonl').read_text().splitlines()]
                        self.assertEqual(calls_before,calls_after)
                    else:
                        actual=semantic_trajectory(trajectory(path))
                        self.assertEqual(expected,actual)
                        with sqlite3.connect(path/'preferences.sqlite') as db:self.assertEqual(expected_profiles,list(db.execute('SELECT user_id,version,body FROM profiles ORDER BY user_id')))
                        self.assertEqual(len([r for r in (baseline/'provider_calls.jsonl').read_text().splitlines()]),len((path/'provider_calls.jsonl').read_text().splitlines()))
                    results.append({'stage':stage,'context':context,'worker_fault':worker,'first_exit':first.returncode,'resume_exit':second.returncode,'summary':out})
        retain('w6_process_crash_matrix.json',results)


class AdditionalExecutionBoundaries(unittest.TestCase):
    def test_shared_global_attempt_limit_is_atomic_across_two_processes(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);limits=dict(max_attempts=1,max_tokens=1000,stop_on_unresolved=True)
            ledger=RequestLedger(root/'requests.sqlite',run_id='owned',identity_hash='same',run_limits=limits);ledger.close()
            code='''import sys,json,time
from pathlib import Path
from responsivegpt.infrastructure.request_ledger import RequestLedger
root=Path(sys.argv[1]);index=sys.argv[2]
l=RequestLedger(root/'requests.sqlite',run_id='owned',identity_hash='same')
(root/('ready'+index)).write_text('ready')
while not (root/'start').exists():time.sleep(.01)
try:
 r=l.prepare(logical_key=index,context='reactive' if index=='0' else 'planning',phase='engineer',identity={'m':1},request={},reservation=10,model='fixture')
 l.dispatch(r['attempt_id'])
 with (root/'actual_dispatches.jsonl').open('a') as f:f.write(json.dumps({'attempt_id':r['attempt_id'],'worker':index})+'\\n')
 l.record_response(r['attempt_id'],{'done':True},usage={'prompt_tokens':1,'completion_tokens':0,'total_tokens':1})
 outcome='sent'
except Exception as e:outcome=type(e).__name__
(root/('result'+index+'.json')).write_text(json.dumps({'result':outcome,'summary':l.summary()}));l.close()
'''
            children=[subprocess.Popen([sys.executable,'-c',code,str(root),str(i)],env={**os.environ,'PYTHONPATH':str(ROOT/'src'),'PYTHONDONTWRITEBYTECODE':'1'}) for i in range(2)]
            import time
            until=time.monotonic()+20
            while not all((root/('ready'+str(i))).exists() for i in range(2)):
                self.assertLess(time.monotonic(),until);time.sleep(.01)
            (root/'start').write_text('go')
            for child in children:self.assertEqual(0,child.wait(20))
            self.assertEqual(1,len((root/'actual_dispatches.jsonl').read_text().splitlines()))
            values=[json.loads((root/('result'+str(i)+'.json')).read_text()) for i in range(2)]
            self.assertEqual(1,sum(v['result']=='sent' for v in values))
            retain('w6_atomic_shared_budget.json',values)

    def test_actual_full_pipeline_missing_usage_keeps_reservation_and_stops_at_budget(self):
        from types import SimpleNamespace
        from responsivegpt.domain.preference_state import canonical
        with TemporaryDirectory() as tmp:
            config=execution_config(max_frames=50,run_limits=dict(max_attempts=8,max_tokens=1000000,stop_on_unresolved=True))
            runner=ExecutionRunner(tmp,config,TARGETS)
            model=runner.session.reactive.llm
            def provider(**kwargs):
                expected=json.loads(kwargs['messages'][-1]['content'].rsplit('\n',1)[1]);answer={**expected,'longitudinal_bias_mps2':0.}
                from responsivegpt.infrastructure.contract_transport import ContractTransport
                ContractTransport(tmp)._record('chat',kwargs,{'model':'contract-local-v1','usage':None,'choices':[{'message':{'content':canonical(answer)}}]})
                return SimpleNamespace(model='contract-local-v1',usage=None,choices=[SimpleNamespace(message=SimpleNamespace(content=canonical(answer)))])
            model.client.chat.completions.create=provider
            try:
                result=runner.run();self.assertEqual('budget_stop',result['status']);self.assertEqual(1,result['cost']['unknown_requests'])
                self.assertGreater(result['cost']['reserved_tokens'],0);self.assertEqual(8,result['cost']['attempts'])
                self.assertFalse(result['technical_complete']);self.assertEqual(1,result['source_frames'])
                retain('w6_actual_missing_usage.json',{'summary':result,'rows':runner.ledger.rows()})
            finally:runner.close()


class ActualMethodConstraintParityTests(unittest.TestCase):
    def test_full_and_transparent_real_services_share_the_same_actual_execution_projection(self):
        outputs=[]
        for rule in ('risk_conditioned','transparent'):
            with TemporaryDirectory() as tmp:
                values={k:v[2] for k,v in PARAMETERS.items()};values.update(following_margin_s=1.,progress_speed_mps=30.)
                cfg=execution_config(max_frames=1,update_rule=rule,protocol='frozen_evaluation',fixture_bias=1.,
                    initial=dict(INITIAL,ego_speed_mps=20.,lead_speed_mps=0.,gap_m=1.),initial_preferences={'sim-A':values})
                run=ExecutionRunner(tmp,cfg,TARGETS)
                try:
                    result=run.run();row=run.store.get(0,'outcome')['execution']
                    self.assertEqual('best_effort_infeasible',row['decision_result']['execution_status'])
                    self.assertGreater(row['decision_result']['candidate_accel_mps2'],0)
                    self.assertEqual(-1.6,row['outcome']['executed_accel_mps2']);self.assertFalse(row['normal_success'])
                    self.assertTrue((Path(tmp)/'provider_calls.jsonl').exists());outputs.append(row)
                finally:run.close()
        self.assertEqual(semantic_trajectory([{'execution':outputs[0]}]),semantic_trajectory([{'execution':outputs[1]}]))
        retain('w6_actual_method_constraint_parity.json',outputs)


class JournalAndCoverageIntegrityTests(unittest.TestCase):
    def test_actual_outcome_matches_frozen_schema_with_real_execution_wall_clocks(self):
        import jsonschema
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);s=w.snapshot('A',now_s=0,context_group_id='g');e=env();service=ExecutionService()
            checked=service.check(e.observation(),s,decision_id='d0',raw_proposal=proposal(s),episode_id='e0')
            begin=time.time();result=service.execute(e,checked);end=time.time();view=result['contract_outcome']
            schema=json.loads((ROOT/'docs/plans/20261028_execution/contracts/20261107_w0_v1/schemas.json').read_text())
            jsonschema.validate(view,{**schema,'$ref':'#/$defs/ExecutionOutcome'})
            self.assertLessEqual(begin,view['before']['clock']['wall_arrival_s'])
            self.assertLessEqual(view['before']['clock']['wall_arrival_s'],view['after']['clock']['wall_arrival_s'])
            self.assertLessEqual(view['after']['clock']['wall_arrival_s'],end)
            self.assertEqual(0,view['before']['clock']['source_frame']);self.assertEqual(1,view['after']['clock']['source_frame'])
            self.assertEqual(round(result['outcome']['actual_accel_mps2'],12),view['actual_accel_mps2'])
            self.assertEqual(result['decision_result']['snapshot_hash'],view['snapshot_hash'])

    def test_large_journal_payload_is_lossless_compressed_and_hash_checked(self):
        with TemporaryDirectory() as tmp:
            store=ExecutionStore(Path(tmp)/'execution.sqlite',run_id='compressed',identity_hash='identity',create=True)
            body={'payload':{'source':'actual raw evidence 中文 '*4000},'session_runtime':{'schema_version':'session_runtime_v1'}}
            store.put(0,'after_reactive',body)
            with sqlite3.connect(store.path) as db:
                raw,digest=db.execute('SELECT body,body_hash FROM phases').fetchone()
                self.assertIsInstance(raw,bytes)
                self.assertLess(len(raw),len(json.dumps(body).encode())//10)
                self.assertEqual(content_hash(body),digest)
            self.assertEqual(body,store.get(0,'after_reactive'))
            self.assertEqual(body['session_runtime'],store.session_runtime(0))
            self.assertEqual([(0,body)],list(store.rows('after_reactive')))
            with sqlite3.connect(store.path) as db:db.execute("UPDATE phases SET body_hash='tampered'")
            with self.assertRaisesRegex(ValueError,'Corrupt'):store.get(0,'after_reactive')

    def test_rag_tracks_only_actual_query_and_memoized_KB_origins_without_full_ledger_scan(self):
        with TemporaryDirectory() as tmp:
            run=ExecutionRunner(Path(tmp)/'run',execution_config(max_frames=20),TARGETS)
            try:
                with patch.object(run.ledger,'rows',side_effect=AssertionError('RAG must not scan complete raw request history')):
                    result=run.run()
                self.assertTrue(result['technical_complete'])
                by_id={r['attempt_id']:r for r in run.ledger.rows()}
                query_sources=[]
                doc_prompts={f'{d.title}\n{d.text}' for d in run.session.rag.retriever.kb.docs}
                for path in (Path(tmp)/'run/private_cache/fast/rag').glob('*.json'):
                    entry=json.loads(path.read_text());sources=entry['metadata']['request_sources']
                    query=entry['value']['rag_query']['query_text'][:12000]
                    prompts=[json.loads(by_id[s['attempt_id']]['request'])['prompt'] for s in sources]
                    self.assertEqual(1,prompts.count(query))
                    self.assertTrue(set(prompts)-{query}<=doc_prompts)
                    self.assertLessEqual(len(sources),1+len(doc_prompts))
                    query_sources.append(next(s['attempt_id'] for s in sources if json.loads(by_id[s['attempt_id']]['request'])['prompt']==query))
                self.assertEqual(4,len(set(query_sources)))
                telemetry=run.ledger.usage_rows()
                self.assertTrue(all('response' not in r for r in telemetry))
                self.assertTrue(any(r.get('reported_model')=='contract-local-v1' for r in telemetry))
            finally:run.close()

    def test_runtime_body_hash_is_checked_before_recovery(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'execution.sqlite';s=ExecutionStore(p,run_id='r',identity_hash='i',create=True)
            s.put(0,'before_retrieval',{'payload':{},'session_runtime':{'schema_version':'session_runtime_v1'}})
            with sqlite3.connect(p) as db:db.execute('UPDATE phases SET body=?',(json.dumps({'session_runtime':{'schema_version':'tampered'}}),))
            with self.assertRaises(ValueError):s.session_runtime(0)

    def test_same_logical_key_with_changed_request_or_context_never_reuses_response(self):
        with TemporaryDirectory() as tmp:
            l=RequestLedger(Path(tmp)/'requests.sqlite',run_id='r',identity_hash='i')
            args=dict(logical_key='same',context='reactive',phase='fast',identity={'model':1},request={'prompt':'original'},reservation=10,model='fixture')
            row=l.prepare(**args);l.dispatch(row['attempt_id']);l.record_response(row['attempt_id'],{'ok':True},usage={'prompt_tokens':1,'completion_tokens':0,'total_tokens':1})
            with self.assertRaises(ValueError):l.prepare(**{**args,'request':{'prompt':'changed'}})
            with self.assertRaises(ValueError):l.prepare(**{**args,'context':'planning'})
            self.assertEqual(1,len(l.rows()));l.close()

    def test_censored_coverage_excludes_unknown_and_foreign_observations(self):
        rows=IndependentFeedbackTests()._outcomes();rows[0]['risk']['validity']='unknown';rows.pop()
        e=ControlledEvaluator(TARGETS);result=e.score('sim-A',rows,required_frames=15)
        self.assertEqual('censored',result['status']);self.assertIsNone(result['value']);self.assertEqual(13,result['valid_count'])
        foreign=e.score('sim-B',rows,required_frames=15);self.assertEqual(0,foreign['valid_count'])
