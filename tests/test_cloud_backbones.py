import copy,hashlib,json,sqlite3,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import httpx
from responsivegpt.application.cloud_backbone_model import ProfiledCloudChatModel
from responsivegpt.application.cloud_pilot import validate_cloud_config,cloud_settings
from responsivegpt.application.execution_config import execution_config
from responsivegpt.application.execution_runner import ExecutionRunner
from responsivegpt.application.execution_components import model_components
from responsivegpt.application.slow_tasks import SlowTaskStore,execute_slow_task
from responsivegpt.application.call_identity import endpoint_identity
from responsivegpt.infrastructure.cloud_backbone import validate_profile,request_payload,decode_response
from responsivegpt.infrastructure.request_ledger import RequestLedger,RequestUnresolved
from responsivegpt.infrastructure.llm_jiekou import JiekouChatModel
from responsivegpt.infrastructure.contract_transport import ContractTransport

ROOT=Path(__file__).resolve().parents[1]
FILES={'claude':'claude_sonnet55','qwen':'qwen38_27b','deepseek':'deepseek_v4pro'}
def profile(family):return json.loads((ROOT/f'config/cloud_backbones_v1/{FILES[family]}.json').read_text())
def environment():return dict(JIEKOU_API_KEY='synthetic-only',JIEKOU_BASE_URL='https://fixture.invalid/openai',
    CHEAP_MODEL='fixture-cloud',OLLAMA_BASE_URL='http://localhost:11434',OLLAMA_EMBED_MODEL='fixture-embed')
