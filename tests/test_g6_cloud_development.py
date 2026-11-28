"""No-network verification of the actual SDK/worker G6 path and its gates."""
import contextlib,copy,json,os,shutil,socket,sqlite3,subprocess,sys,time,unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import httpx
from openai import APITimeoutError
from responsivegpt.application import g6_cloud_contract as contract
from responsivegpt.application import g6_cloud_runtime as runtime
from responsivegpt.application import g6_host_runtime as host_runtime
from responsivegpt.application.g6_cloud_runner import CloudDevelopmentRunner
from responsivegpt.interface import g6_cloud_development as cli
from responsivegpt.infrastructure.atomic_io import atomic_json
from responsivegpt.infrastructure.contract_transport import ContractTransport
from responsivegpt.infrastructure.request_ledger import RequestLedger,RequestUnresolved
from responsivegpt.infrastructure.llm_jiekou import LLMBudgetExceeded
from responsivegpt.application.execution_config import execution_config
from responsivegpt.application.control_proposal import control_prompt, validate_control_proposal
from responsivegpt.application.preference_reasoning import validate_output
from tests.preference_fixture import retain

def environment():
    return dict(PRIMARY_MODEL='gpt-5.2',JIEKOU_API_KEY='synthetic-only',JIEKOU_BASE_URL='https://api.jiekou.ai/openai',
        G6_JIEKOU_BASE_URL=contract.G6_BASE_URL,
        OLLAMA_BASE_URL='http://localhost:11434',OLLAMA_EMBED_MODEL='fixture-embed',OLLAMA_EMBED_DIGEST='a'*64)

def fake_sdk(root,**kwargs):
    transport=ContractTransport(root)
    def chat(**body):
        if '\nRead-only request identity:\n' in body['messages'][-1]['content']:
            content = '{"longitudinal_bias_mps2": 0.0}'
            usage = dict(prompt_tokens=6, completion_tokens=4, total_tokens=10)
            transport._record('chat', body, dict(model='gpt-5.2', usage=usage,
                choices=[dict(message=dict(content=content), finish_reason='stop')]))
            return SimpleNamespace(model='gpt-5.2', usage=SimpleNamespace(**usage),
                choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason='stop')])
        response=transport.chat(**body);response.model='gpt-5.2';response.choices[0].finish_reason='stop';return response
    client = SimpleNamespace(base_url=kwargs['base_url'],
        chat=SimpleNamespace(completions=SimpleNamespace(create=chat)), close=lambda: None)
    def with_options(*, http_client, timeout):
        http_client.close()
        return client
    client.with_options = with_options
    return client

@contextlib.contextmanager
def mocked_clients(root):
    transport=ContractTransport(root)
    def embed(url, *, json, timeout):
        # Match the successful real Ollama body observed in the sealed pilot.
        body = {'embedding': [3., 4., 1.]}
        transport._record('embedding', json, body)
        return SimpleNamespace(text='{"embedding":[3.0,4.0,1.0]}', raise_for_status=lambda: None)
    with patch.object(contract,'load_private_env',return_value=environment()),\
         patch('responsivegpt.infrastructure.llm_jiekou.OpenAI',side_effect=lambda **k:fake_sdk(root,**k)),\
         patch('responsivegpt.infrastructure.embed_ollama.requests.Session',side_effect=lambda:SimpleNamespace(post=embed)):
        yield

def fixture_worker(pipe,root,run_id,identity_hash,config,fault_spec=None):
    def deny(*a,**k):raise AssertionError('No real socket in cloud-development fixture worker')
    socket.socket.connect=deny;socket.socket.connect_ex=deny;socket.create_connection=deny
    with mocked_clients(root):runtime.slow_worker(pipe,root,run_id,identity_hash,config,fault_spec)

class FixtureSlowProcess(runtime.G6SlowProcess):entry=staticmethod(fixture_worker)
class FixtureRunner(CloudDevelopmentRunner):worker_type=FixtureSlowProcess

_EXPOSURE=None
def prepared(tmp,arm='full_history_direct',*,attempts=None):
    global _EXPOSURE
    if _EXPOSURE is None:
        # Retest the same engineering fixture against its pre-run exposure
        # snapshot. A live inventory already includes this retained fixture.
        fixture = (contract.ROOT / 'docs/verification/20261109_g6_cloud_entry_v1'
                   / 'offline-final/fixtures/g6_cloud_raw/full_history_direct/declared-inputs')
        _EXPOSURE = (json.loads((fixture / 'exposure-index.json').read_text()),
                     json.loads((cli.POOL / 'pool.json').read_text()))
    output=Path(tmp)/'study'
    with patch.object(contract,'load_private_env',return_value=environment()),patch.object(cli,'collect_exposure',return_value=copy.deepcopy(_EXPOSURE)),\
         patch.object(cli,'SEED','ResponsiveGPT|G6|engineering-fixtures-only|20261109'):
        cli.prepare(output,units=1)
    path=output/'development-plan.json'
    if attempts is not None:
        plan=json.loads(path.read_text())
        for slot in plan['slots']:slot['public_execution']['run_limits']['max_attempts']=attempts
        plan['budgets']['max_attempts']=len(plan['slots'])*attempts
        atomic_json(path,plan)
    cli.authorize(path,approved_sha256=contract.sha(path),approval_text='Synthetic fixture authorization; no real inference permitted')
    plan=json.loads(path.read_text());slot=next(s for s in plan['slots'] if s['arm']==arm)
    cfg=cli.slot_config(path,output/'authorization.json',slot['slot_id'])
    targets=json.loads((output/plan['targets']).read_text())['targets_by_unit'][slot['unit_id']]
    return output,path,cfg,targets

