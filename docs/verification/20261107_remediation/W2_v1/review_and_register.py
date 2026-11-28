"""Substantive W2 review, current-source revalidation and bounded registration."""
import ast
from datetime import datetime
import difflib
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
from zoneinfo import ZoneInfo

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3];REL=str(HERE.relative_to(ROOT));BATCH='final2'
NOW=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(n,x):(HERE/n).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def artifact(n):return {'path':str((HERE/n).relative_to(ROOT)),'sha256':sha(HERE/n)}
if (HERE/'content-review.json').exists() or (HERE/'manifest.json').exists():raise RuntimeError('New evidence version required')
before=json.loads((HERE/'before.json').read_text());final=json.loads((HERE/BATCH/'result.json').read_text())
assert final['success'] and final['run']==378
assert all(final[k]==0 for k in ('failures','errors','skipped','blocked_socket_attempts','real_network_calls'))
for p,want in final['source_sha256'].items():assert sha(ROOT/p)==want,('source changed after final tests',p)
immutable={}
for name,want in before['immutable_manifests'].items():
 p=ROOT/name;assert sha(p)==want
 manifest=json.loads(p.read_text())
 for child,digest in manifest['files'].items():assert sha(p.parent/child)==digest,(name,child)
 immutable[name]={'sha256':want,'files_verified':len(manifest['files'])}

old_code={p:h for p,h in before['files'].items() if p.endswith('.py') and p.startswith(('src/','tests/','scripts/'))}
new_code=final['source_sha256'];assert all((ROOT/p).is_file() for p in old_code)
modified=sorted(p for p,h in old_code.items() if sha(ROOT/p)!=h);added=sorted(set(new_code)-set(old_code))
patch=[]
for p in [*modified,*added]:
 old=(HERE/'before'/p).read_text() if p in old_code else ''
 patch.extend(difflib.unified_diff(old.splitlines(True),(ROOT/p).read_text().splitlines(True),fromfile='W2-before/'+p,tofile='W2-after/'+p))
(HERE/'source-delta.patch').write_text(''.join(patch))
save('source-identity.json',{'base':'W2 before snapshot, not Git HEAD; pre-existing worktree edits retained',
 'modified':modified,'added':added,'deleted':[],'before_sha256':old_code,'after_sha256':new_code,
 'business_modified':sum(p.startswith('src/') for p in modified),'business_added':sum(p.startswith('src/') for p in added)})
def tests(text):
 tree=ast.parse(text)
 return {f'{c.name}.{m.name}' for c in tree.body if isinstance(c,ast.ClassDef) for m in c.body if isinstance(m,ast.FunctionDef) and m.name.startswith('test_')}
retention={}
for p in old_code:
 if not p.startswith('tests/'):continue
 old,new=tests((HERE/'before'/p).read_text()),tests((ROOT/p).read_text())
 assert old<=new,(p,old-new)
 retention[p]={'before_tests':len(old),'after_tests':len(new),'removed':[]}
assert sum(x['before_tests'] for x in retention.values())==353
save('test-retention.json',{'baseline_tests':353,'new_W2_tests':25,'total':378,'files':retention,
 'fixture_migrations':['Mock decisions/plans now supply valid required core fields; mechanism assertions preserved',
 'Legacy retry/repair probes retained with explicit no-automatic-redispatch expectations and unknown reservations',
 'Legacy no-checkpoint deletion expectation replaced by preserved-byte/reconciliation assertions',
 'Nonfinite TTL probes now assert rejection and no fresh memory; other invalid validity cases still deny admission',
 'A SimpleNamespace logger fixture uses real run ownership; raw embedding HTTP fixture now supplies text',
 'W1 missing-commit fixture removes all commits as well as pointer; positive reconstructable recovery added separately',
 'Same-second tests now freeze the clock, including four subprocesses']})

fixtures=HERE/BATCH/'fixtures';raw={}
observations=json.loads((fixtures/'request_fault_observations.json').read_text())
assert len(observations)==7
for row in observations:
 assert row['child_exit_code']==81
 costs=row['costs']
 if row['stage'] in ('prepared','dispatch_started','provider_returned'):
  assert costs['unknown_requests']==1 and costs['reserved_tokens']==2570 and costs['known_tokens']==0
 else:assert costs['known_tokens']==10 and costs['reserved_tokens']==0 and costs['unknown_requests']==0
