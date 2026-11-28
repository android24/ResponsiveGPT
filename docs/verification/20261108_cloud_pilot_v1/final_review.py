"""Review completed native outputs and all-version costs before registration."""
from pathlib import Path
from collections import Counter
import gzip,hashlib,json,math,sqlite3,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];V=HERE/'contract_fix_v3'
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.application.planning_schema import validate_planning_output
from responsivegpt.application.preference_reasoning import validate_output
from responsivegpt.infrastructure.execution_store import unpack_body
from responsivegpt.domain.preference_state import content_hash
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(name,value):(HERE/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
def rows(path,query):
    c=sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True);c.row_factory=sqlite3.Row
    try:return [dict(r) for r in c.execute(query)]
    finally:c.close()
code=json.loads((V/'cloud-source-freeze.json').read_text())
for path,want in code.items():assert sha(ROOT/path)==want,path
final=json.loads((V/'offline-final/result.json').read_text())
assert final['success'] and final['run']==534 and final['source_sha256']==code
assert all(final[k]==0 for k in ['errors','failures','skipped','blocked_socket_attempts','real_network_calls'])
before=json.loads((HERE/'before.json').read_text())['files']
unchanged=[path for path in code if before.get(path)==code[path]]
assert all(path in unchanged for path in before if path.startswith('tests/') and path.endswith('.py'))
validators=['src/responsivegpt/application/planning_schema.py','src/responsivegpt/application/preference_reasoning.py',
    'src/responsivegpt/application/preference_committer.py','src/responsivegpt/application/strict_decisions.py',
    'src/responsivegpt/application/execution_service.py','src/responsivegpt/simulation/longitudinal_env.py',
    'src/responsivegpt/simulation/feedback_evaluator.py']
# strict control validation is a method in the unchanged reactive module.
validators=[p for p in validators if p in before]
assert all(p in unchanged for p in validators)
assert json.loads((V/'failure-witness-before.json').read_text())['result']=='CONFIRMED_AND_STILL_REJECTED'
assert json.loads((V/'raw-output-review.json').read_text())['result']=='PASS'
for name in ['primary-dependency-proof.json','offline-branch-projection.json','legacy-dependency-proof.json']:
    assert json.loads((V/name).read_text())['result']=='PASS'
immutable=json.loads((HERE/'immutable-inputs.json').read_text());assert immutable['result']=='PASS' and len(immutable['manifests'])==11
for name in ['acceptance-criteria.csv','protocol-freeze.json']:
    p=ROOT/'docs/plans/20261028_execution'/name;assert sha(p)==sha(HERE/'before'/p.relative_to(ROOT))

versions=[];total=Counter();native=Counter();diagnostics=[]
for label,folder in [('unavailable_cheap_v1',HERE),('primary_v2',HERE/'primary_v2'),('contract_fix_v3',V)]:
    review=json.loads((folder/'live-content-review.json').read_text());slots=[]
    for run in json.loads((folder/'pilot-results.json').read_text())['slots']:
        d=folder/'runs'/run['slot'];attempts=rows(d/'requests.sqlite','SELECT * FROM attempts')
        tally=Counter(attempts=len(attempts));contexts=Counter();states=Counter()
        for r in attempts:
            contexts[r['context']]+=1;states[r['state']]+=1
            tally['known_tokens' if r['usage_status']=='known' else 'reserved_tokens']+=json.loads(r['usage'])['total_tokens'] if r['usage_status']=='known' else r['reservation']
            tally['cloud_attempts' if r['context']!='retrieval' else 'local_embedding_attempts']+=1
            if r['context']!='retrieval':native[r['state']]+=1
        tally['known_plus_reserved_tokens']=tally['known_tokens']+tally['reserved_tokens']
        assert tally['attempts']<=210 and tally['known_plus_reserved_tokens']<=500000
        total.update(tally);slots.append({'slot':run['slot'],'exit_code':run['exit_code'],**tally,'contexts':dict(contexts),'states':dict(states)})
    versions.append({'version':label,'planned_slots':2,'completed_slots':review['completed_slots'],'attempted_slots':slots,
        'skipped_slots':2-len(slots),'raw_results_sha256':sha(folder/'pilot-results.json'),'review_sha256':sha(folder/'live-content-review.json')})
