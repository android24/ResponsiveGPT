"""Substantive five-criterion review after real offline runner stress completes."""
import ast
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
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(n,x):(HERE/n).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def artifact(n):return {'path':str((HERE/n).relative_to(ROOT)),'sha256':sha(HERE/n)}
if (HERE/'content-review.json').exists() or (HERE/'manifest.json').exists():raise RuntimeError('New evidence directory required')
before=json.loads((HERE/'before.json').read_text());final=json.loads((HERE/'final3/result.json').read_text())
assert final['success'] and final['run']==424 and all(final[k]==0 for k in ('failures','errors','skipped','blocked_socket_attempts','real_network_calls'))
new_code=final['source_sha256']
for name,want in new_code.items():assert sha(ROOT/name)==want,('Source changed after tests',name)
stress=json.loads((HERE/'resource_full4/result.json').read_text())
stress_identity=json.loads((HERE/'resource_full4/validation-manifest.json').read_text())
relocation=json.loads((HERE/'relocation-verification.json').read_text())
assert relocation['result']=='BYTE_IDENTICAL'
assert json.loads((HERE/'intermediate-archive-verification.json').read_text())['result']=='PASS'
assert stress['result']=='PASS' and stress['concurrent_observed']==4 and len(stress['runs'])==4
assert stress['complete_resume_added_provider_calls']==0 and stress['code_unchanged_during_run']
assert stress_identity['source_sha256']==new_code and not stress_identity['smoke_only'] and stress_identity['frames_per_run']==10000
immutable={}
for name,want in before['immutable_manifests'].items():
 p=ROOT/name;assert sha(p)==want
 manifest=json.loads(p.read_text())
 for child,digest in manifest['files'].items():assert sha(p.parent/child)==digest,(name,child)
 immutable[name]={'sha256':want,'files_verified':len(manifest['files'])}
for name,want in before['files'].items():assert sha(HERE/'before'/name)==want
old_code={p:h for p,h in before['files'].items() if p.endswith('.py') and p.startswith(('src/','tests/','scripts/'))}
modified=sorted(p for p,h in old_code.items() if sha(ROOT/p)!=h);added=sorted(set(new_code)-set(old_code));patch=[]
for p in [*modified,*added]:
 old=(HERE/'before'/p).read_text() if p in old_code else ''
 patch.extend(difflib.unified_diff(old.splitlines(True),(ROOT/p).read_text().splitlines(True),fromfile='G2-before/'+p,tofile='G2-after/'+p))
(HERE/'source-delta.patch').write_text(''.join(patch))
save('source-identity.json',{'base':'G2 before snapshot, not Git HEAD; earlier worktree edits retained','modified':modified,'added':added,'deleted':[],
 'before_sha256':old_code,'after_sha256':new_code,'business_modified':sum(p.startswith('src/') for p in modified),'business_added':sum(p.startswith('src/') for p in added)})
def tests(text):
 tree=ast.parse(text)
 return {f'{c.name}.{m.name}' for c in tree.body if isinstance(c,ast.ClassDef) for m in c.body if isinstance(m,ast.FunctionDef) and m.name.startswith('test_')}
retention={}
for p in old_code:
 if not p.startswith('tests/'):continue
 old,new=tests((HERE/'before'/p).read_text()),tests((ROOT/p).read_text());assert old<=new
 retention[p]={'before_tests':len(old),'after_tests':len(new),'removed':[]}
assert sum(v['before_tests'] for v in retention.values())==405
assert sum(len(tests((ROOT/p).read_text())) for p in added if p.startswith('tests/'))==19
save('test-retention.json',{'baseline_tests':405,'new_G2_tests':19,'total':424,'files':retention,
 'fixture_migrations':['Only existing assertion change: RAG cache namespace v3 to v4; query/input and attribution assertions retained. No tests removed/skipped.',
 'Full1 exposed Mock dynamic attributes as fake cache_context methods. Production capability discovery now checks a declared interface; no old assertion suppressed.',
 'Full2/full3 preserve a fixture constructor error (missing embedding model); corrected required argument, without changing behavioral assertions.']})

