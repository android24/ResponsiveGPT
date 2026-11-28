from dataclasses import FrozenInstanceError
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from responsivegpt.application.preference_session import PreferenceSession,transparent_proposer
from responsivegpt.application.planning_service import PlanningService
from responsivegpt.infrastructure.profile_repo import default_profile
from responsivegpt.interface.experiment_builder import build_service
from responsivegpt.rag.rag_orchestrator import RAGOrchestrator
from tests.preference_fixture import create,event,scene,target,apply,retain
from tests.response_fixtures import planning_fixture

def pipeline(root,writer,cache_budget=None):
    root=Path(root);template=root/'template.json';template.write_text(json.dumps(default_profile()))
    service=build_service(env={'JIEKOU_API_KEY':'synthetic-only','JIEKOU_BASE_URL':'https://fixture.invalid','LLM_MAX_RETRIES':'0'},
        template_profile_path=str(template),runtime_profile_path=str(root/'legacy_runtime.json'),model_role='primary',
        use_trigger=True,use_profile_learner=True,use_retriever=True,dataset='highD',llm_cache_dir=str(root/'private_cache_v1/llm'),cache_budget=cache_budget)
    service.retriever.embedder._request_embedding=Mock(return_value=[3.,4.,1.])
    requests=[]
    def provider(**kwargs):
        text=kwargs['messages'][-1]['content']
        snapshot=json.JSONDecoder().raw_decode(text.rsplit('[Effective Preference Snapshot]\n',1)[1])[0]
        phase=service.llm._usage_context
        requests.append({'context':phase,'scope':service.llm.call_identity(),'prompt':text,'snapshot':snapshot})
        if phase=='planning':answer=planning_fixture({'risk_forecast':{'risk_level':'low'},'recommended_strategy':{'strategy':'yield'}})
        else:answer={'risk_level':'low','is_potential_violation':False,'confidence':.8,
            'recommended_action':'decelerate' if snapshot['values']['following_margin_s']>2 else 'accelerate' if snapshot['values']['following_margin_s']<2 else 'maintain'}
        return SimpleNamespace(usage=SimpleNamespace(prompt_tokens=6,completion_tokens=4,total_tokens=10),
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)))])
    service.llm.client=SimpleNamespace(base_url='https://fixture.invalid',chat=SimpleNamespace(completions=SimpleNamespace(create=provider)))
    retriever=service.retriever
    retriever.retrieve_docs_for_rag=Mock(wraps=retriever.retrieve_docs_for_rag)
    rag=RAGOrchestrator(retriever,cache_dir=str(root/'private_cache_v1/rag'),top_k=4)
    planner=PlanningService(service.llm,cache_dir=str(root/'private_cache_v1/planning'))
    rag.cache.budget=cache_budget;planner.cache.budget=cache_budget
    return PreferenceSession(writer,service,planner,rag),requests,retriever