raw['request_faults']=observations
sql_review={}
for path in sorted(fixtures.rglob('requests.sqlite')):
 # Read-only inspection includes any saved WAL; no migration/schema writes.
 db=sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
 try:
  owner=db.execute('SELECT * FROM owner').fetchall();assert len(owner)==1
  marker_path=path.parent/'run_identity.json'
  if marker_path.is_file():
   marker=json.loads(marker_path.read_text());assert owner[0]['run_id']==marker['run_id'] and owner[0]['identity_hash']==marker['identity_hash']
  rows=[dict(r) for r in db.execute('SELECT * FROM attempts ORDER BY rowid')]
  for row in rows:
   if row['response'] is not None:assert hashlib.sha256(row['response'].encode()).hexdigest()==row['response_sha256']
  sql_review[str(path.relative_to(HERE))]={'owner':dict(owner[0]),'attempts':len(rows),
   'states':[r['state'] for r in rows],'response_hashes_verified':sum(r['response'] is not None for r in rows)}
 finally:db.close()
raw['sqlite_content_review']=sql_review
for mode in ('normal','dry_run','inspect_only'):
 folder=fixtures/('pipeline_'+mode);summary=json.loads((folder/'run/summary.json').read_text())
 valid=json.loads((folder/'valid_frame_records.json').read_text())
 assert len(valid)==2 and all(r['vrus_present'] is None and r['num_rag_evidence']==0 and r['rag_mode']=='none' for r in valid)
 assert summary['technical_complete'] is True and summary['evaluation_valid'] is False and summary['claim_supported'] is False
 assert summary['result_readiness']!='PRIMARY_READY'
 assert (folder/'run/frame_metrics.csv').read_text().endswith('corrupt,row\n') # intentional validator rejection fixture
 raw['pipeline_'+mode]={'successful_records':valid,'qualification':{k:summary[k] for k in ('technical_complete','evaluation_valid','claim_supported','result_readiness')},
  'negative_projection':'CSV ends with intentionally injected corrupt row; successful original round-trip is valid_frame_records.json'}
recovery=fixtures/'pipeline_first_response_recovery'
summary=json.loads((recovery/'run/summary.json').read_text());calls=(recovery/'provider_calls.jsonl').read_text().splitlines()
assert len(calls)==2 and summary['request_ledger']['attempts']==2 and summary['request_ledger']['known_tokens']==20
assert summary['request_ledger']['reserved_tokens']==summary['request_ledger']['unknown_requests']==0
raw['first_episode_recovery']={'provider_calls':2,'distinct_frames':2,'known_tokens':20,'reserved_tokens':0,'unknown_requests':0,'completed_resume_added_calls':0}
invalid=fixtures/'pipeline_invalid_response';summary=json.loads((invalid/'run/summary.json').read_text())
assert summary['llm_calls']==0 and summary['fallback_frame_count']==2 and summary['request_ledger']['protocol_failures']==2
assert len((invalid/'run/invalid_responses.jsonl').read_text().splitlines())==2
raw['invalid_response']={'native_successes':0,'fallback_frames':2,'known_tokens_retained':summary['request_ledger']['known_tokens'],
 'state_preserved':'Actual CLI test compares runtime profile bytes before and after; schema failure precedes learner/trigger/save'}
resource=json.loads((fixtures/'serializer_resource_10000/resource_observation.json').read_text())
assert resource['rows']==10000 and resource['rss_bytes']<=1024**3 and resource['output_bytes']<=512*1024**2
raw['resource']=resource
witness=json.loads((HERE/'baseline_witness_v2/result.json').read_text())
assert witness['unknown_vru']['error_class']=='TypeError' and witness['csv']['header_length']==43 and witness['csv']['row_length']==40
assert witness['csv']['misaligned_row']['num_rag_evidence']=='none'
raw['F14_baseline_witness']=witness
save('raw-output-review.json',raw)

commands=[]
for batch in ('red','green1','full1','fault1','full2','integration1','integration2','full3','full4','final','final2'):
 r=json.loads((HERE/batch/'result.json').read_text())
 commands.append({'batch':batch,'command':['/opt/anaconda3/bin/python',*r['command']],
  'cwd':str(ROOT),'environment':{'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':'src'},'exit_code':0 if r['success'] else 1,
  'observed':{k:r[k] for k in ('run','failures','errors','skipped','blocked_socket_attempts','real_network_calls')},
  'result':artifact(batch+'/result.json'),'raw_log':artifact(batch+'/tests.log')})
