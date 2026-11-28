"""Review successes and the unresolved native request without resending it."""
from pathlib import Path
from collections import Counter
import gzip,hashlib,json,sqlite3,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.execution_store import unpack_body
from responsivegpt.infrastructure.cloud_backbone import decode_response,request_payload
from responsivegpt.application.planning_schema import validate_planning_output
from responsivegpt.application.preference_reasoning import validate_output
from responsivegpt.domain.logic import coerce_json
def save(n,v):(HERE/n).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
def rows(p,query):
    c=sqlite3.connect('file:'+str(p)+'?mode=ro',uri=True);c.row_factory=sqlite3.Row
    try:return [dict(r) for r in c.execute(query)]
    finally:c.close()
code=json.loads((HERE/'cloud-source-freeze.json').read_text())
for path,want in code.items():assert hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==want,path
results=json.loads((HERE/'integration-results.json').read_text())['results'];assert len(results)==3
total=Counter();reviews=[];unresolved=[]
for r in results:
    d=HERE/r['name'];root=d/'runs/env_recheck';plan=json.loads((d/'pilot-public-manifest.json').read_text())
    profile=plan['binding']['backbone_profile'];requests=rows(root/'requests.sqlite','SELECT * FROM attempts')
    summary=r['summary'];counts=Counter(attempts=len(requests));contexts=Counter();states=Counter();native_valid=Counter()
    tasks=rows(root/'slow.sqlite','SELECT * FROM tasks');taskmap={t['task_id']:json.loads(t['body']) for t in tasks}
    for t in tasks:
        assert content_hash(json.loads(t['body']))==t['body_hash']
        if t['response'] is not None:assert content_hash(json.loads(t['response']))==t['response_hash']
    for q in requests:
        counts['cloud_attempts' if q['context']!='retrieval' else 'local_embedding_attempts']+=1
        contexts[q['context']]+=1;states[q['state']]+=1
        counts['known_tokens' if q['usage_status']=='known' else 'reserved_tokens']+=json.loads(q['usage'])['total_tokens'] if q['usage_status']=='known' else q['reservation']
        if q['response'] is None:
            events=rows(root/'requests.sqlite',"SELECT state,detail,occurred_at FROM events WHERE attempt_id='"+q['attempt_id']+"'")
            unresolved.append({'case':r['name'],'attempt_id':q['attempt_id'],'context':q['context'],'state':q['state'],'reservation':q['reservation'],
                'events':events,'action':'Retain unknown and reservation; do not resume or resend. Provider receipt/usage reconciliation required; no read-only reconciliation API/receipt is available in this integration.'})
            continue
        assert hashlib.sha256(q['response'].encode()).hexdigest()==q['response_sha256']
        if q['context']=='retrieval':continue
        wire=json.loads(q['request']);messages=wire['messages']
        if 'system' in wire:messages=[{'role':'system','content':wire['system']},*messages]
        assert request_payload(profile,messages,wire['max_tokens'])==wire
        stored=json.loads(q['response']);original=stored['provider_response']['raw_response']
        normalized=decode_response(profile,original);assert normalized.protocol_error is None
        text=normalized.choices[0].message.content;output=coerce_json(text)
        if q['context']=='planning':validate_planning_output(output)
        if q['context']=='preference':validate_output(taskmap[output['task_id']]['payload'],output)
        assert q['state']=='parsed';native_valid[q['context']]+=1
    counts['known_plus_reserved_tokens']=counts['known_tokens']+counts['reserved_tokens']
    assert counts['attempts']<=40 and counts['known_plus_reserved_tokens']<=110000
    assert summary['cost']['known_tokens']==counts['known_tokens'] and summary['cost']['reserved_tokens']==counts['reserved_tokens']
    assert not summary['claim_supported'] and summary['formal_result_eligibility']=='PILOT_ONLY'
    assert r['combined_rss_peak_bytes']<=1024**3 and r['output_peak_bytes']<=512*1024**2
    for f in rows(root/'execution.sqlite','SELECT * FROM phases'):assert content_hash(unpack_body(f['body']))==f['body_hash']
    versions=rows(root/'preferences.sqlite','SELECT * FROM versions ORDER BY version')
    for v in versions:assert content_hash({'user_id':v['user_id'],'values':json.loads(v['body'])})==v['content_hash']
    feedback=rows(root/'preferences.sqlite','SELECT * FROM feedback')
    for v in feedback:assert content_hash(json.loads(v['body']))==v['body_hash']
    profiles=rows(root/'preferences.sqlite','SELECT user_id,version,body FROM profiles')
    with gzip.open(root/'trajectory.jsonl.gz','rt') as stream:trajectory=[json.loads(line) for line in stream]
    for n,v in enumerate(trajectory):
        assert n==v['source_frame'];x=v['execution'];assert x['controller']['final_accel_mps2']==x['outcome']['executed_accel_mps2']
        if n:assert trajectory[n-1]['execution']['outcome']['after']==x['outcome']['before']
    complete=summary['technical_complete']
    if complete:
        assert r['exit_code']==0 and len(trajectory)==30 and set(native_valid)=={'reactive','planning','preference'}
        assert profiles[0]['version']>=1 and max(v['execution']['effective_snapshot']['profile_version'] for v in trajectory)>=1
    reviews.append({'name':r['name'],'model':profile['model'],'compatibility_status':'PASS' if complete else 'HOLD_UNRESOLVED',
        'technical_complete':complete,'source_frames':len(trajectory),'native_valid_by_role':dict(native_valid),'contexts':dict(contexts),'states':dict(states),
        'profile_version':profiles[0]['version'],'profile_versions_used_in_execution':sorted({v['execution']['effective_snapshot']['profile_version'] for v in trajectory}),'evaluation_valid':summary['evaluation_valid'],'feedback_statuses':dict(Counter(v['status'] for v in feedback)),
        'slow_task_statuses':dict(Counter(v['status'] for v in tasks)),**counts,
        'wall_elapsed_s':r['wall_elapsed_s'],'combined_rss_peak_bytes':r['combined_rss_peak_bytes'],'outcomes':summary['outcomes'],
        'native_request_and_response_reviewed':True,'hidden_targets_in_requests':False})
    total.update(counts)
