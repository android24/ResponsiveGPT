import json
import math
import multiprocessing as mp
import os
from pathlib import Path
import random
import time
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from responsivegpt.application.longitudinal_risk import (
    LongitudinalObservation, integrate, risk_context, controller, local_contrasts, context_group_id)
from responsivegpt.application.preference_reasoning import build_task, validate_output, commit_output, PreferenceReasoner, VERSION
from responsivegpt.application.slow_tasks import SlowTaskStore, execute_slow_task
from responsivegpt.application.feedback_memory import FeedbackMemory, validate_memory_view
from responsivegpt.application.effective_snapshot import EffectiveSnapshot
from responsivegpt.domain.preference_state import PARAMETERS, content_hash
from responsivegpt.infrastructure.profile_loader import materialize_profile_for_scene
from responsivegpt.infrastructure.llm_jiekou import LLMBudgetExceeded
from tests.preference_fixture import create, target, event, apply, scene, retain
from tests.test_remediation_snapshot_integration import pipeline
from tests.response_fixtures import planning_fixture


def observation(user='A', frame=0, **changes):
    value=dict(user_id=user,source_frame=frame,source_time_s=frame/5,gap_m=42.,
               ego_speed_mps=20.,lead_speed_mps=20.,previous_accel_mps2=0.)
    return {**value,**changes}


def permitted(task, action=None):
    proposal=dict(task['permitted_proposal'])
    if action in ('hold','uncertain'):
        proposal.update(update_decision=action,delta=0.,expires_at_time_s=None)
    return dict(schema_version=VERSION,task_id=task['task_id'],input_sha256=content_hash(task),
                conclusions=json.loads(json.dumps(task['required_conclusions'])),proposal=proposal)


def pending_task(w, *, now=3.2, kind='explicit_preference', scope='persistent', expiry=None, task_id='p1'):
    target(w)
    e=event(kind=kind,scope=scope,expiry=expiry)
    w.ingest('A',e,now_s=now)
    snap=w.snapshot('A',now_s=now,context_group_id='g')
    return snap,build_task(w,snap,task_id=task_id,feedback_ids=['f0'])


def inbox(tmp,store):
    return SlowTaskStore(Path(tmp)/'slow.sqlite',run_id=store.run_id,
                         method_identity={'protocol':'controlled-w5-fixture','source':'test'},create=True)


def enqueue_pref(box,snap,task):
    box.observe(snap)
    return box.enqueue(task_id=task['task_id'],kind='preference',snapshot=snap,payload=task,cache_context=snap.cache_context())


def blocking_worker(path,run_id,started,release):
    import socket
    socket.socket.connect=lambda *a,**k: (_ for _ in ()).throw(AssertionError('network forbidden'))
    box=SlowTaskStore(path,run_id=run_id,method_identity={'protocol':'controlled-w5-fixture','source':'test'})
    from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel
    from responsivegpt.infrastructure.request_ledger import RequestLedger
    ledger=RequestLedger(Path(path).parent/'slow_requests.sqlite',run_id=run_id,identity_hash='controlled-w5-fixture')
    model=JiekouChatModel(api_key='synthetic-only',base_url='https://fixture.invalid',max_retries=0,
                         request_ledger=ledger,cache_enabled=False)
    def provider(**kwargs):
        started.set()
        if not release.wait(30):
            raise TimeoutError('test release never arrived')
        task=json.loads(kwargs['messages'][-1]['content'])['task']
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=6,completion_tokens=4,total_tokens=10),
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(permitted(task))))])
    model.client=SimpleNamespace(base_url='https://fixture.invalid',chat=SimpleNamespace(completions=SimpleNamespace(create=provider)))
    reasoner=PreferenceReasoner(model)
    box.execute('p1',lambda body:execute_slow_task(body,planning=None,reasoner=reasoner))
    ledger.close()


def crash_worker(state_path,slow_path,run_id,task_id,stage):
    from responsivegpt.infrastructure.state_store import StateStore
    from responsivegpt.application.preference_committer import PreferenceCommitter
    box=SlowTaskStore(slow_path,run_id=run_id,method_identity={'protocol':'controlled-w5-fixture','source':'test'})
    def fault(at):
        if at==stage:os._exit(83)
    if stage=='after_business_commit':
        w=PreferenceCommitter(StateStore(state_path,run_id=run_id))
        box.collect(task_id,w,fault=fault)
    else:
        box.execute(task_id,lambda body:permitted(body['payload']),fault=fault)