commands.append({'batch':'baseline_witness_first_attempt','command':['/opt/anaconda3/bin/python',str(HERE/'baseline_witness.py')],
 'exit_code':1,'evidence':artifact('baseline_witness/failed-attempt.json'),'notes':'bootstrap missing static JSON; no business probe ran'})
commands.append({'batch':'baseline_witness_v2','command':witness['command'],'cwd':str(ROOT),'environment':{'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':'src'},
 'exit_code':0,'result':artifact('baseline_witness_v2/result.json'),'raw_log':artifact('baseline_witness_v2/stdout.log')})
save('commands.json',commands)

review={'work_package':'W2','result':'VERIFIED','assessed_at':NOW,
 'reviewed_by':'Codex / single-agent source and raw-evidence review; not an independent human annotation/review',
 'source_review':['Atomic JSON encodes/validates before touching target, unique same-directory pending file, fsync/replace/directory sync; corrupt/unsupported input rejected',
 'RunDirectory owns a run marker/lock; RequestLedger checks run_id and identity_hash and persists owner, attempts, raw response hashes and transitions in SQLite FULL-sync transactions',
 'Jiekou JSON/messages and native Anthropic use one durable dispatch; no hidden SDK retry, automatic fallback or JSON-repair request; response stored before semantic validation',
 'Ollama retrieval calls persist attempts/raw HTTP bodies and keep missing usage reserved; chat/RAG/vector cache reuse has origin references without a new network charge',
 'Checkpoint commits are immutable and hash checked; missing/corrupt pointer reconstructed after identity/lock validation; uncommitted logs archived before projection, damaged final line quarantined, middle corruption refused',
 'Checkpoint/episode telemetry restoration cannot refund the durable ledger. Unresolved attempts remain unknown and block unsafe recovery/redispatch',
 'Reactive core is strict for actual bool/risk enum/finite bounded confidence; optional reason/evidence aliases are explicit legacy compatibility, never invented violation truth',
 'Planning core and numeric/boolean metadata reject invalid types/nonfinite values; fallback is explicit and cannot rejuvenate planning memory',
 'One 47-column named frame_record_v2 schema writes normal/dry_run/inspect, preserving VRU None; validator rejects bad header/count/type; readiness booleans kept separate'],
 'F01':{'result':'VERIFIED','conclusion':'W2修改共享源码前已失效W1当前记录并保存history；378项含所有既有选择、零号分片/适配池/limit/source drift和真实入口回归，重新验收到新源码。'},
 'F15':{'result':'VERIFIED','conclusion':'W1目录唯一性/身份先验与W2账本归属接通；固定同秒/tag的四进程各有唯一run_id、独立响应及2 tokens记录，同run第二写者拒绝，关闭writer不能继续写，matrix外层锁与run锁兼容；正确恢复不混run。'},
 'F06':{'result':'IN_PROGRESS','W2_conclusion':'原截断写反例修复；四个子进程写入断点均为完整旧/新版，失败替换和显式JSON迁移保留原文件。','remaining':'W4状态版本/CAS、反馈消费和画像审计同事务尚未完成，不能最终关闭。'},
 'F07':{'result':'IN_PROGRESS','W2_conclusion':'持久请求生命周期、保守reservation、unknown用量、单次发送、原始响应本地重放、无首episode提交恢复及日志保全均通过；成本不随业务回滚退回。','remaining':'W5/W6实际新方法快慢/检索/执行整合中再次验收；本批不等于F07最终关闭或完整REL-05/REL-07 PASS。'},
 'F09':{'result':'IN_PROGRESS','W2_conclusion':'空/非法JSON与核心语义显式拒绝；真实runner错误路径保留raw/attempt，0原生成功、2明确降级、长期状态字节不变，资格不提升。','remaining':'W5慢层/快层提案与有效快照全链校验、旧辅助混合统计的关联处置仍待完成，不能最终关闭。'},
 'F14':{'result':'IN_PROGRESS','W2_conclusion':'旧43列/40字段错位和VRU None崩溃在隔离基线复现；新47列命名schema三模式round-trip、损坏列拒绝均通过。','remaining':'W3评价时钟/缺失语义及相关汇总整合后才能最终关闭。'},
 'behavior_coverage':{'persistent_request_fault_boundaries':7,'atomic_file_fault_boundaries':4,'real_CLI_modes':['normal','dry_run','inspect_only'],
  'real_CLI_first_response_crash_recovery':True,'concurrent_owned_run_ledgers':4,'serializer_rows':10000,
  'network':'Main Python sockets blocked before discovery; subprocess workers also block sockets and only use deterministic local providers. No OS-wide firewall claim or real-provider billing validation.'},
 'compatibility':['replay version responsivegpt_replay_w2_v32; frozen new method still unimplemented',
  'Old caches/results/evidence remain unchanged; new chat/planning/vector namespaces do not relabel history',
  'No-identity/irreconcilable old runs are preserved and refused, not reset; old valid helper input is preserved, not silently upgraded',
  'Known provider tokens, reserved upper bound and unknown request counts are separate. Reservation is not a bill or proof of the external provider tokenization bound',
  'Standalone chat/embedding instances keep a local diagnostic ledger in system temp unless an explicit ledger is supplied; production builder binds its owned run ledger',
  'New schema applies only to newly versioned outputs; historical unversioned files retain historical handling'],
 'limitations':['local POSIX/SQLite filesystem evidence only; no NAS/distributed/power-loss hardware guarantee',
  '10,000-row resource observation is serializer-only, not full runner/preference state resource acceptance; W5/W7 retain full bounded-resource verification',
  'Atomic legacy JSON is not feedback/profile transactional exactly-once; W4 remains required',
  'No new preference algorithm/env.step/scientific or real model language pilot demonstrated; G2 remains IN_PROGRESS, C1-C5 NOT_EVALUATED'],
 'failed_attempts_preserved':['red:10 tests,19 subtest failures/4 errors','full1:363 tests,2 failures/42 errors','full2:369 tests,2 errors',
  'integration1:fixture import path errors; corrected without changing business assertions','baseline witness bootstrap:missing static package JSON; retry materialized copy verified against W1 static hash'],
 'immutable_inputs':immutable}
