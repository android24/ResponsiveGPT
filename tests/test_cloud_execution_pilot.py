import copy,hashlib,json,sqlite3,time,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch,Mock
from responsivegpt.application.execution_config import execution_config
from responsivegpt.application.cloud_pilot import validate_cloud_config,cloud_settings,CloudRequestGuard
from responsivegpt.application.execution_components import model_components
from responsivegpt.application.execution_runner import ExecutionRunner
from responsivegpt.application.call_identity import endpoint_identity
from responsivegpt.infrastructure.request_ledger import RequestLedger
from responsivegpt.infrastructure.llm_jiekou import LLMBudgetExceeded
from responsivegpt.infrastructure.contract_transport import ContractTransport

def config(root,frames=30):
    slot='test';cfg=execution_config(max_frames=frames,users=['A'],programs=['constant'],feedback_program='P2',
        run_limits=dict(max_attempts=100,max_tokens=200000,stop_on_unresolved=True));cfg.pop('inference_mode')
    b=dict(chat_model='fixture-cloud',chat_endpoint=endpoint_identity('https://fixture.invalid/openai'),
        embedding_model='fixture-embed',embedding_endpoint=endpoint_identity('http://localhost:11434'),embedding_digest='a'*64,
        max_completion_tokens=512,timeout_s=5,max_wall_time_s=60)
    manifest=dict(status='AUTHORIZED_BOUNDED_PILOT',real_model_calls_authorized=True,binding=b,runs={slot:{'config':cfg}})
    path=Path(root)/'authorization.json';path.write_text(json.dumps(manifest))
    binding={**b,'authorization_path':str(path),'authorization_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'run_slot':slot}
    return execution_config(**cfg,inference_mode='cloud_pilot',cloud_binding=binding)

def env():return dict(JIEKOU_API_KEY='synthetic-only',JIEKOU_BASE_URL='https://fixture.invalid/openai',CHEAP_MODEL='fixture-cloud',
    OLLAMA_BASE_URL='http://localhost:11434',OLLAMA_EMBED_MODEL='fixture-embed')

class CloudPilotTests(unittest.TestCase):
    def test_cloud_prompt_contract_does_not_weaken_planning_or_preference_validation(self):
        from responsivegpt.application.cloud_pilot import CloudChatModel
        from responsivegpt.application.planning_schema import validate_planning_output
        from responsivegpt.application.preference_reasoning import validate_output
        model=CloudChatModel(api_key='synthetic-only',base_url='https://fixture.invalid',primary_model='fixture',max_retries=0)
        try:
            with patch.object(type(model).__mro__[1],'complete_json',return_value={}) as call:
                with model.usage_context('planning'):model.complete_json('legacy','legacy text example')
                self.assertIn('number or null',call.call_args.args[0])
                with model.usage_context('preference'):model.complete_json('structured','task')
                self.assertIn('SAME keys',call.call_args.args[0]);self.assertIn('zero delta',call.call_args.args[0])
            bad=dict(risk_forecast=dict(risk_level='low',metric_evidence={'physical_risk_index':'low per snapshot'}),recommended_strategy=dict(strategy='keep_current'),confidence=.8)
            with self.assertRaises(ValueError):validate_planning_output(bad)
            with self.assertRaises(ValueError):validate_output({},dict(conclusions={'evidence_reference_check':{'status':'pass'}}))
        finally:
            if model.request_ledger:model.request_ledger.close()

    def test_cloud_CLI_keeps_evaluation_targets_out_of_model_config_and_authorization(self):
        from responsivegpt.interface.run_cloud_pilot import main
        with TemporaryDirectory() as tmp:
            cfg=config(tmp);auth=Path(cfg['cloud_binding']['authorization_path']);targetfile=Path(tmp)/'evaluation.json'
            captured=[]
            def make_runner(root,config,targets):
                captured.append((config,targets))
                return SimpleNamespace(run=lambda:dict(technical_complete=True,status='technical_complete',source_frames=30,cost={}),close=lambda:None)
            inventory=SimpleNamespace(raise_for_status=lambda:None,json=lambda:dict(models=[dict(name='fixture-embed:latest',digest='a'*64)]))
            with patch('responsivegpt.interface.run_cloud_pilot.cloud_settings',return_value=(env(),{})),patch('requests.get',return_value=inventory),patch('responsivegpt.interface.run_cloud_pilot.ExecutionRunner',side_effect=make_runner):
                for value in [2.731927,1.618033]:
                    targetfile.write_text(json.dumps({'targets_by_slot':{'test':{'A':dict(following_margin_s=value)}}}))
                    self.assertEqual(0,main(['--manifest',str(auth),'--run-slot','test','--targets-json',str(targetfile),'--authorized']))
                    self.assertNotIn(str(value),json.dumps(captured[-1][0]))
            self.assertEqual(captured[0][0],captured[1][0]);self.assertNotEqual(captured[0][1],captured[1][1])

    def test_explicit_manifest_binding_and_finite_budgets_cannot_drift(self):
        with TemporaryDirectory() as tmp:
            cfg=config(tmp);validate_cloud_config(cfg)
            for key,value in [('run_limits',dict(max_attempts=101,max_tokens=200000,stop_on_unresolved=True)),('users',['B']),('max_frames',31)]:
                bad=copy.deepcopy(cfg);bad[key]=value
                with self.assertRaises(PermissionError):execution_config(**bad)
            bad=copy.deepcopy(cfg);bad['cloud_binding']['api_key']='not-permitted'
            with self.assertRaises(PermissionError):execution_config(**bad)
            Path(cfg['cloud_binding']['authorization_path']).write_text('{}')
            with self.assertRaises(PermissionError):validate_cloud_config(cfg)

    def test_private_env_endpoint_and_model_pair_are_checked_without_exposing_key(self):
        with TemporaryDirectory() as tmp:
            cfg=config(tmp)
            with patch('responsivegpt.application.cloud_pilot.load_private_env',return_value=env()):
                _,settings=cloud_settings(cfg);self.assertEqual('synthetic-only',settings['api_key'])
            for key,value in [('JIEKOU_BASE_URL','https://other.invalid'),('CHEAP_MODEL','other'),('OLLAMA_EMBED_MODEL','other')]:
                bad=env();bad[key]=value
                with patch('responsivegpt.application.cloud_pilot.load_private_env',return_value=bad):
                    with self.assertRaises(PermissionError):cloud_settings(cfg)

    def test_cloud_factory_retains_real_sdk_no_fixture_no_retry_and_owns_role_clients(self):
        with TemporaryDirectory() as tmp:
            cfg=config(tmp);root=Path(tmp)/'runs/test';root.mkdir(parents=True)
            sdk1=SimpleNamespace(base_url='https://fixture.invalid/openai');sdk2=SimpleNamespace(base_url='https://fixture.invalid/openai')
            with patch('responsivegpt.application.cloud_pilot.load_private_env',return_value=env()),patch('responsivegpt.infrastructure.llm_jiekou.OpenAI',side_effect=[sdk1,sdk2]) as sdk,patch('responsivegpt.application.execution_components.ContractTransport',side_effect=AssertionError('No fixture in cloud factory')):
                one=model_components(root,'owner','identity',cfg,role='fast');two=model_components(root,'owner','identity',cfg,role='slow')
                try:
                    self.assertIs(one[0].client,sdk1);self.assertIs(two[0].client,sdk2)
                    self.assertIsNot(one[3].db,two[3].db);self.assertIsNone(one[-1]);self.assertEqual(0,one[0].max_retries)
                    self.assertIsNone(one[0].fallback_model);self.assertEqual(100,two[3].run_limits['max_attempts'])
                    self.assertEqual(0,sdk.call_args_list[0].kwargs['max_retries'])
                finally:one[3].close();two[3].close()
            with self.assertRaises(PermissionError):model_components(Path(tmp)/'wrong','owner','identity',cfg,role='fast')

    def test_wall_and_known_schema_quality_guards_stop_before_dispatch_preserving_reservation(self):
        with TemporaryDirectory() as tmp:
            cfg=config(tmp);root=Path(tmp)/'runs/test';root.mkdir(parents=True)
            guard=CloudRequestGuard(root,cfg,role='fast');ledger=RequestLedger(root/'requests.sqlite',run_id='owner',identity_hash='id',fault=guard,run_limits=cfg['run_limits'])
            try:
                for i in range(3):
                    r=ledger.prepare(logical_key=str(i),context='reactive',phase='reactive',identity={},request={},reservation=10,model='fixture')
                    ledger.dispatch(r['attempt_id']);ledger.record_response(r['attempt_id'],{},usage=dict(prompt_tokens=1,completion_tokens=1,total_tokens=2));ledger.mark(r['attempt_id'],'invalid_response',{})
                with self.assertRaises(LLMBudgetExceeded):ledger.prepare(logical_key='stop',context='reactive',phase='reactive',identity={},request={},reservation=10,model='fixture')
                self.assertEqual('prepared',ledger.get('stop')['state']);self.assertGreater(ledger.summary()['reserved_tokens'],0)
                guard.deadline['started_epoch_s']=time.time()-100
                with self.assertRaises(LLMBudgetExceeded):guard('prepared')
            finally:ledger.close()

    def test_actual_fast_cloud_path_consumes_sdk_responses_and_real_embedding_protocol(self):
        class Worker:
            def __init__(self,*a,**k):pass
            def execute_and_wait(self,*a,**k):return {'status':'test_pending'}
            def close(self):pass
        with TemporaryDirectory() as tmp:
            cfg=config(tmp);root=Path(tmp)/'runs/test';root.mkdir(parents=True)
            transport=ContractTransport(root)
            sdk=SimpleNamespace(base_url='https://fixture.invalid/openai',chat=SimpleNamespace(completions=SimpleNamespace(create=transport.chat)))
            targets={'A':dict(following_margin_s=2.731927,comfort_jerk_mps3=.913512,progress_speed_mps=23.48129)}
            with patch('responsivegpt.application.cloud_pilot.load_private_env',return_value=env()),patch('responsivegpt.infrastructure.llm_jiekou.OpenAI',return_value=sdk),patch('responsivegpt.application.execution_runner.SlowProcess',Worker),patch('requests.Session.post',side_effect=transport.embedding),patch('responsivegpt.application.execution_components.ContractTransport',side_effect=AssertionError('Cloud fixture override forbidden')):
                # Remove only fixture's empty precreation: the owned runner must
                # create its directory itself. Transport stores just the path.
                root.rmdir();runner=ExecutionRunner(root,cfg,targets)
                try:
                    result=runner.run();self.assertTrue(result['technical_complete']);self.assertEqual('PILOT_ONLY',result['formal_result_eligibility'])
                    self.assertEqual(6,runner.ledger.db.execute("SELECT count(*) FROM attempts WHERE context='reactive'").fetchone()[0])
                    for line in (root/'provider_calls.jsonl').read_text().splitlines():
                        self.assertNotIn('2.731927',json.dumps(json.loads(line)['request']))
                finally:runner.close()