prior=json.loads((HERE/'suite-plan.json').read_text())['prior_costs_retained']
assert total['attempts']+prior['attempts']<=180 and total['known_plus_reserved_tokens']+prior['known_plus_reserved_tokens']<=450000
old_unknown=json.loads((ROOT/'docs/verification/20261108_multimodel_integration_v1/claude-reconciliation-needed.json').read_text())
for r in results:
    p=HERE/r['name']/'runs/env_recheck/requests.sqlite'
    for q in rows(p,"SELECT * FROM attempts WHERE context != 'retrieval'"):
        assert q['attempt_id']!=old_unknown['client_attempt_id'] and q['logical_key']!=old_unknown['logical_key']
        assert hashlib.sha256(q['request'].encode()).hexdigest()!=old_unknown['ledger_request_sha256']
save('unresolved-requests.json',{'status':'HOLD_UNRESOLVED' if unresolved else 'NO_NEW_UNRESOLVED','prior_unknown_preserved':old_unknown,'requests':unresolved,'automatic_retry_permitted':False})
save('integration-content-review.json',{'result':'PASS' if all(r['technical_complete'] for r in reviews) else 'REVIEW_COMPLETE_PARTIAL_HOLD','current_source_sha256':code,'models_planned':3,
    'models_technical_complete':sum(r['technical_complete'] for r in reviews),'models':reviews,'totals':dict(total),
    'all_three_live_accepted':all(r['technical_complete'] for r in reviews),'scientific_claim_supported':False,'effect_comparison_performed':False,
    'finding':'Actual .env settings consumed by standard prepare CLI and frozen manifests. New env-recheck/brake context is a distinct explicitly requested task; no old unknown attempt/request was restored or resent. All prior fees and reservations remain. This is technical compatibility only.'})
print({'review':'COMPLETE','models_complete':sum(r['technical_complete'] for r in reviews),**dict(total),'unresolved_calls':len(unresolved)})
