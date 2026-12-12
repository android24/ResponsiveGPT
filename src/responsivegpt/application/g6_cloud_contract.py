"""Separate, finite G6 development authorization. Never extends the old pilot."""
from copy import deepcopy
from contextlib import closing
import hashlib,json,os,re,sqlite3,time
from pathlib import Path
from urllib.parse import urlsplit
from .call_identity import endpoint_identity
from .execution_config import execution_config
from . import g6_r4_second_unit as second
from . import g6_r4_unstarted as supplement
from . import g6_presend_plan as presend
from . import g6_presend_pair as technical
from . import g6_native_routing as routing
from .g6_matched_controls_v2 import ARMS
from .g6_host_runtime import verify_awake, wall_seconds
from ..infrastructure.account_config import load_private_env,compatible_api_settings
from ..infrastructure.request_ledger import RequestUnresolved
from ..infrastructure.llm_jiekou import LLMBudgetExceeded

VERSION='g6_cloud_adapt_frozen_development_v7'
MODE='g6_cloud_development'
ROOT=Path(__file__).resolve().parents[3]
G6_BASE_URL = 'https://api.highwayapi.ai/openai'
G6_CONNECT_TIMEOUT_S = 5
HARD_LIMITS=dict(max_units=2,max_slots=10,max_attempts_per_slot=600,max_tokens_per_slot=2000000,
                 max_wall_s_per_slot=1800,max_total_attempts=6000,max_total_tokens=20000000,max_total_wall_s=18000)
CALIBRATION_SCOPE = 'PUBLIC_SIMULATED_G6_VARIANCE_CALIBRATION_V7_NOT_G7'
REMAINING_SCOPE = 'PUBLIC_SIMULATED_G6_V7_UNSTARTED_CONTINUATION_V8_NOT_G7'
REMAINING_V9_SCOPE = 'PUBLIC_SIMULATED_G6_V8_UNSTARTED_CONTINUATION_V9_NOT_G7'
REMAINING_V10_SCOPE = 'PUBLIC_SIMULATED_G6_V9_UNSTARTED_CONTINUATION_V10_NOT_G7'
REMAINING_V11_SCOPE = 'PUBLIC_SIMULATED_G6_V10_UNSTARTED_CONTINUATION_V11_NOT_G7'
CALIBRATION_UNITS = 7
CALIBRATION_SEED = 'ResponsiveGPT|G6|same-version-calibration-v7|20261122'
CALIBRATION_LIMITS = dict(HARD_LIMITS, max_units=7, max_slots=35,
                         max_total_attempts=21000, max_total_tokens=70000000, max_total_wall_s=63000)
STOP_POLICY='stop_entire_batch_on_first_incomplete_invalid_unknown_host_suspend_or_budget_stop; retain all slots; no resume/retry/replacement'
CONTINUATION_SCOPE = 'PUBLIC_SIMULATED_G6_V5_MISSING_CONTROLS_NOT_G7'
CONTROL_OUTPUT_ARMS = {'full_history_direct', 'respond_pattern_plus_transparent'}
CONTINUATION_STOP_POLICY = (
    'stop_the_slot_on_incomplete_invalid_unknown_or_slot_budget; continue_with_next_unstarted_slot_after_bounded_accounting; '
    'stop_batch_on_host_identity_supervision_accounting_or_total_budget_failure; no resume/retry/replacement'
)
BINDING_KEYS={'chat_model','chat_endpoint','embedding_model','embedding_endpoint','embedding_digest',
              'max_completion_tokens','timeout_s','connect_timeout_s','generation','max_wall_time_s'}

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def source_hashes():
    return {str(p.relative_to(ROOT)):sha(p) for pattern in ('src/**/*.py','scripts/run_g6_cloud_development.py','scripts/prepare_g6_holdout.py') for p in sorted(ROOT.glob(pattern))}

def v5_pair_completion():
    live = ROOT / 'docs/verification/20261111_g6_cloud_live_v5'
    live_sha = 'fbf482687f6fc200b07f127d32e3de0434a0b33f54a6e29ac5e6f34d369f01a2'
    manifest_path = live / 'manifest.json'
    if sha(manifest_path) != live_sha:
        raise PermissionError('G6 continuation archive changed')
    manifest = json.loads(manifest_path.read_text())

    def member(name):
        path = live / name
        if sha(path) != manifest['files'][name]:
            raise PermissionError('G6 continuation evidence changed')
        return json.loads(path.read_text())

    source = member('raw/development-plan.json')
    batch = member('raw/batch-status.json')
    accounting = member('cumulative-accounting.json')['cumulative_v3_v4_v5']
    if [slot['slot_id'] for slot in source['slots']] != [run['slot_id'] for run in batch['runs']]:
        raise PermissionError('Source slot order changed')
    paired = [(slot, run) for slot, run in zip(source['slots'], batch['runs'])
              if slot['unit_id'] == 'dev-cloud-v1-0002']
    expected = ['FAILED' if arm in CONTROL_OUTPUT_ARMS else 'COMPLETED' for arm in ARMS]
    if [slot['arm'] for slot, _ in paired] != list(ARMS) or [run['status'] for _, run in paired] != expected:
        raise PermissionError('Unexpected terminal statuses for the paired development unit')
    failed_ids = [slot['slot_id'] for slot, run in paired if run['status'] == 'FAILED']
    slots = [dict(slot, slot_id=slot['slot_id'] + '__v6') for slot, run in paired if run['status'] == 'FAILED']
    origin = dict(source_plan_sha256=batch['plan_sha256'], source_evidence_sha256=live_sha,
                  spent_attempts=accounting['attempts'],
                  spent_tokens=accounting['known_plus_reserved_tokens'],
                  spent_wall_s=accounting['wall_seconds'],
                  source_slot_ids=failed_ids,
                  completed_companion_ids=[slot['slot_id'] for slot, run in paired if run['status'] == 'COMPLETED'])
    return origin, source, slots