class NumericRiskTests(unittest.TestCase):
    def test_stopping_integral_and_actual_jerk(self):
        self.assertEqual((.00015625000000000003,0.),integrate(.05,-8))
        result=risk_context(observation(ego_speed_mps=.05,lead_speed_mps=0,previous_accel_mps2=-6),user_id='A',source_frame=0,now_s=0)
        self.assertEqual('known_infeasible',result['feasibility'])
        self.assertEqual('high',result['risk_level'])

    def test_missing_nonfinite_bool_foreign_future_and_stale_remain_unknown(self):
        cases=[None,{},observation(gap_m=float('nan')),observation(ego_speed_mps=True),
               observation(user='B'),observation(frame=1),observation(source_time_s=.1),observation(source_time_s=-1),
               observation(hidden_target=3)]
        for value in cases:
            result=risk_context(value,user_id='A',source_frame=0,now_s=0)
            self.assertEqual('unknown',result['feasibility']);self.assertIsNone(result['shortfall'])
        self.assertEqual('unknown',risk_context(observation(),user_id='A',source_frame=0,now_s=.2001)['risk_level'])

    def test_close_fast_case_is_not_declared_safe(self):
        r=risk_context(observation(gap_m=1,ego_speed_mps=20,lead_speed_mps=0),user_id='A',source_frame=0,now_s=0)
        self.assertEqual('known_infeasible',r['feasibility']);self.assertGreater(r['shortfall'],.9)
        c=controller(observation(gap_m=1,lead_speed_mps=0),{k:v[2] for k,v in PARAMETERS.items()})
        self.assertEqual(-1.6,c['final_accel_mps2']);self.assertEqual('best_effort_infeasible',c['execution_status'])

    def test_interval_endpoints_against_independent_time_to_stop_reference(self):
        rng=random.Random(20261107);rows=[]
        def reference(o,a):
            def travel(v,a):
                t=min(.2,v/-a) if a<0 else .2
                return v*t+.5*a*t*t,max(0,v+a*.2)
            de,ve=travel(o['ego_speed_mps'],a);dl,vl=travel(o['lead_speed_mps'],-8)
            gap=o['gap_m']+dl-de;actual=(ve-o['ego_speed_mps'])/.2
            return (a>=-8-1e-10 and a<=2+1e-10 and abs(a-o['previous_accel_mps2'])<=1.6+1e-10
                and abs(actual-o['previous_accel_mps2'])<=1.6+1e-10 and 0<=ve<=30+1e-10
                and gap>=2-1.00001e-6 and gap>=2+.8*ve-1.00001e-6
                and gap>=2+max(0,(ve*ve-vl*vl)/16)-1.00001e-6)
        for _ in range(500):
            o=observation(gap_m=rng.uniform(-2,150),ego_speed_mps=rng.uniform(0,30),lead_speed_mps=rng.uniform(0,30),previous_accel_mps2=rng.uniform(-8,2))
            r=risk_context(o,user_id='A',source_frame=0,now_s=0);iv=r['feasible_accel_interval']
            if iv:
                self.assertTrue(reference(o,iv[0]));self.assertTrue(reference(o,iv[1]));self.assertTrue(reference(o,sum(iv)/2))
                self.assertFalse(reference(o,iv[1]+1e-4))
            else:
                self.assertFalse(reference(o,max(-8,o['previous_accel_mps2']-1.6)))
            rows.append({'observation':o,'risk':r})
        retain('w5_numeric_reference.json',rows)

    def test_all_three_coordinates_affect_check_only_controls_with_choice(self):
        values={k:v[2] for k,v in PARAMETERS.items()}
        cases=[('following_margin_s',observation()),('comfort_jerk_mps3',observation(gap_m=100,ego_speed_mps=15)),
               ('progress_speed_mps',observation(gap_m=100))]
        results=[]
        for dimension,o in cases:
            contrast=local_contrasts(o,values)
            self.assertGreaterEqual(contrast[dimension],.01);results.append(contrast)
        retain('w5_controller_coordinates.json',results)

    def test_group_identity_excludes_ineffective_aliases(self):
        initial={k:v for k,v in observation().items() if k not in ('user_id','source_frame','source_time_s')}
        a=context_group_id('constant',initial)
        self.assertEqual(a,context_group_id('constant',dict(reversed(list(initial.items())))))
        self.assertNotEqual(a,context_group_id('pulse',initial))
        with self.assertRaises(ValueError):context_group_id('constant',dict(initial,seed=12))

    def test_legacy_absolute_overlay_cannot_hide_saved_learning(self):
        p={'global':{'risk_sensitivity':.55},'scenario_bias':{'highD':{'risk_sensitivity':.2,'new_default':3}},
           'scene_preferences':{'highD':{'FOLLOWING':{'global':{'risk_sensitivity':.1}}}}}
        result=materialize_profile_for_scene(p,scene())
        self.assertEqual(.55,result['global']['risk_sensitivity']);self.assertEqual(3,result['global']['new_default'])
        self.assertEqual(.55,p['global']['risk_sensitivity'])


