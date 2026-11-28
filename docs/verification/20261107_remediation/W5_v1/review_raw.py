"""Substantive checks of retained raw rows; not a stage-promotion checker."""
import ast
from collections import Counter
import csv,hashlib,json,sqlite3,sys,difflib
from pathlib import Path
import jsonschema
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3];sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from responsivegpt.domain.preference_state import content_hash,PARAMETERS
from responsivegpt.application.preference_reasoning import validate_output
from responsivegpt.application.effective_snapshot import EffectiveSnapshot
from responsivegpt.experiments.validate_runs import validate_run_dir
from responsivegpt.experiments.selection_manifest import validate_selection_manifest

def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def save(name,value):(HERE/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
final=json.loads((HERE/'final/result.json').read_text());code=final['source_sha256']
assert final['success'] and final['run']==498 and all(final[k]==0 for k in ('failures','errors','skipped','blocked_socket_attempts','real_network_calls'))
for name,want in code.items():assert sha(ROOT/name)==sha(HERE/'final_source'/name)==want,name
before=json.loads((HERE/'before-source.json').read_text())
for name,want in before.items():assert sha(HERE/'before'/name)==want,name
for name in ('acceptance-criteria.csv','protocol-freeze.json'):
 p='docs/plans/20261028_execution/'+name;assert sha(ROOT/p)==before[p]
params=json.loads((ROOT/'docs/plans/20261028_execution/contracts/20261107_w0_v1/parameters.json').read_text())
assert PARAMETERS=={k:tuple(v[n] for n in ('minimum','maximum','initial','step')) for k,v in params['preferences'].items()}
assert json.loads((HERE/'immutable-inputs.json').read_text())['result']=='PASS'

def test_methods(p):
 return {f'{c.name}.{m.name}':ast.dump(m,include_attributes=False) for c in ast.parse(p.read_text()).body if isinstance(c,ast.ClassDef)
         for m in c.body if isinstance(m,ast.FunctionDef) and m.name.startswith('test_')}
counts=Counter();retention={};migration=[];patch=[];changes=[]
for name,want in code.items():
 oldpath=HERE/'before'/name;newpath=ROOT/name
 if before.get(name)!=want:
  old=oldpath.read_text() if oldpath.exists() else ''
  patch.extend(difflib.unified_diff(old.splitlines(True),newpath.read_text().splitlines(True),fromfile='W5-before/'+name,tofile='W5-final/'+name))
  changes.append({'path':name,'before':before.get(name),'after':want})
 if name.startswith('tests/') and Path(name).name.startswith('test_'):
  old=test_methods(oldpath) if oldpath.exists() else {};new=test_methods(newpath)
  for test,body in old.items():
   if test.endswith('.test_efficiency_dissatisfaction_increases_efficiency_weight'):
    renamed=test.rsplit('.',1)[0]+'.test_untyped_efficiency_text_cannot_change_preference'
    assert renamed in new
    migration.append({'file':name,'before':test,'after':renamed,'reason':'The old assertion required untyped keyword feedback to change efficiency_weight to .416; that is the audited F03/F05 defect. New assertion rejects keyword authority, preserves original state under tuning, and positive typed learning is covered by actual model-proposal and bidirectional integration tests.'})
    counts['migrated']+=1
   else:assert new.get(test)==body,(name,test);counts['unchanged']+=1
  counts['before']+=len(old);counts['after']+=len(new)
  retention[name]={'before':len(old),'after':len(new)}
assert counts['before']==463 and counts['after']==498 and counts['unchanged']==462 and counts['migrated']==1
save('test-retention.json',{'result':'PASS','counts':dict(counts),'new':35,'removed_without_equivalent':0,'skipped':0,'assertion_migration':migration,'files':retention})
(HERE/'source-delta.patch').write_text(''.join(patch));save('changed-files.json',changes)

# Original counterexamples and the late identity/timeout counterexamples.
b=json.loads((HERE/'baseline-witness-before.json').read_text());a=json.loads((HERE/'baseline-witness-after.json').read_text())
assert all(b[k] and not a[k] for k in ('risk_changes_preference','model_self_tuning','overlay_hides_learning'))
b2=json.loads((HERE/'late-boundary-before.json').read_text());a2=json.loads((HERE/'late-boundary-after.json').read_text())
assert b2['caller_contexts_equal'] and not a2['caller_contexts_equal']
assert b2['task_status']=='responded' and a2['task_status']=='unresolved' and a2['unknown_attempts']==1

fixtures=HERE/'final/fixtures/preference';original_schema=json.loads((ROOT/'docs/plans/20261028_execution/contracts/20261107_w0_v1/schemas.json').read_text())
reason_schema=json.loads((ROOT/'docs/plans/20261028_execution/reasoning-schema.json').read_text());schema_cases=[]
for path in fixtures.glob('w5_*.json'):
 v=json.loads(path.read_text())
 if isinstance(v,dict) and 'task' in v:
  out=v.get('output',v.get('response'))
  if isinstance(out,dict):
   validate_output(v['task'],out);jsonschema.validate(out,reason_schema)
   jsonschema.validate(out['proposal'],{**original_schema,'$ref':'#/$defs/UpdateProposal'})
   EffectiveSnapshot.from_dict(v['task']['snapshot']);schema_cases.append(path.name)
for sign in (-1,1):
 v=json.loads((fixtures/f'w5_actual_model_update_{sign}.json').read_text());r=v['result'];snap=r['snapshot']
 assert snap['profile_version']==1 and snap['values']['following_margin_s']==2+sign*.1
 assert snap['values']['comfort_jerk_mps3']==1.5 and snap['values']['progress_speed_mps']==20
 assert r['decision']['recommended_action']==('accelerate' if sign<0 else 'decelerate')
 assert r['private_memory']['items'][0]['feedback_id']=='f0'
 for request in v['requests']:assert request['snapshot']==snap
model_invalid=json.loads((fixtures/'w5_actual_reasoner_invalid.json').read_text())
assert model_invalid['attempt']['state']=='invalid_response' and model_invalid['attempt']['response_sha256']
timeout=json.loads((fixtures/'w5_actual_timeout_fallback.json').read_text())
assert timeout['result']['slow_status']['status']=='unresolved' and timeout['result']['decision']['native_success']
assert sum(row['response'] is None for row in timeout['attempts'])==1
crashes=json.loads((fixtures/'w5_real_process_death.json').read_text())
assert len(crashes)==3 and all(r['exit_code']==83 for r in crashes)
assert [r['state']['profile_version'] if 'profile_version' in r['state'] else r['state']['version'] for r in crashes]==[0,1,1]
modes=json.loads((fixtures/'w5_modes.json').read_text());assert len({c['user'] for c in modes['calls']})==1 and len({c['system'] for c in modes['calls']})==3
assert 'raw_text' not in modes['calls'][0]['user'] and 'hidden_target' not in modes['calls'][0]['user']
assert json.loads((fixtures/'w5_memory.json').read_text())['database_unchanged']
assert json.loads((fixtures/'w5_fast_while_pending.json').read_text())['slow_process_still_blocked']
assert len(json.loads((fixtures/'w5_numeric_reference.json').read_text()))==500
save('schema-validation-final.json',{'result':'PASS','actual_outputs':schema_cases,'schema_sha256':sha(ROOT/'docs/plans/20261028_execution/reasoning-schema.json')})

# Full actual CLI runner: source frames, raw providers/attempts, plots, recovery.
scope=json.loads((HERE/'G2-dependency-scope.json').read_text());assert scope['result']=='PASS' and scope['current_full_source_sha256']==code
replay=HERE/'replay_resources';summary=json.loads((replay/'result.json').read_text())
assert summary['result']=='PASS' and summary['concurrent_observed']==4 and summary['complete_resume_added_provider_calls']==0 and summary['code_unchanged_during_run']
assert json.loads((replay/'validation-manifest.json').read_text())['source_sha256']==scope['captured_full_source_sha256']
raw={'replay':[],'typed':[]};ids=set()
for index in range(4):
 root=replay/f'run_{index}';run=root/'run';observed=json.loads((root/'resource_observation.json').read_text())
 assert observed['frames']==10000 and observed['rss_bytes']<=1024**3 and observed['output_bytes']<=512*1024**2
 assert observed['blocked_socket_attempts']==observed['real_network_calls']==0
 selection=json.loads((run/'selection_manifest.json').read_text());validate_selection_manifest(selection,source_sha256=selection['source_sha256'])
 assert set(selection['selected_ids'])==set(selection['executed_ids'])==set(range(34)) and validate_run_dir(run)['execution_valid']
 expected={(e,f) for e in range(34) for f in range(300 if e<33 else 100)};trace_pairs=set()
 with (run/'temporal_trace.jsonl').open() as stream:
  count=0
  for line in stream:
   r=json.loads(line);count+=1;trace_pairs.add((r['event_index'],r['clock']['source_frame']))
   assert r['clock']['source_time_s']==r['clock']['source_frame']/5 and max(r['runtime_history_lengths'].values())<=64 and r['cache_budget']['entries']<=256
 assert count==10000 and trace_pairs==expected
 with (run/'frame_metrics.csv').open() as f:frame_rows=list(csv.DictReader(f))
 assert len(frame_rows)==10000 and {(int(r['event_index']),int(r['frame_index'])) for r in frame_rows}==expected
 with sqlite3.connect('file:'+str(run/'requests.sqlite')+'?mode=ro',uri=True) as db:
  db.row_factory=sqlite3.Row;owner=dict(db.execute('SELECT * FROM owner').fetchone());ids.add(owner['run_id']);expected_calls=Counter();attempts=0
  for row in db.execute('SELECT context,request,response,response_sha256,state,usage_status FROM attempts'):
   assert row['response'] and hashlib.sha256(row['response'].encode()).hexdigest()==row['response_sha256'] and row['usage_status']=='known'
   assert row['state'] not in ('prepared','dispatch_started','unknown');request=json.loads(row['request']);attempts+=1
   key=('embedding',hashlib.sha256(request['prompt'].encode()).hexdigest()) if row['context']=='retrieval' else (row['context'],hashlib.sha256(json.dumps(request,sort_keys=True).encode()).hexdigest())
   expected_calls[key]+=1
 observed_calls=Counter()
 with (root/'provider_calls.jsonl').open() as f:
  for line in f:
   r=json.loads(line);observed_calls[(r['context'] if r['kind']=='chat' else 'embedding',r['request_hash'])]+=1
 assert observed_calls==expected_calls
 raw['replay'].append({'run':index,'owner':owner,'unique_source_frames':count,'raw_provider_attempt_pairs':attempts,'resources':observed})
assert len(ids)==4
complete=json.loads((replay/'run_0/completed_resume_resource.json').read_text());assert complete['rss_bytes']<=1024**3 and complete['output_bytes']<=512*1024**2
raw['completed_resume']=complete

# Actual typed chain: all user/decision/task bodies and original provider scopes.
state=HERE/'state_resources';summary2=json.loads((state/'result.json').read_text())
assert summary2['result']=='PASS' and summary2['source_unchanged'] and summary2['concurrent_observed']==4
assert json.loads((state/'source-identity.json').read_text())==code
for index in range(4):
 root=state/f'run_{index}';r=json.loads((root/'result.json').read_text())
 assert r['source_frames']==10000 and r['decision_ticks']==2000 and r['contexts']=={'reactive':2000,'planning':900,'preference':200}
 assert r['planning_hints_admitted']==850 and r['history_peak']<=64 and r['max_pending']<=32
 assert r['rss_bytes']<=1024**3 and r['output_bytes']<=512*1024**2 and r['cache']['peak_entries']<=256 and r['cache']['evictions']>0
 assert r['blocked_socket_attempts']==r['real_network_calls']==0
 assert len(list((root/'private_cache_v1').rglob('*.json')))<=256
 pairs=set();decisions={};feedback=0;admitted=0
 with (root/'state_trace.jsonl').open() as f:
  for line in f:
   row=json.loads(line)
   if row['kind']=='observation':
    assert row['source_time_s']==row['source_frame']/5 and row['episode_elapsed_s']<60 and row['cache_entries']<=256
    pairs.add(row['source_frame'])
   elif row['kind']=='decision':
    v=row['result'];snap=v['snapshot'];EffectiveSnapshot.from_dict(snap)
    for name in ('reactive','rag','decision_record'):assert v['consumer_identity'][name]==snap['effective_hash']
    assert v['numerical_risk']['user_id']==row['user_id'] and v['numerical_risk']['validity']=='valid'
    assert snap['effective_hash'] in v['rag']['rag_query']['query_text']
    assert v['private_memory']['snapshot_hash']==snap['effective_hash'] and v['private_memory']['learnable'] is False
    admitted+=v['planning_hint_status']=='admitted';decisions[snap['effective_hash']]=snap
   else:feedback+=1
 assert pairs==set(range(10000)) and len(decisions)==2000 and feedback==200 and admitted==850
 with sqlite3.connect('file:'+str(root/'preferences.sqlite')+'?mode=ro',uri=True) as db:
  db.row_factory=sqlite3.Row
  for user in ('A','B'):
   assert db.execute('SELECT count(*) FROM decisions WHERE user_id=?',(user,)).fetchone()[0]==1000
   rows=list(db.execute('SELECT * FROM feedback WHERE user_id=?',(user,)));assert len(rows)==100
   assert all(json.loads(row['body'])['user_id']==user and row['consumed_version'] is not None for row in rows)
   for row in db.execute('SELECT body,body_hash FROM decisions WHERE user_id=?',(user,)):
    body=json.loads(row['body']);assert content_hash(body)==row['body_hash'] and body['user_id']==user
    assert set(body['local_contrasts_mps2'])==set(PARAMETERS) and body['risk_context']['model_version']=='longitudinal_braking_constraint_v1'
 with sqlite3.connect('file:'+str(root/'slow.sqlite')+'?mode=ro',uri=True) as db:
  db.row_factory=sqlite3.Row;tasks=0
  for row in db.execute('SELECT * FROM tasks'):
   body=json.loads(row['body']);assert content_hash(body)==row['body_hash'] and body['snapshot']['user_id']==row['user_id']
   if row['response'] is not None:
    response=json.loads(row['response']);assert content_hash(response)==row['response_hash']
    if row['kind']=='preference':validate_output(body['payload'],response)
   tasks+=1
 contexts=Counter();request_count=0
 with (root/'provider_requests.jsonl').open() as f:
  for line in f:
   row=json.loads(line);snap=row['snapshot'];EffectiveSnapshot.from_dict(snap);contexts[row['context']]+=1;request_count+=1
   if row['context']!='preference':assert decisions[snap['effective_hash']]==snap
   else:
    task=json.loads(row['prompt'])['task'];assert task['snapshot']==snap and task['required_conclusions']['scope'] in ('persistent','temporary')
    assert 'raw_text' not in row['prompt'] and 'hidden_target' not in row['prompt']
 assert contexts==r['contexts'] and request_count==3100
 with sqlite3.connect('file:'+str(root/'requests.sqlite')+'?mode=ro',uri=True) as db:
  db.row_factory=sqlite3.Row;attempt_contexts=Counter()
  for row in db.execute('SELECT * FROM attempts'):
   assert row['response'] and hashlib.sha256(row['response'].encode()).hexdigest()==row['response_sha256'] and row['usage_status']=='known'
   attempt_contexts[row['context']]+=1
 assert attempt_contexts==contexts
 raw['typed'].append({'run':index,'observations':len(pairs),'decision_snapshots':len(decisions),'raw_calls_verified':request_count,'slow_task_bodies_verified':tasks,'resources':r})
raw.update({'schema_actual_cases':schema_cases,'real_slow_process_death':crashes,'baseline_before':b,'baseline_after':a,'late_before':b2,'late_after':a2,
            'G2_unchanged_executable_dependencies':len(scope['static_transitive_imports_including_function_local_imports']),
            'scope':'Engineering evidence only. Fixed local provider responses, socket denial, no env.step, human annotation, paid model or scientific benefit claim.'})
save('raw-output-review.json',raw)
print(json.dumps({'result':'PASS','tests':498,'G2_frames':40000,'W5_frames':40000,'actual_typed_requests':12400,'schema_outputs':len(schema_cases)}))