def v7_unstarted_continuation():
    """Select only never-started slots from the sealed, host-stopped v7 batch."""
    live = ROOT/'docs/verification/20261122_g6_cloud_live_v7'
    digest = 'd8c8e1eacfaf86a0b7bfe75abfa21b057af24620fe7c66ca3866b810170e4698'
    manifest_path = live/'manifest.json'
    if sha(manifest_path) != digest:
        raise PermissionError('Sealed v7 continuation archive changed')
    manifest = json.loads(manifest_path.read_text())

    def member(name):
        path = live/name
        if sha(path) != manifest['files'][name]:
            raise PermissionError('Sealed v7 continuation member changed')
        return json.loads(path.read_text())

    source = member('raw/development-plan.json')
    batch = member('raw/batch-status.json')
    review = member('live-content-review.json')
    if (source['scope'] != CALIBRATION_SCOPE or batch['pending'] != 0
            or batch['plan_sha256'] != sha(live/'raw/development-plan.json')
            or review['plan_sha256'] != batch['plan_sha256']
            or [s['slot_id'] for s in source['slots']] != [s['slot_id'] for s in batch['runs']]):
        raise PermissionError('v7 continuation provenance changed')
    allowed_changes = {'src/responsivegpt/application/g6_host_runtime.py',
                       'src/responsivegpt/application/g6_cloud_contract.py',
                       'src/responsivegpt/interface/g6_cloud_development.py'}
    if any(sha(ROOT/name) != value for name, value in source['source_sha256'].items()
           if name not in allowed_changes):
        raise PermissionError('v7 continuation must retain the original method and metric source')
    selected = [slot for slot, record in zip(source['slots'], batch['runs'], strict=True)
                if record['status'] == 'NOT_STARTED_BATCH_STOP']
    if len(selected) != 29:
        raise PermissionError('v8 binds the exact 29 never-started v7 slots')
    totals = review['totals']
    origin = dict(source_plan_sha256=batch['plan_sha256'], source_evidence_sha256=digest,
                  source_slot_ids=[slot['slot_id'] for slot in selected],
                  spent_attempts=totals['attempts'],
                  spent_tokens=totals['known_total_tokens'] + totals['reserved_tokens'],
                  spent_wall_s=review['elapsed_seconds'])
    slots = [dict(slot, slot_id=slot['slot_id']+'__v8') for slot in selected]
    return origin, source, slots


def v8_unstarted_continuation():
    """Bind only the 28 never-started slots and cumulative original-cohort costs."""
    live = ROOT/'docs/verification/20261123_g6_cloud_live_v8'
    digest = '2d8bb90ae9c1f5e879803d5c1e98e19145ec27d7e1fad2d7c077f6db263baa3a'
    manifest_path = live/'manifest.json'
    if sha(manifest_path) != digest:
        raise PermissionError('Sealed v8 continuation archive changed')
    manifest = json.loads(manifest_path.read_text())

    def member(name):
        path = live/name
        if sha(path) != manifest['files'][name]:
            raise PermissionError('Sealed v8 continuation member changed')
        return json.loads(path.read_text())

    source = member('raw/development-plan.json')
    batch = member('raw/batch-status.json')
    cumulative = member('cumulative-content-review.json')
    if (source['scope'] != REMAINING_SCOPE or batch['pending'] != 0
            or batch['plan_sha256'] != sha(live/'raw/development-plan.json')
            or [s['slot_id'] for s in source['slots']] != [s['slot_id'] for s in batch['runs']]):
        raise PermissionError('v8 continuation provenance changed')
    allowed_changes = {'src/responsivegpt/application/g6_host_runtime.py',
                       'src/responsivegpt/application/g6_cloud_contract.py',
                       'src/responsivegpt/interface/g6_cloud_development.py'}
    if any(sha(ROOT/name) != value for name, value in source['source_sha256'].items()
           if name not in allowed_changes):
        raise PermissionError('v9 must retain the original method and metric source')
    selected = [slot for slot, record in zip(source['slots'], batch['runs'], strict=True)
                if record['status'] == 'NOT_STARTED_BATCH_STOP']
    if len(selected) != 28 or any(not slot['slot_id'].endswith('__v8') for slot in selected):
        raise PermissionError('v9 binds the exact 28 never-started v8 slots')
    totals = cumulative['totals']
    origin = dict(source_plan_sha256=batch['plan_sha256'], source_evidence_sha256=digest,
                  source_slot_ids=[slot['slot_id'] for slot in selected],
                  spent_attempts=totals['attempts'],
                  spent_tokens=totals['known_total_tokens'] + totals['reserved_tokens'],
                  spent_wall_s=cumulative['elapsed_seconds'])
    slots = [dict(slot, slot_id=slot['slot_id'][:-4]+'__v9') for slot in selected]
    return origin, source, slots