class ReasoningTests(unittest.TestCase):
    def test_direct_generic_and_structured_use_same_info_output_and_validator(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);snap,task=pending_task(w)
            calls=[]
            class Model:
                def complete_json(self,system,user):
                    calls.append({'system':system,'user':user});return permitted(json.loads(user)['task'])
            for mode in ('direct','generic','structured'):
                out=PreferenceReasoner(Model(),mode=mode).run(task,cache_context=snap.cache_context())
                self.assertEqual(task['permitted_proposal'],validate_output(task,out))
            self.assertEqual(1,len({c['user'] for c in calls}));self.assertEqual(3,len({c['system'] for c in calls}))
            self.assertNotIn('raw_text',calls[0]['user']);self.assertNotIn('hidden_target',calls[0]['user'])
            self.assertEqual(0,store.load('A').version)
            retain('w5_modes.json',{'task':task,'calls':calls})

    def test_invented_evidence_scope_conflict_constraint_delta_and_types_rejected(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);snap,task=pending_task(w)
            changes=[lambda r:r.update(task_id='foreign'),lambda r:r.update(input_sha256='0'*64),
                lambda r:r['conclusions'].update(scope='environment'),lambda r:r['conclusions']['conflict'].update(direction_sum=-1),
                lambda r:r['conclusions']['constraints'][0].update(selectability='informative'),
                lambda r:r['proposal'].update(feedback_ids=['invented']),lambda r:r['proposal'].update(delta=.2),
                lambda r:r['proposal'].update(delta=True),lambda r:r['proposal'].update(source_profile_version=True),
                lambda r:r['proposal'].update(delta=float('nan')),lambda r:r['proposal'].update(user_id='B'),
                lambda r:r['proposal'].update(hidden_target=2)]
            for mutate in changes:
                r=permitted(task);mutate(r)
                with self.assertRaises((ValueError,TypeError)):commit_output(w,task,r,now_s=3.2)
            for raw in ({},None,[],{'schema_version':VERSION}):
                with self.assertRaises(ValueError):validate_output(task,raw)
            self.assertEqual(0,store.load('A').version)

    def test_hold_uncertain_and_no_evidence_are_real_no_consumption_outcomes(self):
        for action in ('hold','uncertain'):
            with TemporaryDirectory() as tmp:
                store,w=create(tmp);snap,task=pending_task(w)
                result=commit_output(w,task,permitted(task,action),now_s=3.2)
                self.assertEqual('held',result['status']);self.assertEqual('pending',store.feedback('A','f0')['status'])
                self.assertEqual(0,store.load('A').version)
                retain('w5_'+action+'.json',{'task':task,'output':permitted(task,action),'result':result})
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);snap=w.snapshot('A',now_s=0,context_group_id='g')
            task=build_task(w,snap,task_id='empty',feedback_ids=[])
            self.assertEqual('held',commit_output(w,task,permitted(task),now_s=0)['status'])
            forged=permitted(task);forged['proposal'].update(update_decision='propose_persistent_update',delta=.1)
            with self.assertRaises(ValueError):commit_output(w,task,forged,now_s=0)

    def test_temporary_and_persistent_revalidate_then_commit_exactly_once(self):
        for scope in ('temporary','persistent'):
            with TemporaryDirectory() as tmp:
                store,w=create(tmp);snap,task=pending_task(w,scope=scope,expiry=5 if scope=='temporary' else None)
                out=permitted(task);a=commit_output(w,task,out,now_s=3.2);b=commit_output(w,task,out,now_s=3.4)
                self.assertIn(a['status'],('committed','no_change'));self.assertTrue(b['replayed'])
                self.assertEqual(0 if scope=='temporary' else 1,store.load('A').version)
                self.assertAlmostEqual(2.1,w.snapshot('A',now_s=4,context_group_id='g').values['following_margin_s'])
                if scope=='temporary':self.assertEqual(2.,w.snapshot('A',now_s=5,context_group_id='g').values['following_margin_s'])
                retain('w5_commit_'+scope+'.json',{'task':task,'response':out,'result':a,'replay':b})

    def test_conflicting_behavior_batch_uses_original_observation_and_holds(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp)
            for frame,sign in ((0,1),(5,-1)):
                snap=w.snapshot('A',now_s=frame/5,context_group_id='group'+str(frame))
                w.record_decision(snap,decision_id='d'+str(frame),window_end_time_s=frame/5+3,
                    longitudinal_observation=observation(frame=frame))
                w.ingest('A',event('f'+str(frame),target_id='d'+str(frame),kind='behavior_comparison',direction=sign,observed=4,arrived=4.2),now_s=4.2)
            snap=w.snapshot('A',now_s=4.2,context_group_id='arrival-different')
            task=build_task(w,snap,task_id='conflict',feedback_ids=['f0','f5'])
            self.assertEqual('uncertain_consensus',task['required_conclusions']['eligibility'])
            self.assertEqual('uncertain',task['permitted_proposal']['update_decision'])
            self.assertEqual(0,task['evidence'][0]['original_observation']['source_time_s'])
            self.assertEqual('held',commit_output(w,task,permitted(task),now_s=4.2)['status'])
            retain('w5_conflict.json',{'task':task,'result':store.load('A').to_dict()})

    def test_original_controller_contrast_holds_forced_behavior_but_allows_explicit(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp)
            snap=w.snapshot('A',now_s=0,context_group_id='g')
            w.record_decision(snap,decision_id='forced',window_end_time_s=3,
                longitudinal_observation=observation(gap_m=1,lead_speed_mps=0))
            e=event(target_id='forced',kind='behavior_comparison')
            self.assertEqual('held_uninformative',w.ingest('A',e,now_s=3.2)['reason'])
            explicit=event('explicit',target_id='forced')
            self.assertEqual('pending',w.ingest('A',explicit,now_s=3.2)['status'])
            snap=w.snapshot('A',now_s=3.2,context_group_id='g')
            t=build_task(w,snap,task_id='explicit',feedback_ids=['explicit'])
            self.assertEqual('committed',commit_output(w,t,permitted(t),now_s=3.2)['status'])