def save_plan(path,plan):atomic_json(path,plan)

def retain_run(root,label):
    evidence=os.environ.get('RESPONSIVEGPT_TEST_EVIDENCE')
    if evidence:
        destination=Path(evidence)/'g6_cloud_raw'/label
        shutil.copytree(root,destination)
        inputs=destination/'declared-inputs';inputs.mkdir()
        for source in root.parent.parent.glob('*.json'):shutil.copy2(source,inputs/source.name)

class AuthorizationTests(unittest.TestCase):
    def test_calibration_prepares_exact_seven_units_all_arms_and_retains_approval_boundary(self):
        with TemporaryDirectory() as tmp:
            prepared(tmp)
            output = Path(tmp)/'calibration'
            with patch.object(contract,'load_private_env',return_value=environment()), \
                 patch.object(cli,'collect_exposure',return_value=copy.deepcopy(_EXPOSURE)):
                cli.prepare(output,units=contract.CALIBRATION_UNITS,calibration=True)
            path = output/'development-plan.json'
            plan = contract.validate_plan(path)
            self.assertEqual(35,len(plan['slots']))
            self.assertEqual(contract.CALIBRATION_SCOPE,plan['scope'])
            self.assertEqual(contract.CONTINUATION_STOP_POLICY,plan['stop_policy'])
            self.assertEqual(dict(max_attempts=21000,max_tokens=70000000,max_wall_time_s=63000,
                                  max_parallel_slots=1,max_execution_processes=2),plan['budgets'])
            self.assertFalse((output/'authorization.json').exists())
            with self.assertRaises(PermissionError):
                contract.validate_authorization(path,output/'authorization-request.json')
            for unit in {slot['unit_id'] for slot in plan['slots']}:
                self.assertEqual(list(contract.ARMS),[slot['arm'] for slot in plan['slots'] if slot['unit_id']==unit])
            for altered in (dict(plan,scope='PUBLIC_SIMULATED_G6_DEVELOPMENT_NOT_G7',stop_policy=contract.STOP_POLICY),
                            dict(plan,slots=plan['slots'][:-1]),
                            dict(plan,budgets=dict(plan['budgets'],max_tokens=70000001))):
                atomic_json(path,altered)
                with self.assertRaises(PermissionError):
                    contract.validate_plan(path)

    def test_all_calibration_arms_share_control_contract_and_cache_retains_snapshot_identity(self):
        requests = []
        expected = dict(schema_version='responsivegpt_contracts_v1',decision_id='episode:0:frame:0',
                        user_id='fixture-user',snapshot_hash='a'*64)
        for arm in contract.ARMS:
            with self.subTest(arm=arm), TemporaryDirectory() as tmp:
                output,_,cfg,_ = prepared(tmp,arm)
                root=output/'runs'/cfg['g6_binding']['slot_id']
                root.mkdir(parents=True)
                with mocked_clients(root):
                    model,_,_,ledger,_=runtime.model_components(root,'fixture','fixture',cfg,role='fast')
                    try:
                        with model.usage_context('reactive'):
                            first=model.complete_json('fixture','observation'+control_prompt(expected))
                            self.assertEqual({**expected,'longitudinal_bias_mps2':0.0},first)
                            request=json.loads(ledger.rows()[0]['request'])
                            requests.append(request)
                            other=dict(expected,snapshot_hash='b'*64)
                            second=model.complete_json('fixture','observation'+control_prompt(other))
                            self.assertEqual(other['snapshot_hash'],second['snapshot_hash'])
                            cached=model.complete_json('fixture','observation'+control_prompt(expected))
                            self.assertEqual(first,cached)
                            self.assertEqual(2,len(ledger.rows()))
                            self.assertTrue(model.last_cache_hit)
                    finally:
                        model.client.close()
                        ledger.close()
        self.assertTrue(all(request==requests[0] for request in requests))
        retain('g6_cloud_v7_common_output.json',dict(arms=list(contract.ARMS),snapshot_cache_check='PASS',requests_identical=True))

    def test_continuation_binds_missing_controls_new_ids_inputs_and_caps(self):
        with TemporaryDirectory() as tmp:
            output = Path(tmp)
            path = output / 'development-plan.json'
            origin, source, slots = contract.v5_pair_completion()
            raw = contract.ROOT / 'docs/verification/20261111_g6_cloud_live_v5/raw'
            for key in ('split', 'targets', 'exposure_index'):
                shutil.copy2(raw / source[key], output / source[key])
            plan = dict(source, schema_version=contract.VERSION, scope=contract.CONTINUATION_SCOPE,
                        stop_policy=contract.CONTINUATION_STOP_POLICY, continuation=origin, slots=slots,
                        execution_path=str(path.resolve()), source_sha256=contract.source_hashes(),
                        budgets=dict(source['budgets'], max_attempts=1200, max_tokens=4000000,
                                     max_wall_time_s=3600))
            save_plan(path, plan)
            self.assertEqual(2, len(contract.validate_plan(path)['slots']))
            for changed in (dict(plan, slots=[source['slots'][1], *slots[1:]]),
                            dict(plan, slots=[dict(slots[0], slot_id=origin['source_slot_ids'][0]), slots[1]]),
                            dict(plan, targets_sha256='0' * 64),
                            dict(plan, stop_policy=contract.STOP_POLICY),
                            dict(plan, budgets=dict(plan['budgets'], max_tokens=20000000))):
                save_plan(path, changed)
                with self.assertRaises(PermissionError):
                    contract.validate_plan(path)

    def test_replay_sealed_contract_failures_and_preserve_raw_responses(self):
        archive = contract.ROOT / 'docs/verification/20261111_g6_cloud_live_v5'
        manifest = json.loads((archive/'manifest.json').read_text())
        counts = Counter()
        for arm in sorted(contract.CONTROL_OUTPUT_ARMS):
            source = archive/'raw/runs'/f'dev-cloud-v1-0002__{arm}'/'requests.sqlite'
            self.assertEqual(manifest['files'][str(source.relative_to(archive))], contract.sha(source))
            with contextlib.closing(sqlite3.connect(source.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
                events = db.execute("SELECT context,request,response FROM attempts WHERE state='invalid_response'").fetchall()
            self.assertEqual(3, len(events))
            with TemporaryDirectory() as tmp:
                output, _, cfg, _ = prepared(tmp,arm)
                root = output/'runs'/cfg['g6_binding']['slot_id']
                root.mkdir(parents=True)
                with mocked_clients(root):
                    model, _, _, ledger, _ = runtime.model_components(root,'fixture','fixture',cfg,role='fast')
                    try:
                        for context, request, response in events:
                            system, user = [msg['content'] for msg in json.loads(request)['messages']]
                            body = json.loads(json.loads(response)['provider_response']['choices'][0]['message']['content'])
                            with model.usage_context(context):
                                if context == 'preference':
                                    task = json.loads(user)['task']
                                    system = system.rsplit('\n[Validated cloud preference output contract v1]',1)[0]
                                    with self.assertRaisesRegex(ValueError,'Invalid UpdateProposal fields'):
                                        validate_output(task,body)
                                    with patch.object(model.client.chat.completions,'create',return_value=self.sdk_body(body)):
                                        accepted = model.complete_json(system,user)
                                    validate_output(task,accepted)
                                    self.assertEqual({k:v for k,v in body['proposal'].items() if k!='scope'},accepted['proposal'])
                                    stored = ledger.rows()[-1]
                                    self.assertEqual(body,json.loads(json.loads(stored['response'])['provider_response']['choices'][0]['message']['content']))
                                    self.assertEqual(json.loads(request),json.loads(stored['request']))
                                    if not counts[context]:
                                        contradictory = copy.deepcopy(body)
                                        contradictory['proposal']['scope'] = 'temporary'
                                        with patch.object(model.client.chat.completions,'create',return_value=self.sdk_body(contradictory)):
                                            rejected = model.complete_json(system,user+'\n')
                                        with self.assertRaises(ValueError):
                                            validate_output(task,rejected)
                                else:
                                    expected = json.loads(user.rsplit('\n',1)[-1])
                                    with self.assertRaises(ValueError):
                                        validate_control_proposal(body,expected)
                                    # A stale legacy identity is still rejected. The new wire shape
                                    # gives the provider no fields in which to claim an identity.
                                    if not counts[context]:
                                        with patch.object(model.client.chat.completions,'create',return_value=self.sdk_body(body)):
                                            with self.assertRaisesRegex(ValueError,'Invalid bias-only response fields'):
                                                model.complete_json(system,user)
                                    fresh_user = user.removesuffix(control_prompt(expected)) + '\nfixture variant' + control_prompt(expected)
                                    bias = {'longitudinal_bias_mps2':body['longitudinal_bias_mps2']}
                                    with patch.object(model.client.chat.completions,'create',return_value=self.sdk_body(bias)) as send:
                                        accepted = model.complete_json(system,fresh_user)
                                    self.assertEqual({**expected,**bias},validate_control_proposal(accepted,expected))
                                    self.assertIn(expected['snapshot_hash'],send.call_args.kwargs['messages'][-1]['content'])
                                counts[context]+=1
                    finally:
                        model.client.close()
                        ledger.close()
        self.assertEqual(dict(preference=3,reactive=3),dict(counts))
        retain('g6_cloud_v5_response_regression.json',dict(replayed=counts,real_model_calls=0))

    @staticmethod
    def sdk_body(body):
        return SimpleNamespace(model='gpt-5.2',
            usage=SimpleNamespace(prompt_tokens=6,completion_tokens=4,total_tokens=10),
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(body)),finish_reason='stop')])

    def test_copying_plan_and_receipt_cannot_allocate_another_batch(self):
        with TemporaryDirectory() as tmp:
            output, path, cfg, targets = prepared(tmp)
            duplicate = Path(tmp) / 'duplicate'
            shutil.copytree(output, duplicate)
            with self.assertRaisesRegex(PermissionError, 'canonical execution path'):
                contract.validate_authorization(duplicate / path.name, duplicate / 'authorization.json')
            self.assertFalse((duplicate / 'batch-started.json').exists())

    def test_draft_requires_explicit_exact_hash_approval_and_old_pilot_stays_300(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp)
            with self.assertRaises(PermissionError):cli.authorize(path,approved_sha256='0'*64,approval_text='x')
            with self.assertRaises((PermissionError,ValueError)):execution_config(**cfg)
            with self.assertRaises(PermissionError):contract.validate_authorization(path,output/'authorization-request.json')
            self.assertFalse(json.loads(path.read_text())['real_model_calls_authorized'])
            self.assertFalse((output/'runs').exists())

    def test_model_scope_and_aggregate_budgets_cannot_expand(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp);original=json.loads(path.read_text())
            for mutate in [lambda p:p['binding'].update(chat_model='gpt-4.1'),lambda p:p['budgets'].update(max_tokens=999999999),
                lambda p:p['slots'][0]['public_execution'].update(max_frames=901),lambda p:p['slots'][0]['public_execution']['run_limits'].update(max_attempts=601),
                lambda p:p['slots'][0].update(api_key='forbidden'),lambda p:p['slots'].append(p['slots'][0])]:
                plan=copy.deepcopy(original);mutate(plan);save_plan(path,plan)
                with self.assertRaises(PermissionError):contract.validate_plan(path)
            save_plan(path,original)

    def test_source_and_target_input_drift_rejected_before_owned_run(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp);root=output/'runs'/cfg['g6_binding']['slot_id']
            with patch.object(contract,'source_hashes',return_value={}):
                with self.assertRaises(PermissionError):contract.validate_config(cfg,root)
            target=output/'evaluation-inputs.json';data=json.loads(target.read_text());uid=next(iter(data['targets_by_unit']))
            next(iter(data['targets_by_unit'][uid].values()))['following_margin_s']+=.01;atomic_json(target,data)
            with self.assertRaises(PermissionError):FixtureRunner(root,cfg,z)
            self.assertFalse(root.exists())

    def test_wrong_root_resume_and_hidden_target_substitution_rejected_before_files(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp);root=output/'runs'/cfg['g6_binding']['slot_id']
            for target,resume,where in [(z,True,root),({},False,root),(z,False,output/'other')]:
                with self.assertRaises(PermissionError):FixtureRunner(where,cfg,target,resume=resume)
                self.assertFalse(where.exists())

    def test_environment_model_endpoint_embedding_and_digest_drift_rejected(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp)
            for key,value in [('PRIMARY_MODEL','other'),('G6_JIEKOU_BASE_URL','https://api.jiekou.ai/openai'),('OLLAMA_BASE_URL','http://localhost:11435'),
                ('OLLAMA_EMBED_MODEL','other'),('OLLAMA_EMBED_DIGEST','b'*64)]:
                env=environment();env[key]=value
                with patch.object(contract,'load_private_env',return_value=env):
                    with self.assertRaises(PermissionError):contract.settings_for(cfg)

    def test_development_prefix_is_independent_and_prepare_is_not_execution(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp);p=contract.validate_plan(path)
            exposure=json.loads((output/p['exposure_index']).read_text());split=json.loads((output/p['split']).read_text())
            for u in split['units']:
                self.assertNotIn(u['target_fingerprint'],exposure['holdout_target_fingerprints'])
                self.assertFalse(set(u['context_fingerprints'])&set(exposure['holdout_context_fingerprints']))
            self.assertEqual(1,split['independent_units']);self.assertIsNone(split['formal_N'])
            self.assertEqual(3000,p['budgets']['max_attempts']);self.assertEqual(10000000,p['budgets']['max_tokens'])
            self.assertFalse((output/'runs').exists())