def v9_unstarted_continuation():
    """Preserve the supervisor-failed 900-frame slot; select only 27 unstarted."""
    live = ROOT/'docs/verification/20261123_g6_cloud_live_v9'
    digest = '94f01b2ed35b7e14c4c995c24ee7c84b01a95a3361b097e37a7b279a10d177cb'
    manifest_path = live/'manifest.json'
    if sha(manifest_path) != digest:
        raise PermissionError('Sealed v9 continuation archive changed')
    manifest = json.loads(manifest_path.read_text())
    def member(name):
        path = live/name
        if sha(path) != manifest['files'][name]:
            raise PermissionError('Sealed v9 continuation member changed')
        return json.loads(path.read_text())
    source = member('raw/development-plan.json')
    batch = member('raw/batch-status.json')
    cumulative = member('cumulative-content-review.json')
    if (source['scope'] != REMAINING_V9_SCOPE or batch['pending'] != 0
            or batch['plan_sha256'] != sha(live/'raw/development-plan.json')
            or [s['slot_id'] for s in source['slots']] != [s['slot_id'] for s in batch['runs']]):
        raise PermissionError('v9 continuation provenance changed')
    allowed = {'src/responsivegpt/application/g6_host_runtime.py',
               'src/responsivegpt/application/g6_cloud_contract.py',
               'src/responsivegpt/interface/g6_cloud_development.py'}
    if any(sha(ROOT/name) != value for name,value in source['source_sha256'].items() if name not in allowed):
        raise PermissionError('v10 must retain the original method and metric source')
    selected = [slot for slot,record in zip(source['slots'],batch['runs'],strict=True)
                if record['status'] == 'NOT_STARTED_BATCH_STOP']
    if len(selected) != 27 or any(not slot['slot_id'].endswith('__v9') for slot in selected):
        raise PermissionError('v10 binds the exact 27 never-started v9 slots')
    totals = cumulative['totals']
    origin = dict(source_plan_sha256=batch['plan_sha256'],source_evidence_sha256=digest,
                  source_slot_ids=[slot['slot_id'] for slot in selected],
                  spent_attempts=totals['attempts'],
                  spent_tokens=totals['known_total_tokens']+totals['reserved_tokens'],
                  spent_wall_s=cumulative['elapsed_seconds'])
    return origin,source,[dict(slot,slot_id=slot['slot_id'][:-4]+'__v10') for slot in selected]

def v10_unstarted_continuation():
    """Keep all terminal failures; bind only the seven never-started v10 slots."""
    live = ROOT/'docs/verification/20261123_g6_cloud_live_v10'
    digest = 'd417b5ba2eac00c13fc1d304b09b0555fbf1c898f3950d5a07f1e655966da7a2'
    if sha(live/'manifest.json') != digest:
        raise PermissionError('Sealed v10 continuation archive changed')
    manifest = json.loads((live/'manifest.json').read_text())
    def member(name):
        path = live/name
        if sha(path) != manifest['files'][name]:
            raise PermissionError('Sealed v10 continuation member changed')
        return json.loads(path.read_text())
    source = member('raw/development-plan.json')
    batch = member('raw/batch-status.json')
    cumulative = member('cumulative-content-review.json')
    if (source['scope'] != REMAINING_V10_SCOPE or batch['pending'] != 0
            or batch['plan_sha256'] != sha(live/'raw/development-plan.json')
            or [s['slot_id'] for s in source['slots']] != [s['slot_id'] for s in batch['runs']]):
        raise PermissionError('v10 continuation provenance changed')
    allowed = {'src/responsivegpt/application/g6_host_runtime.py',
               'src/responsivegpt/application/g6_cloud_contract.py',
               'src/responsivegpt/interface/g6_cloud_development.py'}
    if any(sha(ROOT/name) != value for name,value in source['source_sha256'].items() if name not in allowed):
        raise PermissionError('v11 must retain the original method and metric source')
    selected = [slot for slot,record in zip(source['slots'],batch['runs'],strict=True)
                if record['status'] == 'NOT_STARTED_BATCH_STOP']
    if len(selected) != 7 or any(not slot['slot_id'].endswith('__v10') for slot in selected):
        raise PermissionError('v11 binds the exact seven never-started v10 slots')
    totals = cumulative['totals']
    origin = dict(source_plan_sha256=batch['plan_sha256'],source_evidence_sha256=digest,
                  source_slot_ids=[slot['slot_id'] for slot in selected],
                  spent_attempts=totals['attempts'],
                  spent_tokens=totals['known_total_tokens']+totals['reserved_tokens'],
                  spent_wall_s=cumulative['elapsed_seconds'])
    return origin,source,[dict(slot,slot_id=slot['slot_id'][:-5]+'__v11') for slot in selected]