save('content-review.json',review)
(HERE/'README.md').write_text('''# W2 存储、请求账本与故障恢复验收

W2已完成。F01因共享源码变更先失效、现已按新版本重验VERIFIED；F15最终VERIFIED。专项当前关闭2/17项，六项架构控制仍未最终验收。G2保持IN_PROGRESS，G3—G8未开始；未增加科学SUPPORTED。

本批新增同目录原子JSON写入及显式迁移、SQLite持久请求账本、不可变checkpoint提交与恢复投影保全、严格响应校验、统一frame_record_v2命名序列化。builder将run_id/identity/锁与账本绑定，CLI结束释放writer；关闭writer不能继续写。快/慢chat及Ollama检索的实际网络边界先写attempt/reservation，响应先存原始内容/hash，再做解析和业务提交。unknown用量保留额度，不猜账单、不自动重发、不自动模型fallback或JSON修复；已有完整响应只做本地重放。缓存复用保留来源，不新增网络成本。

首次episode之前已有完整基线提交。恢复先验证代码/配置/数据等身份与锁，再从有效提交恢复缺失/损坏pointer；不再删除无checkpoint的文件。原始日志在投影前保存只读副本，坏尾行隔离，中间损坏拒绝。业务回滚不能退回已发生请求成本。没有可核验提交或有未解决发送时明确拒绝并保留现场。

最终命令见commands.json的final2：378项离线测试（原353全部保留，W2新增25），0failure/error/skip、0真实网络调用。七个请求断点、四个原子文件断点均实际退出子进程；真实CLI在首次响应落盘后中断，恢复与再次恢复后两个不同帧仍仅两次替身调用、20个已知tokens。空响应真实CLI为0原生成功、2降级，原始响应/成本保留且长期画像字节不变。

固定同秒/tag的四个独立进程各有独立run/账本/响应/成本；同run双writer和已关闭writer写入均拒绝。真实normal/dry_run/inspect使用同一47列schema，VRU unknown保持None；故意损坏列数的投影会被validator拒绝。输出technical_complete、evaluation_valid和claim_supported独立；本批重放/检查不具PRIMARY_READY资格。

10,000行序列化子进程的实际RSS、输出字节及范围见raw-output-review.json/resource和final2/fixtures/serializer_resource_10000/resource_observation.json。此项只验证序列化边界；完整runner/反馈状态资源与压力验收仍在W5/W7，不宣称REL-07已全部通过。

独立内容复核见content-review.json；SQL owner/状态/响应hash、原始断点成本与实际CLI输出复核见raw-output-review.json。源码差异以本轮before为基线，source-delta.patch/source-identity.json记录，不归入原有Git未提交改动。所有红测、兼容调整失败、夹具导入失败及基线脚本启动失败均保留。

基线额外复核：baseline_witness_v2以before源码隔离复现VRU int(None)崩溃与43列表头/40字段（num_rag_evidence被读成none）。仅将旧审计夹具的logger目录取得时机前移以符合W1；公共静态prompt JSON按W1封存hash补入隔离副本，未改旧审计或before快照。首次缺JSON的失败目录保留。

版本/迁移：重放版本responsivegpt_replay_w2_v32，新chat/planning/vector缓存namespace隔离旧结果；不冒充冻结的新偏好方法。旧无身份或无可对账提交的运行须显式迁移，不能隐式接着写。保守reservation与known_tokens/unknown分开；它不是提供商账单或外部tokenizer上界的实证。当前仅本地POSIX/SQLite，不承诺NAS、分布式或硬件断电性能。

F06原子文件部分完成，反馈消费/画像版本同事务和CAS留W4；F07请求/恢复部分完成，留W5/W6全链复核；F09严格响应和错误路径部分完成，留W5有效快照/提案集成；F14序列化部分完成，留W3时钟/缺失/汇总整合。F08仍待W5。下一项W3，不能跳入G3或把本批全绿当G2 PASS。后续共享源码变化必须失效并重验F01/F15当前记录。

49条标准、protocol-freeze、既有G0/G1记录及已封存审计/计划/W0/W1逐项hash不变。未启动真实模型、付费调用、训练、矩阵、NAS写入或历史结果重算。本目录由manifest.json封存，后续新审查使用新目录。
''')

