"""Read actual traces, requests, state transactions and schemas before promotion."""
from pathlib import Path
from collections import Counter
import ast,csv,difflib,gzip,hashlib,json,sqlite3,sys
import jsonschema
HERE=Path(__file__).resolve().parent;ROOT=Path.cwd()
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from responsivegpt.domain.preference_state import content_hash
from responsivegpt.infrastructure.execution_store import unpack_body
from responsivegpt.application.effective_snapshot import EffectiveSnapshot
from responsivegpt.application.preference_reasoning import validate_output

def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def save(n,v):(HERE/n).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
def methods(p):
    return {f'{c.name}.{m.name}':ast.dump(m,include_attributes=False) for c in ast.parse(p.read_text()).body if isinstance(c,ast.ClassDef)
            for m in c.body if isinstance(m,ast.FunctionDef) and m.name.startswith('test_')}
def db(p):
    con=sqlite3.connect('file:'+str(p)+'?mode=ro',uri=True);con.row_factory=sqlite3.Row;return con
def body(row):
    value=unpack_body(row['body']);assert content_hash(value)==row['body_hash'];return value
def key(kind,request):return kind,hashlib.sha256(json.dumps(request,sort_keys=True).encode()).hexdigest()

def main(final_name):
    final=HERE/final_name;result=json.loads((final/'result.json').read_text());code=result['source_sha256']
    assert result['success'] and all(result[k]==0 for k in ('failures','errors','skipped','blocked_socket_attempts','real_network_calls'))
    for n,want in code.items():assert sha(ROOT/n)==want
    baseline=json.loads((HERE/'before.json').read_text())['files'];counts=Counter();changes=[];patch=[]
    for n,want in code.items():
        old=HERE/'before'/n;current=ROOT/n
        if baseline.get(n)!=want:
            changes.append({'path':n,'before':baseline.get(n),'after':want})
            patch.extend(difflib.unified_diff(old.read_text().splitlines(True) if old.exists() else [],current.read_text().splitlines(True),fromfile='W6-before/'+n,tofile='W6-final/'+n))
        if n.startswith('tests/') and Path(n).name.startswith('test_'):
            before=methods(old) if old.exists() else {};after=methods(current)
            for test,tree in before.items():assert after.get(test)==tree,(n,test)
            counts['before']+=len(before);counts['after']+=len(after);counts['unchanged']+=len(before)
    assert counts['before']==counts['unchanged']==545 and counts['after']==result['run']
    save('test-retention.json',{'result':'PASS','counts':dict(counts),'new':counts['after']-545,'removed_or_changed_baseline_tests':0})
    save('changed-files.json',changes);(HERE/'source-delta.patch').write_text(''.join(patch))
    schemas=json.loads((ROOT/'docs/plans/20261028_execution/contracts/20261107_w0_v1/schemas.json').read_text())
    validators={n:jsonschema.Draft202012Validator({**schemas,'$ref':'#/$defs/'+n}) for n in ('DecisionResult','EffectiveSnapshot','ControlProposal','FeedbackEvent','ExecutionOutcome')}
    resources=ROOT/'docs/verification/20261108_cloud_pilot_v1/execution_resources';r=json.loads((resources/'result.json').read_text())
    assert r['result']=='PASS' and r['source_unchanged'] and r['concurrent_observed']==4
    captured_code=json.loads((resources/'source-identity.json').read_text())
    assert json.loads((HERE/'default-path-proof.json').read_text())['result']=='PASS'
    changed={'src/responsivegpt/infrastructure/llm_jiekou.py','src/responsivegpt/application/cloud_pilot.py','src/responsivegpt/application/execution_components.py','src/responsivegpt/interface/run_cloud_pilot.py','tests/test_cloud_execution_pilot.py'}
    for name,want in captured_code.items():
        if name not in changed:assert code[name]==want,name
    assert set(code)-set(captured_code)=={'src/responsivegpt/infrastructure/cloud_backbone.py','src/responsivegpt/application/cloud_backbone_model.py','tests/test_cloud_backbones.py','src/responsivegpt/infrastructure/cloud_backbone_env.py','src/responsivegpt/interface/prepare_cloud_pilot.py','tests/test_cloud_environment_flow.py'}
    # The late public/evaluation CLI separation is not imported by this offline
    # resource worker. Keep the captured source as-is; never resume it under the new identity.
    aggregate=[];run_ids=set()
    for i in range(4):
        root=resources/f'run_{i}';summary=json.loads((root/'resource_final_summary.json').read_text());run_ids.add(summary['run_id'])
        assert summary['source_frames']==10000 and summary['technical_complete']
        assert not summary['evaluation_valid'] and not summary['claim_supported'] and summary['formal_result_eligibility']=='ENGINEERING_ONLY'
        assert summary['fast_cache']['peak_entries']<=128 and summary['slow_cache']['peak_entries']<=128
        assert r['per_run_combined_rss_peak_bytes'][str(i)]<=1024**3
        assert sum(p.stat().st_size for p in root.rglob('*') if p.is_file())<=512*1024**2
        private=json.loads((root/'evaluation/targets.json').read_text())['targets']
        canaries=[str(value) for prefs in private.values() for value in prefs.values()]
        calls=Counter();pids=set()
        with (root/'provider_calls.jsonl').open() as stream:
            for line in stream:
                v=json.loads(line);calls[key(v['kind'],v['request'])]+=1;pids.add(v['pid'])
                assert all(value not in json.dumps(v['request']) for value in canaries)
        assert len(pids)>=2
        for p in (root/'private_cache').rglob('*.json'):
            text=p.read_text();assert all(value not in text for value in canaries)
        ledger=db(root/'requests.sqlite');attempts=Counter();context=Counter();known=0;reply_digests=set()
        for row in ledger.execute('SELECT * FROM attempts'):
            assert row['response'] is not None and sha_text(row['response'])==row['response_sha256']
            assert row['usage_status']=='known' and row['state']=='parsed'
            request=json.loads(row['request']);reply=json.loads(row['response'])
            attempts[key('embedding' if row['context']=='retrieval' else 'chat',request)]+=1;context[row['context']]+=1
            known+=json.loads(row['usage'])['total_tokens']
            if row['context']=='reactive':reply_digests.add(sha_text(reply['provider_response']['choices'][0]['message']['content']))
        assert calls==attempts
        assert summary['cost']['known_tokens']==known and summary['cost']['attempts']==sum(context.values())
        assert summary['cost']['reserved_tokens']==summary['cost']['unknown_requests']==summary['cost']['unresolved_requests']==0
        ledger.close()
        states=db(root/'preferences.sqlite');decisions={};versions={}
        for row in states.execute('SELECT user_id,version,body,content_hash FROM profiles'):
            values=json.loads(row['body']);versions[row['user_id']]=row['version'];assert row['version']>=0
        for row in states.execute('SELECT * FROM decisions'):
            v=body(row);decisions[v['decision_id']]=v;assert v['user_id']==row['user_id'] and v['run_id']==summary['run_id']
        assert len(decisions)==2000
        prefs=Counter()
        for row in states.execute('SELECT * FROM feedback'):
            event=body(row);validators['FeedbackEvent'].validate(event);target=decisions[event['target_decision_id']]
            assert event['user_id']==target['user_id']==row['user_id']
            assert target['snapshot']['source_time_s']<=event['observed_at_time_s']<event['arrived_at_time_s']
            assert event['arrived_at_time_s']==(round(event['observed_at_time_s']*5)+1)/5
            prefs[row['status']]+=1
        states.close()
        journal=db(root/'execution.sqlite');ticks=0;frames=0;last=None;episodes=Counter();statuses=Counter();interventions=0;owner_now={}
        for row in journal.execute("SELECT frame_id,body,body_hash FROM phases WHERE phase='outcome' ORDER BY frame_id"):
            frame=row['frame_id'];assert frame==frames;frames+=1;v=body(row);x=v['execution'];out=x['outcome'];dr=x['decision_result'];snap=x['effective_snapshot']
            validators['DecisionResult'].validate(dr);validators['EffectiveSnapshot'].validate(snap)
            validators['ExecutionOutcome'].validate(x['contract_outcome'])
            assert dr['user_id']==snap['user_id']==out['user_id'] and dr['snapshot_hash']==snap['effective_hash']
            assert dr['source_time_s']==frame/5 and out['outcome_time_s']==(frame+1)/5
            owner_now[dr['user_id']]=dr['source_time_s']
            assert dr['final_accel_mps2']==out['executed_accel_mps2']==x['controller']['final_accel_mps2']
            assert abs(out['actual_accel_mps2']-(out['after']['ego_speed_mps']-out['before']['ego_speed_mps'])/.2)<1e-10
            assert abs(out['actual_jerk_mps3']-(out['actual_accel_mps2']-out['before']['previous_accel_mps2'])/.2)<1e-10
            assert out['state_hash']==content_hash(out['after'])
            if last is not None and last['episode_id']==out['episode_id']:assert last['after']==out['before']
            last=out;episodes[out['episode_id']]+=1;statuses[dr['execution_status']]+=1
            interventions+=bool(x['controller']['intervention_reasons'])
            if x['is_decision_tick']:
                ticks+=1;validators['ControlProposal'].validate(x['raw_candidate_proposal'])
                assert dr['raw_response_sha256'] in reply_digests
            else:assert x['bias_origin']['raw_response_sha256'] in reply_digests
        assert frames==10000 and ticks==2000 and len(episodes)==34 and max(episodes.values())<=300
        assert list(episodes.values())==[300]*33+[100]
        trace_count=0
        with gzip.open(root/'trajectory.jsonl.gz','rt',encoding='utf-8') as stream:
            for line in stream:
                trace=json.loads(line);frame=trace.pop('source_frame');assert frame==trace_count
                stored=journal.execute("SELECT body,body_hash FROM phases WHERE frame_id=? AND phase='outcome'",(frame,)).fetchone()
                assert trace==body(stored);trace_count+=1
        assert trace_count==10000
        for row in journal.execute("SELECT body,body_hash FROM phases WHERE phase='before_reactive'"):
            prepared=body(row);runtime=prepared['session_runtime'];payload=prepared['payload']
            assert all(len(values)<=64 for values in runtime['history'].values())
            assert len(payload['private_memory']['items'])<=4 and not payload['private_memory']['learnable']
            assert payload['private_memory']['user_id']==payload['user_id']
        pending_db=db(root/'preferences.sqlite')
        for row in pending_db.execute("SELECT user_id,json_extract(body,'$.dimension'),count(*) AS n FROM feedback WHERE status='pending' GROUP BY 1,2"):
            assert row['n']<=32
        pending_db.close()
        incomplete=0;closed=0
        evaluation=db(root/'evaluation/scores.sqlite')
        for row in evaluation.execute('SELECT * FROM receipts'):
            receipt=body(row);target=decisions[receipt['decision_id']];closed+=1
            assert receipt['user_id']==target['user_id'] and receipt['source_snapshot_hash']==target['snapshot']['effective_hash']
            assert receipt['scored_at_time_s']==target['window_end_time_s'] and receipt['score']['status']=='observed'
        for target in decisions.values():
            if evaluation.execute('SELECT 1 FROM receipts WHERE decision_id=?',(target['decision_id'],)).fetchone() is None:incomplete+=1
        assert closed+incomplete==2000 and incomplete==68
        delivery_status=Counter()
        for row in evaluation.execute('SELECT * FROM deliveries'):
            event=body(row);validators['FeedbackEvent'].validate(event)
            assert event['arrived_at_time_s']==row['arrived_at']
            if row['result'] is None:
                assert event['arrived_at_time_s']>owner_now[event['user_id']]
                delivery_status['not_yet_visible_to_owner']+=1
            else:delivery_status['delivered']+=1
        evaluation.close();journal.close()
        windows=Counter(w['score']['status'] for w in summary['declared_preference_windows'])
        assert windows=={'observed':67,'censored':1}
        slow=db(root/'slow.sqlite');tasks=Counter()
        for row in slow.execute('SELECT * FROM tasks'):
            task=body(row);assert task['snapshot']['user_id']==row['user_id'];tasks[row['kind']]+=1
            if row['response'] is not None:
                response=json.loads(row['response']);assert content_hash(response)==row['response_hash']
                if row['kind']=='preference':validate_output(task['payload'],response)
        slow.close()
        aggregate.append({'index':i,'frames':frames,'decision_ticks':ticks,'closed_feedback_windows':closed,'incomplete_targets_retained':incomplete,
            'fixed_evaluation_windows':dict(windows),'contexts':dict(context),'profile_versions':versions,'feedback_statuses':dict(prefs),
            'execution_statuses':dict(statuses),'delivery_status':dict(delivery_status),'intervened_frames':interventions,'slow_tasks':dict(tasks),'cost':summary['cost'],
            'rss_peak_bytes_including_worker':r['per_run_combined_rss_peak_bytes'][str(i)],'output_bytes':sum(p.stat().st_size for p in root.rglob('*') if p.is_file())})
    assert len(run_ids)==4
    assert json.loads((resources/'run_0/completed_resume.json').read_text())['added_provider_calls']==0
    crashes=json.loads((final/'fixtures/preference/w6_process_crash_matrix.json').read_text());assert len(crashes)==14
    for case in crashes:
        assert case['first_exit']==(2 if case['worker_fault'] else 84)
        unknown=case['stage'] in ('dispatch_started','provider_returned')
        assert case['resume_exit']==(2 if unknown else 0)
        if unknown:assert case['summary']['cost']['reserved_tokens']>0 and case['summary']['status']=='unresolved_request_stop'
        name=case['stage']+'_'+str(case['context'])+'_'+str(case['worker_fault'])
        raw=final/'fixtures/w6_raw/crashes'/name
        before=raw/'before_resume';after=raw/'after_resume';assert before.is_dir() and after.is_dir()
        bc=(before/'provider_calls.jsonl').read_bytes() if (before/'provider_calls.jsonl').exists() else b''
        ac=(after/'provider_calls.jsonl').read_bytes() if (after/'provider_calls.jsonl').exists() else b''
        if unknown:assert bc==ac
        else:
            con=db(after/'execution.sqlite')
            assert con.execute("SELECT count(*) FROM phases WHERE phase='outcome'").fetchone()[0]==50
            con.close()
    save('raw-output-review.json',{'result':'PASS','command':sys.argv,'tests':result['run'],'runs':aggregate,'crash_cases':crashes,
        'scope':'Engineering verification of actual execution with deterministic external transport only; no paid model, human feedback or scientific effect evidence.'})
    print(json.dumps({'result':'PASS','tests':result['run'],'execution_frames':40000,'crash_cases':14}))

def sha_text(text):return hashlib.sha256(text.encode()).hexdigest()
if __name__=='__main__':main(sys.argv[1])