class SnapshotIntegrationTests(unittest.TestCase):
    def test_actual_builder_fast_planning_and_rag_consume_same_frozen_snapshot(self):
        outcomes=[]
        for sign in (-1,1):
            with TemporaryDirectory() as tmp:
                store,w=create(tmp);session,requests,retriever=pipeline(tmp,w)
                initial=session.decide(scene(),user_id='A',context_group_id='g',decision_id='d0')
                before_legacy=(Path(tmp)/'legacy_runtime.json').read_bytes()
                result=session.submit_feedback('A',event(direction=sign,observed=.8,arrived=1),now_s=1,proposer=transparent_proposer)
                self.assertEqual('committed',result['status'])
                final=session.decide(scene(10),user_id='A',context_group_id='g',decision_id='d1')
                expected=final['snapshot']
                self.assertEqual(1,expected['profile_version']);self.assertAlmostEqual(2+sign*.1,expected['values']['following_margin_s'])
                current=requests[-2:];self.assertEqual({'planning','reactive'},{r['context'] for r in current})
                self.assertTrue(all(r['snapshot']==expected for r in current))
                self.assertIn(expected['effective_hash'],retriever.retrieve_docs_for_rag.call_args.kwargs['query_text'])
                self.assertEqual(expected,retriever.retrieve_docs_for_rag.call_args.kwargs['profile']['effective_snapshot'])
                self.assertEqual({expected['effective_hash']},set(final['consumer_identity'].values()))
                self.assertEqual('decelerate' if sign==1 else 'accelerate',final['decision']['recommended_action'])
                self.assertEqual(before_legacy,(Path(tmp)/'legacy_runtime.json').read_bytes())
                self.assertEqual(0,store.load('B').version)
                retain(f'actual_consumers_{sign}.json',{'initial':initial,'final':final,'requests':requests,'retrieval_query':retriever.retrieve_docs_for_rag.call_args.kwargs['query_text'],
                    'proposer':'transparent deterministic fixture, not an LLM preference proposer','legacy_bytes_unchanged':True})
                outcomes.append(final['decision']['recommended_action'])
        self.assertEqual(['accelerate','decelerate'],outcomes)

    def test_unapproved_proposal_holds_and_snapshot_is_immutable_and_schema_valid(self):
        import jsonschema
        contract=Path(__file__).resolve().parents[1]/'docs/plans/20261028_execution/contracts/20261107_w0_v1/schemas.json'
        schema=json.loads(contract.read_text())
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w)
            snapshot=w.snapshot('A',now_s=1,context_group_id='g',scene_defaults={'following_margin_s':1.0})
            self.assertEqual(2,snapshot.values['following_margin_s'])
            values=snapshot.values;values['following_margin_s']=3
            self.assertEqual(2,snapshot.values['following_margin_s'])
            with self.assertRaises(FrozenInstanceError):snapshot.user_id='B'
            jsonschema.validate(snapshot.to_dict(),{**schema,'$ref':'#/$defs/EffectiveSnapshot'})
            session,requests,_=pipeline(tmp,w)
            result=session.submit_feedback('A',event(),now_s=3.2)
            self.assertEqual('proposal_ready',result['status']);self.assertEqual(0,store.load('A').version)

    def test_temporary_effects_reach_actual_consumers_then_revert_without_permanent_change(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);session,requests,retriever=pipeline(tmp,w)
            session.decide(scene(),user_id='A',context_group_id='g',decision_id='d0')
            baseline=store.load('A').to_dict()
            e=event('temporary',scope='temporary',observed=.8,arrived=1,expiry=4)
            session.submit_feedback('A',e,now_s=1,proposer=transparent_proposer)
            active=session.decide(scene(10),user_id='A',context_group_id='g',decision_id='d1')
            expired=session.decide(scene(20),user_id='A',context_group_id='g',decision_id='d2')
            self.assertEqual('decelerate',active['decision']['recommended_action'])
            self.assertEqual('maintain',expired['decision']['recommended_action'])
            self.assertEqual(baseline,store.load('A').to_dict())
            retain('actual_temporary.json',{'active':active,'expired':expired,'base':baseline,'requests':requests})

    def test_A_and_B_actual_pipeline_and_feedback_do_not_share_private_results(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);session,requests,retriever=pipeline(tmp,w)
            a=session.decide(scene(),user_id='A',context_group_id='g',decision_id='d0')
            b=session.decide(scene(),user_id='B',context_group_id='g',decision_id='d0')
            self.assertNotEqual(a['snapshot']['effective_hash'],b['snapshot']['effective_hash'])
            self.assertEqual(4,len(requests))
            self.assertEqual('rejected',session.submit_feedback('B',event(user='A'),now_s=3.2,proposer=transparent_proposer)['status'])
            self.assertEqual(0,store.load('A').version);self.assertEqual(0,store.load('B').version)

    def test_old_absolute_overlay_is_not_silently_applied_as_new_default_or_bias(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp)
            with self.assertRaises(ValueError):w.snapshot('A',now_s=0,context_group_id='g',scene_defaults={'risk_sensitivity':.2})
            target(w);apply(w,event())
            snapshot=w.snapshot('A',now_s=4,context_group_id='g',scene_defaults={'following_margin_s':1})
            self.assertAlmostEqual(2.1,snapshot.values['following_margin_s'])

    def test_actual_frozen_session_uses_readonly_state_and_cannot_consume_test_feedback(self):
        from responsivegpt.infrastructure.state_store import StateStore
        from responsivegpt.application.preference_committer import PreferenceCommitter
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);target(w);apply(w,event())
            frozen=PreferenceCommitter(StateStore(store.path,run_id=store.run_id,read_only=True),protocol='frozen_evaluation')
            before=store.path.read_bytes();session,requests,retriever=pipeline(tmp,frozen)
            result=session.decide(scene(),user_id='A',context_group_id='heldout',decision_id='eval')
            self.assertEqual(1,result['snapshot']['profile_version'])
            self.assertEqual(2,len(requests))
            with self.assertRaises(PermissionError):session.submit_feedback('A',event('test'),now_s=4,proposer=transparent_proposer)
            self.assertEqual(before,store.path.read_bytes())
            retain('frozen_session.json',{'result':result,'requests':requests,'database_bytes_unchanged':True})

    def test_planning_attempts_use_source_time_and_obey_two_second_minimum(self):
        with TemporaryDirectory() as tmp:
            store,w=create(tmp);session,requests,retriever=pipeline(tmp,w)
            results=[session.decide(scene(frame),user_id='A',context_group_id='different-context' if frame==5 else 'g',decision_id='d'+str(frame)) for frame in (0,5,10)]
            self.assertEqual(2,sum(r['context']=='planning' for r in requests))
            self.assertEqual(3,sum(r['context']=='reactive' for r in requests))
            self.assertEqual('not_scheduled',results[1]['planning']['diagnostics']['response_status'])
            self.assertIsNone(results[1]['consumer_identity']['planning'])
