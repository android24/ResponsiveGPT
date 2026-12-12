"""Prepare, explicitly authorize, or execute the finite G6 development study."""
import argparse,csv,datetime,hashlib,json,os,signal,sqlite3,subprocess,sys,time
from collections import Counter
from contextlib import ExitStack, closing
import math
from pathlib import Path
from ..application import g6_cloud_contract as contract, g6_window_candidate as candidate
from ..application import g6_r4_second_unit as second
from ..application import g6_r4_unstarted as supplement
from ..application import g6_presend_plan as presend
from ..application import g6_presend_pair as technical
from ..application import g6_native_routing as routing
from ..application.g6_cloud_runtime import cloud_gateway_preflight
from ..application.g6_host_runtime import hold_awake, verify_awake, wall_seconds, require_external_power
from ..application.g6_matched_controls_v2 import ARMS
from ..infrastructure.atomic_io import atomic_json, sync_directory

ROOT=contract.ROOT
POOL=ROOT/'docs/plans/20261108_g6_holdout_pool_v1'
POOL_SHA='174e21f207236f724325b9734c923b522bbbd08975c7800d31715913b1bb7cc2'
EXPOSURE=ROOT/'docs/verification/20261108_g6_staged_v3/exposure-index-complete.json'
EXPOSURE_SHA='e24541f5c19c3043453773bdf4527576c9dc9f04a3a1052f15eaf92856602964'
SEED='ResponsiveGPT|G6|representative-development-v1|20261109'

def gate():
    result=subprocess.run([sys.executable,str(ROOT/'scripts/check_route_acceptance.py'),'--before','G6'],cwd=ROOT,capture_output=True,text=True)
    if result.returncode:raise PermissionError('G6 prerequisites do not pass')
    return json.loads(result.stdout)

def collect_exposure(*, include_window_fixture=False):
    from scripts.prepare_g6_holdout import target_fingerprint,environment_fingerprint
    if contract.sha(EXPOSURE)!=EXPOSURE_SHA or contract.sha(POOL/'manifest.json')!=POOL_SHA:raise PermissionError('Sealed split/exposure provenance changed')
    prior=json.loads(EXPOSURE.read_text())
    for old in prior['owned_sources']:
        for field in ('path','config_path','study_path'):
            if field in old:
                key={'path':'sha256','config_path':'config_sha256','study_path':'study_sha256'}[field]
                if contract.sha(ROOT/old[field])!=old[key]:raise PermissionError('Prior exposure evidence changed')
    for old in prior['supplemental_calibration_sources']:
        if contract.sha(ROOT/old['path'])!=old['sha256']:raise PermissionError('Calibration exposure evidence changed')
    targets=set(prior['target_fingerprints']);contexts=set(prior['context_fingerprints']);sources=[]
    result=subprocess.run(['rg','--files','--hidden','--no-ignore','docs/verification','-g','targets.json'],cwd=ROOT,capture_output=True,text=True,check=True)
    for name in sorted(result.stdout.splitlines()):
        path=ROOT/name;cfgpath=path.parent.parent/'config.json';data=json.loads(path.read_text());cfg=json.loads(cfgpath.read_text())
        targets.update(target_fingerprint(v) for v in data['targets'].values())
        contexts.update(environment_fingerprint(p,cfg['initial']) for p in cfg['programs'])
        source=dict(path=name,sha256=contract.sha(path),config_path=str(cfgpath.relative_to(ROOT)),config_sha256=contract.sha(cfgpath))
        study=cfgpath.parent/'study.json'
        if study.exists():
            contexts.add(environment_fingerprint('pulse',json.loads(study.read_text())['evaluation_initial']))
            source.update(study_path=str(study.relative_to(ROOT)),study_sha256=contract.sha(study))
        sources.append(source)
    if include_window_fixture:
        # The writer bridge exported only projections. Its public mechanical fixture
        # is still development exposure even though the evaluator store was ephemeral.
        bridge = candidate.WRITER / 'five-arms-verified/full/study.json'
        declared = json.loads(bridge.read_bytes())
        targets.add(target_fingerprint(dict(progress_speed_mps=29., following_margin_s=3.5, comfort_jerk_mps3=1.5)))
        for phase in declared['phases']:
            contexts.update(phase['context_groups'])
        sources.append(dict(path=str(bridge.relative_to(ROOT)),sha256=contract.sha(bridge),role='public_source_time_fixture'))
    # Include every prepared G6 development input, even when zero runs exist.
    prepared=[]
    for path in sorted((ROOT/'docs').rglob('development-plan.json')):
        if path.is_symlink():raise PermissionError('Symlinked development exposure')
        plan=json.loads(path.read_text());splitpath=path.parent/plan['split'];targetpath=path.parent/plan['targets']
        split=json.loads(splitpath.read_text());z=json.loads(targetpath.read_text())['targets_by_unit']
        for unit in split['units']:
            targets.update(target_fingerprint(v) for v in z[unit['unit_id']].values())
            contexts.update(environment_fingerprint(p,unit['adaptation_initial']) for p in ('constant','brake_recover'))
            contexts.add(environment_fingerprint('pulse',unit['evaluation_initial']))
        prepared.append(dict(path=str(path.relative_to(ROOT)),sha256=contract.sha(path),split_sha256=contract.sha(splitpath),targets_sha256=contract.sha(targetpath)))
    manifest=json.loads((POOL/'manifest.json').read_text())
    for name,want in manifest['files'].items():
        if contract.sha(POOL/name)!=want:raise PermissionError('Unused candidate pool member changed')
    pool=json.loads((POOL/'pool.json').read_text());hold_t={x['target_fingerprint'] for x in pool['ordered_units']};hold_c={g for x in pool['ordered_units'] for g in x['context_fingerprints']}
    if targets&hold_t or contexts&hold_c:raise PermissionError('Existing development exposure overlaps unused pool')
    index=dict(schema_version=contract.VERSION+':exposure',prior_index=dict(path=str(EXPOSURE.relative_to(ROOT)),sha256=EXPOSURE_SHA),
        scanner='rg --files --hidden --no-ignore docs/verification -g targets.json; plus all prepared development-plan.json inputs',
        owned_sources=sources,prepared_sources=prepared,target_fingerprints=sorted(targets),context_fingerprints=sorted(contexts),
        holdout_manifest=dict(path=str((POOL/'manifest.json').relative_to(ROOT)),sha256=POOL_SHA),
        holdout_target_fingerprints=sorted(hold_t),holdout_context_fingerprints=sorted(hold_c))
    return index,pool