def public_settings():
    env = load_private_env()
    settings = g6_api_settings(env)
    return public_binding(env, settings)

def g6_api_settings(env):
    base_url = env.get('G6_JIEKOU_BASE_URL', G6_BASE_URL).rstrip('/')
    if base_url != G6_BASE_URL:
        raise PermissionError('G6 v3 requires the official domestic direct Base URL')
    return compatible_api_settings({**env, 'JIEKOU_BASE_URL': base_url})

def public_binding(env, settings):
    chat = urlsplit(settings['base_url'])
    embedding_url = env.get('OLLAMA_BASE_URL', 'http://localhost:11434')
    embedding = urlsplit(embedding_url)
    for endpoint in (chat, embedding):
        if endpoint.username is not None or endpoint.password is not None or endpoint.query or endpoint.fragment:
            raise PermissionError('G6 endpoints require plain URLs without credentials, query or fragment')
    if chat.scheme != 'https' or not chat.hostname:
        raise PermissionError('G6 chat requires its bound HTTPS provider')
    if embedding.scheme != 'http' or embedding.hostname not in {'localhost', '127.0.0.1', '::1'} or embedding.path not in {'', '/'}:
        raise PermissionError('G6 embedding requires a direct local Ollama endpoint')
    # One already integrated primary release, no automatic cross-family matrix.
    if env.get('PRIMARY_MODEL')!='gpt-5.2':raise PermissionError('This development version binds the existing PRIMARY_MODEL=gpt-5.2')
    digest=env.get('OLLAMA_EMBED_DIGEST','')
    if not re.fullmatch('[0-9a-f]{64}',digest):raise ValueError('Explicit installed embedding digest required')
    return dict(chat_model='gpt-5.2',chat_endpoint=endpoint_identity(settings['base_url']),
        embedding_model=env.get('OLLAMA_EMBED_MODEL','nomic-embed-text'),
        embedding_endpoint=endpoint_identity(embedding_url),
        embedding_digest=digest,max_completion_tokens=2048,timeout_s=45,
        connect_timeout_s=G6_CONNECT_TIMEOUT_S,max_wall_time_s=1800,
        generation=dict(transport='openai_chat',temperature=None,seed=None,max_retries=0,fallback=None))

def normalize_config(public,*,binding,plan_path,plan_sha256,authorization_path,authorization_sha256,slot_id,
                     scope=None,slot=None):
    # Reuse common W6 field validation, without passing a cloud binding to the
    # old 300-frame pilot. The actual stored/runtime config has its own mode.
    base=execution_config(**public)
    if base['inference_mode']!='offline_contract' or 'cloud_binding' in base:raise PermissionError('Only public common execution fields permitted')
    base.update(schema_version=VERSION,inference_mode=MODE,g6_binding=dict(binding=deepcopy(binding),
        plan_path=str(Path(plan_path).resolve()),plan_sha256=plan_sha256,
        authorization_path=str(Path(authorization_path).resolve()),authorization_sha256=authorization_sha256,slot_id=slot_id))
    if slot is not None and (slot['slot_id'] != slot_id or slot['public_execution'] != public):
        raise PermissionError('Native routing slot/config mismatch')
    route = routing.select(scope, slot if slot is not None else {'slot_id':slot_id})
    base['g6_binding'].update(route.config_fields(ROOT, binding))
    return base