class PrivateMemoryTests(unittest.TestCase):
    def test_owner_future_expiry_version_and_repeat_reads_have_no_learning(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w);apply(w,event(scope='temporary',expiry=5))
            memory=FeedbackMemory(store)
            a=w.snapshot('A',now_s=4,context_group_id='g');b=w.snapshot('B',now_s=4,context_group_id='g')
            before=store.path.read_bytes()
            views=[memory.query(a) for _ in range(10)]
            self.assertEqual(1,len(views[0]['items']));self.assertEqual([],memory.query(b)['items'])
            self.assertEqual([],memory.query(w.snapshot('A',now_s=3,context_group_id='g'))['items'])
            self.assertEqual([],memory.query(w.snapshot('A',now_s=5,context_group_id='g'))['items'])
            with self.assertRaises(ValueError):validate_memory_view(views[0],b)
            forged=json.loads(json.dumps(views[0]));forged['items'][0]['arrived_at_time_s']=6
            with self.assertRaises(ValueError):validate_memory_view(forged,a)
            self.assertEqual(before,store.path.read_bytes());self.assertEqual(0,store.load('A').version)
            retain('w5_memory.json',{'view':views[0],'repeated_reads':len(views),'database_unchanged':True})

    def test_committed_old_version_memory_not_reused_after_new_commit(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w);apply(w,event())
            target(w,decision_id='new',now=4);apply(w,event('next',target_id='new',observed=7,arrived=7.2),now=7.2)
            view=FeedbackMemory(store).query(w.snapshot('A',now_s=8,context_group_id='g'))
            self.assertEqual(['next'],[i['feedback_id'] for i in view['items']])