registry_path=ROOT/'docs/plans/20261028_execution/acceptance-registry.json'
r=json.loads(registry_path.read_text());old=json.loads((HERE/'before/docs/plans/20261028_execution/acceptance-registry.json').read_text())
assert r['stages'][:2]==old['stages'][:2] and r['scientific_claims']==old['scientific_claims']
for name in ('acceptance-criteria.csv','protocol-freeze.json'):
 assert sha(ROOT/'docs/plans/20261028_execution'/name)==before['files']['docs/plans/20261028_execution/'+name]
program=r['remediation_programs'][-1];program['finding_statuses']['F01']=program['finding_statuses']['F15']='VERIFIED'
program['verified_finding_count']=2;program['notes']='W0—W2已完成；F01重验和F15最终VERIFIED，其他15项仍必修、六项A未验收。G2 IN_PROGRESS；W3下一项，科学和正式协议状态未变。'
arts=[artifact(n) for n in ('README.md','content-review.json','source-identity.json','source-delta.patch','test-retention.json','commands.json','raw-output-review.json',BATCH+'/result.json',BATCH+'/tests.log','baseline_witness_v2/result.json')]
program['work_packages']['W2'].update(status='VERIFIED',started_at=before['started_at'],completed_at=NOW,artifacts=arts,
 notes='378离线回归及实际子进程故障/真实CLI恢复/并发归属/序列化内容复核；F15最终关闭，其他跨包项保留。')
