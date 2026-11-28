"""Read raw W4 evidence and original criteria before any stage promotion."""
import ast
from collections import Counter
import csv
from datetime import datetime
import difflib
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
from zoneinfo import ZoneInfo

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3];REL=str(HERE.relative_to(ROOT))
NOW=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as stream:
  for chunk in iter(lambda:stream.read(1048576),b''):h.update(chunk)
 return h.hexdigest()
def save(name,value):(HERE/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
def artifact(name):return {'path':str((HERE/name).relative_to(ROOT)),'sha256':sha(HERE/name)}
assert not (HERE/'content-review.json').exists() and not (HERE/'manifest.json').exists()
before=json.loads((HERE/'before.json').read_text());final=json.loads((HERE/'final7/result.json').read_text())
assert final['success'] and final['run']==463 and all(final[k]==0 for k in ('failures','errors','skipped','blocked_socket_attempts','real_network_calls'))
code=final['source_sha256']
for name,want in code.items():assert sha(ROOT/name)==want and sha(HERE/'source_snapshot'/name)==want,name
for name,want in before['files'].items():assert sha(HERE/'before'/name)==want,name
immutable={}
for name,want in before['immutable_manifests'].items():
 path=ROOT/name;assert sha(path)==want
 for child,digest in json.loads(path.read_text())['files'].items():assert sha(path.parent/child)==digest,(name,child)
 immutable[name]={'sha256':want,'files_verified':len(json.loads(path.read_text())['files'])}
for name in ('acceptance-criteria.csv','protocol-freeze.json'):
 relative='docs/plans/20261028_execution/'+name
 assert sha(ROOT/relative)==before['files'][relative]
from responsivegpt.domain.preference_state import PARAMETERS,content_hash
params=json.loads((ROOT/'docs/plans/20261028_execution/contracts/20261107_w0_v1/parameters.json').read_text())
assert PARAMETERS=={k:tuple(v[n] for n in ('minimum','maximum','initial','step')) for k,v in params['preferences'].items()}
assert json.loads((HERE/'filesystem-evidence.json').read_text())['result']=='PASS'
dimension_matrix=json.loads((HERE/'dimension-matrix-final.json').read_text())
assert dimension_matrix['result']=='PASS' and len(dimension_matrix['cases'])==6 and dimension_matrix['source_sha256']==code

old={p:h for p,h in before['files'].items() if p.endswith('.py') and p.startswith(('src/','tests/','scripts/'))}
modified=sorted(p for p,h in old.items() if code[p]!=h);added=sorted(set(code)-set(old));patch=[]
for name in modified+added:
 previous=(HERE/'before'/name).read_text() if name in old else ''
 patch.extend(difflib.unified_diff(previous.splitlines(True),(ROOT/name).read_text().splitlines(True),fromfile='W4-before/'+name,tofile='W4-after/'+name))
(HERE/'source-delta.patch').write_text(''.join(patch))
save('source-identity.json',{'baseline':'W4 before snapshot; all earlier worktree changes preserved, not Git HEAD','modified':modified,'added':added,'deleted':[],
                          'before_sha256':old,'after_sha256':code})
def tests(path):
 tree=ast.parse(path.read_text())
 return {f'{c.name}.{m.name}':ast.dump(m,include_attributes=False) for c in tree.body if isinstance(c,ast.ClassDef)
         for m in c.body if isinstance(m,ast.FunctionDef) and m.name.startswith('test_')}
retention={};old_count=0;new_count=0
for name in [n for n in code if n.startswith('tests/') and Path(n).name.startswith('test_')]:
 prior=tests(HERE/'before'/name) if name in old else {};current=tests(ROOT/name)
 assert set(prior)<=set(current) and all(prior[k]==current[k] for k in prior),name
 old_count+=len(prior);new_count+=len(current)-len(prior)
 retention[name]={'before':len(prior),'after':len(current),'removed':[],'prior_test_bodies_unchanged':True}
assert old_count==424 and new_count==39
save('test-retention.json',{'retained':424,'added':39,'total':463,'old_assertions_changed':False,'files':retention})

from responsivegpt.experiments.validate_runs import validate_run_dir
from responsivegpt.experiments.selection_manifest import validate_selection_manifest
replay=HERE/'replay_resources';stress=json.loads((replay/'result.json').read_text())
assert stress['result']=='PASS' and stress['concurrent_observed']==4 and stress['complete_resume_added_provider_calls']==0 and stress['code_unchanged_during_run']
scope=json.loads((HERE/'G2-dependency-scope.json').read_text())
assert scope['result']=='PASS' and scope['current_full_source_sha256']==code
assert json.loads((replay/'validation-manifest.json').read_text())['source_sha256']==scope['captured_full_source_sha256']
for name,want in scope['static_transitive_imports_including_function_local_imports'].items():assert code[name]==want
raw={'replay':[],'state_stress':[]};run_ids=set()
for index in range(4):
 root=replay/f'run_{index}';run=root/'run';observed=json.loads((root/'resource_observation.json').read_text())
 assert observed['frames']==10000 and observed['rss_bytes']<=1024**3 and observed['output_bytes']<=512*1024**2
 assert observed['blocked_socket_attempts']==observed['real_network_calls']==0
 assert sum(p.stat().st_size for p in root.rglob('*') if p.is_file())<=512*1024**2
 selection=json.loads((run/'selection_manifest.json').read_text());validate_selection_manifest(selection,source_sha256=selection['source_sha256'])
 assert set(selection['selected_ids'])==set(selection['executed_ids'])==set(range(34))
 assert validate_run_dir(run)['execution_valid']
 expected={(event,frame) for event in range(34) for frame in range(300 if event<33 else 100)}
 with (run/'temporal_trace.jsonl').open() as stream:trace=[json.loads(line) for line in stream]
 assert len(trace)==10000 and {(r['event_index'],r['clock']['source_frame']) for r in trace}==expected
 assert all(r['clock']['source_time_s']==r['clock']['source_frame']/5 and max(r['runtime_history_lengths'].values())<=64 and r['cache_budget']['entries']<=256 for r in trace)
 with (run/'frame_metrics.csv').open() as stream:frame_rows=list(csv.DictReader(stream))
 assert len(frame_rows)==10000 and {(int(r['event_index']),int(r['frame_index'])) for r in frame_rows}==expected
 first={int(r['frame_index']):r for r in frame_rows if int(r['event_index'])==0}
 assert all(first[f]['planning_hint_admitted']=='0' for f in (6,11))
 expected_calls=Counter();db=sqlite3.connect('file:'+str(run/'requests.sqlite')+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
 try:
  owner=dict(db.execute('SELECT * FROM owner').fetchone());run_ids.add(owner['run_id']);attempts=0
  for row in db.execute('SELECT context,request,response,response_sha256,state,usage_status FROM attempts'):
   assert row['response'] and hashlib.sha256(row['response'].encode()).hexdigest()==row['response_sha256']
   assert row['usage_status']=='known' and row['state'] not in ('prepared','dispatch_started','unknown')
   request=json.loads(row['request'])
   key=('embedding',hashlib.sha256(request['prompt'].encode()).hexdigest()) if row['context']=='retrieval' else (row['context'],hashlib.sha256(json.dumps(request,sort_keys=True).encode()).hexdigest())
   expected_calls[key]+=1;attempts+=1
 finally:db.close()
 observed_calls=Counter()
 with (root/'provider_calls.jsonl').open() as stream:
  for line in stream:
   call=json.loads(line);observed_calls[(call['context'] if call['kind']=='chat' else 'embedding',call['request_hash'])]+=1
 assert observed_calls==expected_calls
 raw['replay'].append({'run':index,'owner':owner,'source_frames':10000,'unique_csv_and_json_event_frame_pairs':10000,
   'request_hash_multiplicities_and_response_hashes_verified':attempts,'resources':observed})
assert len(run_ids)==4
complete=json.loads((replay/'run_0/completed_resume_resource.json').read_text())
assert complete['rss_bytes']<=1024**3 and complete['output_bytes']<=512*1024**2
raw['completed_resume']=complete

state_root=HERE/'state_resources';state_stress=json.loads((state_root/'result.json').read_text())
assert state_stress['result']=='PASS' and state_stress['concurrent_observed']==4 and state_stress['source_unchanged']
assert json.loads((state_root/'source-identity.json').read_text())==code
state_ids=set()
for index in range(4):
 root=state_root/f'run_{index}';result=json.loads((root/'result.json').read_text());state_ids.add(result['run_id'])
 assert result['source_frames']==10000 and result['decision_ticks']==2000 and result['provider_requests']==4000
 assert result['rss_bytes']<=1024**3 and result['output_bytes']<=512*1024**2 and result['cache']['peak_entries']<=256 and result['cache']['evictions']>0
 assert result['blocked_socket_attempts']==result['real_network_calls']==0
 assert len(list((root/'private_cache_v1').rglob('*.json')))<=256 and result['max_pending']<=32
 assert sum(p.stat().st_size for p in root.rglob('*') if p.is_file())<=512*1024**2
 observations=set();decisions={};feedback=[]
 with (root/'state_trace.jsonl').open() as stream:
  for line in stream:
   row=json.loads(line)
   if row['kind']=='observation':
    assert row['source_time_s']==row['source_frame']/5 and row['cache_entries']<=256
    observations.add(row['source_frame'])
   elif row['kind']=='decision':
    snap=row['result']['snapshot'];digest=snap['effective_hash']
    assert {digest}==set(row['result']['consumer_identity'].values())
    assert digest in row['result']['rag']['rag_query']['query_text']
    assert snap['user_id']==row['user_id']
    decisions[digest]=snap
   else:feedback.append(row)
 assert observations==set(range(10000)) and len(decisions)==2000 and len(feedback)==200
 contexts=Counter();requests=0
 with (root/'provider_requests.jsonl').open() as stream:
  for line in stream:
   row=json.loads(line);snap=row['snapshot'];assert decisions[snap['effective_hash']]==snap
   contexts[row['context']]+=1;requests+=1
 assert requests==4000 and contexts=={'planning':2000,'reactive':2000}
 db=sqlite3.connect('file:'+str(root/'preferences.sqlite')+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
 try:
  for user in ('A','B'):
   assert db.execute('SELECT count(*) FROM decisions WHERE user_id=?',(user,)).fetchone()[0]==1000
   rows=list(db.execute('SELECT * FROM feedback WHERE user_id=?',(user,)));assert len(rows)==100
   assert all(json.loads(r['body'])['user_id']==user and r['consumed_version'] is not None for r in rows)
   for row in db.execute('SELECT body,body_hash FROM decisions WHERE user_id=?',(user,)):
    assert content_hash(json.loads(row['body']))==row['body_hash']
 finally:db.close()
 raw['state_stress'].append({'run':index,'resources':result,'observations':len(observations),'decision_snapshots':len(decisions),
   'raw_prompt_snapshots_verified':requests,'two_users_in_same_store_isolated':True})
assert len(state_ids)==4

fixtures=HERE/'final7/fixtures/preference'
matrix=json.loads((fixtures/'crash_matrix.json').read_text());assert len(matrix)==6
for row in matrix:
 assert row['exit_code']==83 and row['version_after_restart']==(1 if row['fault_stage']=='after_commit' else 0)
 root=HERE/'final7/fixtures/preference_crashes'/row['fault_stage']/'after_recovery'
 db=sqlite3.connect('file:'+str(root/'preferences.sqlite')+'?mode=ro',uri=True)
 assert db.execute("SELECT version FROM profiles WHERE user_id='A'").fetchone()[0]==1
 assert db.execute("SELECT consumed_version FROM feedback WHERE user_id='A' AND feedback_id='f0'").fetchone()[0]==1
 assert db.execute("SELECT count(*) FROM proposals WHERE user_id='A'").fetchone()[0]==1;db.close()
cas=json.loads((fixtures/'cas.json').read_text());assert {r['status'] for r in cas['results']}=={'committed','stale_proposal'}
actual=[]
for sign in (-1,1):
 value=json.loads((fixtures/f'actual_consumers_{sign}.json').read_text());snapshot=value['final']['snapshot']
 assert snapshot['profile_version']==1 and snapshot['values']['following_margin_s']==2+sign*.1
 assert snapshot['values']['comfort_jerk_mps3']==1.5 and snapshot['values']['progress_speed_mps']==20
 assert all(r['snapshot']==snapshot for r in value['requests'][-2:])
 assert snapshot['effective_hash'] in value['retrieval_query']
 actual.append({'direction':sign,'snapshot':snapshot,'advice':value['final']['decision']['recommended_action']})
assert actual[0]['advice']!=actual[1]['advice']
temporary=json.loads((fixtures/'temporary.json').read_text());assert temporary['boundary_values']==[2,2.1,2.1,2]
frozen=json.loads((fixtures/'frozen_session.json').read_text());assert frozen['database_bytes_unchanged']
online=json.loads((fixtures/'external_online_scoring.json').read_text());assert online['scorer_calls']==1
actions=[r['action'] for r in online['audit']];assert actions.index('score_recorded')<actions.index('feedback_pending')<actions.index('proposal_committed')
assert '2.731927' not in json.dumps(online['requests'])
receipt=json.loads(online['score_receipts']);digest=receipt.pop('receipt_sha256');assert content_hash(receipt)==digest
failed=json.loads((HERE/'replay_failed_identity_v1/content-review.json').read_text());assert failed['result']=='FAIL_NOT_ACCEPTED'
raw.update({'sqlite_crash_matrix':matrix,'cas':cas,'actual_bidirectional_consumers':actual,'temporary_boundaries':temporary['boundary_values'],
 'all_three_signed_coordinate_cases':dimension_matrix['cases'],
 'frozen_database_bytes_unchanged':True,'actual_external_score_precedes_ingestion':True,'independent_scoring_fixture_only':True,
 'earlier_source_drift_failure':failed,'immutable_inputs':immutable})
restart_before=json.loads((HERE/'protocol_restart_before/result.json').read_text())
restart_final=json.loads((HERE/'protocol_restart_final/result.json').read_text())
assert restart_before['protocol_after_restart']=='adaptation' and restart_before['persistent_version']==1
assert restart_final['protocol_after_restart']=='online_predict_then_feedback' and restart_final['persistent_version']==0
raw['protocol_restart_before_after']={'before':restart_before,'final':restart_final}
raw['G2_dependency_scope']=scope
save('raw-output-review.json',raw)
commands=[]
for p in sorted(HERE.glob('*/result.json')):
 result=json.loads(p.read_text())
 if 'run' in result:
  commands.append({'batch':p.parent.name,'command':['/opt/anaconda3/bin/python',*result['command']],
    'environment':{'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':'src'},'exit_code':0 if result['success'] else 1,
    'observed':{k:result[k] for k in ('run','failures','errors','skipped','blocked_socket_attempts','real_network_calls')},
    'result':artifact(str(p.relative_to(HERE))),'log':artifact(str((p.parent/'tests.log').relative_to(HERE)))})
 elif p.parent.name in ('replay_resources','state_resources'):
  commands.append({'batch':p.parent.name,'command':['/opt/anaconda3/bin/python',*result['command']],'exit_code':0,'result':artifact(str(p.relative_to(HERE)))})
commands.append({'batch':'replay_failed_identity_v1','command':['/opt/anaconda3/bin/python','scripts/validate_runner_resources.py','--output-dir','/private/tmp/responsivegpt_w4_replay_resources_v1_20261107'],
 'exit_code':1,'failure':artifact('replay_failed_identity_v1/failure.json'),'raw_archive':artifact('replay_failed_identity_v1/raw-evidence.tar.gz'),
 'review':artifact('replay_failed_identity_v1/content-review.json'),'note':'Four complete initial runs; completed resume refused source identity drift caused by added files. Preserved failure, no promotion, no bypass. Successful batch uses complete frozen final source.'})
save('commands.json',commands)
commands.append({'batch':'dimension_matrix','command':['/opt/anaconda3/bin/python',*dimension_matrix['command']],
 'exit_code':0,'result':artifact('dimension-matrix-final.json'),'scope':'Independent W0 parameter reference; six signed actual application-consumer cases, no real network.'})
for batch in ('protocol_restart_before','protocol_restart_after','protocol_restart_final'):
 commands.append({'batch':batch,'command':['/opt/anaconda3/bin/python',REL+'/protocol_restart_witness.py',REL+'/'+batch],
  'exit_code':0,'result':artifact(batch+'/result.json'),'scope':'Before counterexample and explicit intermediate/final restart protocol witness; original source identities retained.'})
commands.append({'batch':'state_intermediate_v1','command':['/opt/anaconda3/bin/python',REL+'/validate_state_resources.py','--output-dir','/private/tmp/responsivegpt_w4_state_resources_v1_20261107'],
 'exit_code':0,'result':artifact('state_intermediate_v1/result.json'),'raw_archive':artifact('state_intermediate_v1/raw-evidence.tar.gz'),
 'scope':'Intermediate pre-pinning source only, not final G3 acceptance.'})
save('commands.json',commands)
notes={
 'PREF-01':'Actual fast service with enabled legacy learner, high-risk triggers and model tuning makes zero profile writes; only typed source-valid feedback through the committer can change long-term state. Existing risk/tuning legacy helpers are historical, not authorities.',
 'PREF-02':'All three frozen coordinate dimensions verified in six signed cases against independent W0 parameter/unit reference, changing only the target coordinate and reaching actual fast/planning prompts and retrieval query. Following-margin responses yield 1.9/2.1 and opposite deterministic advice; no real-model/control effect claim.',
 'PREF-03':'Temporary delta is separately persisted, latest arrival/ID wins, [arrival,expiry) boundaries and revocation restore original persistent content hash/version. Actual consumers change then revert; no permanent habit update.',
 'PREF-04':'Exact W0 FeedbackEvent fields; explicit source/user/run/decision/time checks and rejection reasons. Same-store A/B and actual call chains isolate; raw text never grants learning authority; controlled simulation not labeled human feedback.',
 'PREF-05':'Single SQLite authority and read/write transactions with CAS. Six real process-death boundaries on this local APFS medium preserve full old/new states; consumption/version/audit/receipt atomic; duplicate IDs, restart and competing processes do not double-update. Export failure cannot refund consumption.',
 'PREF-06':'One immutable effective snapshot from a consistent read transaction reaches actual fast, planning and RAG consumers and the recorded decision. Learned values survive scene defaults; legacy absolute overlay is rejected by the new composition entry. Execution status explicitly not_executed, G5 remains pending.',
 'PREF-07':'Frozen SQLite capability, query_only reader, JSON repository and legacy case memory block writes; actual frozen CLI/session verified. Online protocol/update rule atomically pinned to run metadata, default restart inherits the pinned values and explicit drift rejects. Separate online coordinator evaluates original decision, fsyncs score journal, then enables feedback/commit; failure/cross-run/future/corrupt receipts reject, hidden target absent from model requests.'}
g2notes=json.loads((ROOT/'docs/verification/20261107_remediation/G2_closure_v1/G2-criterion-review.json').read_text())['criteria']
review={'result':'PASS','work_package':'W4','assessed_at':NOW,'reviewed_by':'Codex / single-agent source and raw-evidence review; automated controlled fixtures, no human annotation claim',
 'G3_criteria':{k:{'result':'PASS','notes':v} for k,v in notes.items()},
 'G2_revalidation':{k:{'result':'PASS','notes':v['notes']+' W4 shared source revalidated with final463 tests, complete 4x10000 replay/resource/recovery evidence and current state/session stress; all 116 executable G2 dependency files match final source. Later protocol pinning touches only unimported G3 state modules; exact older captured source preserved. No identity or bound relaxed.'} for k,v in g2notes.items()},
 'tests':{'retained':424,'new':39,'total':463,'failures':0,'errors':0,'skipped':0,'real_network_calls':0},
 'finding_closure':{'revalidated':['F01','F10','F12','F13','F14','F15','F16','F17'],'newly_verified':['F02','F06'],
                    'partial_only':['F03','F05','F11'],'remaining_findings':7,'architecture_controls_verified':0},
 'limitations':['Preference state/transaction engineering PASS only. LLM preference proposer, trusted controller local contrast recomputation, user feedback retrieval and complete risk/slow integration remain W5; F03/F05/F11 and A01-A05 not finally closed.',
 'The complete candidate method and controller are not implemented end-to-end; protocol implemented flags and formal freeze remain unchanged. No env.step or scientific support claim.',
 'Actual advice changes use deterministic local transport, not evidence of real language-model benefit. The external online scorer fixture proves ordering only, not the final behavior endpoint.',
 'G2 stress uses four replay runs A/B/A/B, each 10000 frames; supplemental G3 stress uses two users alternating decision ticks within each of four independent SQLite stores, 10000 source observations/2000 total decision ticks per store. It is not a two-actor driving performance experiment.',
 'First replay revalidation failed due added-source identity drift at completed resume. Full failed bytes and source snapshot retained; successful final-source batch rerun without bypassing identity checks.',
 'After successful G2 recovery validation, a restart witness exposed missing state protocol/rule binding. Only StateStore/PreferenceCommitter and a new test changed; static transitive imports prove none belongs to the G2 replay executable dependency closure. That older completed run is not resumed under changed full source. The changed G3 state chain is fully re-tested and its stress repeated on final235-file source.',
 'Only public/synthetic data, offline providers and local APFS outputs. No paid API, training, formal matrix, human annotation or NAS writes.'],
 'immutable_inputs':immutable}
save('content-review.json',review)
save('G3-criterion-review.json',{'stage':'G3','result':'PASS','standards_changed':False,'criteria':review['G3_criteria']})
save('G2-revalidation.json',{'stage':'G2','result':'PASS','standards_changed':False,'criteria':review['G2_revalidation']})
max_replay_rss=max(complete['rss_bytes'],*[r['rss_bytes'] for r in stress['runs']])
max_replay_output=max(complete['output_bytes'],*[r['output_bytes'] for r in stress['runs']])
max_state_rss=max(r['rss_bytes'] for r in state_stress['runs']);max_state_output=max(r['output_bytes'] for r in state_stress['runs'])
(HERE/'README.md').write_text(f'''# W4 / G3 偏好与反馈状态机验收

G3原七条标准全部PASS，受影响G2原五条已返验PASS。最终463项离线回归（424原测试逐方法/断言保留+39新增）0失败/错误/跳过、0真实网络。新关闭F02/F06，并重验原八项，累计10/17；F03/F05/F11仅局部通过，七项缺陷及六项架构控制仍未终验。下一项G4/W5，未实施或验收G4。

接口与调用图见 [当前偏好契约](../../../plans/20261028_execution/preference-contract.md)。新增类型、唯一SQLite提交器、临时意图、不可变快照、真实快/慢/RAG应用入口及外部先评分后反馈协调器。旧service推理不再重置driver_type或保存画像，风险/裸字符串/模型tuning无写权限；合法事件仍可通过提交器更新并进入实际提示及建议。旧JSON只读迁移/新路径导出，新数据库为单一权威。兼容的旧learner工具不再接入推理写状态链。

实读原始证据：相反跟车反馈只改2.0→1.9/2.1，快/慢prompt和检索查询包含相同user/version/effective hash；临时值在到达前和到期时均恢复2.0，永久hash/version不变。六个真实进程退出断点只留下完整旧版或新版；重启后各只消费一次。两个实际进程同源版本仅一个提交，另一个stale_proposal。只读DB/JSON/用户记忆及实际冻结CLI/session没有学习写入。在线入口实际调用外部评分器，先fsync评分证据，再摄取反馈；回放不重复评分或学习，模型请求不含隐藏目标。

| 离线压力批次 | 并发 | 每run范围 | 最高RSS MiB | 最高输出 MiB |
|---|---:|---|---:|---:|
| 完整旧重放调用链返验，含完成后再恢复 | 4 | 10000源帧，A/B/A/B，真实CSV/快慢/RAG/账本/日志/绘图 | {max_replay_rss/1024**2:.1f} | {max_replay_output/1024**2:.2f} |
| 新G3状态/会话入口补充压力 | 4 | 每store两主体轮流，10000源观测、2000总决策tick | {max_state_rss/1024**2:.1f} | {max_state_output/1024**2:.2f} |

两批均在1024 MiB RSS/512 MiB输出界内；组合cache<=256，主runner历史<=64，反馈pending每维<=32。第二批是状态/调用接线压力，包含每主体1000次决策及100条受控反馈；不声称双主体同步驾驶或实际实时吞吐。外部传输均确定性替身，socket禁止。完整runner在响应落盘后真实退出并安全恢复，完成run再次恢复新增0发送；逐请求体hash和响应hash与账本核对，CSV/JSON逐源帧全集复核。

源码边界透明区分：成功G2批次保留其当时234文件源码；之后发现在线重启默认参数会丢失协议门禁，已在StateStore/PreferenceCommitter中持久绑定协议和更新规则，增加一个新测试文件。G2完整调用链的116个静态传递导入文件与最终源码逐hash一致，这两处G3修改均不在该链中；见G2-dependency-scope.json。旧完整run不再用新全源码恢复，不改其身份或历史结果。最终463回归、重跑的新状态压力和六方向用例均使用完整最终235文件源码。旧状态压力仅作为intermediate归档，未冒充新实现。

失败保留：focused1暴露SQL占位符数目错误；full1新增冻结CLI夹具缺identity-aligned census；均修复且没有改旧断言。第一轮长runner的四路初始运行均完成，但验证期间新增在线模块使完成后恢复拒绝源码身份漂移，整轮记FAIL，不计PASS。全部原字节、初始232文件源码及失败记录压缩封存于replay_failed_identity_v1，成员逐一SHA-256核验；随后冻结当时234文件重放源码重跑成功。后续G3协议绑定问题有before/final反例和单独返验，不改旧run的身份或结果。既有G2/W0—W3/审计/计划封存内容未改。

actual命令见commands.json/control-commands.json，源码身份和相对本轮before的差异见source-identity.json/source-delta.patch，旧测试保留见test-retention.json，内容结论及原始实读见content-review.json/raw-output-review.json。临时执行根到保留根的原字节迁移映射见relocation-verification.json；原绝对路径不改写。首轮基线见证遗漏了只读prompt JSON依赖，后从已封存G2快照按原hash补齐并单独记录；原F02在before复现、after变为零save。

本轮工程PASS不证明偏好机制的科学收益。透明提案适配器不是LLM偏好推理；局部控制对比需W5可信重算，真实控制器/动作执行在W6。旧CLI的--use_profile_learner参数不能冒充新方法已接通；使用当前PreferenceSession与类型化提交入口。正式协议/预算仍未冻结，完整候选方法及控制器implemented仍false，C1—C5仍NOT_EVALUATED。没有真实API/付费/训练/正式实验/真人标注/NAS写入。
''')

artnames=['README.md','content-review.json','raw-output-review.json','G3-criterion-review.json','G2-revalidation.json','commands.json',
          'source-identity.json','source-delta.patch','test-retention.json','baseline-witness.json','relocation-verification.json',
          'filesystem-evidence.json',
          'dimension-matrix-final.json','G2-dependency-scope.json','protocol_restart_before/result.json','protocol_restart_final/result.json',
          'final7/result.json','final7/tests.log','replay_resources/result.json','replay_resources/validation-manifest.json',
          'state_resources/result.json','state_resources/source-identity.json']
arts=[artifact(n) for n in artnames]
prefdoc=ROOT/'docs/plans/20261028_execution/preference-contract.md';arts.append({'path':str(prefdoc.relative_to(ROOT)),'sha256':sha(prefdoc)})
registry_path=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';registry=json.loads(registry_path.read_text())
original=json.loads((HERE/'before/docs/plans/20261028_execution/acceptance-registry.json').read_text())
for stage in ('G0','G1'):
 assert next(s for s in registry['stages'] if s['id']==stage)==next(s for s in original['stages'] if s['id']==stage)
assert registry['scientific_claims']==original['scientific_claims']
identity={p:h for p,h in code.items() if p.startswith('src/') or p.startswith('tests/') and (p in modified or p in added)}
for sid,criteria in [('G2',review['G2_revalidation']),('G3',review['G3_criteria'])]:
 stage=next(s for s in registry['stages'] if s['id']==sid);assert not stage['evidence_records']
 stage['evidence_records']=[{'criterion_id':key,'result':'PASS','assessed_at':NOW,'reviewed_by':review['reviewed_by'],
    'notes':value['notes'],'artifacts':arts,'code_sha256':scope['static_transitive_imports_including_function_local_imports'] if sid=='G2' else identity,
    'commands':[{'command':['/opt/anaconda3/bin/python',*final['command']],'exit_code':0},
                {'command':['/opt/anaconda3/bin/python',*stress['command']],'exit_code':0},
                {'command':['/opt/anaconda3/bin/python',*state_stress['command']],'exit_code':0}]} for key,value in criteria.items()]
 stage['status']='PASS'
program=registry['remediation_programs'][-1]
for issue in ('F01','F02','F06','F10','F12','F13','F14','F15','F16','F17'):
 program['finding_statuses'][issue]='VERIFIED'
 program['evidence_records'].append({'issue_id':issue,'result':'VERIFIED','assessed_at':NOW,'reviewed_by':review['reviewed_by'],
   'notes':('W4唯一提交/只读边界及SQLite真实事务/崩溃/CAS闭环验收。' if issue in ('F02','F06') else '共享代码变更前已失效旧证据；按最终源码463回归及完整资源/恢复原始内容重新验收。'),
   'artifacts':arts,'commands':[{'command':['/opt/anaconda3/bin/python',*final['command']],'exit_code':0}],'code_sha256':identity})
for issue in ('F03','F05','F11'):
 program['finding_statuses'][issue]='IN_PROGRESS'
 program['partial_evidence_records'].append({'issue_id':issue,'work_package':'W4','result':'PARTIAL_VERIFIED','assessed_at':NOW,
  'notes':'类型化状态/反馈/快照与实际消费者局部接线通过G3；不提前关闭W5跨包集成。',
  'remaining':'按原计划在W5接通完整慢层提案/可信局部对比、私有反馈记忆/过期与失败路径后终验。','artifacts':arts})
program['verified_finding_count']=10
program['work_packages']['W4'].update(status='VERIFIED',completed_at=NOW,artifacts=arts,
 notes='G3七条内容复核PASS，G2五条按最终源码返验PASS；463回归、SQLite实际崩溃/CAS/只读及两个4x10000离线压力批次。下一项G4/W5。')
program['notes']='G0—G3 PASS；10/17缺陷VERIFIED，余七项和六项架构控制未终验，下一项G4/W5。新完整方法/控制器/正式实验/科学状态不提前提升。'
registry['notes']=program['notes'];registry['updated_date']='2026-11-07'
registry_path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')

p=ROOT/'README.md';text=p.read_text();start=text.index('As of 2026-11-07');end=text.index('\nThe [W0 contract',start)
text=text[:start]+'''As of 2026-11-07, G0-G3 are PASS. G4-G8 have not been accepted.
The G3 preference/feedback state machine, atomic consumption and immutable
snapshot entry are implemented. The full LLM preference proposer, trusted
controller contrast, execution controller and formal protocol remain pending.
C1-C5 remain NOT_EVALUATED. Ten of 17 findings are VERIFIED; the remaining
seven and all six architecture controls still require planned integration.

The [W4 evidence](docs/verification/20261107_remediation/W4_v1/README.md)
records 463 passing offline regressions, six real SQLite process-death
boundaries, CAS/readonly/online ordering and two four-process stress batches.
The [preference contract](docs/plans/20261028_execution/preference-contract.md)
describes the typed application entry and compatibility boundaries.
The next work is G4/W5 risk, slow-proposal and feedback-memory integration.
'''+text[end:]
text=text.replace('--before G3','--before G4').replace('The next work is G3/W4. Check its G2 prerequisite before implementation.','The next work is G4/W5. Check its G3 prerequisite before implementation.')
p.write_text(text)
p=ROOT/'src/responsivegpt/experiments/README.md';text=p.read_text()
text=text.replace('G0, G1/W0 and G2 are PASS. W1-W3 and the G2 reliability closure are verified;\nG3/W4 state and feedback work is next. G3-G8 are not accepted.',
 'G0-G3 are PASS. W4 state/feedback engineering and shared G2 reliability are verified;\nG4/W5 risk/slow-proposal/memory integration is next. G4-G8 are not accepted.')
text=text.replace('--before G3','--before G4').replace('responsivegpt_replay_g2_v34','responsivegpt_replay_w4_v35')
text+='\nW4 inference no longer writes legacy profiles from risk, driver_type, raw strings or tuning. Typed updates use PreferenceSession/PreferenceCommitter and the new SQLite authority; old --use_profile_learner flags do not implement the new method. See docs/plans/20261028_execution/preference-contract.md for frozen and online capabilities and remaining W5/W6 work.\n';p.write_text(text)
p=ROOT/'docs/plans/20261028_execution/README.md';text=p.read_text()
text=text.replace('W0—W3专项完成；8/17缺陷VERIFIED，六项架构控制未验收。G2收口补齐三处缺口并按原五条验收PASS，下一项G3/W4；专项关闭数仍8/17，不提前关闭跨包项。',
 'W0—W4专项完成；10/17缺陷VERIFIED，六项架构控制未验收。G2返验与G3七条内容验收PASS，下一项G4/W5；跨包F03/F05/F11等不提前关闭。')
text=text.replace('当前G0历史审计、G1/W0契约与G2可靠性已通过；G3—G8未验收。','当前G0—G3已通过；G4—G8未验收。')
start=text.index('G0、G1与G2 PASS；G3—G8 NOT_STARTED。');end=text.index('\n检查命令',start)
text=text[:start]+'''G0—G3 PASS；G4—G8 NOT_STARTED。W4完成唯一SQLite提交器、只读评价、类型反馈/临时意图/有效快照及实际先评分后反馈入口。463离线回归、真实六断点进程终止/CAS、完整runner与新状态入口压力均通过；共享G2已经返验。10/17缺陷关闭，七项F和六项A仍未终验。下一项G4/W5，进入前检查G3。完整候选方法、可信局部控制对比、控制器和执行闭环未完成，正式协议/样本/模型预算未冻结，C1—C5未评价。不存在可直接执行的正式run manifest。
'''+text[end:]
text+='\n2026-11-07 W4交付：['+REL+'/README.md](</'+str(HERE/'README.md').lstrip('/')+'>)。G3七条与G2返验PASS；F02/F06终验关闭，其余跨包项保留。下一项G4/W5。\n';p.write_text(text)
p=ROOT/'docs/plans/20261028_execution/execution-log.md'
with p.open('a') as out:
 out.write('\n## 2026-11-07 · W4 / G3 状态与反馈事务验收\n\n'
 '- 用户授权继续下一项；before G3通过后保存源码/注册表/标准/协议快照。共享变更前失效G2五条及八项当前VERIFIED并留history，未以高阶段名义绕过返验。\n'
 '- 实现显式初始化/迁移、唯一SQLite提交器和一致读事务；受控事件来源/目标/主体/时间/范围检查、去重/冲突、pending32、共识及边界校验、临时TTL/撤销和CAS。旧service不再重置或保存画像，风险/字符串/tuning无写权限；有效反馈仍经新入口到达实际快/慢/RAG提示及建议。\n'
 '- 最终命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir '+REL+'/final7；463项=424原断言/方法原样保留+39新增，0failure/error/skip/真实网络。focused1 SQL占位符错误和full1 census夹具错误原样保留。\n'
 '- 六个真实os._exit(83)事务断点在本地APFS验证完整旧/新版、反馈消费/版本/审计/回执一致；双进程同expected_version只一方提交，另一方stale_proposal。保留崩溃前恢复原字节、恢复后DB和实际进程结果。\n'
 '- 在线评分由独立外部callback实际执行并先fsync回执，再mark/ingest/commit；回放不重复评分/学习。该夹具只证明顺序，不是正式行为终点。冻结DB/JSON/case memory及实际CLI/session均无学习写入。\n'
 '- 首轮完整返验命令--output-dir /private/tmp/responsivegpt_w4_replay_resources_v1_20261107：四路各10000源帧完成，但期间新增在线模块/测试导致再次恢复被身份守卫拒绝，该轮FAIL完整压缩保留，不放宽检查。最终全源码冻结后完整重跑--output-dir /private/tmp/responsivegpt_w4_replay_resources_v2_20261107通过，含响应落盘退出/安全恢复/完整再恢复0新增发送。\n'
 '- 补充命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. /opt/anaconda3/bin/python '+REL+'/validate_state_resources.py --output-dir /private/tmp/responsivegpt_w4_state_resources_v2_20261107；四个独立store、每store两主体轮流、10000源观测/2000总决策tick，实际builder/快慢/RAG/SQLite，socket禁止/外部替身。两压力批次按1024MiB RSS/512MiB输出、cache256及原日志/时间边界复核；迁移保存路径与逐文件hash见relocation-verification.json。\n'
 '- 完整G2批次成功后，重启反例确认未绑定协议会从online回落adaptation并越过评分门禁；仅修改未被该runner导入的StateStore/PreferenceCommitter并加一个测试文件。修后默认继承协议/规则，显式漂移拒绝；before/final见证、463回归和新状态压力重跑通过。旧状态压力压缩保留intermediate。G2的116个静态传递可执行依赖逐hash与最终相同，见G2-dependency-scope.json；保留G2原234文件源码，不用新全源码再次恢复旧run，不改身份或结果。\n'
 '- G3原PREF-01..07逐条实读PASS；G2原五条依据相同实际依赖及最终回归返验PASS。原八项重验，F02/F06新增VERIFIED，共10/17；F03/F05/F11仅局部，七项F及六项A保留。下一项G4/W5；完整LLM提案/可信局部对比/记忆/执行未冒充完成。\n'
 '- 原49标准、protocol-freeze、G0/G1记录与旧审计/计划/W0—W3/G2封存逐hash不变。新重放身份responsivegpt_replay_w4_v35，候选方法及控制器implemented仍false；正式冻结/科学状态不变。没有付费API/训练/正式矩阵/真人标注/NAS写入。证据：'+REL+'/README.md、content-review.json、raw-output-review.json及manifest.json。\n')
gates=[]
for script,args,want in [('check_route_acceptance.py',[],0),('check_route_acceptance.py',['--require','G2'],0),
 ('check_route_acceptance.py',['--require','G3'],0),('check_route_acceptance.py',['--before','G4'],0),
 ('check_route_acceptance.py',['--before','G5'],2),('check_remediation_completion.py',[],0),
 ('check_remediation_completion.py',['--issues','F01,F02,F06,F10,F12,F13,F14,F15,F16,F17'],0),('check_remediation_completion.py',['--require-all'],2)]:
 command=['python3','scripts/'+script,*args];r=subprocess.run(command,cwd=ROOT,capture_output=True,text=True)
 record={'command':command,'exit_code':r.returncode,'expected_exit_code':want,'stdout':r.stdout,'stderr':r.stderr};gates.append(record)
 assert r.returncode==want and not json.loads(r.stdout)['errors'],record
save('gates-after.json',gates)
status=json.loads(gates[0]['stdout']);(ROOT/'docs/plans/20261028_execution/current-status.json').write_text(json.dumps(status,ensure_ascii=False,indent=2)+'\n')
save('registration-verification.json',{'result':'PASS','assessed_at':NOW,'gates_verified':len(gates),'stage_status':status['stage_status'],
 'scientific_claims':status['scientific_claims'],'immutable_inputs':immutable,'G0_G1_unchanged':True,'criteria_protocol_unchanged':True,
 'verified_findings':10,'verified_architecture_controls':0,'registration_hashes':{str(p.relative_to(ROOT)):sha(p) for p in [registry_path,ROOT/'README.md',ROOT/'src/responsivegpt/experiments/README.md',prefdoc,*[ROOT/'docs/plans/20261028_execution'/n for n in ('README.md','execution-log.md','current-status.json')]]}})
print('W4/G3 PASS; G2 revalidated; 463 offline tests, 10/17 findings, next G4/W5')