class SlowLifecycleTests(unittest.TestCase):
    def test_one_active_task_owner_and_hash_identity_enforced(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);box=inbox(tmp,store);snap,t=pending_task(w)
            self.assertEqual('queued',enqueue_pref(box,snap,t)['status'])
            t2={**t,'task_id':'p2'}
            self.assertEqual('busy',enqueue_pref(box,snap,t2)['status'])
            with self.assertRaises(ValueError):SlowTaskStore(box.path,run_id='other',method_identity=box.owner['method_identity'])
            with self.assertRaises(ValueError):box.enqueue(task_id='p1',kind='preference',snapshot=snap,payload={},cache_context=snap.cache_context())

    def test_stale_owner_version_intent_and_expiry_rechecked_after_response(self):
        for change in ('user','version','intent','expiry'):
            with TemporaryDirectory() as tmp:
                store,w=create(tmp);box=inbox(tmp,store);snap,t=pending_task(w)
                enqueue_pref(box,snap,t);box.execute('p1',lambda body:permitted(body['payload']))
                if change=='version':apply(w,event('new'),proposal_id='independent')
                elif change=='intent':apply(w,event('temp',scope='temporary',expiry=5),proposal_id='independent')
                elif change=='expiry':box.observe(w.snapshot('A',now_s=5.2,context_group_id='g'))
                else:
                    raw=permitted(t);raw['proposal']['user_id']='B'
                    with box.transaction() as db:db.execute('UPDATE tasks SET response=?',(json.dumps(raw),))
                result=box.collect('p1',w)
                self.assertIn(result['status'],('stale','invalid_response'))
                self.assertEqual('pending' if change!='version' else 'held',store.feedback('A','f0')['status'])
                retain('w5_stale_'+change+'.json',{'task':t,'result':result})

    def test_parse_failure_and_timeout_do_not_make_valid_low_risk_or_redispatch(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);box=inbox(tmp,store);snap,t=pending_task(w);enqueue_pref(box,snap,t)
            worker=Mock(side_effect=TimeoutError('synthetic timeout'))
            self.assertEqual('failed',box.execute('p1',worker)['status'])
            self.assertEqual('unresolved',box.execute('p1',worker)['status']);self.assertEqual(1,worker.call_count)
            self.assertEqual('busy',enqueue_pref(box,snap,{**t,'task_id':'p2'})['status'])
            self.assertEqual(0,store.load('A').version)
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);box=inbox(tmp,store);snap,t=pending_task(w);enqueue_pref(box,snap,t)
            box.execute('p1',lambda body:{})
            self.assertEqual('invalid_response',box.collect('p1',w)['status']);self.assertEqual(0,store.load('A').version)

    def test_real_process_death_before_after_response_and_after_preference_commit(self):
        ctx=mp.get_context('spawn');records=[]
        for stage in ('after_dispatch_record','after_response_record','after_business_commit'):
            with TemporaryDirectory() as tmp:
                store,w=create(tmp);box=inbox(tmp,store);snap,t=pending_task(w);enqueue_pref(box,snap,t)
                if stage=='after_business_commit':box.execute('p1',lambda body:permitted(body['payload']))
                process=ctx.Process(target=crash_worker,args=(str(store.path),str(box.path),store.run_id,'p1',stage))
                process.start();process.join(30);self.assertFalse(process.is_alive());self.assertEqual(83,process.exitcode)
                box=SlowTaskStore(box.path,run_id=store.run_id,method_identity=box.owner['method_identity'])
                if stage=='after_dispatch_record':
                    worker=Mock();self.assertEqual('dispatched',box.execute('p1',worker)['status']);worker.assert_not_called()
                    self.assertEqual(0,store.load('A').version)
                else:
                    result=box.collect('p1',w);self.assertEqual('committed',result['status']);self.assertEqual(1,store.load('A').version)
                    self.assertEqual(1,len(store.records('proposals','A')))
                    again=box.collect('p1',w);self.assertEqual(result,again)
                records.append({'stage':stage,'exit_code':process.exitcode,'task_status':box.get('p1')['status'],'state':store.load('A').to_dict()})
        retain('w5_real_process_death.json',records)

    def test_actual_fast_service_continues_while_slow_process_is_blocked(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);box=inbox(tmp,store);snap,t=pending_task(w);enqueue_pref(box,snap,t)
            ctx=mp.get_context('spawn');started=ctx.Event();release=ctx.Event()
            process=ctx.Process(target=blocking_worker,args=(str(box.path),store.run_id,started,release));process.start()
            try:
                self.assertTrue(started.wait(20))
                session,requests,_=pipeline(tmp,w);session.slow_tasks=box
                # Worker source timestamp is 3.2, fast advances to 4 within TTL.
                out=session.decide(scene(20),user_id='A',context_group_id='g',decision_id='fast',longitudinal_observation=observation(frame=20))
                self.assertTrue(process.is_alive());self.assertEqual('dispatched',out['slow_status']['status'])
                self.assertEqual(['reactive'],[r['context'] for r in requests])
                self.assertEqual(0,store.load('A').version)
                retain('w5_fast_while_pending.json',{'result':out,'requests':requests,'slow_process_still_blocked':True})
            finally:
                release.set();process.join(30)
                if process.is_alive():process.terminate();process.join()
            self.assertEqual(0,process.exitcode)
            self.assertEqual('committed',box.collect('p1',w)['status'])


def actual_reasoner(session, *, invalid=False):
    """The real Jiekou protocol/ledger/cache path, only provider transport replaced."""
    model=session.reactive.llm
    def provider(**kwargs):
        task=json.loads(kwargs['messages'][-1]['content'])['task']
        answer={} if invalid else permitted(task)
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=6,completion_tokens=4,total_tokens=10),
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)))])
    model.client=SimpleNamespace(base_url='https://fixture.invalid',chat=SimpleNamespace(completions=SimpleNamespace(create=provider)))
    return PreferenceReasoner(model)


