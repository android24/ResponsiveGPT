"""Real SDK clients, one request ledger and one owned worker for G6 development."""
import json,multiprocessing as mp,os,time
from pathlib import Path
import httpx
from openai import APIConnectionError
from . import execution_components as common
from . import g6_native_routing as routing
from .g6_cloud_contract import G6_BASE_URL, G6_CONNECT_TIMEOUT_S, settings_for,validate_config,RequestGuard
from .control_proposal import control_prompt, validate_control_proposal
from .g6_matched_controls_v2 import ARMS
from .preference_committer import PROPOSAL_FIELDS
from .g6_host_runtime import wall_seconds
from .cloud_pilot import CloudChatModel
from .execution_worker import SlowProcess
from .slow_tasks import SlowTaskStore,execute_slow_task
from ..infrastructure.atomic_io import atomic_json,append_json_record
from ..infrastructure.request_ledger import RequestUnresolved,raw_json

def direct_http_client(timeout_s):
    timeout = httpx.Timeout(timeout_s, connect=min(timeout_s, G6_CONNECT_TIMEOUT_S))
    return httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False, verify=True)


def cloud_gateway_preflight(base_url):
    if base_url != G6_BASE_URL:
        raise PermissionError('Unbound G6 gateway')
    url = base_url + '/chat/completions'
    started = time.monotonic()
    try:
        with direct_http_client(G6_CONNECT_TIMEOUT_S) as client:
            response = client.head(url)
    except httpx.HTTPError as exc:
        raise PermissionError(f'G6 gateway reachability check failed ({type(exc).__name__})') from None
    # The documented route handles POST. HEAD can reach the gateway and still
    # be rejected by authentication or method routing.
    if not (200 <= response.status_code < 300 or response.status_code in (401, 404, 405)):
        raise PermissionError(f'G6 gateway preflight rejected HTTP {response.status_code}')
    return dict(url=url, method='HEAD', http_status=response.status_code,
                elapsed_ms=round((time.monotonic()-started)*1000, 1),
                direct=True, connect_timeout_s=G6_CONNECT_TIMEOUT_S, metadata_only=True)


class DevelopmentChatModel(CloudChatModel):
    def __init__(self, *, arm=None, **kwargs):
        super().__init__(**kwargs)
        self.arm = arm
        original = self.client
        transport = direct_http_client(self.timeout_s)
        try:
            self.client = original.with_options(http_client=transport, timeout=transport.timeout)
        except BaseException:
            transport.close()
            raise
        finally:
            original.close()

    def complete_json(self, system, user):
        if self.arm in ARMS and self._usage_context == 'reactive':
            return self.complete_bound_control(system, user)
        output = super().complete_json(system, user)
        if self.arm in ARMS and self._usage_context == 'preference':
            proposal = output.get('proposal')
            if isinstance(proposal, dict) and set(proposal) == PROPOSAL_FIELDS | {'scope'}:
                facts = json.loads(user)['task']['required_conclusions']
                if proposal['scope'] == facts['scope']:
                    output = dict(output, proposal={k: v for k, v in proposal.items() if k != 'scope'})
        return output

    def complete_bound_control(self, system, user):
        marker = '\n[Control Output Contract]\n'
        prefix, found, legacy = user.rpartition(marker)
        if not found:
            raise ValueError('Missing typed control context')
        expected = json.loads(legacy.rsplit('\n', 1)[-1])
        if marker + legacy != control_prompt(expected):
            raise ValueError('Malformed typed control context')
        # Keep the entire request-specific identity in the input and cache key.
        # The provider chooses only a bias. The host owns the proposal identity.
        instruction = 'Return only a JSON object with one field, longitudinal_bias_mps2, a finite number in [-1,1].'
        system = system.removesuffix('\nReturn only ControlProposal for this call; the final control contract supersedes risk JSON.')
        output = super().complete_json(
            system + '\nThe final control output contract supersedes risk JSON. ' + instruction,
            prefix + marker + instruction + '\nRead-only request identity:\n' + json.dumps(expected, sort_keys=True),
        )
        try:
            if set(output) != {'longitudinal_bias_mps2'}:
                raise ValueError('Invalid bias-only response fields')
            return validate_control_proposal({**expected, **output}, expected)
        except ValueError as exc:
            self.record_validation_failure(exc)
            raise

    def _send_request(self,kwargs):
        from types import SimpleNamespace
        response=super()._send_request(kwargs)
        reported=getattr(response,'model',None)
        usage=getattr(response,'usage',None)
        from ..infrastructure.request_ledger import normalize_usage
        errors=[]
        if reported!='gpt-5.2':errors.append('provider_model_identity_mismatch')
        if normalize_usage(usage) is None:errors.append('provider_usage_missing_or_invalid')
        choices=getattr(response,'choices',None)
        if not isinstance(choices,list) or len(choices)!=1:errors.append('unexpected_choice_count')
        elif (getattr(choices[0],'finish_reason',None)!='stop'
              or getattr(getattr(choices[0],'message',None),'tool_calls',None) or getattr(getattr(choices[0],'message',None),'refusal',None)):
            errors.append('incomplete_or_nontext_stop')
        return SimpleNamespace(choices=choices or [],usage=usage,reported_model=reported,
            protocol_error=','.join(errors) if errors else None,raw_response=json.loads(raw_json(response)))

    def _complete(self, *args, **kwargs):
        try:
            return super()._complete(*args, **kwargs)
        except APIConnectionError as exc:
            # The shared sender has already journaled the original SDK error
            # and reservation. Stop through the standard unresolved outcome.
            chain = [type(exc).__name__]
            cause = exc.__cause__
            while cause is not None and len(chain) < 5:
                chain.append(type(cause).__name__)
                cause = cause.__cause__
            if self.request_ledger is not None:
                append_json_record(Path(self.request_ledger.path).parent/'g6-transport-errors.jsonl',
                                   dict(attempt_id=self.last_attempt_id, exception_classes=chain))
            raise RequestUnresolved(f'G6 cloud request unresolved ({type(exc).__name__})') from None