def validate_plan(path,*,check_sources=True):
    path=Path(path).resolve();plan=json.loads(path.read_text())
    from . import g6_window_candidate as candidate
    supplemental = plan.get('scope') == supplement.SCOPE
    second_unit = supplemental or plan.get('scope') == second.SCOPE
    qualification = plan.get('scope') == presend.SCOPE
    real_pair = plan.get('scope') == technical.SCOPE
    if not real_pair and path in (ROOT/p for p in technical.RESERVED_PATHS):
        raise PermissionError('Reserved real pre-send pair path')
    window_method = second_unit or qualification or real_pair or plan.get('scope') == candidate.SCOPE
    continuing = plan.get('scope') == CONTINUATION_SCOPE
    calibrating = plan.get('scope') == CALIBRATION_SCOPE
    remaining = plan.get('scope') in (REMAINING_SCOPE, REMAINING_V9_SCOPE, REMAINING_V10_SCOPE, REMAINING_V11_SCOPE)
    bounds = CALIBRATION_LIMITS if calibrating or remaining else HARD_LIMITS
    expected={'schema_version','status','real_model_calls_authorized','scope','binding','slots','budgets','stop_policy','execution_path',
              'source_sha256','split','split_sha256','holdout_manifest','exposure_index','exposure_index_sha256','targets','targets_sha256'}
    if window_method:
        expected.add('candidate')
        if plan.get('candidate') != candidate.method_contract():
            raise PermissionError('R4 plan requires the sealed candidate method')
    if second_unit or real_pair:
        expected.add('admission')
    if qualification or real_pair:
        expected.add('presend')
    if continuing or remaining or supplemental:
        expected.add('continuation')
    if set(plan)!=expected or plan['schema_version']!=VERSION or plan['status']!='PREPARED_NO_INFERENCE' or plan['real_model_calls_authorized'] is not False:
        raise PermissionError('A versioned development-only draft is required')
    routing.reject_dispatch(plan['scope'], {})
    for slot in plan['slots']:
        routing.reject_dispatch(plan['scope'], slot)
    if plan['execution_path'] != str(path):
        raise PermissionError('Single-use draft is bound to its canonical execution path')
    expected_policy = CONTINUATION_STOP_POLICY if continuing or calibrating or remaining else STOP_POLICY
    if plan['scope'] not in {'PUBLIC_SIMULATED_G6_DEVELOPMENT_NOT_G7', candidate.SCOPE, second.SCOPE, supplement.SCOPE, presend.SCOPE, technical.SCOPE, CONTINUATION_SCOPE, CALIBRATION_SCOPE, REMAINING_SCOPE, REMAINING_V9_SCOPE, REMAINING_V10_SCOPE, REMAINING_V11_SCOPE} or plan['stop_policy']!=expected_policy:raise PermissionError('Development scope or stopping rule drift')
    if continuing or remaining:
        origin, source, paired_slots = (v10_unstarted_continuation() if plan['scope']==REMAINING_V11_SCOPE
                                       else v9_unstarted_continuation() if plan['scope']==REMAINING_V10_SCOPE
                                       else v8_unstarted_continuation() if plan['scope']==REMAINING_V9_SCOPE
                                       else v7_unstarted_continuation() if remaining else v5_pair_completion())
        locked = ('binding', 'split_sha256', 'targets_sha256', 'exposure_index_sha256', 'holdout_manifest')
        if plan['continuation'] != origin or plan['slots'] != paired_slots or any(plan[k] != source[k] for k in locked):
            raise PermissionError('Only the exact sealed continuation inputs and new slot IDs may run')
    b=plan['binding']
    if (set(b)!=BINDING_KEYS or b['chat_model']!='gpt-5.2' or b['generation']!=dict(transport='openai_chat',temperature=None,seed=None,max_retries=0,fallback=None)
        or b['chat_endpoint'] != endpoint_identity(G6_BASE_URL)
        or b['connect_timeout_s'] != G6_CONNECT_TIMEOUT_S
        or type(b['max_completion_tokens']) is not int or not 1<=b['max_completion_tokens']<=2048
        or type(b['timeout_s']) is not int or not 1<=b['timeout_s']<=45
        or type(b['max_wall_time_s']) is not int or not 1<=b['max_wall_time_s']<=1800
        or not re.fullmatch('[0-9a-f]{64}',b['embedding_digest'])):raise PermissionError('Model/generation/wall binding exceeds this version')
    if check_sources:
        if source_hashes()!=plan['source_sha256']:raise PermissionError('Development source identity drift')
    def member(key):
        p=path.parent/plan[key]
        if p.resolve().parent!=path.parent or p.is_symlink():raise PermissionError('Development input must be a local immutable sibling')
        if sha(p)!=plan[key+'_sha256']:raise PermissionError('Development '+key+' changed')
        return json.loads(p.read_text())
    split=member('split');exposure=member('exposure_index');evaluation=member('targets')
    if not qualification and (split.get('role') == presend.ROLE or any(
            s['slot_id'].startswith(presend.PREFIX) for s in plan['slots'])):
        raise PermissionError('Disclosed offline fixture cannot enter a research scope')
    if real_pair:
        technical.validate(ROOT,path,plan,split,exposure,evaluation)
    elif qualification:
        presend.validate(ROOT,plan,split,exposure,evaluation)
    elif supplemental:
        supplement.validate(ROOT,path,plan)
    elif second_unit:
        second.validate(ROOT,path,plan,split,exposure,evaluation)
    elif any(u['unit_id']==second.UNIT or u['target_fingerprint']==second.TARGET for u in split['units']):
        raise PermissionError('Reserved second R4 unit requires its costed scope')
    if not qualification:
        pool_manifest=ROOT/plan['holdout_manifest']['path']
        if sha(pool_manifest)!=plan['holdout_manifest']['sha256'] or exposure['holdout_manifest']!=plan['holdout_manifest']:raise PermissionError('Unused pool provenance drift')
    if second_unit or qualification:
        # presend.validate pins the disclosed zero-unit fixture and its exact
        # exclusion projection. It certifies no new research sample as unseen.
        hold_t=set(exposure['holdout_target_fingerprints']);hold_c=set(exposure['holdout_context_fingerprints'])
    else:
        pool_index=json.loads(pool_manifest.read_text())
        if sha(pool_manifest.parent/'pool.json')!=pool_index['files']['pool.json']:raise PermissionError('Unused pool changed')
        pool=json.loads((pool_manifest.parent/'pool.json').read_text())
        hold_t={u['target_fingerprint'] for u in pool['ordered_units']};hold_c={g for u in pool['ordered_units'] for g in u['context_fingerprints']}
        if set(exposure['holdout_target_fingerprints'])!=hold_t or set(exposure['holdout_context_fingerprints'])!=hold_c:raise PermissionError('Unused candidate inventory drift')
    from ..domain.preference_state import content_hash,PARAMETERS
    from .longitudinal_risk import context_group_id
    def target_fingerprint(values):return content_hash({k:float(values[k]) for k in PARAMETERS})
    def environment_fingerprint(program,initial):return context_group_id(program,{k:float(v) for k,v in initial.items()})
    prior_t=set(exposure['target_fingerprints']);prior_c=set(exposure['context_fingerprints'])
    units=split['units'];slots=plan['slots'];n=len(units)
    if not window_method and any(s['slot_id'].startswith('dev-cloud-r4-') for s in slots):
        raise PermissionError('R4 slot requires its candidate plan')
    if not real_pair and any(u['unit_id'] in technical.RESERVED_UNITS for u in units):
        raise PermissionError('Real pre-send unit requires its own scope')
    if window_method and not (second_unit or qualification or real_pair) and (n != 1 or split['seed'] != candidate.SEED or any(
            u['unit_id'] != 'dev-cloud-r4-0001' or u['user_id'] != 'controlled-dev-cloud-r4-0001' for u in units)
            or any(s['slot_id'] != 'dev-cloud-r4-0001__'+s['arm'] for s in slots)):
        raise PermissionError('R4 binds one development unit and its five candidate-scope slots')
    if not 1<=n<=bounds['max_units'] or len(slots)>bounds['max_slots']:raise PermissionError('Finite paired development slots required')
    if (calibrating or remaining) and (n != CALIBRATION_UNITS or split['seed'] != CALIBRATION_SEED):
        raise PermissionError('Calibration requires the declared seven-unit prefix')
    if not (continuing or remaining or supplemental or real_pair) and len(slots)!=n*len(ARMS):raise PermissionError('Complete matched arms required for a new study')
    if split['role']!=(presend.ROLE if qualification else 'DEVELOPMENT_EXPOSED_NOT_FORMAL_HOLDOUT') or split['formal_N'] is not None:raise PermissionError('Development cannot be relabeled formal')
    if len({u['unit_id'] for u in units})!=n or len({u['user_id'] for u in units})!=n:raise PermissionError('Duplicate development subject')
    by_id={u['unit_id']:u for u in units}
    if set(evaluation)!={'targets_by_unit'} or set(evaluation['targets_by_unit'])!=set(by_id):raise PermissionError('Independent evaluation input units drift')
    seen_t=set();seen_c=set()
    for unit in units:
        z=evaluation['targets_by_unit'][unit['unit_id']]
        if set(z)!={unit['user_id']}:raise PermissionError('Wrong evaluation user')
        from ..simulation.feedback_evaluator import ControlledEvaluator
        ControlledEvaluator(z,program='P1')
        fingerprint=target_fingerprint(z[unit['user_id']])
        groups=[environment_fingerprint(p,unit['adaptation_initial']) for p in ('constant','brake_recover')]+[environment_fingerprint('pulse',unit['evaluation_initial'])]
        if fingerprint!=unit['target_fingerprint'] or groups!=unit['context_fingerprints']:raise PermissionError('Development input identity drift')
        if fingerprint in hold_t|prior_t|seen_t or set(groups)&(hold_c|prior_c|seen_c) or len(set(groups))!=3:raise PermissionError('Development/unused pool exposure overlap')
        seen_t.add(fingerprint);seen_c.update(groups)
    if len({s['slot_id'] for s in slots})!=len(slots):raise PermissionError('Duplicate single-use slot')
    if not (continuing or remaining or supplemental or real_pair):
        for unit in units:
            if [s['arm'] for s in slots if s['unit_id']==unit['unit_id']]!=list(ARMS):raise PermissionError('All five matched arms in fixed order required')
    attempts=tokens=wall=0
    for slot in slots:
        if set(slot)!={'slot_id','unit_id','arm','public_execution','evaluation_initial'}:raise PermissionError('Targets/undeclared fields forbidden in method slot')
        if not re.fullmatch('[a-zA-Z0-9_-]+',slot['slot_id']):raise PermissionError('Invalid local slot identifier')
        unit=by_id[slot['unit_id']];cfg=execution_config(**slot['public_execution']);arm=slot['arm'];limits=cfg['run_limits']
        if (cfg['max_frames']!=900 or cfg['users']!=[unit['user_id']] or cfg['initial']!=unit['adaptation_initial']
            or slot['evaluation_initial']!=unit['evaluation_initial'] or cfg['programs']!=['constant','brake_recover','pulse']
            or cfg['protocol']!='online_predict_then_feedback' or cfg['feedback_program']!='P1' or cfg['initial_preferences']!={}
            or cfg['update_rule']!=('risk_conditioned' if arm=='full' else 'transparent')
            or cfg['reasoning_mode']!=('structured' if arm=='full' else 'direct') or cfg['fixture_bias']!=0):raise PermissionError('Matched study graph drift')
        if limits['max_attempts']>600 or limits['max_tokens']>2000000:raise PermissionError('Per-slot resource bound exceeded')
        attempts+=limits['max_attempts'];tokens+=limits['max_tokens'];wall+=b['max_wall_time_s']
    if plan['budgets']!=dict(max_attempts=attempts,max_tokens=tokens,max_wall_time_s=wall,max_parallel_slots=1,max_execution_processes=2):raise PermissionError('Aggregate budget must equal sum of immutable single-use slot caps')
    if (attempts>bounds['max_total_attempts'] or tokens>bounds['max_total_tokens']
            or wall>bounds['max_total_wall_s']):raise PermissionError('Aggregate hard bound exceeded')
    if continuing or remaining:
        if (attempts + origin['spent_attempts'] > bounds['max_total_attempts']
                or tokens + origin['spent_tokens'] > bounds['max_total_tokens']
                or wall + origin['spent_wall_s'] > bounds['max_total_wall_s']):
            raise PermissionError('Continuation would exceed original cumulative budget')
    # Equality per unit is part of fair comparison, including failure allowance.
    for u in by_id:
        limits=[s['public_execution']['run_limits'] for s in slots if s['unit_id']==u]
        if any(x!=limits[0] for x in limits):raise PermissionError('Unequal arm budgets')
    return plan