class ActualChainTests(unittest.TestCase):
    def test_current_risk_and_memory_enter_real_prompts_without_future_or_public_feedback_indexing(self):
        from dataclasses import replace
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);session,requests,retriever=pipeline(tmp,w)
            contaminated=replace(scene(),event_type='SECRET_FUTURE',min_ttc_raw=.000123,duration_s=7331)
            result=session.decide(contaminated,user_id='A',context_group_id='g',decision_id='d0',longitudinal_observation=observation())
            target_risk=json.dumps(result['numerical_risk'],sort_keys=True)
            self.assertIn(target_risk,requests[0]['prompt']);self.assertIn(target_risk,requests[1]['prompt'])
            self.assertTrue(all('SECRET_FUTURE' not in r['prompt'] and '7331' not in r['prompt'] for r in requests))
            self.assertNotIn('SECRET_FUTURE',retriever.retrieve_docs_for_rag.call_args.kwargs['query_text'])
            before_public=len(retriever.vector_store.items) if hasattr(retriever,'vector_store') and hasattr(retriever.vector_store,'items') else None
            session.submit_feedback('A',event('private-evidence',observed=.8,arrived=1),now_s=1,proposer=lambda p:p)
            later=session.decide(scene(10),user_id='A',context_group_id='g',decision_id='later',longitudinal_observation=observation(frame=10))
            self.assertEqual('private:private-evidence',later['private_memory']['items'][0]['memory_id'])
            self.assertIn('private:private-evidence',requests[-1]['prompt'])
            self.assertIn('private:private-evidence',requests[-2]['prompt'])
            self.assertNotIn('private-evidence',retriever.retrieve_docs_for_rag.call_args.kwargs['query_text'])
            self.assertEqual(result['snapshot']['effective_hash'],store.records('decisions','A')[0] and json.loads(store.records('decisions','A')[0]['body'])['snapshot']['effective_hash'])
            retain('w5_actual_current_inputs.json',{'initial':result,'later':later,'requests':requests,'public_vector_count_before':before_public,
                'retrieval_query':retriever.retrieve_docs_for_rag.call_args.kwargs['query_text']})

    def test_real_planner_is_executed_and_its_fresh_hint_reaches_fast_prompt(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);session,requests,_=pipeline(tmp,w);box=inbox(tmp,store);session.slow_tasks=box
            first=session.decide(scene(),user_id='A',context_group_id='g',decision_id='d0',longitudinal_observation=observation())
            active=box.active('A');self.assertEqual('queued',active['status'])
            self.assertEqual('responded',box.execute(active['task_id'],lambda b:execute_slow_task(b,planning=session.planning,reasoner=None))['status'])
            second=session.decide(scene(5),user_id='A',context_group_id='g',decision_id='d5',longitudinal_observation=observation(frame=5))
            self.assertEqual('admitted',second['planning_hint_status'])
            self.assertIn('[Planning Thread Insight]',requests[-1]['prompt'])
            self.assertEqual(1,sum(r['context']=='planning' for r in requests))
            third=session.decide(scene(10),user_id='A',context_group_id='g',decision_id='d10',longitudinal_observation=observation(frame=10))
            self.assertEqual('stale_suppressed',third['planning_hint_status'])
            self.assertNotIn('[Planning Thread Insight]',requests[-1]['prompt'])
            self.assertEqual('queued',third['planning']['diagnostics']['response_status'])
            retain('w5_actual_planning_hint.json',{'first':first,'second':second,'third':third,'requests':requests})

    def test_actual_reasoner_ledger_budget_schema_and_local_response_replay(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);session,requests,_=pipeline(tmp,w);snap,task=pending_task(w)
            reasoner=actual_reasoner(session);model=reasoner.model
            model.set_request_scope(slow_task_id='p1');model.configure_budget('preference',max_attempts=1,max_tokens=100000)
            out=reasoner.run(task,cache_context=snap.cache_context())
            ledger=model.request_ledger;self.assertEqual(1,len(ledger.rows()));self.assertEqual('preference',ledger.rows()[0]['context'])
            self.assertEqual('committed',commit_output(w,task,out,now_s=3.2)['status'])
            replay=reasoner.run(task,cache_context=snap.cache_context());self.assertEqual(out,replay);self.assertEqual(1,len(ledger.rows()))
            model.set_request_scope(slow_task_id='p2')
            changed={**task,'task_id':'p2'}
            with self.assertRaises(LLMBudgetExceeded):reasoner.run(changed,cache_context=snap.cache_context())
            self.assertEqual(1,len(ledger.rows()));self.assertEqual(0,store.load('B').version)
            retain('w5_actual_reasoner_ledger.json',{'task':task,'output':out,'attempts':ledger.rows(),'cache_stats':model.cache.stats()})

    def test_actual_reasoner_schema_failure_keeps_raw_response_cost_and_state(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);session,requests,_=pipeline(tmp,w);snap,task=pending_task(w)
            reasoner=actual_reasoner(session,invalid=True)
            with self.assertRaises(ValueError):reasoner.run(task,cache_context=snap.cache_context())
            row=reasoner.model.request_ledger.rows()[0]
            self.assertEqual('invalid_response',row['state']);self.assertIsNotNone(row['response_sha256'])
            self.assertEqual(10,json.loads(row['usage'])['total_tokens']);self.assertEqual(0,store.load('A').version)
            retain('w5_actual_reasoner_invalid.json',{'task':task,'attempt':row,'state':store.load('A').to_dict()})

    def test_risk_planner_cannot_write_preference_even_when_suggesting_tuning(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);session,requests,_=pipeline(tmp,w)
            before=store.load('A').to_dict()
            for frame in (0,10,20):
                session.decide(scene(frame,headway=1),user_id='A',context_group_id='forced',decision_id='d'+str(frame),
                    longitudinal_observation=observation(frame=frame,gap_m=1,lead_speed_mps=0))
            self.assertEqual(before,store.load('A').to_dict());self.assertEqual([],store.records('feedback','A'))
            self.assertEqual(3,sum(r['context']=='planning' for r in requests))

    def test_inline_planning_version_change_rebases_fast_without_using_stale_hint(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w);session,requests,_=pipeline(tmp,w)
            original=session.planning.plan
            def plan(**kwargs):
                out=original(**kwargs)
                apply(w,event(observed=0,arrived=0),now=0)
                return out
            session.planning.plan=plan
            out=session.decide(scene(),user_id='A',context_group_id='g',decision_id='after-change',longitudinal_observation=observation())
            self.assertEqual(1,out['snapshot']['profile_version']);self.assertEqual('state_changed_planning_suppressed',out['planning_hint_status'])
            self.assertEqual(1,requests[-1]['snapshot']['profile_version']);self.assertNotIn('[Planning Thread Insight]',requests[-1]['prompt'])
            self.assertEqual(requests[0]['snapshot']['effective_hash'],out['consumer_identity']['planning'])
            self.assertNotEqual(out['consumer_identity']['planning'],out['consumer_identity']['reactive'])

    def test_persisted_update_through_actual_model_proposal_changes_next_fast_input(self):
        outcomes=[]
        for sign in (-1,1):
            with TemporaryDirectory() as tmp:
                store,w=create(tmp);session,requests,_=pipeline(tmp,w)
                session.decide(scene(),user_id='A',context_group_id='g',decision_id='d0',longitudinal_observation=observation())
                box=inbox(tmp,store);session.slow_tasks=box
                queued=session.submit_queued_feedback('A',event(direction=sign,observed=.8,arrived=1),now_s=1,context_group_id='g')
                reasoner=actual_reasoner(session)
                self.assertEqual('responded',box.execute(queued['task_id'],lambda b:execute_slow_task(b,planning=None,reasoner=reasoner))['status'])
                # Restore the fast provider; it is distinct from the worker in
                # production. No live model connection is shared by processes.
                (Path(tmp)/'fast').mkdir()
                faster,fast_requests,_=pipeline(Path(tmp)/'fast',w)
                faster.slow_tasks=box
                out=faster.decide(scene(5),user_id='A',context_group_id='g',decision_id='updated',longitudinal_observation=observation(frame=5))
                self.assertEqual(1,out['snapshot']['profile_version']);self.assertAlmostEqual(2+sign*.1,out['snapshot']['values']['following_margin_s'])
                outcomes.append(out['decision']['recommended_action'])
                retain('w5_actual_model_update_'+str(sign)+'.json',{'queued':queued,'result':out,'requests':fast_requests})
        self.assertEqual(['accelerate','decelerate'],outcomes)


