import copy,hashlib,io,json,sqlite3,unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import httpx
from openai import APIConnectionError
from responsivegpt.infrastructure.account_config import load_private_env
from responsivegpt.infrastructure.cloud_backbone_env import configured_profile
from responsivegpt.infrastructure.cloud_backbone import decode_response
from responsivegpt.application.cloud_pilot import cloud_settings
from responsivegpt.application.cloud_backbone_model import ProfiledCloudChatModel
from responsivegpt.application.execution_components import model_components
from responsivegpt.application.execution_config import execution_config
from responsivegpt.application.slow_tasks import execute_slow_task
from responsivegpt.infrastructure.contract_transport import ContractTransport
from responsivegpt.infrastructure.request_ledger import RequestLedger
from responsivegpt.interface.prepare_cloud_pilot import main as prepare
from responsivegpt.interface.run_cloud_pilot import main as run_pilot

ROOT=Path(__file__).resolve().parents[1]
NAMES={'claude':'claude_sonnet55','qwen':'qwen38_27b','deepseek':'deepseek_v4pro'}
def profile(family):return json.loads((ROOT/f'config/cloud_backbones_v1/{NAMES[family]}.json').read_text())
def environment():
    env={'JIEKOU_API_KEY':'credential-never-print-this','JIEKOU_BASE_URL':'https://fixture.invalid/openai',
        'ANTHROPIC_BASE_URL':'https://fixture.invalid/anthropic','OLLAMA_BASE_URL':'http://localhost:11434',
        'OLLAMA_EMBED_MODEL':'fixture-embed','OLLAMA_EMBED_DIGEST':'a'*64}
    for family in NAMES:
        env[family.upper()+'_MODEL']=profile(family)['model']
        env[family.upper()+'_PROFILE']=str(ROOT/f'config/cloud_backbones_v1/{NAMES[family]}.json')
    return env
def targets(path):
    path.write_text(json.dumps({'targets_by_slot':{'env_recheck':{'env-recheck':dict(
        following_margin_s=2.731927,comfort_jerk_mps3=.913512,progress_speed_mps=23.48129)}}}))
def arguments(family,out,target):return ['--backbone',family,'--output-dir',str(out),'--targets-json',str(target),'--authorized']
def load_config(out):
    p=out/'pilot-public-manifest.json';raw=p.read_bytes();m=json.loads(raw)
    return execution_config(**m['runs']['env_recheck']['config'],inference_mode='cloud_pilot',cloud_binding={**m['binding'],
        'authorization_path':str(p),'authorization_sha256':hashlib.sha256(raw).hexdigest(),'run_slot':'env_recheck'})