code_targets={
 'F01':['src/responsivegpt/experiments/selection_manifest.py','src/responsivegpt/experiments/experiment_fingerprint.py','src/responsivegpt/experiments/experiment_matrix.py','src/responsivegpt/experiments/job_spec.py','src/responsivegpt/experiments/validate_runs.py','src/responsivegpt/interface/runner_core.py','src/responsivegpt/interface/run_ablation.py','src/responsivegpt/interface/experiment_builder.py','tests/test_remediation_selection_identity.py','scripts/run_remediation_checks.py','scripts/check_remediation_completion.py'],
 'F15':['src/responsivegpt/application/run_identity.py','src/responsivegpt/application/run_recovery.py','src/responsivegpt/infrastructure/request_ledger.py','src/responsivegpt/infrastructure/atomic_io.py','src/responsivegpt/evaluation/run_logger.py','src/responsivegpt/interface/experiment_builder.py','src/responsivegpt/interface/runner_core.py','src/responsivegpt/interface/run_ablation.py','src/responsivegpt/experiments/run_matrix.py','tests/test_remediation_selection_identity.py','tests/test_remediation_request_recovery.py','tests/remediation_fault_worker.py','scripts/run_remediation_checks.py','scripts/check_remediation_completion.py']}
for issue,paths in code_targets.items():
 assert not any(x.get('issue_id')==issue for x in program['evidence_records'])
 program['evidence_records'].append({'issue_id':issue,'result':'VERIFIED','assessed_at':NOW,'reviewed_by':review['reviewed_by'],
  'notes':review[issue]['conclusion'],'artifacts':arts,
  'commands':[{'command':commands[10]['command'],'environment':commands[10]['environment'],'exit_code':0}],
  'code_sha256':{p:new_code[p] for p in paths}})
for issue in ('F06','F07','F09','F14'):
 program['partial_evidence_records'].append({'issue_id':issue,'work_package':'W2','result':'PARTIAL_VERIFIED','assessed_at':NOW,
  'notes':review[issue]['W2_conclusion'],'remaining':review[issue]['remaining'],'artifacts':arts})
r['updated_date']='2026-11-07';registry_path.write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n')

p=ROOT/'README.md';text=p.read_text()
a=text.index('W1 reliability repairs are complete:');b=text.index('\n\nThe [W1 evidence]',a)
text=text[:a]+'''W1/W2 reliability work is verified. F01 has been revalidated and F15 is
VERIFIED; the remaining 15 findings are OPEN or IN_PROGRESS, and all six
architecture controls remain OPEN. G2 is IN_PROGRESS. Final W2 offline
regression: 378 tests, zero failures/errors/skips.'''+text[b:]
text=text.replace('W2 request\naccounting, storage and recovery is next.','The [W2 evidence](docs/verification/20261107_remediation/W2_v1/README.md) records\ndurable requests, atomic storage, strict responses and fault recovery.\nW3 clocks, missingness and aggregation is next.')
p.write_text(text)
p=ROOT/'src/responsivegpt/experiments/README.md';text=p.read_text().replace('W1 is verified and G2\nis IN_PROGRESS; W2 storage/request/recovery is next.','W1/W2 are verified and G2\nis IN_PROGRESS; W3 clocks/missingness/aggregation is next.').replace('responsivegpt_replay_w1_v31','responsivegpt_replay_w2_v32');p.write_text(text)
p=ROOT/'docs/plans/20261028_execution/README.md';text=p.read_text()
text=text.replace('W0契约和W1已完成；F01已验收，F08/F15仅W1部分通过。当前G2进行中，后续W2。','W0—W2已完成；F01重验、F15最终验收，F06/F07/F08/F09/F14部分完成。当前G2进行中，下一项W3。')
text=text.replace('后续用户已授权并完成W1业务修复；','后续用户已授权并完成W1/W2业务修复；')
text=text.replace('W1已完成353项离线回归与内容复核，F01 VERIFIED；F08/F15等待W5/W2最终关闭。下一项G2/W2存储、请求账本与恢复。','W2已完成378项离线回归、故障注入与内容复核，F01重验、F15最终VERIFIED；其余跨包问题按计划保留。下一项G2/W3时钟、缺失与汇总。')
text+='\n2026-11-07 W2交付：[验收与迁移说明](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/'+REL+'/README.md>)。专项当前关闭2/17项、架构控制0/6；G2仍IN_PROGRESS，W3下一项。\n';p.write_text(text)
p=ROOT/'docs/plans/20261028_execution/execution-log.md'
with p.open('a') as out:
 out.write('\n## 2026-11-07 · W2存储、持久请求账本与故障恢复完成\n\n'
 '- 用户授权继续W1之后的W2，并要求继续未完成验收。开始门禁默认/before G2通过、before G3预期拒绝。W2 VERIFIED；共享代码修改前F01当前记录已失效并存evidence_history，现按新源码重验；F15最终VERIFIED。当前关闭2/17，六项A仍OPEN；G2 IN_PROGRESS，无新阶段PASS或科学SUPPORTED。\n'
 '- 新增atomic_io、request_ledger、run_recovery、decision_result、frame_record_schema。17份既有业务文件修复；原子JSON验证/替换/迁移、单run账本owner与锁、发送前attempt/reservation、响应先落盘、unknown保留、不自动重发/fallback/JSON修复；checkpoint不可变提交、缺失/损坏pointer恢复、原日志归档后投影；严格核心响应与47列统一命名CSV、独立资格标记。\n'
 '- 实际最终命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir '+REL+'/final2；378项（353保留+25新增）0failure/error/skip、0真实网络。七个请求断点/四个原子文件断点实际退出子进程；首次响应落盘后中断的真实CLI恢复及幂等再恢复仅两次不同帧提供商替身调用、known20/reserved0/unknown0；unknown断点保持2570预留额度。\n'
 '- 固定同秒/tag四进程各独立run/ledger/响应/成本；同run双写者及关闭writer拒绝。空响应真实CLI原生成功0、降级2且画像字节不变。normal/dry_run/inspect保留VRU None，坏列validator拒绝。10,000行序列化RSS/文件大小实际记录，范围仅serializer，不替代完整系统资源验收。\n'
 '- 失败保留：首批10例19子测试fail/4error、full1的2fail/42error、full2的2error、integration1夹具路径错误及基线脚本缺静态JSON启动失败；无删除/跳过既有测试。兼容夹具补齐必填核心字段，旧重试/修复/删除期待显式改为新拒绝/保留契约；非有限TTL拒绝不授予新鲜性。基线复核v2用W1 hash验证静态JSON后隔离运行，原VRU异常与43/40列、num_rag_evidence=none均重现。\n'
 '- replay版本responsivegpt_replay_w2_v32，不是新偏好算法实现。F06反馈版本/CAS同事务留W4；F07新链集成留W5/W6；F09全链语义/快照留W5；F14时钟缺失汇总留W3；F08仍待W5。49标准、protocol-freeze、G0/G1、已封存审计/计划/W0/W1逐项hash不变；未调用真实模型、训练、矩阵或NAS写入，旧结果未重算。\n'
 '- 证据：'+REL+'/README.md、content-review.json、commands.json、raw-output-review.json、source-identity.json、test-retention.json及manifest.json。下一项W3；后续共享源码变更需失效并重验F01/F15，不得越级G3。\n')