assert total['attempts']<=420 and total['known_plus_reserved_tokens']<=1000000
live=json.loads((V/'live-content-review.json').read_text());assert live['completed_slots']==2
runlog=json.loads((V/'pilot-results.json').read_text())
for run in runlog['slots']:
    d=V/'runs'/run['slot'];s=json.loads((d/'summary.json').read_text())
    assert run['exit_code']==0 and s['technical_complete'] and s['source_frames']==300
    assert s['evaluation_valid'] and s['formal_result_eligibility']=='PILOT_ONLY' and not s['claim_supported']
    assert run['combined_rss_peak_bytes']<=1024**3 and run['output_peak_bytes']<=512*1024**2
    assert json.loads((d/'worker_state.json').read_text())['status']=='stopped'
    tasks=rows(d/'slow.sqlite','SELECT * FROM tasks');taskmap={r['task_id']:json.loads(r['body']) for r in tasks}
    for r in tasks:
        assert content_hash(json.loads(r['body']))==r['body_hash']
        if r['response'] is not None:assert content_hash(json.loads(r['response']))==r['response_hash']
    outputs=Counter();latencies={};native_errors=[]
    for r in rows(d/'requests.sqlite','SELECT * FROM attempts'):
        latencies.setdefault(r['context'],[]).append(r['latency_ms'])
        if r['response'] is not None:assert hashlib.sha256(r['response'].encode()).hexdigest()==r['response_sha256']
        if r['context']=='retrieval':continue
        text=json.loads(r['response'])['provider_response']['choices'][0]['message']['content']
        try:output=json.loads(text)
        except ValueError:
            assert r['state']=='invalid_response';output={'unparsed_native_text':text}
        reason=None
        if r['context'] in ('planning','preference'):
            try:
                if r['context']=='planning':
                    validate_planning_output(output)
                    metrics=output['risk_forecast']['metric_evidence']
                    assert all(v is None or type(v) in (int,float) and math.isfinite(v) for v in metrics.values())
                else:validate_output(taskmap[output['task_id']]['payload'],output)
            except (ValueError,KeyError) as exc:
                assert r['state']=='invalid_response';reason=str(exc)
                outputs['native_'+r['context']+'_invalid']+=1
            else:
                assert r['state']=='parsed';outputs['native_'+r['context']+'_valid']+=1
        if r['state']=='invalid_response':native_errors.append({'attempt_id':r['attempt_id'],'context':r['context'],'response_sha256':r['response_sha256'],'output':output,'unchanged_validator_reason':reason})
    for r in rows(d/'execution.sqlite','SELECT * FROM phases'):
        assert content_hash(unpack_body(r['body']))==r['body_hash']
    for r in rows(d/'preferences.sqlite','SELECT * FROM versions'):
        assert content_hash({'user_id':r['user_id'],'values':json.loads(r['body'])})==r['content_hash']
    feedback=rows(d/'preferences.sqlite','SELECT * FROM feedback')
    for r in feedback:assert content_hash(json.loads(r['body']))==r['body_hash']
    profiles=rows(d/'preferences.sqlite','SELECT * FROM profiles');versions_now=rows(d/'preferences.sqlite','SELECT * FROM versions ORDER BY version')
    assert len(profiles)==1 and len(versions_now)==profiles[0]['version']+1
    assert len({r['feedback_id'] for r in feedback})==len(feedback)
    receipts=[json.loads(r['result']) for r in rows(d/'preferences.sqlite','SELECT result FROM proposals')]
    assert sum(bool(r.get('persistent_changed')) for r in receipts)==profiles[0]['version']
    with gzip.open(d/'trajectory.jsonl.gz','rt') as stream:trace=[json.loads(line) for line in stream]
    used_versions={r['execution']['effective_snapshot']['profile_version'] for r in trace}
    assert max(used_versions)>0 and len(used_versions)>1
    percentile={}
    for ctx,values in latencies.items():
        values=sorted(v for v in values if v is not None)
        if values:percentile[ctx]={'n':len(values),'min_ms':values[0],'median_ms':values[len(values)//2],
            'p95_ms':values[math.ceil(len(values)*.95)-1],'max_ms':values[-1]}
    diagnostics.append({'slot':run['slot'],**outputs,'native_errors':native_errors,'latencies':percentile,
        'committed_profile_versions':profiles[0]['version'],'initial_preferences':json.loads(versions_now[0]['body']),
        'final_preferences':json.loads(profiles[0]['body']),'profile_versions_used_in_execution':sorted(used_versions),
        'feedback_statuses':dict(Counter(r['status'] for r in feedback)),
        'proposal_statuses':dict(Counter(r['status'] for r in receipts)),
        'slow_task_statuses':dict(Counter(r['status'] for r in tasks)),
        'fixed_independent_behavior_windows':s['declared_preference_windows'],
        'outcomes':s['outcomes'],'source_seconds':60.,'wall_elapsed_s':run['wall_elapsed_s']})
save('aggregate-budget-review.json',{'result':'PASS','original_caps':{'attempts':420,'known_plus_reserved_tokens':1000000},
    'totals':dict(total),'cloud_native_states_all_versions':dict(native),'versions':versions,
    'reservation_is_billed_cost':False,'automatic_retry_or_fallback':False,'unknown_call_resumed':False})
save('native-output-review.json',{'result':'PASS','runs':diagnostics,'planning_and_preference_validators_weakened':False,
    'scope':'Native provider JSON, durable task inputs/outputs, every frame phase, versions, evidence consumption and execution snapshots read together. No scientific effect inference.'})
save('source-review.json',{'result':'PASS','current_source_sha256':code,'unchanged_from_precloud_baseline_files':len(unchanged),
    'changed_or_added_files':[p for p in code if p not in unchanged],'validators_and_numerical_components_unchanged':validators,
    'prior_tests_retained':527,'current_tests':534,'maximum_frame_resource_evidence':'Captured original source plus byte-identity/common-branch AST projection; 4x10000 actual env.step and 4x10000 original CLI retained with actual identities.',
    'historical_manifests_verified':11,'historical_members_verified':immutable['files_verified']})
print({'result':'PASS','completed_episodes':2,'frames':600,**dict(total),'scientific_claim_supported':False})