class CloudEnvironmentFlowTests(unittest.TestCase):
    def test_profile_paths_follow_dotenv_account_process_precedence(self):
        with TemporaryDirectory() as tmp:
            tmp=Path(tmp);paths=[]
            for n,effort in enumerate(['low','medium','high']):
                value=profile('claude');value['generation']['effort']=effort;p=tmp/f'p{n}.json';p.write_text(json.dumps(value));paths.append(str(p))
            dotenv=tmp/'.env';dotenv.write_text('CLAUDE_MODEL=claude-sonnet-5-5\nCLAUDE_PROFILE='+paths[0]+'\n')
            account=tmp/'accounts.json';account.write_text(json.dumps({'local':{'CLAUDE_PROFILE':paths[1]}}))
            for process,expected in [({},'medium'),({'CLAUDE_PROFILE':paths[2]},'high')]:
                env=load_private_env(dotenv,account,environ=process);selected,_=configured_profile('claude',env)
                self.assertEqual(expected,selected['generation']['effort'])

    def test_check_config_is_offline_and_never_prints_credential(self):
        for family in NAMES:
            stream=io.StringIO()
            with patch('responsivegpt.interface.prepare_cloud_pilot.load_private_env',return_value=environment()),patch('requests.get',side_effect=AssertionError('No network in config check')),redirect_stdout(stream):
                self.assertEqual(0,prepare(['--backbone',family,'--check-config']))
            self.assertNotIn(environment()['JIEKOU_API_KEY'],stream.getvalue())
            result=json.loads(stream.getvalue());self.assertTrue(result['credential_configured']);self.assertEqual(0,result['inference_calls'])

    def test_prepare_consumes_model_settings_separates_targets_and_never_overwrites(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/'new';target=Path(tmp)/'targets.json';targets(target)
            with patch('responsivegpt.interface.prepare_cloud_pilot.load_private_env',return_value=environment()),patch('responsivegpt.application.cloud_pilot.load_private_env',return_value=environment()),patch('requests.get',side_effect=AssertionError('Preparation must remain offline')),redirect_stdout(io.StringIO()):
                self.assertEqual(0,prepare(arguments('qwen',out,target)));original=(out/'pilot-public-manifest.json').read_bytes()
                self.assertNotIn(b'2.731927',original);self.assertNotIn(environment()['JIEKOU_API_KEY'].encode(),original)
                self.assertEqual(profile('qwen'),json.loads(original)['binding']['backbone_profile'])
                with self.assertRaises(FileExistsError):prepare(arguments('qwen',out,target))
                self.assertEqual(original,(out/'pilot-public-manifest.json').read_bytes())

    def test_runtime_rejects_environment_model_or_profile_drift_after_freeze(self):
        with TemporaryDirectory() as tmp:
            out=Path(tmp)/'new';target=Path(tmp)/'targets.json';targets(target)
            with patch('responsivegpt.interface.prepare_cloud_pilot.load_private_env',return_value=environment()),patch('responsivegpt.application.cloud_pilot.load_private_env',return_value=environment()),redirect_stdout(io.StringIO()):prepare(arguments('claude',out,target))
            cfg=load_config(out);bad=environment();bad['CLAUDE_MODEL']='other'
            with patch('responsivegpt.application.cloud_pilot.load_private_env',return_value=bad):
                with self.assertRaises(PermissionError):cloud_settings(cfg)
            modified=profile('claude');modified['generation']['effort']='high';p=Path(tmp)/'changed.json';p.write_text(json.dumps(modified))
            bad=environment();bad['CLAUDE_PROFILE']=str(p)
            with patch('responsivegpt.application.cloud_pilot.load_private_env',return_value=bad):
                with self.assertRaises(PermissionError):cloud_settings(cfg)

    def test_prepare_rejects_missing_pin_mismatched_model_and_unsafe_output_slot(self):
        with TemporaryDirectory() as tmp:
            target=Path(tmp)/'targets.json';targets(target)
            for key,value in [('OLLAMA_EMBED_DIGEST',''),('QWEN_MODEL','other')]:
                bad=environment();bad[key]=value
                with patch('responsivegpt.interface.prepare_cloud_pilot.load_private_env',return_value=bad):
                    with self.assertRaises((ValueError,PermissionError)):prepare(arguments('qwen',Path(tmp)/'new',target))
                self.assertFalse((Path(tmp)/'new').exists())
            with patch('responsivegpt.interface.prepare_cloud_pilot.load_private_env',return_value=environment()):
                with self.assertRaises(SystemExit):prepare(arguments('qwen',Path(tmp)/'new',target)+['--run-slot','../escape'])
            self.assertFalse((Path(tmp)/'new').exists())

    def test_prepare_to_run_cli_covers_all_roles_and_real_execution_for_each_env_model(self):
        class InlineSlow:
            def __init__(self,root,owned,config,**unused):
                self.model,self.planning,self.reasoner,self.ledger,self.budget,_=model_components(root,owned.run_id,owned.identity_hash,config,role='slow')
            def execute_and_wait(self,task_id,*,inbox,ledger):return inbox.execute(task_id,lambda body:execute_slow_task(body,planning=self.planning,reasoner=self.reasoner))
            def close(self):self.ledger.close()
        for family in NAMES:
            with self.subTest(family=family),TemporaryDirectory() as tmp:
                tmp=Path(tmp);out=tmp/'new';target=tmp/'targets.json';targets(target);root=out/'runs/env_recheck'
                fixture=ContractTransport(root);seen=[]
                def send(m,wire):
                    seen.append(m._usage_context);messages=wire['messages']
                    if 'system' in wire:messages=[{'role':'system','content':wire['system']},*messages]
                    answer=fixture.chat(messages=messages,model=wire['model']).choices[0].message.content
                    if family=='claude':data=dict(model=wire['model'],stop_reason='end_turn',content=[dict(type='text',text=answer)],usage=dict(input_tokens=6,output_tokens=4))
                    else:data=dict(model=wire['model'],choices=[dict(finish_reason='stop',message=dict(content=answer))],usage=dict(prompt_tokens=6,completion_tokens=4,total_tokens=10))
                    return decode_response(profile(family),data)
                inventory=SimpleNamespace(raise_for_status=lambda:None,json=lambda:{'models':[{'name':'fixture-embed:latest','digest':'a'*64}]})
                with patch('responsivegpt.interface.prepare_cloud_pilot.load_private_env',return_value=environment()),patch('responsivegpt.application.cloud_pilot.load_private_env',return_value=environment()),patch.object(ProfiledCloudChatModel,'_send_request',send),patch('responsivegpt.application.execution_runner.SlowProcess',InlineSlow),patch('requests.get',return_value=inventory),patch('requests.Session.post',side_effect=fixture.embedding),redirect_stdout(io.StringIO()):
                    self.assertEqual(0,prepare(arguments(family,out,target)))
                    self.assertEqual(0,run_pilot(['--manifest',str(out/'pilot-public-manifest.json'),'--run-slot','env_recheck',
                        '--targets-json',str(out/'evaluation-inputs.json'),'--authorized']))
                summary=json.loads((root/'summary.json').read_text());self.assertEqual(30,summary['source_frames']);self.assertTrue(summary['technical_complete'])
                self.assertEqual({'reactive','planning','preference'},set(seen))
                with sqlite3.connect(root/'preferences.sqlite') as db:self.assertGreater(db.execute('select version from profiles').fetchone()[0],0)

    def test_native_connection_reason_preserves_error_type_without_private_exception_text(self):
        with TemporaryDirectory() as tmp:
            p=profile('claude');ledger=RequestLedger(Path(tmp)/'requests.sqlite',run_id='owner',identity_hash='id')
            model=ProfiledCloudChatModel(api_key='credential-never-print-this',base_url='https://fixture.invalid/openai',
                anthropic_base_url='https://fixture.invalid/anthropic',primary_model=p['model'],transport=p['transport'],backbone_profile=p,max_retries=0,request_ledger=ledger)
            error=httpx.ConnectError('credential-never-print-this',request=httpx.Request('POST','https://fixture.invalid/anthropic/v1/messages'))
            try:
                with patch.object(model.anthropic_client.client,'post',side_effect=error):
                    with self.assertRaises(APIConnectionError) as caught:model.complete_json('s','u')
                self.assertIn('ConnectError',str(caught.exception));self.assertNotIn('credential-never-print-this',str(caught.exception))
                self.assertEqual(1,ledger.summary()['unresolved_requests']);self.assertGreater(ledger.summary()['reserved_tokens'],0)
            finally:ledger.close()

if __name__=='__main__':unittest.main()