def build_role_chat(model_type, *, scope, slot, config, role, ledger, receipt_trust=None, sdk_lease=None, **kwargs):
    if scope == routing.SCOPE:
        from .g6_native_spend import MeteredChatLedger, PreSendCandidateModel, SpendBoundPreSendModel
        if model_type is not PreSendCandidateModel:
            raise PermissionError("DEV-05 requires the native pre-send transport")
        if sdk_lease is not None:
            if type(ledger) is not MeteredChatLedger or ledger.sdk_lease is not sdk_lease:
                raise PermissionError('Missing process-local SDK role claim')
            with ledger.transaction() as db:
                sdk_lease.before_sdk(ledger, db)
        else:
            if kwargs.get('api_key') != 'synthetic-only':
                raise PermissionError('DEV-05 requires a single-use SDK release')
            ledger = MeteredChatLedger(ledger, config=config, slot=slot, role=role, trust=receipt_trust)
        model_type = SpendBoundPreSendModel
    return model_type(**kwargs, arm=slot['arm'], request_ledger=ledger)


def model_components(root,run_id,identity_hash,config,*,role,fault=None,handoff_only=None,sdk_release=None):
    if handoff_only is not None:
        if sdk_release is not None:
            raise PermissionError('No-send and execution releases cannot be combined')
        from scripts.g6_dev05_production_handoff import RoleCheck
        if type(handoff_only) is RoleCheck:
            return handoff_only.verify(root,config,role,run_id,identity_hash)
        # Terminal branch: a rehearsal returns evidence, never usable components.
        from scripts.g6_dev05_launcher_handoff import verify_role
        return verify_role(*handoff_only, root=root, config=config, run_id=run_id,
                           identity_hash=identity_hash, role=role)
    options = {}
    lease = None
    if sdk_release is None:
        plan, slot = validate_config(config,root)
        routing.reject_dispatch(plan['scope'], slot)
        env,settings=settings_for(config)
        guard=RequestGuard(root,config,role=role,fault=fault)
    else:
        from .g6_sdk_release import SDKRelease
        from .g6_dev05_live import LiveSDKRelease
        if type(sdk_release) not in (SDKRelease, LiveSDKRelease):
            raise PermissionError('Explicit trusted SDK release required')
        plan,slot,trust,lease=sdk_release.open(root,config,role,run_id,identity_hash)
        if type(sdk_release) is LiveSDKRelease and role == 'slow':
            from .g6_dev05_live import restrict_learner
            restrict_learner(sdk_release.anchors.plan.parent)
        guard=None
    model_type = routing.select(plan['scope'], slot).model_type(role)
    b=config['g6_binding']['binding']
    ledger=common.RequestLedger(Path(root)/'requests.sqlite',run_id=run_id,identity_hash=identity_hash,run_limits=config['run_limits'],fault=guard)
    model_ledger = ledger
    try:
        if lease is not None:
            from .g6_native_spend import MeteredChatLedger
            from .g6_cloud_contract import bound_settings
            model_ledger=MeteredChatLedger(ledger,config=config,slot=slot,role=role,trust=trust)
            lease.claim(model_ledger)
            model_ledger.sdk_lease=lease
            options=dict(sdk_lease=lease)
            ledger.fault=RequestGuard(root,config,role=role,fault=fault,sdk_lease=lease)
            env,settings=bound_settings(b)
        budget=common.RunCacheBudget(Path(root)/'private_cache'/role,max_entries=128)
        from . import g6_presend_plan as presend
        from . import g6_presend_pair as technical
        if plan['scope'] == presend.SCOPE:
            if presend.fixture_context.get() is None or settings['api_key'] != 'synthetic-only':
                raise PermissionError('Pre-send integration is fixture-only')
        if plan['scope']==technical.SCOPE and presend.fixture_context.get() is not None:
            raise PermissionError('Real pre-send pair may not attach a fixture peer')
        model=build_role_chat(model_type, scope=plan['scope'], slot=slot, config=config, role=role, ledger=model_ledger,
            **settings,**options,primary_model=b['chat_model'],fallback_model=None,max_retries=0,
            max_completion_tokens=b['max_completion_tokens'],timeout_s=b['timeout_s'],cache_dir=str(budget.root/'llm'))
        if plan['scope'] == presend.SCOPE:
            presend.fixture_context.get()[1](model,role,Path(root))
        model.cache.budget=budget
        planning=common.PlanningService(model,cache_dir=str(budget.root/'planning'));planning.cache.budget=budget
        reasoner=common.PreferenceReasoner(model,mode=config['reasoning_mode'])
        return model,planning,reasoner,ledger,budget
    except BaseException:
        try:
            if options:
                with model_ledger.transaction() as db:
                    db.execute("UPDATE owner SET stop=COALESCE(stop,'SDK initialization failed')")
        finally:
            ledger.close()
        raise