class RuntimeTests(unittest.TestCase):
    def test_sdk_disables_redirect_and_environment_proxy(self):
        model = runtime.DevelopmentChatModel(api_key='synthetic-only',
            base_url='https://fixture.invalid/openai', primary_model='gpt-5.2',
            fallback_model=None, max_retries=0)
        try:
            self.assertFalse(model.client._client.follow_redirects)
            self.assertFalse(model.client._client.trust_env)
            self.assertEqual(model.client.timeout.connect, 5)
            self.assertEqual(model.client.timeout.read, model.timeout_s)
        finally:
            model.client.close()

    def test_other_four_matched_arms_finish_on_actual_cloud_path_without_network(self):
        results=[]
        for arm in ('fixed_profile','transparent_update','respond_pattern_plus_transparent','full'):
            with self.subTest(arm=arm),TemporaryDirectory() as tmp:
                output,path,cfg,z=prepared(tmp,arm=arm);root=output/'runs'/cfg['g6_binding']['slot_id']
                with mocked_clients(root):
                    runner=FixtureRunner(root,cfg,z)
                    try:
                        result=runner.run();self.assertTrue(result['technical_complete'],result['status']);self.assertEqual(900,result['source_frames'])
                        self.assertEqual(300,result['frozen_state_checks']);self.assertTrue(result['frozen_store_unchanged'])
                        self.assertEqual(8,runner.freeze_capsule['table_counts']['feedback']);self.assertEqual(0,result['cost']['unresolved_requests'])
                        if arm in ('transparent_update','respond_pattern_plus_transparent'):
                            approvals=[json.loads(x) for x in (root/'g6-local-approvals.jsonl').read_text().splitlines()]
                            self.assertEqual(8,len(approvals));self.assertTrue(all(x['source']=='deterministic_transparent_approval_not_LLM' for x in approvals))
                        results.append(dict(arm=arm,summary=result,capsule=runner.freeze_capsule))
                    finally:runner.close();retain_run(root,arm)
        retain('g6_cloud_four_other_arms_900.json',dict(results=results,real_network_calls=0,scope='SDK/HTTP mocks only; not model-effect evidence'))

    def test_real_factories_use_separate_sdk_clients_one_ledger_and_no_fixture_backend(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp);root=output/'runs'/cfg['g6_binding']['slot_id'];root.mkdir(parents=True)
            with mocked_clients(root):
                one=runtime.model_components(root,'owner','identity',cfg,role='fast');two=runtime.model_components(root,'owner','identity',cfg,role='slow')
                try:
                    self.assertIsNot(one[0].client,two[0].client);self.assertIsNot(one[3].db,two[3].db)
                    self.assertEqual(one[3].path,two[3].path);self.assertEqual(0,one[0].max_retries);self.assertIsNone(one[0].fallback_model)
                    self.assertIsInstance(one[0],runtime.DevelopmentChatModel)
                finally:one[3].close();two[3].close()

    def test_native_900_frame_worker_and_frozen_history_share_one_budget(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp);root=output/'runs'/cfg['g6_binding']['slot_id']
            with mocked_clients(root):
                runner=FixtureRunner(root,cfg,z)
                try:
                    result=runner.run();self.assertTrue(result['technical_complete'],result['status']);self.assertEqual(900,result['source_frames'])
                    self.assertEqual('DEVELOPMENT_ONLY',result['formal_result_eligibility']);self.assertEqual(300,result['frozen_state_checks'])
                    capsule=runner.freeze_capsule;self.assertTrue(result['frozen_store_unchanged']);self.assertEqual(8,capsule['table_counts']['feedback'])
                    self.assertEqual(cfg['run_limits'],capsule['run_limits']);self.assertEqual(1,runner.ledger.db.execute('SELECT count(*) FROM owner').fetchone()[0])
                    histories=[]
                    for row in runner.ledger.db.execute("SELECT request FROM attempts WHERE context='reactive'"):
                        text=json.loads(row['request'])['messages'][-1]['content']
                        view,_=json.JSONDecoder().raw_decode(text.split('[Complete Controlled Feedback History; no truncation]\n',1)[1])
                        if view['source_time_s']>=120:histories.append(view)
                    self.assertEqual(60,len(histories));self.assertTrue(all(h['item_count']==8 for h in histories))
                    with runner.evaluations.db() as db:
                        deliveries=[json.loads(r[0]) for r in db.execute("SELECT result FROM deliveries WHERE decision_id LIKE 'episode:2:%'")]
                    self.assertEqual(4,len(deliveries));self.assertTrue(all(r['status']=='withheld_frozen_evaluation' for r in deliveries))
                    self.assertEqual(0,result['cost']['unresolved_requests']);self.assertGreater(result['cost']['attempts'],capsule['cost_before_frozen']['attempts'])
                    accounting = cli.ledger_cost(runner.ledger.path, embedding_model='fixture-embed')
                    self.assertGreater(accounting['local_embedding_unmetered'], 0)
                    self.assertEqual(accounting['local_embedding_reserved_tokens'], result['cost']['reserved_tokens'])
                    self.assertEqual(accounting['unknown_usage_requests'], 0)
                    self.assertEqual(2,len({json.loads(line)['pid'] for line in (root/'provider_calls.jsonl').read_text().splitlines()}))
                    retain('g6_cloud_actual_sdk_fixture_900.json',dict(summary=result,capsule=capsule,frozen_history=histories[0],deliveries=deliveries,accounting=accounting,
                        test_transport='deterministic SDK and HTTP mocks; zero network, not real model evidence'))
                finally:runner.close();retain_run(root,'full_history_direct')

    def test_budget_stop_retains_reservations_and_never_claims_900(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp,attempts=1);root=output/'runs'/cfg['g6_binding']['slot_id']
            with mocked_clients(root):
                runner=FixtureRunner(root,cfg,z)
                try:
                    result=runner.run();self.assertEqual('budget_stop',result['status']);self.assertFalse(result['technical_complete'])
                    self.assertEqual(1,result['cost']['attempts']);retain('g6_cloud_budget_stop.json',result)
                finally:runner.close()

    def test_unknown_attempt_blocks_next_send_and_accounting_keeps_full_reservation(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp);root=output/'runs'/cfg['g6_binding']['slot_id'];root.mkdir(parents=True)
            with mocked_clients(root):
                model,_,_,ledger,_=runtime.model_components(root,'owner','identity',cfg,role='fast')
                try:
                    def fail(**kwargs):
                        request = httpx.Request('POST', contract.G6_BASE_URL + '/chat/completions')
                        raise APITimeoutError(request=request) from httpx.ReadTimeout('synthetic', request=request)
                    model.client.chat.completions.create=fail
                    with self.assertRaisesRegex(RequestUnresolved, 'APITimeoutError'):
                        model.complete_json('public','first')
                    before=ledger.summary();self.assertEqual(1,before['unresolved_requests']);self.assertGreater(before['reserved_tokens'],0)
                    detail=ledger.db.execute("SELECT detail FROM events WHERE state='unknown'").fetchone()[0]
                    self.assertEqual('APITimeoutError',json.loads(detail)['error_class'])
                    trace = json.loads((root/'g6-transport-errors.jsonl').read_text())
                    self.assertEqual(['APITimeoutError', 'ReadTimeout'], trace['exception_classes'])
                    with self.assertRaises(RequestUnresolved):model.complete_json('public','different operation')
                    cost=cli.ledger_cost(ledger.path);self.assertEqual(1,cost['attempts']);self.assertEqual(before['reserved_tokens'],cost['reserved_tokens'])
                    self.assertEqual(1,cost['unresolved_requests']);retain('g6_cloud_unknown_preserved.json',dict(ledger=before,accounting=cost))
                finally:ledger.close()

    def test_missing_usage_and_model_mismatch_keep_raw_and_never_fallback(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp);root=output/'runs'/cfg['g6_binding']['slot_id'];root.mkdir(parents=True)
            with mocked_clients(root):
                model,_,_,ledger,_=runtime.model_components(root,'owner','identity',cfg,role='fast')
                try:
                    model.client.chat.completions.create=lambda **k:SimpleNamespace(model='another-model',usage=None,choices=[SimpleNamespace(message=SimpleNamespace(content='{}'))])
                    with self.assertRaises(ValueError):model.complete_json('public','public')
                    row=ledger.rows()[0];self.assertEqual('invalid_response',row['state']);self.assertIn('another-model',row['response'])
                    self.assertEqual('unknown',row['usage_status']);self.assertGreater(ledger.summary()['reserved_tokens'],0)
                    with self.assertRaises(RequestUnresolved):model.complete_json('public','second')
                    self.assertEqual(2,len(ledger.rows()));self.assertEqual('prepared',ledger.rows()[-1]['state'])
                    self.assertIsNone(ledger.rows()[-1]['response'])
                finally:ledger.close()

    def test_wall_and_three_invalid_guard_prevent_new_sends(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp);root=output/'runs'/cfg['g6_binding']['slot_id'];root.mkdir(parents=True)
            with mocked_clients(root):
                model,_,_,ledger,_=runtime.model_components(root,'owner','identity',cfg,role='fast')
                try:
                    deadline=json.loads((root/'g6-deadline.json').read_text())
                    with patch.object(contract,'wall_seconds',return_value=deadline['deadline_wall_s']+1):
                        with self.assertRaises(LLMBudgetExceeded):model.complete_json('public','wall')
                    self.assertEqual('prepared',ledger.rows()[0]['state'])
                    self.assertGreater(ledger.summary()['reserved_tokens'],0)
                finally:ledger.close()
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp);root=output/'runs'/cfg['g6_binding']['slot_id'];root.mkdir(parents=True)
            with mocked_clients(root):
                model,_,_,ledger,_=runtime.model_components(root,'owner','identity',cfg,role='fast')
                invalid=SimpleNamespace(model='gpt-5.2',usage=SimpleNamespace(prompt_tokens=1,completion_tokens=1,total_tokens=2),
                    choices=[SimpleNamespace(finish_reason='stop',message=SimpleNamespace(content='not-json'))])
                try:
                    with patch.object(model.client.chat.completions,'create',return_value=invalid) as send:
                        for i in range(3):
                            with self.assertRaises(ValueError):model.complete_json('public',str(i))
                        with self.assertRaises(LLMBudgetExceeded):model.complete_json('public','stop')
                        self.assertEqual(3,send.call_count)
                    self.assertEqual(3,ledger.summary()['protocol_failures']);self.assertEqual('prepared',ledger.rows()[-1]['state'])
                    retain('g6_cloud_three_invalid_stop.json',ledger.summary())
                finally:ledger.close()

    def test_embedding_digest_failure_precedes_runner_or_model_send(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp)
            response=SimpleNamespace(status_code=200,json=lambda:dict(models=[dict(name='fixture-embed:latest',digest='b'*64)]))
            with patch.object(contract,'load_private_env',return_value=environment()),patch.object(cli,'cloud_gateway_preflight',return_value={}),\
                 patch.object(cli,'require_external_power',return_value={'source':'AC Power','battery_percent':80}),\
                 patch('requests.Session.get',return_value=response) as request:
                with self.assertRaises(PermissionError):cli.check_readiness(contract.validate_plan(path))
                self.assertFalse(request.call_args.kwargs['allow_redirects'])
            self.assertFalse((output/'runs').exists())