def validate_authorization(plan_path,authorization_path):
    plan_path = Path(plan_path).resolve()
    supplied = Path(authorization_path)
    auth_path = supplied.resolve()
    if supplied.is_symlink() or auth_path != plan_path.with_name('authorization.json'):
        raise PermissionError('Explicit approval must use the owned authorization.json')
    plan=validate_plan(plan_path)
    presend.no_paid_entry(plan)
    auth=json.loads(auth_path.read_text())
    if (set(auth)!={'schema_version','status','plan_sha256','explicit_user_approval','approval_text','budgets'}
        or auth['schema_version']!=VERSION+':authorization' or auth['status']!='AUTHORIZED_SINGLE_USE_DEVELOPMENT'
        or auth['explicit_user_approval'] is not True or not isinstance(auth['approval_text'],str) or not auth['approval_text'].strip()
        or auth['plan_sha256']!=sha(plan_path) or auth['budgets']!=plan['budgets']):raise PermissionError('Explicit approval must bind the exact draft SHA and aggregate caps')
    second.require_dispatch_clearance(plan)
    return plan,auth

def validate_config(config,root=None):
    if config.get('schema_version')!=VERSION or config.get('inference_mode')!=MODE:raise PermissionError('Wrong G6 cloud mode')
    g=config['g6_binding']
    routing.reject_dispatch(None, g)
    if 'native_route' in g:
        raise PermissionError('Offline native routing metadata cannot enter a cloud config')
    verify = presend.fixture_ticket if Path(g['authorization_path']).name=='offline-fixture.json' else validate_authorization
    plan,auth=verify(g['plan_path'],g['authorization_path'])
    if sha(g['plan_path'])!=g['plan_sha256'] or sha(g['authorization_path'])!=g['authorization_sha256']:raise PermissionError('Plan/approval binding changed')
    slot=next((s for s in plan['slots'] if s['slot_id']==g['slot_id']),None)
    if slot is None:raise PermissionError('Unapproved study slot')
    expected=normalize_config(slot['public_execution'],binding=plan['binding'],plan_path=g['plan_path'],plan_sha256=g['plan_sha256'],
        authorization_path=g['authorization_path'],authorization_sha256=g['authorization_sha256'],slot_id=g['slot_id'],
        scope=plan['scope'],slot=slot)
    if config!=expected:raise PermissionError('Execution/model/budget drift')
    if root is not None and Path(root).resolve()!=Path(g['plan_path']).parent/'runs'/g['slot_id']:raise PermissionError('Single-use root drift')
    if root is not None and 'study_method' in g:
        from . import g6_window_candidate as candidate
        path=Path(root).resolve()
        # Only the selected constructor may create this study. Once the owned
        # directory exists, both native workers validate the same immutable config.
        if not (path/'run_identity.json').is_file() and candidate.opening_slot.get()!=(path,g['plan_sha256']):
            raise PermissionError('R4 slot must be opened by the candidate cloud entry')
    return plan,slot