def configuration(root,family):
    cfg=execution_config(max_frames=30,users=['A'],programs=['constant'],feedback_program='P2',
        run_limits=dict(max_attempts=100,max_tokens=200000,stop_on_unresolved=True));cfg.pop('inference_mode')
    p=profile(family);b=dict(chat_model=p['model'],chat_endpoint=endpoint_identity('https://fixture.invalid/openai'),
        embedding_model='fixture-embed',embedding_endpoint=endpoint_identity('http://localhost:11434'),embedding_digest='a'*64,
        max_completion_tokens=2048,timeout_s=5,max_wall_time_s=60,backbone_profile=p,
        native_endpoint=endpoint_identity('https://fixture.invalid/anthropic') if family=='claude' else None)
    path=Path(root)/'authorization.json';path.write_text(json.dumps(dict(status='AUTHORIZED_BOUNDED_PILOT',real_model_calls_authorized=True,
        binding=b,runs={'test':{'config':cfg}})))
    return execution_config(**cfg,inference_mode='cloud_pilot',cloud_binding={**b,'authorization_path':str(path),
        'authorization_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'run_slot':'test'})
def response(family,text='{}'):
    p=profile(family)
    if family=='claude':return dict(model=p['model'],stop_reason='end_turn',content=[dict(type='text',text=text)],
        usage=dict(input_tokens=6,output_tokens=4))
    return dict(model=p['model'],choices=[dict(finish_reason='stop',message=dict(content=text))],
        usage=dict(prompt_tokens=6,completion_tokens=4,total_tokens=10))
def model(tmp,family):
    p=profile(family);ledger=RequestLedger(Path(tmp)/'ledger.sqlite',run_id='owner',identity_hash='id',
        run_limits=dict(max_attempts=30,max_tokens=100000,stop_on_unresolved=True))
    kwargs=dict(api_key='synthetic-only',base_url='https://fixture.invalid/openai',primary_model=p['model'],max_retries=0,
        cache_dir=str(Path(tmp)/'cache'),request_ledger=ledger,transport=p['transport'],backbone_profile=p)
    if family=='claude':kwargs['anthropic_base_url']='https://fixture.invalid/anthropic'
    m=ProfiledCloudChatModel(**kwargs);m.request_scope={'operation':'fixed'}
    return m,ledger

class CloudBackboneTests(unittest.TestCase):
    def test_only_named_models_and_explicit_generation_policies_are_accepted(self):
        for family in FILES:
            good=profile(family);self.assertEqual(good,validate_profile(good))
            for key,value in [('model','other'),('api_key','secret'),('reported_model_ids',['other']),('transport','other')]:
                bad=copy.deepcopy(good);bad[key]=value
                with self.assertRaises(PermissionError):validate_profile(bad)
            bad=copy.deepcopy(good);bad['generation']['api_key']='secret'
            with self.assertRaises(PermissionError):validate_profile(bad)

    def test_new_manifest_keeps_credentials_out_and_rejects_model_generation_or_endpoint_drift(self):
        for family in FILES:
            with TemporaryDirectory() as tmp:
                cfg=configuration(tmp,family);validate_cloud_config(cfg)
                with patch('responsivegpt.application.cloud_pilot.load_private_env',return_value=environment()):
                    _,settings=cloud_settings(cfg)
                self.assertEqual('synthetic-only',settings['api_key']);self.assertNotIn('synthetic-only',json.dumps(cfg))
                for field,value in [('chat_model','other'),('native_endpoint',endpoint_identity('https://other.invalid/anthropic'))]:
                    bad=copy.deepcopy(cfg);bad['cloud_binding'][field]=value
                    with self.assertRaises(PermissionError):validate_cloud_config(bad)
                bad=copy.deepcopy(cfg);bad['cloud_binding']['backbone_profile']['generation']['effort']='high'
                with self.assertRaises(PermissionError):validate_cloud_config(bad)

    def test_actual_wire_policies_omit_unsupported_parameters_and_preserve_messages(self):
        messages=[dict(role='system',content='s'),dict(role='user',content='u')]
        for family in FILES:
            p=profile(family);before=copy.deepcopy(messages);body=request_payload(p,messages,2048)
            self.assertEqual(before,messages);self.assertNotIn('max_completion_tokens',body)
            if family=='claude':
                self.assertEqual('s',body['system']);self.assertEqual(messages[1:],body['messages'])
                self.assertEqual({'type':'between_tools'},body['thinking']);self.assertNotIn('temperature',body)
            elif family=='qwen':self.assertEqual({'enable_thinking':False},body['chat_template_kwargs'])
            else:self.assertEqual({'type':'disabled'},body['thinking'])

    def test_native_http_body_and_original_usage_are_durable_before_parsing(self):
        with TemporaryDirectory() as tmp:
            m,ledger=model(tmp,'claude');seen=[]
            def post(req):
                body=json.loads(req.content);seen.append(body);self.assertNotIn('temperature',body)
                self.assertEqual('/anthropic/v1/messages',req.url.path)
                data=response('claude');data['usage'].update(cache_read_input_tokens=2,cache_creation_input_tokens=3)
                return httpx.Response(200,json=data)
            m.anthropic_client.client=httpx.Client(transport=httpx.MockTransport(post))
            try:
                self.assertEqual({},m.complete_json('s','u'))
                row=ledger.db.execute('select * from attempts').fetchone();self.assertEqual(seen[0],json.loads(row['request']))
                raw=json.loads(row['response']);self.assertEqual(6,raw['provider_response']['raw_response']['usage']['input_tokens'])
                self.assertEqual(15,json.loads(row['usage'])['total_tokens']);self.assertEqual('parsed',row['state'])
                self.assertNotIn('synthetic-only',row['request']+row['response'])
            finally:ledger.close();m.anthropic_client.client.close()

    def test_openai_sdk_receives_exact_extra_body_and_model_identity(self):
        for family in ['qwen','deepseek']:
            with TemporaryDirectory() as tmp:
                m,ledger=model(tmp,family);seen=[]
                def create(**kwargs):
                    seen.append(kwargs);return SimpleNamespace(model_dump=lambda **unused:response(family))
                m.client=SimpleNamespace(base_url='https://fixture.invalid/openai',chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
                try:
                    self.assertEqual({},m.complete_json('s','u'));row=ledger.db.execute('select * from attempts').fetchone()
                    body=json.loads(row['request']);sdk=copy.deepcopy(seen[0]);sdk.update(sdk.pop('extra_body'))
                    self.assertEqual(body,sdk);self.assertEqual('parsed',row['state'])
                finally:ledger.close()

    def test_invalid_model_truncation_thinking_and_usage_keep_raw_cost_without_retry(self):
        cases=[('model','wrong'),('finish','length'),('usage',None),('thinking','unexpected')]
        for key,value in cases:
            with TemporaryDirectory() as tmp:
                m,ledger=model(tmp,'qwen');data=response('qwen')
                if key=='finish':data['choices'][0]['finish_reason']=value
                elif key=='thinking':data['choices'][0]['message']['reasoning_content']=value
                else:data[key]=value
                calls=[]
                def create(**kwargs):calls.append(kwargs);return SimpleNamespace(model_dump=lambda **unused:data)
                m.client=SimpleNamespace(base_url='https://fixture.invalid/openai',chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
                try:
                    with self.assertRaises(ValueError):m.complete_json('s','u')
                    row=ledger.db.execute('select * from attempts').fetchone();self.assertEqual('invalid_response',row['state'])
                    self.assertIsNotNone(row['response']);self.assertEqual(1,len(calls))
                    if key=='usage':self.assertGreater(ledger.summary()['reserved_tokens'],0)
                finally:ledger.close()

    def test_unknown_transport_outcome_is_not_resent(self):
        with TemporaryDirectory() as tmp:
            m,ledger=model(tmp,'qwen');calls=[]
            def create(**kwargs):calls.append(kwargs);raise RuntimeError('unknown transport outcome')
            m.client=SimpleNamespace(base_url='https://fixture.invalid/openai',chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
            try:
                with self.assertRaises(RuntimeError):m.complete_json('s','u')
                with self.assertRaises(RequestUnresolved):m.complete_json('s','u')
                self.assertEqual(1,len(calls));self.assertGreater(ledger.summary()['reserved_tokens'],0)
            finally:ledger.close()

    def test_thinking_and_effort_changes_separate_cache_identity(self):
        for family in FILES:
            with TemporaryDirectory() as tmp:
                m,ledger=model(tmp,family)
                try:
                    before=m.call_identity();key=m._cache_key('s','u')
                    g=m._backbone_profile['generation']
                    if family=='claude':g['effort']='high'
                    elif family=='qwen':g['enable_thinking']=True
                    else:g['thinking_type']='enabled'
                    self.assertNotEqual(before,m.call_identity());self.assertNotEqual(key,m._cache_key('s','u'))
                finally:ledger.close()

    def test_malformed_native_bodies_remain_recordable_instead_of_becoming_success(self):
        values=[None,[],0,'bad',True,{'type':[]}]
        for family in FILES:
            for value in values:
                for field in ['model','usage','content' if family=='claude' else 'choices']:
                    data=response(family);data[field]=value;result=decode_response(profile(family),data)
                    self.assertEqual(data,result.raw_response);self.assertTrue(result.protocol_error)

    def test_all_three_backbones_reach_fast_planning_preference_commit_and_actual_step(self):
        class InlineSlow:
            def __init__(self,root,owned,config,**unused):
                self.model,self.planning,self.reasoner,self.ledger,self.budget,_=model_components(root,owned.run_id,owned.identity_hash,config,role='slow')
                self.root=Path(root)
            def execute_and_wait(self,task_id,*,inbox,ledger):
                return inbox.execute(task_id,lambda body:execute_slow_task(body,planning=self.planning,reasoner=self.reasoner))
            def close(self):self.ledger.close()
        for family in FILES:
            with self.subTest(family=family),TemporaryDirectory() as tmp:
                cfg=configuration(tmp,family);root=Path(tmp)/'runs/test';fixture=ContractTransport(root);seen=[]
                def send(m,wire):
                    seen.append((m._usage_context,copy.deepcopy(wire)))
                    messages=wire['messages']
                    if 'system' in wire:messages=[dict(role='system',content=wire['system']),*messages]
                    result=fixture.chat(messages=messages,model=wire['model'])
                    return decode_response(profile(family),response(family,result.choices[0].message.content))
                targets={'A':dict(following_margin_s=2.731927,comfort_jerk_mps3=.913512,progress_speed_mps=23.48129)}
                with patch('responsivegpt.application.cloud_pilot.load_private_env',return_value=environment()),patch.object(ProfiledCloudChatModel,'_send_request',send),patch('responsivegpt.application.execution_runner.SlowProcess',InlineSlow),patch('requests.Session.post',side_effect=fixture.embedding):
                    runner=ExecutionRunner(root,cfg,targets)
                    try:
                        result=runner.run();self.assertTrue(result['technical_complete']);self.assertEqual(30,result['source_frames'])
                        self.assertEqual({'reactive','planning','preference'},{v[0] for v in seen})
                        self.assertGreater(runner.session.committer.store.load('A').version,0)
                        for _,wire in seen:self.assertNotIn('2.731927',json.dumps(wire))
                        self.assertIsNot(runner.ledger.db,runner.worker.ledger.db)
                    finally:runner.close()

    def test_default_chat_wire_hook_preserves_legacy_gpt_and_claude_arguments(self):
        m=JiekouChatModel(api_key='synthetic-only',base_url='https://fixture.invalid',primary_model='gpt-5.2',seed=7,max_retries=0)
        messages=[dict(role='user',content='u')]
        self.assertEqual(dict(model='gpt-5.2',messages=messages,max_completion_tokens=2048),m._request_kwargs('gpt-5.2',messages,2048,None))
        self.assertEqual(dict(model='other',messages=messages,max_completion_tokens=2048,temperature=.4,seed=7),m._request_kwargs('other',messages,2048,None))

if __name__=='__main__':unittest.main()