class BatchTests(unittest.TestCase):
    def test_gateway_probe_uses_credential_free_head(self):
        calls = []
        def respond(request):
            calls.append(request)
            self.assertEqual('HEAD', request.method)
            self.assertEqual(contract.G6_BASE_URL + '/chat/completions', str(request.url))
            self.assertNotIn('authorization', request.headers)
            self.assertEqual(b'', request.content)
            return httpx.Response(404)
        client = httpx.Client(transport=httpx.MockTransport(respond), trust_env=False)
        with patch.object(runtime, 'direct_http_client', return_value=client):
            self.assertEqual(404, runtime.cloud_gateway_preflight(contract.G6_BASE_URL)['http_status'])
        self.assertEqual(1, len(calls))

    def test_gateway_failure_precedes_batch_claim_and_process(self):
        with TemporaryDirectory() as tmp:
            output, path, cfg, targets = prepared(tmp)
            for status in (None, 307, 403, 503):
                with self.subTest(status=status):
                    def respond(request):
                        if status is None:
                            raise httpx.ConnectTimeout('synthetic', request=request)
                        return httpx.Response(status, headers={'Location': 'https://fixture.invalid/'})
                    client = httpx.Client(transport=httpx.MockTransport(respond), follow_redirects=False)
                    with patch.object(cli,'gate',return_value={}), patch.object(contract,'load_private_env',return_value=environment()), \
                         patch.object(cli,'require_external_power',return_value={'source':'AC Power','battery_percent':80}), \
                         patch.object(runtime,'direct_http_client',return_value=client), patch.object(cli.subprocess,'Popen') as launch:
                        with self.assertRaises(PermissionError):
                            cli.execute_batch(path,output/'authorization.json')
                    launch.assert_not_called()
                    self.assertFalse((output/'batch-started.json').exists())
                    self.assertFalse((output/'runs').exists())

    def test_failed_first_slot_stops_batch_retains_all_remaining_and_cannot_repeat(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp)
            process=SimpleNamespace(wait=lambda **k:2,pid=999999)
            def launch_first(*args, **kwargs):
                records = json.loads((output / 'batch-status.json').read_text())['runs']
                self.assertEqual('STARTED_WITHOUT_FINAL_STATUS', records[0]['status'])
                self.assertEqual(['NOT_STARTED'] * 4, [r['status'] for r in records[1:]])
                return process
            with patch.object(cli,'gate',return_value={'fixture':True}),patch.object(cli,'check_readiness',return_value={'fixture':True}),\
                 patch.object(cli,'hold_awake',return_value=contextlib.nullcontext({'fixture':True})),patch.object(cli,'verify_awake'),\
                 patch.object(cli.subprocess,'Popen',side_effect=launch_first) as launch:
                self.assertEqual(2,cli.execute_batch(path,output/'authorization.json'));self.assertEqual(1,launch.call_count)
            records=json.loads((output/'batch-status.json').read_text())['runs']
            self.assertEqual(5,len(records));self.assertEqual('FAILED',records[0]['status'])
            self.assertTrue(all(x['status']=='NOT_STARTED_BATCH_STOP' for x in records[1:]))
            with self.assertRaises((PermissionError,FileExistsError)):cli.execute_batch(path,output/'authorization.json')
            retain('g6_cloud_batch_fail_stop.json',dict(runs=records))

    def test_external_wall_watchdog_terminates_owned_process_group(self):
        with TemporaryDirectory() as tmp:
            output,path,cfg,z=prepared(tmp);plan=json.loads(path.read_text());plan['binding']['max_wall_time_s']=2
            plan['budgets']['max_wall_time_s']=10;atomic_json(path,plan)
            auth=output/'authorization.json';approval=json.loads(auth.read_text());approval.update(plan_sha256=contract.sha(path),budgets=plan['budgets']);atomic_json(auth,approval)
            root=output/'runs'/plan['slots'][0]['slot_id'];helper=Path(tmp)/'owned_hang.py'
            helper.write_text('''import os,signal,subprocess,sys,time
from pathlib import Path
root=Path(sys.argv[1]);root.mkdir(parents=True,exist_ok=True)
role='slow' if len(sys.argv)>2 else 'fast'
ledger=None
def terminate(*args):
    if ledger is not None:ledger.close()
    (root/(role+'-terminated')).write_text(str(os.getpid()))
    raise SystemExit(0)
signal.signal(signal.SIGTERM,terminate)
if role=='fast':
    from responsivegpt.infrastructure.request_ledger import RequestLedger
    ledger=RequestLedger(root/'requests.sqlite',run_id='fixture-owned',identity_hash='fixture',run_limits=dict(max_attempts=600,max_tokens=2000000,stop_on_unresolved=True))
    row=ledger.prepare(logical_key='one',context='reactive',phase='reactive',identity={},request={},reservation=12345,model='synthetic-only')
    ledger.dispatch(row['attempt_id'])
    subprocess.Popen([sys.executable,__file__,str(root),'slow'])
(root/(role+'-ready')).write_text(str(os.getpid()))
time.sleep(30)
''')
            real_popen=cli.subprocess.Popen
            owned = []
            def launch(command,**kwargs):
                kwargs['env'].update(PYTHONPATH=str(contract.ROOT/'src'))
                process = real_popen([sys.executable,str(helper),str(root)],**kwargs)
                owned.append(process)
                return process
            with patch.object(cli,'gate',return_value={'fixture':True}),patch.object(cli,'check_readiness',return_value={'fixture':True}),\
                 patch.object(cli,'hold_awake',return_value=contextlib.nullcontext({'fixture':True})),patch.object(cli,'verify_awake'),\
                 patch.object(cli.subprocess,'Popen',side_effect=launch):
                self.assertEqual(2,cli.execute_batch(path,auth))
            report=json.loads((output/'batch-status.json').read_text());first=report['runs'][0]
            self.assertEqual('INTERRUPTED_WALL_LIMIT',first['status']);self.assertTrue((root/'fast-terminated').exists());self.assertTrue((root/'slow-terminated').exists())
            self.assertEqual(12345,first['cost']['reserved_tokens']);self.assertEqual(1,first['cost']['unresolved_requests'])
            self.assertTrue(all(r['status']=='NOT_STARTED_BATCH_STOP' for r in report['runs'][1:]))
            cli.require_group_exit(owned[0])
            retain('g6_cloud_actual_process_group_wall_stop.json',dict(report=report,fast_terminated=(root/'fast-terminated').read_text(),slow_terminated=(root/'slow-terminated').read_text(),
                fixture='Actual owned process group; synthetic ledger dispatch, no network or real billing'))
            retain_run(root,'wall-interrupt')

    def test_continuation_runs_next_slot_after_bounded_unknown_and_stops_if_accounting_exceeds_cap(self):
        with TemporaryDirectory() as tmp:
            output, path, _, _ = prepared(tmp)
            auth = output/'authorization.json'
            plan = json.loads(path.read_text())
            plan['stop_policy'] = contract.CONTINUATION_STOP_POLICY
            plan['slots'] = plan['slots'][:3]
            started = []

            def launch(command, **kwargs):
                slot = command[-1]
                started.append(slot)
                root = output/'runs'/slot
                root.mkdir(parents=True)
                ledger = RequestLedger(root/'requests.sqlite', run_id=slot, identity_hash='fixture')
                reservation = 10458 if len(started)==1 else 2000001
                row = ledger.prepare(logical_key='once', context='planning', phase='planning',
                                     identity={}, request={}, reservation=reservation, model='synthetic')
                ledger.dispatch(row['attempt_id'])
                ledger.record_unknown(row['attempt_id'], TimeoutError('synthetic'))
                ledger.close()
                return SimpleNamespace(pid=999999, wait=lambda **_: 2)

            with patch.object(contract,'validate_authorization'), patch.object(cli,'verify_awake'), \
                 patch.object(cli,'require_group_exit'), patch.object(cli.subprocess,'Popen',side_effect=launch):
                self.assertEqual(2, cli.execute_ready_batch(path, auth, plan, {}, {}))
            report = json.loads((output/'batch-status.json').read_text())
            first, second, third = report['runs']
            self.assertEqual(started, [first['slot_id'], second['slot_id']])
            self.assertEqual(['FAILED','ACCOUNTING_BUDGET_EXCEEDED','NOT_STARTED_BATCH_STOP'],
                             [first['status'],second['status'],third['status']])
            self.assertEqual(10458, first['cost']['reserved_tokens'])
            self.assertEqual(1, first['cost']['unresolved_requests'])
            retain('g6_cloud_continuation_isolation.json',report)

    def test_sleep_assertion_failure_precedes_batch_claim(self):
        with TemporaryDirectory() as tmp:
            output, path, _, _ = prepared(tmp)
            with patch.object(cli,'gate'), patch.object(cli,'check_readiness'), \
                 patch.object(cli,'hold_awake',side_effect=PermissionError('fixture assertion failure')), \
                 patch.object(cli.subprocess,'Popen') as launch:
                with self.assertRaisesRegex(PermissionError, 'fixture assertion failure'):
                    cli.execute_batch(path, output/'authorization.json')
            launch.assert_not_called()
            self.assertFalse((output/'batch-started.json').exists())

    def test_sleep_detection_rejects_further_dispatch(self):
        with patch.object(host_runtime, 'sleep_offset', return_value=3):
            with self.assertRaisesRegex(RequestUnresolved, 'Host suspend detected'):
                host_runtime.verify_awake({'initial_sleep_offset_s': 0})

    def test_watchdog_uses_suspend_inclusive_deadline_after_wait(self):
        command = ['fixture']
        with patch.object(cli, 'verify_awake'), patch.object(cli, 'wall_seconds', side_effect=[0, 10]):
            with patch.object(SimpleNamespace(wait=None), 'wait',
                              side_effect=subprocess.TimeoutExpired(command, .5)) as wait:
                process = SimpleNamespace(wait=wait)
                with self.assertRaises(subprocess.TimeoutExpired):
                    cli.wait_for_slot(process, 8, {}, command)
                wait.assert_called_once_with(timeout=.5)