class AdditionalBoundaryTests(unittest.TestCase):
    def test_direct_task_commit_cannot_bypass_expiry_or_effective_state_check(self):
        for cause in ('expiry','intent'):
            with TemporaryDirectory() as tmp:
                store,w=create(tmp);snap,t=pending_task(w)
                if cause=='intent':apply(w,event('temporary',scope='temporary',expiry=5),proposal_id='temp')
                result=commit_output(w,t,permitted(t),now_s=5.2 if cause=='expiry' else 3.2)
                self.assertEqual('stale_proposal',result['status']);self.assertEqual(0,store.load('A').version)

    def test_feedback_busy_on_risk_task_is_preserved_and_scheduled_after_collection(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);session,requests,_=pipeline(tmp,w);box=inbox(tmp,store);session.slow_tasks=box
            session.decide(scene(),user_id='A',context_group_id='g',decision_id='d0',longitudinal_observation=observation())
            risk=box.active('A')
            received=session.submit_queued_feedback('A',event(observed=.1,arrived=.2),now_s=.2,context_group_id='g')
            self.assertEqual('busy',received['status']);self.assertEqual('pending',store.feedback('A','f0')['status'])
            box.execute(risk['task_id'],lambda body:execute_slow_task(body,planning=session.planning,reasoner=None))
            session.decide(scene(5),user_id='A',context_group_id='g',decision_id='next',longitudinal_observation=observation(frame=5))
            active=box.active('A');self.assertEqual('preference',active['kind'])
            box.execute(active['task_id'],lambda body:permitted(body['payload']))
            self.assertEqual('committed',box.collect(active['task_id'],w)['status'])

    def test_identical_held_evidence_does_not_schedule_another_model_request(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);session,requests,_=pipeline(tmp,w);box=inbox(tmp,store);session.slow_tasks=box
            target(w)
            e=event(kind='behavior_comparison')
            queued=session.submit_queued_feedback('A',e,now_s=3.2,context_group_id='g')
            box.execute(queued['task_id'],lambda body:permitted(body['payload']))
            self.assertEqual('held',box.collect(queued['task_id'],w)['status'])
            again=session.submit_queued_feedback('A',e,now_s=3.4,context_group_id='arrival-other')
            self.assertEqual('held',again['status']);self.assertIsNone(box.active('A'))
            self.assertEqual('pending',store.feedback('A','f0')['status'])

    def test_full_independent_behavior_batch_including_opposition_is_consumed_once(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp)
            for i,sign in enumerate((1,1,1,-1)):
                now=i*.2;snap=w.snapshot('A',now_s=now,context_group_id='original-group-'+str(i%2))
                w.record_decision(snap,decision_id='d'+str(i),window_end_time_s=now+3,
                    longitudinal_observation=observation(frame=i))
                w.ingest('A',event('f'+str(i),target_id='d'+str(i),kind='behavior_comparison',direction=sign,observed=4,arrived=4.2),now_s=4.2)
            snap=w.snapshot('A',now_s=4.2,context_group_id='arrival')
            task=build_task(w,snap,task_id='batch',feedback_ids=['f'+str(i) for i in range(4)])
            self.assertAlmostEqual(.05,task['permitted_proposal']['delta'])
            result=commit_output(w,task,permitted(task),now_s=4.2)
            self.assertEqual('committed',result['status']);self.assertAlmostEqual(2.05,store.load('A').values['following_margin_s'])
            self.assertEqual({'committed'},{r['status'] for r in store.records('feedback','A')})
            retain('w5_complete_batch.json',{'task':task,'result':result,'feedback':store.records('feedback','A')})

    def test_same_context_or_partial_batch_cannot_become_persistent_update(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp)
            for i in (0,1):
                target(w,decision_id='d'+str(i),now=i,group='same')
                w.ingest('A',event('f'+str(i),target_id='d'+str(i),kind='behavior_comparison',observed=4,arrived=4.2),now_s=4.2)
            snap=w.snapshot('A',now_s=4.2,context_group_id='arrival')
            for ids in (['f0'],['f0','f1']):
                task=build_task(w,snap,task_id='hold'+str(len(ids)),feedback_ids=ids)
                self.assertEqual('hold',task['permitted_proposal']['update_decision'])
                self.assertEqual('held',commit_output(w,task,permitted(task),now_s=4.2)['status'])
            self.assertEqual(0,store.load('A').version)

    def test_planner_protocol_and_user_state_changes_cannot_reuse_outer_cache(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);session,requests,_=pipeline(tmp,w)
            snap=w.snapshot('A',now_s=0,context_group_id='g')
            kwargs=dict(dataset='highD',driver_type='typed_preference',feedback='',planning_interval=10,current_frame=0,
                time_horizon_s=2.,recent_scene_summaries='[]',recent_safety_summaries='[]',recent_decision_summaries='[]',current_safety_snapshot='unknown',effective_snapshot=snap)
            model=session.planning.chat_model
            with model.usage_context('planning'):
                for protocol in ('adaptation:v1','adaptation:v1','frozen:v1'):
                    session.planning.plan(**kwargs,cache_context={**snap.cache_context(),'protocol':protocol})
            self.assertEqual(2,len(requests))
            self.assertNotEqual(requests[0]['scope']['scope_hash'],requests[1]['scope']['scope_hash'])
            with model.usage_context('planning'):
                for protocol in ('caller-A','caller-B'):
                    session.reactive.cache_namespace['protocol']=protocol
                    session.planning.plan(**kwargs,cache_context=session._context(snap))
            self.assertEqual(4,len(requests))
            self.assertNotEqual(requests[2]['scope']['scope_hash'],requests[3]['scope']['scope_hash'])

    def test_actual_planner_timeout_remains_unresolved_while_fast_uses_current_state(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);session,requests,_=pipeline(tmp,w);box=inbox(tmp,store);session.slow_tasks=box
            session.decide(scene(),user_id='A',context_group_id='g',decision_id='d0',longitudinal_observation=observation())
            active=box.active('A');model=session.planning.chat_model;old=model.client.chat.completions.create
            model.client.chat.completions.create=Mock(side_effect=TimeoutError('controlled provider timeout'))
            result=box.execute(active['task_id'],lambda body:execute_slow_task(body,planning=session.planning,reasoner=None))
            self.assertEqual('failed',result['status']);self.assertEqual('unresolved',box.get(active['task_id'])['status'])
            model.client.chat.completions.create=old
            out=session.decide(scene(5),user_id='A',context_group_id='g',decision_id='d5',longitudinal_observation=observation(frame=5))
            self.assertEqual('unresolved',out['slow_status']['status']);self.assertTrue(out['decision']['native_success'])
            self.assertEqual('missing',out['planning_hint_status']);self.assertEqual(0,store.load('A').version)
            self.assertEqual(1,sum(r['response'] is None for r in model.request_ledger.rows()))
            self.assertEqual(['reactive','reactive'],[r['context'] for r in requests])
            retain('w5_actual_timeout_fallback.json',{'result':out,'attempts':model.request_ledger.rows(),'requests':requests})

    def test_numeric_intervention_is_medium_with_comfort_override_and_trace(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);session,requests,_=pipeline(tmp,w)
            values=w.snapshot('A',now_s=0,context_group_id='g').values
            obs=observation(gap_m=18)
            result=controller(obs,values)
            # A free-progress candidate is safety-projected even though the
            # current stopping-distance shortfall is zero.
            self.assertIn('comfort_override',result['intervention_reasons'])
            self.assertEqual('medium',result['risk']['risk_level'])
            out=session.decide(scene(headway=18),user_id='A',context_group_id='g',decision_id='projected',longitudinal_observation=obs)
            body=json.loads(store.records('decisions','A')[0]['body'])
            self.assertEqual(out['numerical_risk'],body['risk_context'])
            self.assertIn(json.dumps(out['numerical_risk'],sort_keys=True),requests[0]['prompt'])