raw={'resource_runs':stress['runs'],'concurrency':stress['process_observations'],'immutable_inputs':immutable}
monitor=[json.loads(line) for line in (HERE/'resource_full4/monitor.jsonl').read_text().splitlines()]
assert any(len(r['active_pids'])==4 for r in monitor)
raw['live_concurrency_review']={'samples':len(monitor),'maximum_live_workers':max(len(r['active_pids']) for r in monitor)}
subjects=set();owners=set()
from responsivegpt.experiments.validate_runs import validate_run_dir
from responsivegpt.experiments.selection_manifest import validate_selection_manifest
for index in range(4):
 root=HERE/'resource_full4'/f'run_{index}';run=root/'run'
 observation=json.loads((root/'resource_observation.json').read_text())
 assert observation['frames']==10000 and observation['blocked_socket_attempts']==observation['real_network_calls']==0
 assert observation['rss_bytes']<=1024**3 and observation['output_bytes']<=512*1024**2
 retained_output_bytes=sum(p.stat().st_size for p in root.rglob('*') if p.is_file())
 assert retained_output_bytes<=512*1024**2
 subjects.add(observation['user_id'])
 selection=json.loads((run/'selection_manifest.json').read_text());validate_selection_manifest(selection,source_sha256=selection['source_sha256'])
 assert set(selection['selected_ids'])==set(selection['executed_ids'])==set(range(34))
 assert validate_run_dir(run)['execution_valid']
 with (run/'temporal_trace.jsonl').open() as stream:trace=[json.loads(line) for line in stream]
 keys={(r['event_index'],r['clock']['source_frame']) for r in trace}
 expected={(event,frame) for event in range(34) for frame in range(300 if event<33 else 100)}
 assert keys==expected and len(trace)==10000
 assert all(max(r['runtime_history_lengths'].values())<=64 and r['cache_budget']['entries']<=256 for r in trace)
 assert all(r['clock']['source_time_s']==r['clock']['source_frame']/5 for r in trace)
 assert all(r['user_id']==observation['user_id'] for r in trace)
 with (run/'frame_metrics.csv').open() as stream:frame_rows=list(csv.DictReader(stream))
 assert len(frame_rows)==10000 and {(int(r['event_index']),int(r['frame_index'])) for r in frame_rows}==expected
 first_event={int(r['frame_index']):r for r in frame_rows if int(r['event_index'])==0}
 invalidated=[r['clock']['source_frame'] for r in trace if r['event_index']==0 and r['planning_context_invalidated']]
 assert invalidated==[6,11]
 assert all(first_event[f]['planning_hint_admitted']=='0' and first_event[f]['planning_freshness_state']=='missing' for f in (6,11))
 assert all(first_event[f]['planning_hint_admitted']=='1' for f in (0,5,10))
 db=sqlite3.connect('file:'+str(run/'requests.sqlite')+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
 try:
  owner=dict(db.execute('SELECT * FROM owner').fetchone());owners.add(owner['run_id'])
  rows=[dict(r) for r in db.execute('SELECT attempt_id,context,state,response,response_sha256,usage_status FROM attempts')]
  for row in rows:
   assert row['response'] and hashlib.sha256(row['response'].encode()).hexdigest()==row['response_sha256']
   assert row['usage_status']=='known' and row['state'] not in {'prepared','dispatch_started','unknown'}
 finally:db.close()
 raw[f'independent_run_{index}']={'owner':owner,'unique_event_frame_pairs':len(keys),'selection_events':34,'complete_source_time_check':True,
   'raw_response_hashes_verified':len(rows),'no_unresolved_dispatch':True,'qualification':'technical only; no independent target/env.step',
   'csv_unique_event_frame_pairs':len(frame_rows),'planning_scope_invalidated_source_frames':invalidated,
   'complete_retained_output_bytes_including_final_logs_and_observations':retained_output_bytes,
   'stale_hint_suppressed_before_refresh':{str(f):{'admitted':first_event[f]['planning_hint_admitted'],'state':first_event[f]['planning_freshness_state']} for f in (6,11)},
   'observed_resource':observation}
assert subjects=={'A','B'} and len(owners)==4
completed=json.loads((HERE/'resource_full4/run_0/completed_resume_resource.json').read_text())
assert completed['rss_bytes']<=1024**3 and completed['output_bytes']<=512*1024**2
raw['complete_resume_resource']=completed
raw['fault_preservation']={'fault':json.loads((HERE/'resource_full4/run_0/fault-fired.json').read_text()),
 'archives':sum(1 for _ in (HERE/'resource_full4/run_0/run').rglob('manifest.json')),
 'basis':'Controller queries the ledger before recovery; known persisted responses only, unknown/prepared/dispatched work would refuse. Provider log count equals all ledger attempts after recovery; complete resume adds none.'}
fixtures=HERE/'final3/fixtures'
fast=json.loads((fixtures/'fast_cache/requests.json').read_text());assert len(fast)==5
assert fast[0]['request']==fast[1]['request'] and fast[0]['identity']!=fast[1]['identity']
raw['actual_fast_cache']={'provider_requests':5,'A_then_B_identical_prompt_isolated':True,'same_owner_repeat_hits':True,'protocol_knowledge_profile_change_misses':True,
 'artifact':artifact('final3/fixtures/fast_cache/requests.json')}
timed=[json.loads(line) for line in (fixtures/'timed_cli/run/temporal_trace.jsonl').read_text().splitlines()]
active=[r['clock']['source_frame'] for r in timed if r['temporal']['active_intents']]
assert active==[6,7,8,9,10] and timed[11]['temporal']['audit'][0]['status']=='expired'
raw['actual_timing_gate']={'fps':5,'arrival_s':1.2,'expiry_s':2.2,'active_source_frames':active,'wrong_user_rejected':any(a['reason']=='wrong_user' for r in timed for a in r['temporal']['audit']),
 'no_learning_claim':'Temporal visibility and delivery acknowledgement only; new preference committer/temporary delta composition remain W4.'}
raw['red_original_inner_cache_failure']={'artifact':artifact('red/tests.log'),'interpretation':'Same prompt with three outer scopes dispatched only once under W3 source, proving the inner-cache bypass. Missing new clock/cache budget modules also recorded.'}
save('raw-output-review.json',raw)
commands=[]
for p in sorted(HERE.glob('*/result.json')):
 if p.parent.name=='resource_full3_intermediate':continue
 result=json.loads(p.read_text())
 if 'run' in result:
  commands.append({'batch':p.parent.name,'command':['/opt/anaconda3/bin/python',*result['command']],
    'cwd':str(ROOT),'environment':{'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':'src'},'exit_code':0 if result['success'] else 1,
    'observed':{k:result[k] for k in ('run','failures','errors','skipped','blocked_socket_attempts','real_network_calls')},'result':artifact(str(p.relative_to(HERE))),'log':artifact(str((p.parent/'tests.log').relative_to(HERE)))})
 else:
  commands.append({'batch':p.parent.name,'command':['/opt/anaconda3/bin/python',*result['command']], 'exit_code':0,
    'result':artifact(str(p.relative_to(HERE))),'scope':result['result'],'worker_commands':'result.json/process_observations; each root/resource_observation.json records exact argv, PID and actual resource use'})
commands.append({'batch':'resource_full1','command':['/opt/anaconda3/bin/python','scripts/validate_runner_resources.py','--output-dir',REL+'/resource_full1'],
 'exit_code':1,'failure':artifact('resource_full1/failure.json'),'source_manifest':artifact('resource_full1/validation-manifest.json'),
 'notes':'All four reached 10000 source frames, but postprocessing reloaded full raw records and exceeded the unchanged 1GiB limit. Preserved failure and exact intermediate source snapshot. Never counted as PASS.','content_review':artifact('resource_full1/content-review.json')})
commands.append({'batch':'resource_full2','command':['/opt/anaconda3/bin/python','scripts/validate_runner_resources.py','--output-dir',REL+'/resource_full2'],'exit_code':130,'failure':artifact('resource_full2/failure.json'),'interruption_note':artifact('resource_full2/interruption-note.json'),'notes':'Stopped with evidence preserved to run the identical configuration on /private/tmp on the same local APFS volume. Source and acceptance bounds unchanged; incomplete batch never counted as PASS.'})
commands.append({'batch':'resource_full3_intermediate','command':['/opt/anaconda3/bin/python','scripts/validate_runner_resources.py','--output-dir','/private/tmp/responsivegpt_g2_resource_full3_v1_20261107'],'exit_code':0,'result':artifact('resource_full3_intermediate/result.json'),'raw_archive':artifact('resource_full3_intermediate/raw-evidence.tar.gz'),'raw_member_hashes':artifact('resource_full3_intermediate/raw-member-sha256.json'),'notes':'Intermediate 422-test source passed all resource/recovery limits; complete source/raw bytes retained. Final scope repairs add volatile planning identity and knowledge-vector memo accounting, so final acceptance uses resource_full4 with 424-test source.'})
save('commands.json',commands)
criterion_notes={
 'REL-01':'实际builder→fast service及planning→模型内部缓存与RAG显式传播user/protocol/profile/KB/temporal作用域；ContextVar嵌套与异常恢复。相同prompt A/B不误命中、同身份命中；跨模型/endpoint/generation原回归通过。builder使用run独占缓存树并保留来源；volatile PlanningMemory按同一私有身份绑定，改变时移除旧hint/history，同身份正常复用。G4有效快照/用户记忆整合仍待W5，F08不提前关闭。',
 'REL-02':'当前观测source frame/time与wall time分开，跳帧不按调用次数计时；受控反馈到达前不可见，目标用户/run/时序/行为窗检查，temporary左闭右开到期；到达在调用之间会暂存至推理可见，buffer有界且不冒充学习消费。实际CLI快慢/RAG、当前输入不读未来、规划有效期、严格评价窗及unknown/censored既有回归全部通过。G3状态提交/参数合成不在本阶段验收。',
 'REL-05':'当前实际启用的chat/messages/检索发送前有持久attempt，原始响应先落盘，usage未知保留reservation，不自动重试/fallback。424回归重验W2故障矩阵；完整runner故障后只有已知已落盘响应才恢复，提供商替身次数等于attempt数、完整再恢复新增0。账本统计revision避免重复读大prompt，但导入旧业务快照不能退款。无真实外部账单主张。',
 'REL-06':'真实normal/dry/inspect、空/未知响应及长运行分别输出technical_complete/evaluation_valid/claim_supported；无独立模拟目标或实际执行轨迹的重放始终ENGINEERING_ONLY、false/false，不继承旧profile主结果资格。新方法正向资格验收需G5/G6，当前未冒充。',
 'REL-07':'两种受控主体跨四个独立run并发，每run完整10000源帧/5Hz/每episode至多60s，fast cadence=5源帧，快/慢/RAG和真实日志/绘图启用，仅外部传输替身。独立核验每run10000唯一event/frame记录、source time、64历史、组合cache<=256且确实淘汰、RSS<=1GiB/输出<=512MiB、单writer及中断/完整恢复。保留原始账本和所有失败/归档证据；不宣称G5环境执行或一般性能。'}
review={'work_package':'G2_closure','result':'PASS','assessed_at':NOW,'reviewed_by':'Codex / single-agent substantive source and raw-evidence review; no independent human annotation claim',
 'criteria':{k:{'result':'PASS','notes':v} for k,v in criterion_notes.items()},'tests':{'retained':405,'added':19,'total':424,'failures':0,'errors':0,'skipped':0,'real_network_calls':0},
 'source_review':['Private cache scope reaches the actual model identity with ContextVar restoration; outer planning exact-cache identity, inner model result identity and volatile planning hint identity all vary. Stale-context hints/history are invalidated before scheduling; legal same-context reuse remains.',
 'All builder result caches live under a newly owned run tree; one LRU bounds JSON result files, embedding entries and document-vector memo entries. Eviction never touches request ledger or historical global caches.',
 'Temporal gate handles visibility on the source clock, records local decision targets and closed behavior windows, quarantines wrong owner/source/target, and expires temporary input at the exact bound.',
 'Structured timed input requires an explicit subject and disabled legacy learner/triggers; it cannot silently enter old permanent-learning logic. Inference delivery acknowledgement is distinct from learning commit.',
 'History lists and planning memory are bounded; source-frame overflow refuses before dispatch. Original raw evaluation arrays/logs are retained up to the declared run limit.',
 'Plotting retains only required scalar fields; unchanged recovery is byte-preserving and does not clone full logs. Long-run failure under the original 1GiB bound retained and fixed, not excluded.',
 'Ledger telemetry uses small projections and request-event revision, resets after checkpoint imports, keeps reservations and measured latency states; raw durable responses remain unchanged.',
 'Resource validation uses actual CLI/CSV adapters/builder/services/runner/logging/plots with deterministic providers, explicit socket block and independent owner/sample/hash review.'],
 'limitations':['G2 PASS is reliability of the selected reusable call chain and time boundaries, not implementation of the frozen preference algorithm/controller or environment actions.',
 'Resource batch has subjects A/B/A/B across four independently owned runs; it does not claim a shared mutable multiuser learner or G3 user-state transaction acceptance.',
 'Timed feedback adapter gates only source-clock visibility; strict feedback learning semantics, CAS/exactly-once commits, temporary delta application, memory ownership and snapshot composition remain W4/W5.',
 'No real API, paid calls, training, formal matrix, human annotation, NAS writes or historical recomputation. Scientific claims remain NOT_EVALUATED.',
 'All eight previously verified findings revalidated after recorded invalidation. Remaining nine findings and six architecture controls stay unfinished, including F08/F07 integration requirements.'],
 'immutable_inputs':immutable,'resources':{'runs':4,'frames_each':10000,'max_rss_bytes':max([completed['rss_bytes'],*[r['rss_bytes'] for r in stress['runs']]]),
 'max_initial_output_bytes':max(r['output_bytes'] for r in stress['runs']),'complete_resume_output_bytes':completed['output_bytes']}}
save('content-review.json',review)
save('G2-criterion-review.json',{'stage':'G2','result':'PASS','standards_changed':False,'criteria':review['criteria'],
 'original_standards_sha256':before['files']['docs/plans/20261028_execution/acceptance-criteria.csv'],'protocol_sha256':before['files']['docs/plans/20261028_execution/protocol-freeze.json']})
table='\n'.join(f"| {r['index']} | {r['user_id']} | 10000 | {r['rss_bytes']/1024**2:.1f} | {r['output_bytes']/1024**2:.1f} | {r['cache']['peak_entries']} | {r['history_peak']} |" for r in stress['runs'])
resume_measurement=f"\n已完成run再次恢复的峰值RSS为{completed['rss_bytes']/1024**2:.1f} MiB，输出为{completed['output_bytes']/1024**2:.2f} MiB。全部首次运行及恢复的最高RSS为{review['resources']['max_rss_bytes']/1024**2:.1f} MiB；最终保留目录连同观测与日志也逐run重计，均未超过512 MiB。\n"
(HERE/'README.md').write_text('''# G2 可靠性收口验收

G2原五条标准全部PASS，下一阶段为G3/W4；未执行或验收G3。424项离线回归（405保留+19新增）全部通过，0失败/错误/跳过、0真实网络调用。F01/F10/F12/F13/F14/F15/F16/F17先失效后按当前源码重验，仍关闭8/17项；六项架构控制仍0/6，未提前关闭F07/F08等后续集成问题。

新增cache_scope、temporal_inputs、runtime_resources，重放身份responsivegpt_replay_g2_v34。规划外层与模型内部缓存都接收user/protocol/profile/KB/temporal作用域；实际fast builder/service相同prompt在A/B隔离、同身份命中，改变协议/知识/画像正确失效。ContextVar嵌套与异常退出恢复原作用域。内存中的PlanningMemory也绑定同一私有身份，画像/用户/知识/协议/有效临时输入改变后旧结论立即失效。builder缓存改为run/private_cache_v1；所有JSON结果缓存、embedding缓存和知识向量memo共享256项LRU，只淘汰本run派生缓存，原始请求/旧全局缓存不动。旧cache_dir参数保留在兼容入口，当前builder实际路径另存config。

--user_id指定公开受控主体；未指定时按run隔离。有user_id的画像应传匹配主体。--feedback_events_jsonl为版本化事件封装，显式受控来源，要求空旧feedback且关闭legacy learner/triggers；当前只接通时间可见性，不实现新偏好学习。source_frame/source_time与wall arrival分开，未来到达不可见，行为反馈须等结束窗，temporary按[arrival,expiry)处理。推理调用间到达的反馈有有界暂存，送达推理不等于学习消费。实际CLI在5Hz的1.2s到达、2.2s到期时只在源帧6—10提供临时输入，错主体被拒，快/慢/RAG各入口均验证。

四进程完整资源验证：实际CLI、CSV序列适配器、builder、快层、规划、RAG、账本、日志和绘图；仅chat/embedding外部传输使用确定性本地替身。A/B/A/B是两个主体跨四个独立完整run，不是共享多用户学习器。每run10000源帧，5Hz、每episode不超过60秒，快层间隔5源帧、规划间隔10源帧。5Hz表示源时轴，不声称真实推理吞吐或实时控制。数据是编码为现有CSV接口的受控双车合成夹具，不是highD实测研究结果。开始屏障和父进程观测确认四进程同时工作；每run逐一核验10000唯一event/frame、完整CSV/JSON与选择manifest、原始响应SHA-256。

| run | 主体 | 源帧 | 峰值RSS MiB | 首次完整输出 MiB | cache峰值 | history峰值 |
|---|---|---:|---:|---:|---:|---:|
'''+table+resume_measurement+'''

以上均低于冻结的每run1024 MiB RSS、512 MiB输出上限；history<=64，组合cache<=256且确实发生淘汰。run 0在响应写入后真实退出进程；控制器先确认无未知/未决请求再恢复，保留原始现场，替身发送数与账本attempt逐项一致。已完成run再次恢复新增0提供商替身调用；该次恢复资源也单独核验。全部结果、PID/argv、并发观测、失败和归档见resource_full4及raw-output-review.json。

账本telemetry不再反复读取大prompt；按持久request-event revision刷新。此优化不改账本本身，不把checkpoint导入作为费用退款。原unknown/reservation、故障恢复、响应严格校验及结果资格回归均保留。

逐条标准的内容结论见G2-criterion-review.json和content-review.json；实际命令见commands.json；源码差异以本轮before快照为基线，见source-identity.json/source-delta.patch。红测、full1兼容错误、full2/full3夹具错误、300帧预检和首轮10000帧结束处理内存超限的失败原样保留。绘图改为必要字段投影；无变化的恢复不复制整份日志，需裁剪时仍先归档原字节。未放宽1GiB或512MiB上限。最终回归和10000帧验证使用相同源码哈希；旧审计/计划/W0/W1/W2/W3逐项hash、原49标准、正式协议和G0/G1记录不变。

工程PASS不证明偏好学习、真实驾驶动作或科学效果。新committer/CAS、临时delta合成、有效快照和执行闭环仍在W4—W6；正式协议/预算未冻结，C1—C5仍NOT_EVALUATED。未启动付费模型、训练、正式矩阵、真人标注或NAS写入。后续修改相关调用链必须失效受影响PASS证据、重验G2并在新目录封存。
''')

rp=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';registry=json.loads(rp.read_text())
original=json.loads((HERE/'before/docs/plans/20261028_execution/acceptance-registry.json').read_text())
assert registry['stages']==original['stages'] and registry['scientific_claims']==original['scientific_claims']
for name in ('acceptance-criteria.csv','protocol-freeze.json'):assert sha(ROOT/'docs/plans/20261028_execution'/name)==before['files']['docs/plans/20261028_execution/'+name]
arts=[artifact(n) for n in ('README.md','content-review.json','raw-output-review.json','G2-criterion-review.json','commands.json','source-identity.json','source-delta.patch','test-retention.json','relocation-verification.json','intermediate-archive-verification.json','final3/result.json','final3/tests.log','resource_full4/result.json','resource_full4/validation-manifest.json')]
pipeline=set(p for p in [*modified,*added] if p.startswith('src/'))
pipeline.update(['src/responsivegpt/application/run_identity.py','src/responsivegpt/application/run_recovery.py','src/responsivegpt/application/online_inputs.py',
 'src/responsivegpt/application/planning_policy.py','src/responsivegpt/evaluation/frame_record_schema.py','src/responsivegpt/evaluation/run_logger.py','src/responsivegpt/evaluation/evaluation_clock.py',
 'src/responsivegpt/evaluation/metric_observation.py','src/responsivegpt/evaluation/planning_quality.py','src/responsivegpt/evaluation/request_latency.py',
 'src/responsivegpt/experiments/selection_manifest.py','src/responsivegpt/experiments/validate_runs.py','src/responsivegpt/experiments/aggregation_identity.py',
 'src/responsivegpt/infrastructure/atomic_io.py','src/responsivegpt/infrastructure/hybrid_retriever.py','src/responsivegpt/infrastructure/profile_repo.py',
 'tests/test_g2_runtime_boundaries.py','tests/remediation_runtime_fixture.py','tests/remediation_runtime_worker.py','scripts/run_remediation_checks.py','scripts/validate_runner_resources.py'])
identity={p:new_code[p] for p in sorted(pipeline)}
g2=next(s for s in registry['stages'] if s['id']=='G2');assert not g2['evidence_records']
for criterion,notes in criterion_notes.items():
 g2['evidence_records'].append({'criterion_id':criterion,'result':'PASS','assessed_at':NOW,'reviewed_by':review['reviewed_by'],'notes':notes,'artifacts':arts,
  'commands':[{'command':['/opt/anaconda3/bin/python',*final['command']],'exit_code':0},{'command':['/opt/anaconda3/bin/python',*stress['command']],'exit_code':0}],
  'code_sha256':identity,'implementation_state':'selected_call_chain_reliability_only'})
g2['status']='PASS'
program=registry['remediation_programs'][-1]
definitions={d['id']:d for d in json.loads((ROOT/'docs/plans/20261107_remediation_v1/repair-plan.json').read_text())['findings']}
for issue in ('F01','F10','F12','F13','F14','F15','F16','F17'):
 paths=set(definitions[issue]['existing_code_targets']+definitions[issue]['proposed_new_modules']+definitions[issue]['planned_tests'])|pipeline
 program['finding_statuses'][issue]='VERIFIED'
 program['evidence_records'].append({'issue_id':issue,'result':'VERIFIED','assessed_at':NOW,'reviewed_by':review['reviewed_by'],
  'notes':'G2收口修改共享代码前已失效旧记录并保存history；424回归及完整runner原始日志/时钟/分片/成本/恢复复核重验到当前源码。原W3结论保留，见本批content-review及raw-output-review。',
  'artifacts':arts,'commands':[{'command':['/opt/anaconda3/bin/python',*final['command']],'exit_code':0}], 'code_sha256':{p:new_code[p] for p in sorted(paths) if p in new_code}})
program['verified_finding_count']=8
program['work_packages']['G2_closure'].update(status='VERIFIED',started_at=before['started_at'],completed_at=NOW,artifacts=arts,
 notes='原REL-01/02/05/06/07全部实质复核PASS；424回归及四独立run各10000帧、两主体、资源/恢复完整验收。下一项G3/W4，未越级实施。')
program['notes']='G2可靠性已PASS，8/17缺陷重验VERIFIED、六项A仍未终验。下一项G3/W4偏好与反馈状态机；科学和正式协议状态未变。'
for issue in ('F07','F08'):
 program['partial_evidence_records'].append({'issue_id':issue,'work_package':'G2_closure','result':'PARTIAL_VERIFIED','assessed_at':NOW,
  'notes':'实际缓存/请求/恢复边界与完整runner资源已接通，原G2对应标准通过。','remaining':'按原计划在新偏好有效快照/状态/执行链W5/W6完成最终集成，不能因本批G2 PASS提前关闭。','artifacts':arts})
registry['updated_date']='2026-11-07';rp.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')

p=ROOT/'README.md';text=p.read_text();a=text.index('As of 2026-11-07');b=text.index('\nThe [W0 contract',a)
text=text[:a]+'''As of 2026-11-07, G0, G1/W0 and G2 reliability are PASS. G3-G8 have
not been accepted. The method design is frozen; its preference algorithm and
controller remain unimplemented, and the formal protocol is not frozen.
C1-C5 remain NOT_EVALUATED. Eight of 17 findings are VERIFIED after current
source revalidation; the remaining nine and all six architecture controls
still need their planned integration work.

The [G2 evidence](docs/verification/20261107_remediation/G2_closure_v1/README.md)
records 424 passing offline regressions and four concurrent complete runner
runs of 10,000 source frames each across two simulated subjects, including
cache/time boundaries, actual resource measurements and crash recovery.
The next work is G3/W4 preference and feedback state management.
'''+text[b:]
text=text.replace('The next work remains G2 closure after W3; see its five-criterion review.\nW0 has not implemented the frozen preference method.','The next work is G3/W4. Check its G2 prerequisite before implementation.\nEngineering acceptance does not establish scientific support.')
p.write_text(text)
p=ROOT/'src/responsivegpt/experiments/README.md';text=p.read_text().replace('G0 and G1/W0 contracts are PASS. W1-W3 are verified and G2\nis IN_PROGRESS; actual-chain cache/clock/resource closure is next. G2-G8 are not accepted.','G0, G1/W0 and G2 are PASS. W1-W3 and the G2 reliability closure are verified;\nG3/W4 state and feedback work is next. G3-G8 are not accepted.').replace('responsivegpt_replay_w3_v33','responsivegpt_replay_g2_v34')
text+='\nCurrent builder caches are bounded and run-owned under private_cache_v1; explicit --user_id binds their private scope. Timed controlled feedback uses --feedback_events_jsonl and source time, requires disabled legacy learning/triggers, and provides temporal visibility only. See the G2 evidence for input format, measurements, recovery and remaining W4/W5 boundaries.\n';p.write_text(text)
p=ROOT/'docs/plans/20261028_execution/README.md';text=p.read_text()
text=text.replace('G2五条已复核但仍缺实际缓存作用域、反馈/意图时钟边界和完整runner资源证据，下一项先G2收口。','G2收口补齐三处缺口并按原五条验收PASS，下一项G3/W4；专项关闭数仍8/17，不提前关闭跨包项。')
text=text.replace('当前G0历史审计与G1/W0契约已通过；G2—G8未验收。','当前G0历史审计、G1/W0契约与G2可靠性已通过；G3—G8未验收。')
text=text.replace('G0与G1 PASS；G2 IN_PROGRESS，G3—G8 NOT_STARTED。','G0、G1与G2 PASS；G3—G8 NOT_STARTED。')
text=text.replace('G2五条复核仍有未满足项，下一项G2缓存、反馈/意图时钟与完整runner资源收口；不得越级W4/G3。','G2收口补齐缓存/时钟/资源，424回归及四run各10000源帧的实际资源/恢复复核通过原五条。下一项G3/W4，进入前检查G2；尚未实施新偏好状态机。')
text+='\n2026-11-07 G2收口：[五条标准内容与原始资源验收](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/'+REL+'/README.md>)。G2 PASS；G3/W4为下一项。424离线回归、4×10000源帧、两受控主体及故障/完整恢复全部保留；正式协议、科学结论与未完成F/A状态不变。\n';p.write_text(text)
p=ROOT/'docs/plans/20261028_execution/execution-log.md'
with p.open('a') as out:
 out.write('\n## 2026-11-07 · G2缓存／时钟／完整runner资源收口PASS\n\n'
 '- 用户明确授权补齐三处缺口；先验证before G2通过、before G3拒绝，再记录失效全部八项当前VERIFIED并保留history。实际缓存作用域穿透规划/fast模型/RAG，ContextVar恢复；run独占256组合LRU，64历史及源帧上限；受控事件source-clock可见性和临时到期接入实际CLI，不实现或冒充G3学习提交。\n'
 '- 最终命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir '+REL+'/final3；424项（405保留+19新增）0failure/error/skip、0真实网络调用。唯一旧断言迁移为RAG缓存v4；原回归不删不跳过。失败迭代、300帧预检及首轮10000帧结束处理RSS超限失败均保留；原1GiB/512MiB上限不变。\n'
 '- 完整实际命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/validate_runner_resources.py --output-dir /private/tmp/responsivegpt_g2_resource_full4_v1_20261107；关闭后原字节复制保存在'+REL+'/resource_full4（迁移映射与逐文件哈希见relocation-verification.json）。四独立run各10000源帧，5Hz/至多60s episode、快层5帧间隔、规划10帧，两个主体A/B跨run，真实CSV适配器/builder/快慢/RAG/日志/绘图、仅外部提供商离线替身。开始屏障和父进程确认4并发；每run唯一event/frame集合、时钟/owner/响应hash/全日志和资格实读核验；history64/cache256、RSS<=1024MiB/输出<=512MiB。\n'
 '- 响应落盘后真实退出，控制器先核验无未知usage/未决发送再恢复，提供商替身日志数与持久attempt相符，完整再次恢复新增0调用且资源亦达标；保留故障现场和所有恢复归档。ledger revision和轻量投影避免重复读大prompt，导入旧checkpoint不退回已发生费用。\n'
 '- G2原REL-01/02/05/06/07逐条实质内容复核PASS，标准/协议没有放宽；G2 PASS、G3—G8 NOT_STARTED，下一项G3/W4。八项F按当前源码重验仍8/17，六项A未终验，F07/F08等跨包项保持原未完成状态。新画像/CAS/临时delta/有效快照/执行闭环仍待W4—W6。\n'
 '- 49标准、protocol-freeze、G0/G1记录与封存审计/计划/W0/W1/W2/W3逐项SHA-256不变；重放身份responsivegpt_replay_g2_v34，新方法/控制器仍未实现、正式协议预算未冻结、科学C1—C5未评价。无真实API/付费/训练/正式矩阵/真人标注/NAS写入/历史重算。证据：'+REL+'/README.md、content-review.json、raw-output-review.json、G2-criterion-review.json、commands.json、source-identity.json、test-retention.json、resource_full4及manifest.json。\n')
gates=[]
for script,args,want in [('check_route_acceptance.py',[],0),('check_route_acceptance.py',['--require','G2'],0),('check_route_acceptance.py',['--before','G3'],0),('check_route_acceptance.py',['--before','G4'],2),('check_remediation_completion.py',[],0),('check_remediation_completion.py',['--issues','F01,F10,F12,F13,F14,F15,F16,F17'],0),('check_remediation_completion.py',['--require-all'],2)]:
 cmd=['python3','scripts/'+script,*args];result=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True)
 gates.append({'command':cmd,'exit_code':result.returncode,'expected_exit_code':want,'stdout':result.stdout,'stderr':result.stderr});assert result.returncode==want,gates[-1]
save('gates-after.json',gates)
status=json.loads(gates[0]['stdout']);(ROOT/'docs/plans/20261028_execution/current-status.json').write_text(json.dumps(status,ensure_ascii=False,indent=2)+'\n')
save('registration-verification.json',{'reviewed_at':NOW,'result':'PASS','gates_verified':7,'immutable_inputs':immutable,
 'G0_G1_records_unchanged':True,'criteria_and_protocol_unchanged':True,'verified_findings':8,'verified_architecture_controls':0,
 'stage_status':status['stage_status'],'scientific_claims':status['scientific_claims'],
 'registration_hashes':{str(p.relative_to(ROOT)):sha(p) for p in [rp,ROOT/'docs/plans/20261028_execution/README.md',ROOT/'docs/plans/20261028_execution/execution-log.md',ROOT/'docs/plans/20261028_execution/current-status.json',ROOT/'README.md',ROOT/'src/responsivegpt/experiments/README.md']}})
print('G2 PASS: 424 tests, four complete 10000-frame offline runs, five original criteria reviewed; next G3/W4')