def build_session(root,owned,config,*,create=True,fault=None,sdk_release=None):
    root=Path(root)
    options = {} if sdk_release is None else dict(sdk_release=sdk_release)
    model,planning,reasoner,ledger,budget=model_components(root,owned.run_id,owned.identity_hash,config,
        role='fast',fault=fault,**options)
    try:
        b=config['g6_binding']['binding']
        if sdk_release is None:
            env,_=settings_for(config)
        else:
            from .g6_cloud_contract import bound_settings
            env,_=bound_settings(b)
        embedder=common.OllamaEmbedder(base_url=env.get('OLLAMA_BASE_URL','http://localhost:11434'),model=b['embedding_model'],
            timeout_s=b['timeout_s'],max_retries=0,cache_dir=str(budget.root/'embedding'),cache_budget=budget,request_ledger=ledger,durable_reuse=True)
        embedder.session.trust_env = False
        embedder.session.max_redirects = 0
        retriever=common.HybridRetriever(common.KnowledgeBase(common.default_kb_docs()),embedder)
        template=root/'bootstrap_profile.json';atomic_json(template,common.default_profile())
        repo=common.JsonProfileRepository(template_path=str(template),runtime_path=str(root/'legacy_profile_readonly.json'),auto_init=True);repo.read_only=True
        service=common.ResponsiveGPTService(retriever,model,repo,common.TriggerManager(),common.LayeredProfileLearner())
        service.cache_namespace={'user_id':'typed_execution','protocol':config['schema_version'],'knowledge_hash':retriever.retrieval_fingerprint}
        rag=common.RAGOrchestrator(retriever,cache_dir=str(budget.root/'rag'),top_k=4);rag.cache.budget=budget
        store=common.StateStore(root/'preferences.sqlite',run_id=owned.run_id,create=True)
        writer=common.PreferenceCommitter(store,protocol=config['protocol'],rule=config['update_rule'])
        for user in config['users']:writer.initialize(user,values=config.get('initial_preferences',{}).get(user))
        if fault is not None:writer.fault=fault
        inbox=SlowTaskStore(root/'slow.sqlite',run_id=owned.run_id,method_identity={'identity_hash':owned.identity_hash,'source_protocol':'responsivegpt_execution_w6_v1'},create=True)
        return common.PreferenceSession(writer,service,planning,rag,slow_tasks=inbox),ledger,budget
    except BaseException:ledger.close();raise