def prepare(output,*,units=2,calibration=False,window_candidate=False,presend_fixture=False):
    if presend_fixture and (not window_candidate or units != 1 or calibration):
        raise PermissionError('Pre-send qualification binds one disclosed R4 mechanical fixture')
    if window_candidate and (calibration or units != 1):
        raise PermissionError('R4 requires exactly one five-arm development unit')
    from scripts.prepare_g6_holdout import generate_units
    if type(units) is not int or (units != contract.CALIBRATION_UNITS if calibration else not 1<=units<=2):
        raise PermissionError('Use one or two feasibility units, or the declared seven-unit calibration')
    seed = contract.CALIBRATION_SEED if calibration else candidate.SEED if window_candidate else SEED
    before=gate()
    if presend_fixture:
        unit,binding,index=presend.fixture_inputs(ROOT)
        disclosed=second.verified(ROOT/presend.PUBLIC_SPLIT,presend.SPLIT_SHA)
        pool=dict(initial_prior_bounds=disclosed['prior'],target_prior=disclosed['target_prior'])
        generated,rejected=[unit],0
    else:
        binding=contract.public_settings()
        index,pool=collect_exposure(include_window_fixture=True) if window_candidate else collect_exposure()
        excluded_t=set(index['target_fingerprints'])|set(index['holdout_target_fingerprints'])
        excluded_c=set(index['context_fingerprints'])|set(index['holdout_context_fingerprints'])
        generated,rejected=generate_units(capacity=units,seed=seed,bounds=pool['initial_prior_bounds'],excluded_targets=excluded_t,excluded_contexts=excluded_c)
    # A second preparation must not silently regenerate later units. Fresh
    # approval applies to this exact deterministic prefix, never replacements.
    if rejected:raise PermissionError('Predeclared development prefix overlaps exposure; version/review a new namespace, do not skip it')
    split=[];targets={};slots=[]
    for i,unit in enumerate(generated,1):
        uid=f'dev-cloud-r4-{i:04d}' if window_candidate else f'dev-cloud-v7-{i:04d}';user='controlled-'+uid
        split.append(dict(unit_id=uid,user_id=user,adaptation_initial=unit['adaptation_initial'],evaluation_initial=unit['evaluation_initial'],
            target_fingerprint=unit['target_fingerprint'],context_fingerprints=unit['context_fingerprints']))
        targets[uid]={user:unit['simulated_target']}
        for arm in ARMS:
            cfg=dict(max_frames=900,users=[user],programs=['constant','brake_recover','pulse'],initial=unit['adaptation_initial'],
                protocol='online_predict_then_feedback',feedback_program='P1',update_rule='risk_conditioned' if arm=='full' else 'transparent',
                reasoning_mode='structured' if arm=='full' else 'direct',run_limits=dict(max_attempts=600,max_tokens=2000000,stop_on_unresolved=True))
            slots.append(dict(slot_id=(presend.PREFIX if presend_fixture else uid+'__')+arm,unit_id=uid,arm=arm,public_execution=cfg,evaluation_initial=unit['evaluation_initial']))
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    atomic_json(output/'prepare-gate.json',before)
    atomic_json(output/'exposure-index.json',index)
    atomic_json(output/'evaluation-inputs.json',dict(targets_by_unit=targets))
    atomic_json(output/'development-split.json',dict(schema_version=contract.VERSION+':split',role=presend.ROLE if presend_fixture else 'DEVELOPMENT_EXPOSED_NOT_FORMAL_HOLDOUT',
        seed=None if presend_fixture else seed,formal_N=None,independent_units=0 if presend_fixture else units,no_outcome_or_feasibility_filter=True,
        prior=pool['initial_prior_bounds'],target_prior=pool['target_prior'],units=split))
    path = output / 'development-plan.json'
    plan=dict(schema_version=contract.VERSION,status='PREPARED_NO_INFERENCE',real_model_calls_authorized=False,
        execution_path=str(path),
        scope=contract.CALIBRATION_SCOPE if calibration else 'PUBLIC_SIMULATED_G6_DEVELOPMENT_NOT_G7',binding=binding,slots=slots,
        budgets=dict(max_attempts=len(slots)*600,max_tokens=len(slots)*2000000,max_wall_time_s=len(slots)*binding['max_wall_time_s'],max_parallel_slots=1,max_execution_processes=2),
        stop_policy=contract.CONTINUATION_STOP_POLICY if calibration else contract.STOP_POLICY,source_sha256=contract.source_hashes(),split='development-split.json',
        split_sha256=contract.sha(output/'development-split.json'),holdout_manifest=index['holdout_manifest'],
        exposure_index='exposure-index.json',exposure_index_sha256=contract.sha(output/'exposure-index.json'),
        targets='evaluation-inputs.json',targets_sha256=contract.sha(output/'evaluation-inputs.json'))
    if window_candidate:
        plan.update(scope=candidate.SCOPE,candidate=candidate.method_contract())
    if presend_fixture:
        plan.update(scope=presend.SCOPE,presend=presend.identity(ROOT))
    atomic_json(path,plan);contract.validate_plan(path)
    fields=['slot_id','unit_id','arm','frames','adaptation_frames','frozen_frames','max_attempts','max_tokens','max_wall_time_s','status','raw_result']
    with (output/'run-manifest.csv').open('x',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
        for slot in slots:
            writer.writerow(dict(slot_id=slot['slot_id'],unit_id=slot['unit_id'],arm=slot['arm'],frames=900,adaptation_frames=600,frozen_frames=300,
                max_attempts=600,max_tokens=2000000,max_wall_time_s=binding['max_wall_time_s'],status='OFFLINE_FIXTURE_ONLY' if presend_fixture else 'PENDING_EXPLICIT_AUTHORIZATION',raw_result='runs/'+slot['slot_id']))
    if presend_fixture:
        for p in output.iterdir():p.chmod(0o444)
        return dict(status='OFFLINE_FIXTURE_ONLY',plan=str(path),plan_sha256=contract.sha(path),slots=len(slots),model_calls=0)
    atomic_json(output/'authorization-request.json',dict(schema_version=contract.VERSION+':authorization_request',status='PENDING_USER_APPROVAL',
        plan_sha256=contract.sha(path),model=binding['chat_model'],independent_development_units=units,slots=len(slots),budgets=plan['budgets'],
        note='Resource ceilings, not forecast bill or formal N. Existing 300-frame pilot authorization is not reused. No inference until exact-plan approval.'))
    for p in output.iterdir():p.chmod(0o444)
    return dict(status='PREPARED_NO_INFERENCE',plan=str(path),plan_sha256=contract.sha(path),slots=len(slots),budgets=plan['budgets'],model_calls=0)

def claim_once(path, record):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(record, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    sync_directory(path.parent)


def prepare_remaining(output, *, after_v8=False, after_v9=False, after_v10=False):
    """Prepare a new single-use plan for only the sealed never-started slots."""
    gate()
    if sum((after_v8, after_v9, after_v10)) > 1:
        raise PermissionError('Choose exactly one sealed continuation source')
    origin, source, slots = (contract.v10_unstarted_continuation() if after_v10
                             else contract.v9_unstarted_continuation() if after_v9
                             else contract.v8_unstarted_continuation() if after_v8
                             else contract.v7_unstarted_continuation())
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    raw = ROOT/('docs/verification/20261123_g6_cloud_live_v10/raw' if after_v10
                else 'docs/verification/20261123_g6_cloud_live_v9/raw' if after_v9
                else 'docs/verification/20261123_g6_cloud_live_v8/raw' if after_v8
                else 'docs/verification/20261122_g6_cloud_live_v7/raw')
    for name in ('split', 'targets', 'exposure_index'):
        (output/source[name]).write_bytes((raw/source[name]).read_bytes())
    path = output/'development-plan.json'
    scope = (contract.REMAINING_V11_SCOPE if after_v10 else contract.REMAINING_V10_SCOPE if after_v9
             else contract.REMAINING_V9_SCOPE if after_v8 else contract.REMAINING_SCOPE)
    plan = dict(source, scope=scope, continuation=origin,
                execution_path=str(path), slots=slots, source_sha256=contract.source_hashes(),
                budgets=dict(max_attempts=len(slots)*600, max_tokens=len(slots)*2000000,
                             max_wall_time_s=len(slots)*source['binding']['max_wall_time_s'],
                             max_parallel_slots=1, max_execution_processes=2))
    atomic_json(path, plan)
    contract.validate_plan(path)
    with (output/'run-manifest.csv').open('x', newline='') as stream:
        fields = ['source_slot_id', 'slot_id', 'unit_id', 'arm', 'frames', 'max_attempts',
                  'max_tokens', 'max_wall_time_s', 'status', 'raw_result']
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for old_id, slot in zip(origin['source_slot_ids'], slots, strict=True):
            writer.writerow(dict(source_slot_id=old_id, slot_id=slot['slot_id'], unit_id=slot['unit_id'],
                arm=slot['arm'], frames=900, max_attempts=600, max_tokens=2000000,
                max_wall_time_s=source['binding']['max_wall_time_s'],
                status='PENDING_EXPLICIT_AUTHORIZATION', raw_result='runs/'+slot['slot_id']))
    atomic_json(output/'authorization-request.json', dict(
        schema_version=contract.VERSION+':authorization_request', status='PENDING_USER_APPROVAL',
        plan_sha256=contract.sha(path), slots=len(slots), budgets=plan['budgets'],
        prior_budget_consumption=origin,
        note='New single-use continuation after terminal host stop; only never-started slots. '
             'No retry/resume/replacement; original seven-unit denominator and all unresolved calls retained.'))
    for member in output.iterdir():
        member.chmod(0o444)
    return dict(status='PREPARED_NO_INFERENCE', plan=str(path), plan_sha256=contract.sha(path),
                slots=len(slots), budgets=plan['budgets'], model_calls=0)


def authorize(path,*,approved_sha256,approval_text):
    plan=contract.validate_plan(path)
    presend.no_paid_entry(plan)
    if contract.sha(path)!=approved_sha256 or not approval_text.strip():raise PermissionError('Explicit approval text and exact reviewed plan hash required')
    second.require_dispatch_clearance(plan)
    out=Path(path).parent/'authorization.json'
    if out.exists() or (out.parent/'batch-started.json').exists():raise PermissionError('Authorization is single use; no overwrite')
    record=dict(schema_version=contract.VERSION+':authorization',status='AUTHORIZED_SINGLE_USE_DEVELOPMENT',plan_sha256=approved_sha256,
        explicit_user_approval=True,approval_text=approval_text,budgets=plan['budgets'])
    claim_once(out, record)
    out.chmod(0o444);return dict(status='AUTHORIZED_NO_INFERENCE',authorization=str(out),plan_sha256=approved_sha256)

def slot_config(path,authorization,slot_id):
    plan,_=contract.validate_authorization(path,authorization)
    slot=next(s for s in plan['slots'] if s['slot_id']==slot_id)
    return contract.normalize_config(slot['public_execution'],binding=plan['binding'],plan_path=path,plan_sha256=contract.sha(path),
        authorization_path=authorization,authorization_sha256=contract.sha(authorization),slot_id=slot_id,
        scope=plan['scope'],slot=slot)

def embedding_inventory(binding, env):
    import requests
    url = env.get('OLLAMA_BASE_URL', 'http://localhost:11434').rstrip('/') + '/api/tags'
    with requests.Session() as session:
        session.trust_env = False
        response = session.get(url, timeout=5, allow_redirects=False)
        if response.status_code != 200:
            raise PermissionError('Ollama metadata endpoint must return HTTP 200 directly')
    name = binding['embedding_model']
    name = name if ':' in name else name + ':latest'
    matches=[x for x in response.json().get('models',[]) if x.get('name')==name]
    if len(matches)!=1 or matches[0].get('digest')!=binding['embedding_digest']:raise PermissionError('Installed local embedding identity changed')
    return dict(model=name,digest=binding['embedding_digest'],metadata_only=True)


def execute_slot(path,authorization,slot_id,*,supervised=None):
    if supervised is not None:
        from ..application import g6_dev05_live as live
        if type(supervised) is live.LiveStage:
            return live.execute_slot(path, authorization, slot_id, supervised)
        from scripts.g6_dev05_production_handoff import StagedCheck, StagedRequest, check_slot, signature_request
        if type(supervised) is StagedRequest:
            return signature_request(path,authorization,slot_id,supervised)
        if type(supervised) is StagedCheck:
            return check_slot(path,authorization,slot_id,supervised)
        from scripts.g6_dev05_research_entry import execute_disclosed_slot
        return execute_disclosed_slot(path, authorization, slot_id, supervised)
    routing.reject_dispatch(None, {'slot_id':slot_id})
    cfg=slot_config(path,authorization,slot_id);plan,slot=contract.validate_config(cfg)
    routing.reject_dispatch(plan['scope'], slot)
    runner_type = routing.select(plan['scope'], slot).runner_type()
    root=Path(path).parent/'runs'/slot_id
    if root.exists():raise PermissionError('G6 slot already exists: preserve it, never resume or reissue')
    marker = Path(path).parent / 'batch-started.json'
    claim = Path(path).parent / (slot_id + '.started.json')
    expected = dict(plan_sha256=cfg['g6_binding']['plan_sha256'],
                    authorization_sha256=cfg['g6_binding']['authorization_sha256'],
                    supervisor_pid=os.getppid())
    if not marker.is_file() or not claim.is_file():
        raise PermissionError('Slot requires an owned batch launch')
    batch = json.loads(marker.read_text())
    if any(batch.get(k) != v for k, v in expected.items()):
        raise PermissionError('Slot supervisor or approval changed')
    owned_claim = json.loads(claim.read_text())
    deadline = owned_claim.get('deadline_wall_s')
    if (type(deadline) not in (float, int) or not math.isfinite(deadline)
            or deadline > batch['deadline_wall_s']
            or owned_claim != dict(expected, slot_id=slot_id, deadline_wall_s=deadline)):
        raise PermissionError('Slot claim does not match the active supervisor')
    claim_once(claim.with_suffix('.consumed.json'), owned_claim)
    readiness = check_readiness(plan)
    verify_awake(batch['power_guard'])
    if wall_seconds() >= deadline:
        raise PermissionError('Slot wall budget ended during readiness checks')
    atomic_json(Path(path).parent/(slot_id+'.embedding-preflight.json'), readiness['local_embedding'])
    atomic_json(Path(path).parent/(slot_id+'.cloud-preflight.json'), readiness['cloud_gateway'])
    targets=json.loads((Path(path).parent/plan['targets']).read_text())['targets_by_unit'][slot['unit_id']]
    runner=runner_type(root,cfg,targets)
    try:
        result=runner.run();rows=[dict(source_frame=f,**row) for f,row in runner.store.rows('outcome')]
        from ..evaluation.staged_preference import score_frozen_phase
        from ..evaluation.preference_fixed_windows import FixedWindowPreferenceEvaluator
        user=cfg['users'][0]
        record=dict(unit_id=slot['unit_id'],arm=slot['arm'],summary=result,
            adaptation=FixedWindowPreferenceEvaluator(targets,initial_gap_m=cfg['initial']['gap_m']).score_run(user,[r for r in rows if r['source_frame']<600]),
            frozen_evaluation=score_frozen_phase(user,rows,targets=targets,initial_gap_m=slot['evaluation_initial']['gap_m']),
            scientific_support='NOT_EVALUATED',formal_result=False)
        atomic_json(root/'g6-development-result.json',record)
        if plan['scope']==technical.SCOPE:
            cost=ledger_cost(root/'requests.sqlite',embedding_model=plan['binding']['embedding_model'])
            review=technical.slot_acceptance(root,result,record['frozen_evaluation'],cost)
            atomic_json(root/'g6-technical-acceptance.json',review)
            return 0 if review['technical_pass'] else 2
        return 0 if result['technical_complete'] else 2
    finally:runner.close()

def ledger_cost(path, *, embedding_model=''):
    rows = []
    if path.exists():
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            rows = db.execute(
                "SELECT state,reservation,usage,usage_status,(" + contract.UNMETERED_LOCAL + ") "
                "FROM attempts",
                (embedding_model,),
            ).fetchall()
    known = reserved = unresolved = unmetered = local_reserved = unknown_usage = 0
    for state, reservation, usage, usage_status, local_vector in rows:
        unresolved += state in ('prepared', 'dispatch_started', 'unknown')
        if usage_status == 'known':
            known += json.loads(usage)['total_tokens']
        else:
            reserved += reservation
            if local_vector:
                unmetered += 1
                local_reserved += reservation
            else:
                unknown_usage += 1
    return dict(attempts=len(rows), known_tokens=known, reserved_tokens=reserved,
                unresolved_requests=unresolved, unknown_usage_requests=unknown_usage,
                local_embedding_unmetered=unmetered, local_embedding_reserved_tokens=local_reserved)

def provider_account_rejection(path, *, chat_model):
    """Read durable cloud failures; account-wide 401/403 must stop every arm."""
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        rows = db.execute(
            "SELECT e.detail FROM events e JOIN attempts a ON a.attempt_id=e.attempt_id "
            "WHERE a.model=? AND e.state='unknown' ORDER BY e.seq DESC", (chat_model,)
        )
        for (detail,) in rows:
            status = json.loads(detail).get('status_code')
            if status in (401, 403):
                return dict(http_status=status, reason='PROVIDER_AUTHENTICATION_OR_ACCOUNT_REJECTED',
                            source='durable_request_ledger', unresolved_reservation_retained=True)
    return None

def wait_group_exit(group_id, timeout_s=2):
    """Confirm disappearance, allowing Darwin's transient zombie-only EPERM."""
    deadline = wall_seconds() + timeout_s
    while True:
        try:
            os.killpg(group_id, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            # EPERM alone proves neither liveness nor exit. Never accept it as
            # success: a later ESRCH must confirm disappearance within the cap.
            pass
        remaining = deadline - wall_seconds()
        if remaining <= 0:
            return False
        time.sleep(min(.05, remaining))


def terminate_group(process):
    try:os.killpg(process.pid,signal.SIGTERM)
    except ProcessLookupError:pass
    except PermissionError:
        if wait_group_exit(process.pid):
            process.wait(timeout=5)
            return
        raise
    try:process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    # The group may outlive its leader after SIGTERM.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        if not wait_group_exit(process.pid):
            raise
    process.wait(timeout=5)

def require_group_exit(process):
    if wait_group_exit(process.pid):
        return
    terminate_group(process)
    if wait_group_exit(process.pid):
        return
    raise RuntimeError('Owned slot process group did not exit')


def check_readiness(plan):
    power = require_external_power()
    env, settings = contract.bound_settings(plan['binding'])
    return dict(host_power=power, cloud_gateway=cloud_gateway_preflight(settings['base_url']),
                local_embedding=embedding_inventory(plan['binding'], env))

def wait_for_slot(process, deadline, protection, command):
    while True:
        verify_awake(protection)
        remaining = deadline - wall_seconds()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(command, 0)
        try:
            return process.wait(timeout=min(remaining, .5))
        except subprocess.TimeoutExpired:
            pass


def execute_batch(path,authorization):
    started = wall_seconds()
    path=Path(path).resolve();authorization=Path(authorization).resolve();plan,_=contract.validate_authorization(path,authorization)
    gate();output=path.parent
    if any((output / name).exists() for name in ('runs', 'batch-status.json', 'batch-started.json')):
        raise PermissionError('Batch already used; no retry or resume')
    deadline = started + plan['budgets']['max_wall_time_s']
    if plan['stop_policy'] != contract.CONTINUATION_STOP_POLICY:
        first_unit = plan['slots'][0]['unit_id']
        n = sum(s['unit_id'] == first_unit for s in plan['slots'])
        deadline = min(deadline, started + n * plan['binding']['max_wall_time_s'])
    readiness = check_readiness(plan) if wall_seconds() < deadline else {}
    if wall_seconds() >= deadline:
        return execute_ready_batch(path, authorization, plan, readiness, {}, started=started)
    with ExitStack() as stack:
        protection = stack.enter_context(hold_awake())
        verify_awake(protection)
        return execute_ready_batch(path, authorization, plan, readiness, protection,
                                   started=started, release_protection=stack.close)


def record_wall_stop(record, started, unit_deadline, deadline):
    now = wall_seconds()
    bound = 'pilot' if now >= deadline else 'unit' if now >= unit_deadline else None
    if bound is None:
        return False
    record['wall_stop'] = dict(bound=bound, elapsed_s=now-started,
                               deadline_wall_s=deadline if bound == 'pilot' else unit_deadline)
    if record['status'] == 'COMPLETED':
        record['status'] = 'COMPLETED_AFTER_WALL_LIMIT'
    return True


def execute_ready_batch(path, authorization, plan, readiness, protection, *, started=None, release_protection=None,
                        sdk_probe=None):
    if started is None:
        started = wall_seconds()
    if sdk_probe is not None:
        from scripts.g6_dev05_sdk_supervisor import SDKProbe
        if type(sdk_probe) is not SDKProbe or plan is not None or readiness:
            raise PermissionError('Only the fixed offline SDK supervisor probe may use this branch')
        plan = sdk_probe.schedule(path, authorization, fresh=True)
        readiness = dict(execution_kind='OFFLINE_SDK_PROBE', external_requests=0, research_slots=0)
    output = path.parent
    ownership = dict(plan_sha256=contract.sha(path), authorization_sha256=contract.sha(authorization),
                     supervisor_pid=os.getpid())
    deadline = started + plan['budgets']['max_wall_time_s']
    if sdk_probe is not None:
        deadline = min(deadline, wall_seconds() + sdk_probe.expires_at - time.time())
    if plan.get('scope') == supplement.SCOPE:
        remaining = plan['continuation']['latest_end_epoch_s'] - time.time()
        if remaining <= 0:
            raise PermissionError('Original R4 machine window has ended')
        deadline = min(deadline, wall_seconds() + remaining)
    claim_once(output / 'batch-started.json', dict(ownership, started_epoch_s=time.time()-(wall_seconds()-started),
                    started_wall_s=started,
                    deadline_wall_s=deadline, clock_includes_suspend=True, power_guard=protection, **readiness))
    results = [dict(slot_id=slot['slot_id'], status='NOT_STARTED') for slot in plan['slots']]
    prefix = sdk_probe.admitted_prefix if sdk_probe is not None else None
    isolate_slot_failure = plan['stop_policy'] == contract.CONTINUATION_STOP_POLICY
    slot_wall = plan['binding']['max_wall_time_s']
    unit_sizes = Counter(s['unit_id'] for s in plan['slots'])
    unit_deadlines = {}
    stopped = False

    def save_status():
        atomic_json(output / 'batch-status.json', dict(
            **ownership, runs=results, planned=len(results),
            pending=sum(record['status'] == 'NOT_STARTED' for record in results),
            wall_elapsed_s=wall_seconds() - started, stop_policy=plan['stop_policy'],
            scientific_support='NOT_EVALUATED',
            **(readiness if sdk_probe is not None else {}),
        ))

    save_status()
    for index, slot in enumerate(plan['slots']):
        sid=slot['slot_id']
        if stopped:
            record = dict(slot_id=sid, status='NOT_STARTED_BATCH_STOP', exit_code=None)
        elif prefix is not None and index >= prefix:
            record = dict(slot_id=sid, status='NOT_STARTED_OUT_OF_SCOPE', exit_code=None)
        else:
            process=None
            failure_stage='before_launch'
            unit = slot['unit_id']
            # The first target also owns batch setup. Never renew a unit's allowance.
            unit_start = wall_seconds() if index else started
            unit_deadline = (deadline if isolate_slot_failure else
                             unit_deadlines.setdefault(unit, unit_start + unit_sizes[unit] * slot_wall))
            slot_deadline = min(deadline, unit_deadline, wall_seconds() + slot_wall)
            try:
                if wall_seconds() >= slot_deadline:
                    raise TimeoutError('Deadline before slot checks')
                verify_awake(protection)
                if sdk_probe is None:
                    contract.validate_authorization(path,authorization)
                else:
                    sdk_probe.schedule(path, authorization)
                if contract.sha(path) != ownership['plan_sha256'] or contract.sha(authorization) != ownership['authorization_sha256']:
                    raise PermissionError('Active batch identity changed')
                now = wall_seconds()
                command=[sys.executable,str(ROOT/'scripts/run_g6_cloud_development.py'),'run-slot','--plan',str(path),'--authorization',str(authorization),'--slot',sid]
                if now>=slot_deadline:record=dict(slot_id=sid,status='NOT_STARTED_WALL_LIMIT',exit_code=None)
                else:
                    claim_once(output / (sid + '.started.json'), dict(ownership, slot_id=sid, deadline_wall_s=slot_deadline))
                    results[index] = dict(slot_id=sid, status='STARTED_WITHOUT_FINAL_STATUS')
                    save_status()
                    with (output/(sid+'.log')).open('x') as log:
                        if wall_seconds() >= slot_deadline:
                            raise TimeoutError('Deadline before worker launch')
                        env = dict(os.environ,PYTHONDONTWRITEBYTECODE='1')
                        if sdk_probe is not None:
                            command, env = sdk_probe.child(path, sid, ownership, slot_deadline)
                        process=subprocess.Popen(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
                                                 start_new_session=True,env=env)
                        failure_stage='wait_slot'
                        try:
                            code=wait_for_slot(process, slot_deadline, protection, command)
                            record=dict(slot_id=sid,status='COMPLETED' if code==0 else 'FAILED',exit_code=code)
                            if code == 0 and wall_seconds() >= slot_deadline:
                                record['status'] = 'INTERRUPTED_WALL_LIMIT'
                        except subprocess.TimeoutExpired:
                            terminate_group(process)
                            record=dict(slot_id=sid,status='INTERRUPTED_WALL_LIMIT',exit_code=process.returncode)
                        if isolate_slot_failure:
                            failure_stage='verify_process_group_exit'
                            require_group_exit(process)
                        if sdk_probe is not None:
                            failure_stage='verify_offline_slot_exit'
                            if not wait_group_exit(process.pid):
                                terminate_group(process)
                                raise RuntimeError('SDK probe left a live process group')
                            if record['status'] == 'COMPLETED':
                                sdk_probe.reconcile(sid, process.pid)
                            elif prefix is not None:
                                from scripts.g6_dev05_research_entry import failed_accounting
                                record['stopped_spend'] = failed_accounting(sdk_probe, sid)
                record['command']=command
                if process is not None:
                    record.update(process_pid=process.pid, process_group_id=process.pid)
            except BaseException as exc:
                record=dict(slot_id=sid,status='INTERRUPTED_OR_LAUNCH_FAILED',
                            exit_code=getattr(process,'returncode',None),
                            error_type=type(exc).__name__,failure_stage=failure_stage)
                if process is None and isinstance(exc, TimeoutError) and wall_seconds() >= slot_deadline:
                    record['status'] = 'NOT_STARTED_WALL_LIMIT'
                if type(exc).__name__ == 'RequestUnresolved':
                    record['reason'] = str(exc)
                if process is not None:
                    record.update(process_pid=process.pid, process_group_id=process.pid)
                    try:
                        terminate_group(process)
                    except (OSError, subprocess.TimeoutExpired) as cleanup_error:
                        record['cleanup_error_type'] = type(cleanup_error).__name__
                        record['cleanup_error_errno'] = getattr(cleanup_error, 'errno', None)
                        record['cleanup_error_message'] = getattr(cleanup_error, 'strerror', None)
            try:
                ledger_path = output / 'runs' / sid / 'requests.sqlite'
                may_continue = (record['status'] == 'INTERRUPTED_WALL_LIMIT'
                                or record.get('exit_code') == 2)
                if (record['status'] == 'COMPLETED' or (isolate_slot_failure and may_continue)) and not ledger_path.is_file():
                    raise ValueError('Slot is missing its request ledger')
                cost = ledger_cost(ledger_path, embedding_model=plan['binding']['embedding_model'])
                limits = slot['public_execution']['run_limits']
                if cost['attempts'] > limits['max_attempts'] or cost['known_tokens'] + cost['reserved_tokens'] > limits['max_tokens']:
                    record['status'] = 'ACCOUNTING_BUDGET_EXCEEDED'
                    may_continue = False
                record['cost'] = cost
                account_rejection = provider_account_rejection(ledger_path, chat_model=plan['binding']['chat_model'])
                if account_rejection:
                    record['batch_stop'] = account_rejection
                    may_continue = False
            except (sqlite3.Error, ValueError, KeyError, TypeError):
                record['cost'] = None
                record['status'] = 'ACCOUNTING_UNRESOLVED'
                may_continue = False
            if record['status']=='COMPLETED' and record['cost'] and (record['cost']['unresolved_requests'] or record['cost']['unknown_usage_requests']):
                record['status']='COMPLETED_WITH_UNRESOLVED_ACCOUNTING'
            stopped = record['status'] != 'COMPLETED' and not (isolate_slot_failure and may_continue)
        if sdk_probe is not None and prefix == 5 and index < prefix:
            record['local_workload'] = 'isolated_study' if sdk_probe.isolated_slot(sid) else 'transport_check_only'
        results[index] = record
        # Reconcile late results, including reservations. Neither the final ledger
        # read nor the atomic status write may turn a late batch into a success.
        if index == len(results)-1 and release_protection is not None:
            try:
                release_protection()
            except Exception as exc:
                record['cleanup_error_type'] = type(exc).__name__
                if record['status'] == 'COMPLETED':
                    record['status'] = 'HOST_CLEANUP_FAILED'
        if record['status'] in ('NOT_STARTED_BATCH_STOP', 'NOT_STARTED_OUT_OF_SCOPE'):
            save_status()
            continue
        stopped = record_wall_stop(record, started, unit_deadline, deadline) or stopped
        save_status()
        if 'wall_stop' not in record and record_wall_stop(record, started, unit_deadline, deadline):
            stopped = True
            save_status()
    if prefix is not None:
        return 0 if all(r['status']=='COMPLETED' for r in results[:prefix]) and all(
            r['status']=='NOT_STARTED_OUT_OF_SCOPE' for r in results[prefix:]) else 2
    return 0 if all(record['status'] == 'COMPLETED' for record in results) else 2

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    prep=sub.add_parser('prepare');prep.add_argument('--output-dir',type=Path,required=True);prep.add_argument('--units',type=int)
    modes=prep.add_mutually_exclusive_group()
    modes.add_argument('--calibration',action='store_true')
    modes.add_argument('--window-candidate',action='store_true')
    unit2=sub.add_parser('prepare-r4-unit2',help='Materialize only the reviewed offline second R4 unit')
    offline=sub.add_parser('prepare-presend',help='Pin the tested transport in a non-billable five-arm mechanical qualification')
    pair=sub.add_parser('prepare-presend-real-pair',help='Prepare a pinned two-arm technical draft without credentials or inference')
    pair.add_argument('--after-awake-window',action='store_true',help='Prepare independent unit 0002; never resume unit 0001')
    offline.add_argument('--output-dir',type=Path,required=True)
    sub.add_parser('prepare-r4-unit2-unstarted',help='Prepare only the four never-started arms of the stopped R4 unit')
    unit2.add_argument('--archive',required=True,type=Path)
    unit2.add_argument('--dispatch-budget', action='store_true', help='Separate, single-use local USD-budget plan')
    remaining = sub.add_parser('prepare-remaining')
    remaining.add_argument('--output-dir', type=Path, required=True)
    continuation_source = remaining.add_mutually_exclusive_group()
    continuation_source.add_argument('--after-v8', action='store_true')
    continuation_source.add_argument('--after-v9', action='store_true')
    continuation_source.add_argument('--after-v10', action='store_true')
    for action in ('check', 'preflight'):
        check = sub.add_parser(action)
        check.add_argument('--plan', type=Path, required=True)
    auth=sub.add_parser('authorize');auth.add_argument('--plan',type=Path,required=True);auth.add_argument('--approved-plan-sha256',required=True);auth.add_argument('--approval-text',required=True)
    for action in ('execute','run-slot'):
        item=sub.add_parser(action);item.add_argument('--plan',type=Path,required=True);item.add_argument('--authorization',type=Path,required=True)
        if action=='run-slot':item.add_argument('--slot',required=True)
    args=p.parse_args(argv)
    if args.action=='prepare-presend-real-pair':
        gate()
        result=technical.prepare(ROOT,fresh=args.after_awake_window)
    elif args.action=='prepare-presend':
        result=prepare(args.output_dir,units=1,window_candidate=True,presend_fixture=True)
    elif args.action=='prepare-r4-unit2-unstarted':
        gate()
        result=supplement.prepare(ROOT)
    elif args.action=='prepare-r4-unit2':
        gate()
        result=second.prepare(ROOT,args.archive,dispatch=args.dispatch_budget)
    elif args.action=='prepare':
        units = args.units if args.units is not None else contract.CALIBRATION_UNITS if args.calibration else 1 if args.window_candidate else 2
        result=prepare(args.output_dir,units=units,calibration=args.calibration,window_candidate=args.window_candidate)
    elif args.action=='prepare-remaining':
        result=prepare_remaining(args.output_dir, after_v8=args.after_v8, after_v9=args.after_v9, after_v10=args.after_v10)
    elif args.action in ('check', 'preflight'):
        plan=contract.validate_plan(args.plan)
        if plan['scope']==technical.SCOPE:
            if args.action=='check':
                print(json.dumps(dict(status='VALID_TECHNICAL_DRAFT_NO_INFERENCE',plan_sha256=contract.sha(args.plan),
                                      slots=len(plan['slots']),budgets=plan['budgets'],admission=plan['admission'],model_calls=0)))
                return 0
            contract.validate_authorization(args.plan,args.plan.with_name('authorization.json'))
        if plan['scope']==presend.SCOPE:
            if args.action=='preflight':
                presend.no_paid_entry(plan)
            print(json.dumps(dict(status='VALID_OFFLINE_FIXTURE_ONLY',slots=len(plan['slots']),plan_sha256=contract.sha(args.plan),model_calls=0)))
            return 0
        if plan['scope']==second.SCOPE and plan['admission']['dispatch_status']!=second.DISPATCH:
            if args.action=='preflight':
                second.require_dispatch_clearance(plan)
            print(json.dumps(dict(status='OFFLINE_ADMITTED_DISPATCH_BLOCKED',plan_sha256=contract.sha(args.plan),
                                  slots=len(plan['slots']),admission=plan['admission'],model_calls=0)))
            return 0
        contract.bound_settings(plan['binding'])
        result=dict(status='VALID_DRAFT_NO_INFERENCE',plan_sha256=contract.sha(args.plan),slots=len(plan['slots']),budgets=plan['budgets'],model_calls=0)
        if args.action == 'preflight':
            gate()
            result.update(check_readiness(plan))
            result['status'] = 'PREFLIGHT_PASS_PENDING_EXPLICIT_APPROVAL'
    elif args.action=='authorize':result=authorize(args.plan,approved_sha256=args.approved_plan_sha256,approval_text=args.approval_text)
    elif args.action=='execute':return execute_batch(args.plan,args.authorization)
    else:return execute_slot(args.plan,args.authorization,args.slot)
    print(json.dumps(result,ensure_ascii=False));return 0