def bound_settings(bound):
    env = load_private_env()
    settings = g6_api_settings(env)
    current = public_binding(env, settings)
    # These are approved resource ceilings, not environment-owned settings.
    for key in ('max_completion_tokens','timeout_s','max_wall_time_s'):current[key]=bound[key]
    if current!=bound:raise PermissionError('Effective .env provider/model/embedding settings drift')
    return env,settings

def settings_for(config):
    validate_config(config)
    return bound_settings(config['g6_binding']['binding'])

# Retrieval is built solely with the bound loopback Ollama client. Its legacy
# response can contain a validated vector without a token count. Keep the
# reservation in the ledger and distinguish it from unresolved paid usage.
UNMETERED_LOCAL = "context='retrieval' AND state='parsed' AND response IS NOT NULL AND model=?"

class RequestGuard:
    """Runs at prepared and dispatch_started; preserves unknown/reservations."""
    def __init__(self,root,config,*,role,fault=None,sdk_lease=None):
        self.sdk_lease=sdk_lease
        if sdk_lease is None:
            plan,_=validate_config(config,root)
        else:
            from .g6_sdk_release import RoleLease
            if type(sdk_lease) is not RoleLease or (sdk_lease.root,sdk_lease.role)!=(Path(root),role):
                raise PermissionError('Foreign SDK request guard')
            sdk_lease.check()
            plan={'scope':routing.SCOPE}
        self.root=Path(root);self.config=config;self.fault=fault or (lambda _:None)
        self.r4_dispatch_budget = (plan['scope'] in (presend.SCOPE,technical.SCOPE) or
            plan['scope'] in (second.SCOPE, supplement.SCOPE) and plan['admission']['dispatch_status'] == second.DISPATCH)
        self.marker=self.root/'g6-deadline.json'
        parent = Path(config['g6_binding']['plan_path']).parent
        marker = parent / 'batch-started.json'
        batch = json.loads(marker.read_text()) if marker.exists() else None
        self.supervisor_pid = batch['supervisor_pid'] if batch else None
        self.power_guard = batch['power_guard'] if batch else None
        if role=='fast':
            limit = config['g6_binding']['binding']['max_wall_time_s']
            deadline = wall_seconds() + limit
            if batch:
                slot_claim = parent / (config['g6_binding']['slot_id'] + '.started.json')
                deadline = min(deadline, batch['deadline_wall_s'], json.loads(slot_claim.read_text())['deadline_wall_s'])
            with self.marker.open('x') as f:
                json.dump(dict(started_epoch_s=time.time(), max_wall_time_s=limit, deadline_wall_s=deadline), f)
        self.deadline=json.loads(self.marker.read_text())
        if 'study_method' in config['g6_binding']:
            from .g6_transport_observer import ConnectionJournal
            self.connection_journal = ConnectionJournal(self.root, role)

    def __call__(self,phase):
        self.fault(phase)
        if phase not in ('prepared','dispatch_started'):return
        if self.supervisor_pid is not None:
            try:
                os.kill(self.supervisor_pid, 0)
            except ProcessLookupError:
                raise RequestUnresolved('G6 batch supervisor exited; preserve all reservations') from None
        # Hash/settings checks precede every external dispatch, not only startup.
        if self.sdk_lease is None:
            settings_for(self.config)
        else:
            self.sdk_lease.check()
            bound_settings(self.config['g6_binding']['binding'])
        if self.power_guard:
            verify_awake(self.power_guard)
        if wall_seconds()>=self.deadline['deadline_wall_s']:raise LLMBudgetExceeded('g6','wall_time',self.deadline['max_wall_time_s'])
        uri = (self.root / 'requests.sqlite').resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as db:
            if self.r4_dispatch_budget:
                second.check_reserved_spend(db)
            invalid=db.execute("SELECT count(*) FROM attempts WHERE state='invalid_response'").fetchone()[0]
            unknown = db.execute(
                "SELECT count(*) FROM attempts WHERE usage_status!='known' "
                "AND state NOT IN ('prepared','dispatch_started') AND NOT (" + UNMETERED_LOCAL + ")",
                (self.config['g6_binding']['binding']['embedding_model'],),
            ).fetchone()[0]
        if unknown:raise RequestUnresolved('Prior request cost is unknown; preserve reservation and stop')
        if invalid>=3:raise LLMBudgetExceeded('g6','invalid_response_count',3)