def slow_worker(pipe,root,run_id,identity_hash,config,fault_spec=None,*,handoff_only=None,sdk_release=None):
    from .execution_faults import ExecutionFault
    ledger=None
    try:
        if handoff_only is not None:
            if sdk_release is not None:
                raise PermissionError('No-send and execution releases cannot be combined')
            pipe.send(model_components(root,run_id,identity_hash,config,role='slow',handoff_only=handoff_only))
            return
        options = {} if sdk_release is None else dict(sdk_release=sdk_release)
        model,planning,reasoner,ledger,budget=model_components(root,run_id,identity_hash,config,role='slow',
            fault=ExecutionFault(root,fault_spec),**options)
        inbox=SlowTaskStore(Path(root)/'slow.sqlite',run_id=run_id,method_identity={'identity_hash':identity_hash,'source_protocol':'responsivegpt_execution_w6_v1'})
        pipe.send({'status':'ready','pid':os.getpid()})
        while True:
            task_id=pipe.recv()
            if task_id is None:break
            result=inbox.execute(task_id,lambda body:execute_slow_task(body,planning=planning,reasoner=reasoner))
            atomic_json(Path(root)/'slow_cache_stats.json',budget.stats());pipe.send(result)
    except EOFError:pass
    except BaseException as exc:
        # Exception text may contain provider/credential material. Retain type,
        # and the separate request ledger retains the durable scoped outcome.
        try:pipe.send({'status':'worker_error','error_type':type(exc).__name__})
        except (BrokenPipeError,EOFError):pass
        raise SystemExit(1) from None
    finally:
        if ledger is not None:ledger.close()
        pipe.close()

class G6SlowProcess(SlowProcess):
    """Reuse validated dispatch/collect/close, with bounded init and wait too."""
    entry=staticmethod(slow_worker)
    def __init__(self,root,owned,config,*,fault_spec=None,sdk_release=None):
        self.root=Path(root);self.run_id=owned.run_id
        self.deadline=json.loads((self.root/'g6-deadline.json').read_text())
        marker=self.root/'worker_state.json'
        if marker.exists():raise PermissionError('G6 worker is fresh only; no takeover or resume')
        ctx=mp.get_context('spawn');self.pipe,child=ctx.Pipe()
        options = {} if sdk_release is None else dict(sdk_release=sdk_release)
        self.process=ctx.Process(target=self.entry,args=(child,str(root),owned.run_id,owned.identity_hash,config,fault_spec),
                                kwargs=options,daemon=True)
        self.process.start();child.close()
        try:
            if not self.pipe.poll(30):raise RequestUnresolved('G6 slow initialization deadline')
            ready=self.pipe.recv()
            if ready.get('status')!='ready':raise RequestUnresolved('G6 slow initialization failed; no redispatch')
            atomic_json(marker,dict(run_id=self.run_id,pid=self.process.pid,parent_pid=os.getpid(),status='running'))
            append_json_record(self.root/'worker_lifecycle.jsonl',dict(event='started',**ready,run_id=self.run_id))
        except BaseException:
            self.close();raise

    def execute_and_wait(self,task_id,*,inbox,ledger):
        row=inbox.get(task_id)
        if row['status'] in ('dispatched','unresolved'):raise RequestUnresolved('G6 unknown slow task; no resume/reconciliation dispatch')
        if row['status']!='queued':return super().execute_and_wait(task_id,inbox=inbox,ledger=ledger)
        self.pipe.send(task_id)
        while not self.pipe.poll(.1):
            if not self.process.is_alive():raise RequestUnresolved('Owned G6 slow worker exited')
            if wall_seconds()>=self.deadline['deadline_wall_s']:
                # Terminating a possibly sent request leaves its reservation and
                # unknown state intact. Never reclaim/refund it here.
                self.process.terminate();self.process.join(5)
                raise RequestUnresolved('G6 slow wait reached the overall wall bound')
        try:result=self.pipe.recv()
        except (EOFError,ConnectionResetError):raise RequestUnresolved('G6 slow response unavailable') from None
        if result.get('status')=='worker_error':raise RequestUnresolved('G6 slow worker error; inspect scoped ledger')
        if result['status']=='failed':
            if result.get('error_type') in ('LLMBudgetExceeded','ReservationExceeded'):
                from ..infrastructure.llm_jiekou import LLMBudgetExceeded
                raise LLMBudgetExceeded('g6','run_budget',ledger.run_limits['max_tokens'])
            if inbox.reconcile_response(task_id,ledger)['status']=='unresolved':raise RequestUnresolved('G6 slow outcome unknown')
        return result