gates=[]
for script,args,want in [('check_route_acceptance.py',[],0),('check_route_acceptance.py',['--before','G2'],0),('check_route_acceptance.py',['--before','G3'],2),('check_route_acceptance.py',['--require','G2'],2),('check_remediation_completion.py',[],0),('check_remediation_completion.py',['--issues','F01,F15'],0),('check_remediation_completion.py',['--require-all'],2)]:
 cmd=['python3','scripts/'+script,*args];result=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True)
 gates.append({'command':cmd,'exit_code':result.returncode,'expected_exit_code':want,'stdout':result.stdout,'stderr':result.stderr});assert result.returncode==want,gates[-1]
save('gates-after.json',gates)
status=json.loads(gates[0]['stdout']);(ROOT/'docs/plans/20261028_execution/current-status.json').write_text(json.dumps(status,ensure_ascii=False,indent=2)+'\n')
save('registration-verification.json',{'reviewed_at':NOW,'result':'PASS','gates_verified':7,'immutable_inputs':immutable,
 'G0_G1_records_unchanged':True,'criteria_and_protocol_unchanged':True,'verified_findings':2,'verified_architecture_controls':0,
 'stage_status':status['stage_status'],'scientific_claims':status['scientific_claims'],
 'registration_hashes':{str(p.relative_to(ROOT)):sha(p) for p in [registry_path,ROOT/'docs/plans/20261028_execution/README.md',ROOT/'docs/plans/20261028_execution/execution-log.md',ROOT/'docs/plans/20261028_execution/current-status.json',ROOT/'README.md',ROOT/'src/responsivegpt/experiments/README.md']}})
print('W2 reviewed and registered; 378 offline tests; F01 reverified; F15 verified; G2 in progress; next W3')
