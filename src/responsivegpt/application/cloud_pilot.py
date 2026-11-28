"""Explicit, manifest-bound cloud pilot authorization, with no credentials in IDs."""
from pathlib import Path
import hashlib,json,sqlite3,time
from ..infrastructure.account_config import load_private_env,compatible_api_settings
from .call_identity import endpoint_identity
from ..infrastructure.llm_jiekou import JiekouChatModel

BINDING_KEYS={'authorization_path','authorization_sha256','run_slot','chat_model','chat_endpoint','embedding_model',
    'embedding_endpoint','embedding_digest','max_completion_tokens','timeout_s','max_wall_time_s'}

def validate_cloud_config(config):
    binding=config.get('cloud_binding')
    if not isinstance(binding,dict) or set(binding) not in (BINDING_KEYS,BINDING_KEYS|{'backbone_profile','native_endpoint'}):raise PermissionError('Explicit public cloud binding required; credentials are forbidden in config')
    path=Path(binding['authorization_path']);raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=binding['authorization_sha256']:raise PermissionError('Pilot manifest changed')
    manifest=json.loads(raw)
    if manifest.get('status')!='AUTHORIZED_BOUNDED_PILOT' or manifest.get('real_model_calls_authorized') is not True:raise PermissionError('Cloud pilot is not authorized')
    slot=manifest['runs'].get(binding['run_slot'])
    if slot is None:raise PermissionError('Unknown authorized run slot')
    public_keys=set(binding)-{'authorization_path','authorization_sha256','run_slot'}
    if set(manifest['binding'])!=public_keys or any(binding[k]!=manifest['binding'][k] for k in public_keys):raise PermissionError('Cloud model/settings drift')
    if 'backbone_profile' in binding:
        from ..infrastructure.cloud_backbone import validate_profile
        profile=validate_profile(binding['backbone_profile'])
        if profile['model']!=binding['chat_model']:raise PermissionError('Backbone model drift')
        native=binding['native_endpoint']
        if profile['transport']=='anthropic_messages':
            if native!={**binding['chat_endpoint'],'path':'/anthropic','route_query':[]}:
                raise PermissionError('Native backbone endpoint must stay on the same configured provider')
        elif native is not None:raise PermissionError('Non-native backbone cannot carry another endpoint')
    for key in ['max_frames','users','programs','feedback_program','protocol','update_rule','reasoning_mode','run_limits']:
        if config[key]!=slot['config'][key]:raise PermissionError('Pilot scope/budget drift: '+key)
    if config['initial']!=slot['config']['initial'] or config['initial_preferences']!=slot['config']['initial_preferences']:raise PermissionError('Pilot public initial state changed')
    if (config['max_frames']>300 or config['run_limits']['max_attempts']>210 or config['run_limits']['max_tokens']>500000
        or not 1<=binding['max_completion_tokens']<=2048 or not 1<=binding['timeout_s']<=45
        or not 1<=binding['max_wall_time_s']<=900 or len(manifest['runs'])>2):raise PermissionError('Small pilot hard bounds exceeded')
    return manifest,slot

def cloud_settings(config):
    validate_cloud_config(config);binding=config['cloud_binding'];env=load_private_env();settings=compatible_api_settings(env)
    if 'backbone_profile' in binding:
        from ..infrastructure.cloud_backbone_env import validate_configured_profile
        validate_configured_profile(binding['backbone_profile'],env)
    if endpoint_identity(settings['base_url'])!=binding['chat_endpoint']:raise PermissionError('Configured provider endpoint changed')
    if 'backbone_profile' not in binding and binding['chat_model'] not in {env.get('CHEAP_MODEL'),env.get('PRIMARY_MODEL')}:
        raise PermissionError('Pilot must use an existing explicitly configured model')
    if 'backbone_profile' in binding and binding['backbone_profile']['transport']=='anthropic_messages':
        from urllib.parse import urlsplit
        native=urlsplit(settings['base_url'])._replace(path='/anthropic',query='',fragment='').geturl()
        if endpoint_identity(env.get('ANTHROPIC_BASE_URL') or native)!=binding['native_endpoint']:
            raise PermissionError('Configured native endpoint changed')
        settings.update(transport='anthropic_messages',anthropic_base_url=native)
    if (env.get('OLLAMA_EMBED_MODEL','nomic-embed-text')!=binding['embedding_model'] or
        endpoint_identity(env.get('OLLAMA_BASE_URL','http://localhost:11434'))!=binding['embedding_endpoint']):raise PermissionError('Configured embedding changed')
    return env,settings

class CloudRequestGuard:
    def __init__(self,root,config,*,role,fault=None):
        self.root=Path(root);self.fault=fault or (lambda phase:None)
        marker=self.root/'pilot_deadline.json'
        if role=='fast' and not marker.exists():
            with marker.open('x') as out:json.dump({'started_epoch_s':time.time(),'max_wall_time_s':config['cloud_binding']['max_wall_time_s']},out)
        self.deadline=json.loads(marker.read_text())

    def __call__(self,phase):
        self.fault(phase)
        if phase!='prepared':return
        from ..infrastructure.llm_jiekou import LLMBudgetExceeded
        if time.time()-self.deadline['started_epoch_s']>=self.deadline['max_wall_time_s']:
            raise LLMBudgetExceeded('pilot','wall_time',self.deadline['max_wall_time_s'])
        # Three known native schema failures stop new sends. They are retained,
        # not retried or relabeled; the manifest declares this quality bound.
        with sqlite3.connect('file:'+str(self.root/'requests.sqlite')+'?mode=ro',uri=True) as db:
            invalid=db.execute("SELECT count(*) FROM attempts WHERE state='invalid_response'").fetchone()[0]
        if invalid>=3:raise LLMBudgetExceeded('pilot','invalid_response_count',3)


class CloudChatModel(JiekouChatModel):
    """Explain existing validated output types; never repair model responses."""
    def complete_json(self,system,user):
        if self._usage_context=='planning':
            system+=('\n[Validated cloud planning output contract v1]\n'
                'Every risk_forecast.metric_evidence value must be a finite JSON number or null. '
                'Textual trend descriptions in legacy examples are placeholders, not permitted values. '
                'Use null when the input does not supply that numeric metric. A qualitative risk_level '
                'is not a numeric physical_risk_index; never invent an index or convert a label to a number. '
                'Put qualitative explanations in main_risk_factors/rationale instead. '
                'All other planning_v2 fields and constraints remain as requested.')
        elif self._usage_context=='preference':
            system+=('\n[Validated cloud preference output contract v1]\n'
                'The output has exactly schema_version, task_id, input_sha256, conclusions, proposal. '
                'Copy schema_version=preference_reasoning_v1, task_id from task.task_id, '
                'and input_sha256 from the supplied outer input_sha256. '
                'conclusions must copy task.required_conclusions as a JSON object with the SAME keys, '
                'types, and values: feedback_ids, decision_ids, constraints, scope, conflict, eligibility. '
                'Do not replace it with pass/fail checklists, status/notes objects, verifiable_facts_used, '
                'a narrative, or new keys. These are already supplied verifiable facts, not new user truth. '
                'proposal must use the exact task.permitted_proposal fields and bounded values; '
                'you may instead withhold with hold/uncertain and zero delta as allowed. '
                'Only proposal.summary may be rephrased, within 600 characters. Return JSON only.')
        return super().complete_json(system,user)
