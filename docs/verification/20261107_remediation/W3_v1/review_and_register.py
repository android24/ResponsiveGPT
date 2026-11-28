"""Review actual W3 evidence and register only the completed finding scope."""
import ast
from dataclasses import asdict
from datetime import datetime
import difflib
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
from zoneinfo import ZoneInfo

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[3]
REL=str(HERE.relative_to(ROOT))
NOW=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
BATCH='final2'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(n,x):(HERE/n).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def artifact(n):return {'path':str((HERE/n).relative_to(ROOT)),'sha256':sha(HERE/n)}
if (HERE/'content-review.json').exists() or (HERE/'manifest.json').exists():raise RuntimeError('New evidence version required')
before=json.loads((HERE/'before.json').read_text())
final=json.loads((HERE/BATCH/'result.json').read_text())
assert final['run']==405 and final['success']
assert all(final[k]==0 for k in ('failures','errors','skipped','blocked_socket_attempts','real_network_calls'))
new_code=final['source_sha256']
for name,want in new_code.items():assert sha(ROOT/name)==want,('final source changed',name)
immutable={}
for name,want in before['immutable_manifests'].items():
 p=ROOT/name;assert sha(p)==want
 manifest=json.loads(p.read_text())
 for child,digest in manifest['files'].items():assert sha(p.parent/child)==digest,(name,child)
 immutable[name]={'sha256':want,'files_verified':len(manifest['files'])}
for name,want in before['files'].items():assert sha(HERE/'before'/name)==want,name
old_code={p:h for p,h in before['files'].items() if p.endswith('.py') and p.startswith(('src/','tests/','scripts/'))}
modified=sorted(p for p,h in old_code.items() if sha(ROOT/p)!=h)
added=sorted(set(new_code)-set(old_code));patch=[]
for p in [*modified,*added]:
 old=(HERE/'before'/p).read_text() if p in old_code else ''
 patch.extend(difflib.unified_diff(old.splitlines(True),(ROOT/p).read_text().splitlines(True),fromfile='W3-before/'+p,tofile='W3-after/'+p))
(HERE/'source-delta.patch').write_text(''.join(patch))
save('source-identity.json',{'base':'W3 before snapshot; preexisting Git worktree edits retained, not attributed to W3','modified':modified,'added':added,'deleted':[],
 'before_sha256':old_code,'after_sha256':new_code,'business_modified':sum(p.startswith('src/') for p in modified),'business_added':sum(p.startswith('src/') for p in added)})
def tests(text):
 tree=ast.parse(text)
 return {f'{c.name}.{m.name}' for c in tree.body if isinstance(c,ast.ClassDef) for m in c.body if isinstance(m,ast.FunctionDef) and m.name.startswith('test_')}
retention={}
for p in old_code:
 if not p.startswith('tests/'):continue
 old,new=tests((HERE/'before'/p).read_text()),tests((ROOT/p).read_text());assert old<=new,(p,old-new)
 retention[p]={'before_tests':len(old),'after_tests':len(new),'removed':[]}
assert sum(v['before_tests'] for v in retention.values())==378
new_tests=sum(len(tests((ROOT/p).read_text())) for p in added if p.startswith('tests/'))
assert new_tests==27
save('test-retention.json',{'baseline_tests':378,'new_W3_tests':27,'total':405,'files':retention,
 'fixture_migrations':['Original planning confusion test retains its expected scores but now supplies 12 source frames so both strict 10-frame future windows are actually complete.',
 'Original no-response test supplies explicit source frames; its unobserved reaction success changes from fabricated 0 to None with censored status.',
 'No existing tests removed or skipped; all other existing test files retained unchanged except the shared CLI fixture gaining an optional all-missing case.']})

fixtures=HERE/BATCH/'fixtures';raw={}
witness=json.loads((HERE/'baseline_witness/result.json').read_text())
assert witness['F10']['episode']['physical_risk_exposure']==0 and witness['F10']['alignment']['alignment_accuracy']==1
assert witness['F12']['planning_confusion']['fp']==1 and witness['F13']['reaction_delay_frames']==1
assert witness['F16']['same_group'] and witness['F17']['reported_merged_p95_ms']==50.5
for name,want in witness['source_sha256'].items():assert sha(HERE/'before'/name)==want
raw['baseline_counterexamples']={k:witness[k] for k in ('F10','F12','F13','F16','F17')}
missing=fixtures/'missing_metric_cli'
summary=json.loads((missing/'run/summary.json').read_text())
assert summary['global_safety']['avg_physical_risk_exposure'] is None and summary['global_alignment']['avg_alignment_accuracy'] is None
obs=summary['global_safety']['metric_observations']['avg_physical_risk_exposure']
assert obs['value'] is None and obs['valid_count']==0 and obs['total_count']==2
rejection=json.loads((missing/'tamper_rejection.json').read_text());assert not rejection['execution_valid']
raw['missing_metric_cli']={'risk_exposure':None,'alignment':None,'observation':obs,'qualification':{k:summary[k] for k in ('technical_complete','evaluation_valid','claim_supported','result_readiness')},'forged_zero_rejected':rejection['execution_failure_reasons']}
rollup=json.loads((fixtures/'shard_pooling/rollup.json').read_text())
assert rollup['aggregation_status']=='complete' and rollup['reactive_latency_ms_p95']==100 and rollup['sample_coverage']==1
latency=json.loads(rollup['request_latency_json'])['reactive'];assert latency['valid_count']==latency['total_count']==200
raw['raw_shard_pooling']={'selected_samples':rollup['selected_sample_count'],'expected_samples':rollup['expected_sample_count'],'quantile':latency,'evaluation_valid':rollup['evaluation_valid'],'claim_supported':rollup['claim_supported']}
from responsivegpt.experiments.selection_manifest import validate_selection_manifest
pool_root=fixtures/'shard_pooling';relocation={};union=set()
for row in json.loads((pool_root/'rows.json').read_text()):
 original=Path(row['run_dir']);retained=pool_root/original.name
 config=json.loads((retained/'config.json').read_text())
 selection=json.loads((retained/'selection_manifest.json').read_text())
 source=pool_root/Path(config['summary_csv']).name
 assert sha(source)==config['aggregation_identity']['source_sha256']
 validate_selection_manifest(selection,source_sha256=sha(source))
 assert not union.intersection(selection['selected_ids'])
 union.update(selection['selected_ids'])
 relocation[str(original)]=str(retained.relative_to(HERE))
 relocation[config['summary_csv']]=str(source.relative_to(HERE))
assert union==set(range(4))
raw['retained_shard_paths']={'relocation_map':relocation,'scope':'Raw configs preserve their actual temporary execution paths. These byte-identical retained source/selection files were independently checked at relocated paths without changing their identities.','selected_union':sorted(union)}
sql_review={};samples=[]
for path in sorted(fixtures.rglob('requests.sqlite')):
 db=sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
 try:
  owners=db.execute('SELECT * FROM owner').fetchall();assert len(owners)==1
  rows=[dict(r) for r in db.execute('SELECT * FROM attempts ORDER BY rowid')]
  for row in rows:
   if row['response'] is not None:assert hashlib.sha256(row['response'].encode()).hexdigest()==row['response_sha256']
  sql_review[str(path.relative_to(HERE))]={'owner':dict(owners[0]),'attempts':len(rows),'states':[r['state'] for r in rows],
   'measured_latency_count':sum(r.get('latency_status')=='observed' for r in rows),'response_hashes_verified':sum(r['response'] is not None for r in rows)}
  if 'shard_pooling' in path.parts:samples.extend(r['latency_ms'] for r in rows if r.get('latency_status')=='observed')
 finally:db.close()
assert len(samples)==200 and sorted(samples)[189]==100
raw['sqlite_content_review']=sql_review
raw['independent_sorted_p95_ms']=sorted(samples)[189]
for mode in ('normal','dry_run','inspect_only'):
 folder=fixtures/('pipeline_'+mode);records=json.loads((folder/'valid_frame_records.json').read_text())
 assert len(records)==2 and all(r['vrus_present'] is None and r['num_rag_evidence']==0 for r in records)
 assert all(r['frame_schema_version']=='frame_record_v3_clock_missingness' and r['decision_step']==i for i,r in enumerate(records))
 raw['pipeline_'+mode]={'successful_records':records,'note':'Deliberately corrupt final CSV retained; original successful round-trip preserved in valid_frame_records.json; validator rejects corruption.'}
# Store actual clock/window values as well as unit-test assertions.
from tests.test_remediation_evaluation_clock import metric
from responsivegpt.evaluation.safety_metrics import compute_behavior_safety_metrics
from responsivegpt.evaluation.planning_quality import compute_planning_quality
from responsivegpt.evaluation.evaluation_clock import future_window
behavior=compute_behavior_safety_metrics([metric(100,True,25),metric(150,False,25)],[{'is_potential_violation':False},{'is_potential_violation':True}],{1:['trigger']})
assert (behavior.reaction_delay_steps,behavior.reaction_delay_frames,behavior.reaction_delay_s)==(1,50,2)
truncated=compute_planning_quality([{'frame_pos':0,'planning':{'risk_forecast':{'risk_level':'high'}}}],[metric(0),metric(1)],[{},{}],horizon=10)
assert truncated['censored_count']==1 and sum(truncated['planning_confusion'].values())==0
raw['clock_and_window']={'reaction':asdict(behavior),'truncated':truncated,'future_unknown_rate':future_window([metric(0),metric(1)],0,time_horizon_s=2)}
save('raw-output-review.json',raw)
commands=[]
for p in sorted(HERE.glob('*/result.json')):
 result=json.loads(p.read_text())
 if 'run' not in result:continue
 commands.append({'batch':p.parent.name,'command':['/opt/anaconda3/bin/python',*result['command']],'cwd':str(ROOT),
  'environment':{'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':'src'},'exit_code':0 if result['success'] else 1,
  'observed':{k:result[k] for k in ('run','failures','errors','skipped','blocked_socket_attempts','real_network_calls')},'result':artifact(str(p.relative_to(HERE))),'raw_log':artifact(str((p.parent/'tests.log').relative_to(HERE)))})
commands.append({'batch':'baseline_witness','command':witness['command'],'exit_code':0,'environment':{'PYTHONDONTWRITEBYTECODE':'1'},'result':artifact('baseline_witness/result.json')})
commands.append({'batch':'invalid_argument_attempt','command':['scripts/run_remediation_checks.py','--issues','F10','F12','F13','F14','F16','F17','--block-network','--output-dir',REL+'/integration3'],'exit_code':2,'note':'Argparse rejects space-separated issues; no business checks ran. Corrected comma-separated command retained in integration3.'})
save('commands.json',commands)

gate_review={
 'stage':'G2','result':'IN_PROGRESS','stage_pass':False,'standards_changed':False,
 'reviewed_by':'Codex; single-agent code/content review, no human annotation or independent reviewer claim',
 'REL-01':{'result':'PARTIAL','verified':'Model/endpoint/generation and outer planning scope probes, profile/KB RAG identity and legal hits pass.',
  'remaining':'Actual runner outer planning cache_context has a profile/run namespace, but its model internal cache_scope is not yet propagated from that context. Private snapshot ownership and post-update actual-chain reuse still require G2 closure; F08 final integration remains W5.'},
 'REL-02':{'result':'PARTIAL','verified':'Source frames/time vs decision steps, strict future windows, missing/invalid/censored states, current-only input probes and planning expiry regressions pass.',
  'remaining':'A shared boundary for simulated feedback arrival and temporary intent TTL has not been integrated/tested against the selected task clock. Must close this G2 requirement before accepting G3; state learning itself remains W4.'},
 'REL-05':{'result':'VERIFIED_CURRENT_ENTRY','verified':'W2 fault injection and current 405 tests revalidate actual chat/messages/embedding request boundaries, durable attempt/raw responses, unknown reservation, no redispatch and CLI recovery.',
  'remaining':'Evidence is local deterministic provider substitution, not real provider billing or a new preference system end-to-end claim. Retest changed call sites in W5/W6; F07 stays IN_PROGRESS.'},
 'REL-06':{'result':'VERIFIED_CURRENT_ENTRY','verified':'Current normal/dry/inspect and invalid/missing replay outputs independently preserve technical_complete, evaluation_valid=false, claim_supported=false and never PRIMARY_READY; no old profile qualification promotes them.',
  'remaining':'New hidden-target simulator evaluation positive eligibility remains future integration, not demonstrated by historical replay.'},
 'REL-07':{'result':'NOT_MET','verified':'Single writer, four independent owned run ledgers, complete response recovery, and 10000-row serializer boundary pass.',
  'remaining':'Full runner at frozen 10000 source frames / 2 identities / 4 independent concurrent runs has no resource acceptance evidence. Must verify 64-frame history, 256 cache entries, RSS<=1024 MiB and output<=512 MiB per run before G2 PASS; serializer stress cannot substitute.'},
 'next_authorized_work':'G2 closure: propagate planning/private cache scope, share and verify feedback/intent task clock boundaries, then full bounded runner resource/recovery validation. No W4/G3 acceptance or formal experiment until all original five requirements pass.'}
save('G2-criterion-review.json',gate_review)
conclusions={
 'F01':'W3共享选择/指纹/runner修改前已失效旧当前证据；405项完整重验零号/空分片、顺序、limit、源数据漂移和实际入口，合法空槽仍可合并。',
 'F10':'全缺失unsafe/risk/alignment/utility均不可评价；有效分母与coverage独立。实际CLI→CSV/JSON→加权观察/表格保留None和版本，伪补零被拒；新分析目录不覆盖旧表。',
 'F12':'严格(t,t+H]；秒窗要求可靠时间/采样率，旧horizon明确源帧。完整负例、部分阳性、尾部/缺帧censored、unknown/invalid分别保留且不计伪混淆。',
 'F13':'100→150输出1决策步/50源帧/已知25Hz为2秒；不同采样保持物理时延，未知fps秒None，观察窗/trigger同钟；各级新字段/单位/metric版本保留。',
 'F14':'继W2修复原VRU None和错列后，统一59列v3结构加入时钟/缺失/元数据，三模式round-trip与坏列拒绝及实际全缺失CLI通过。',
 'F15':'W3共享身份/账本修改后，四进程独立run和owner、同run双writer拒绝、关闭writer拒绝、首次响应恢复全部按新源码重验。',
 'F16':'语义身份包含method/source/config/protocol/metric/model/profile/KB/seed；合法模/范围/空分片可合并，选择源/hash/实际run资格与样本集合独立检查，重复/重叠/异方法或缺身份拒绝、漏片incomplete。',
 'F17':'SQLite唯一attempt原始时长含已测失败请求重算nearest-rank，200样本独立排序P95=100ms；不等片/空/极值/去重冲突/unknown/censored覆盖通过，仅P95时not_computable且不伪造总体值。'}
review={'work_package':'W3','result':'VERIFIED','assessed_at':NOW,'reviewed_by':gate_review['reviewed_by'],'conclusions':conclusions,
 'source_review':['Versioned MetricObservation enforces finite values/status/counts/coverage, nullable safety flags and raw risk vs violation separation; partial observed means do not imply total safety.',
 'EvaluationClock refuses missing/duplicate/nonmonotonic/inconsistent declared source clocks; source fps is explicit CLI/source metadata, never guessed from dataset name.',
 'Planning uses declared time horizon and conservative complete-negative coverage, excludes current frame and never maps unknown predictions to false.',
 'Weighted metrics keep missing/censored observation rows and invalid all-missing estimates; legacy versions stay explicit and table cells separate metric/method versions.',
 'Current analysis entrypoints create exclusive new local directories; source results/old tables are read-only. Provenance hashes current sources, source runs and outputs.',
 'Aggregation verifies structural eligibility and immutable selection source/sample sets, counts unique slots rather than rows, uses valid-denominator observations and raw request latency.',
 'Latency observation state is independent of billing usage: local elapsed can be measured when provider usage is unknown; unavailable duration never becomes a measured zero.',
 'Current replay identity is responsivegpt_replay_w3_v33; frozen new preference algorithm/controller remain unimplemented.'],
 'tests':{'retained':378,'added':27,'total':405,'failures':0,'errors':0,'skipped':0,'real_network_calls':0},
 'limitations':['G2 has three substantive gaps; the five original criteria were reviewed without relaxing them or promoting G3.',
 'Resource evidence still serializer-only and ledger concurrency, not complete selected-task runner stress; all six architecture controls remain OPEN.',
 'Synthetic structural shard fixtures and local providers validate engineering semantics; they are not driving outcomes, real user feedback or scientific support.',
 'Strict negative time coverage currently requires known sampling rate and all expected samples/end boundary; missing rate conservatively gives unknown.',
 'Only new analysis outputs use metrics v2; historical sources untouched, no NAS operation or old matrix rerun. Missing raw latencies cannot reconstruct a pooled P95.',
 'The original legacy classification and diagnostic UPRI remain diagnostics; no hidden target/env.step evidence or formal protocol/budget was created.'],
 'immutable_inputs':immutable,'G2_review':artifact('G2-criterion-review.json')}
save('content-review.json',review)
(HERE/'README.md').write_text('''# W3 时钟、缺失与汇总验收

W3专项修复完成。F10/F12/F13/F14/F16/F17最终VERIFIED，F01/F15因共享源码先失效、现按新版本重验。当前关闭8/17项、六项架构控制0/6；G0/G1 PASS，G2 IN_PROGRESS，G3—G8 NOT_STARTED，科学C1—C5 NOT_EVALUATED。

405项离线回归全部通过（原378项保留，新增27），0失败/错误/跳过，0真实网络调用。最终命令和失败迭代见commands.json；所有红测及启动/夹具错误保留。代码身份和差异以本轮before快照为基线，见source-identity.json和source-delta.patch，不归入原有Git未提交修改。

指标版本responsivegpt_metrics_v2_clock_missingness、frame_record_v3_clock_missingness（59列），重放方法版本responsivegpt_replay_w3_v33。MetricObservation保留value/status、有效/总数、coverage、单位与时钟。全缺失风险暴露、alignment和utility为None；增加缺失不改善已观测均值。真实CLI全缺失输入、CSV/JSON及加权观察/表格round-trip通过；伪补0风险被validator拒绝。旧数据明确legacy，不覆盖或改名。

规划采用严格(t,t+H]，当前帧不入未来标签；可靠时间和采样率齐全才可判完整负例，尾部/缺帧为censored，观测/预测unknown不折负例。已观测阳性可在不完整窗成立。源帧100→150为50源帧、1决策步；25Hz时2秒，不同采样物理时延不变，无可靠fps秒为None。观察窗/触发延迟使用同一源时钟；新汇总/表格分别保留源帧、步和秒。

分片身份含方法、源码、语义配置、协议、metric、model/generation、profile/KB和种子。独立核验SelectionManifest及实际源文件/hash、执行集合、唯一槽位和资格。合法模分片、声明范围分片及空槽可合并；异方法/模式/learner/seed/protocol/model、重复/重叠、失败/pilot/dry/inspect或缺身份拒绝，漏片incomplete而非凑行数。原始SQLite owner/attempt和分片输出见final2/fixtures/shard_pooling。

总体P95从唯一attempt原始已测终态时长nearest-rank重算，成功/失败均包含，unknown/censored另报覆盖；100个1ms+100个100ms的P95为100ms，独立排序核验一致。不等片、空、极值、重复与冲突均检查；仅片级P95没有原始样本时not_computable，不能用50.5ms均值替代。baseline_witness基于只读before源码重现原五类反例（含旧50.5ms），没有重跑历史矩阵。

aggregate_runs、aggregate_shards和weighted_estimator默认输出到本地analysis_outputs下的新目录；显式--output_dir也必须新建。输入结果和旧派生表不被覆盖。权重/报表版本和来源哈希保留；不具资格的重放/检查不变成PRIMARY_READY或科学SUPPORTED。

G2五条逐项内容复核见G2-criterion-review.json。REL-01实际链内部规划cache_scope传递与私有状态隔离、REL-02反馈到达/临时意图TTL与任务源时钟的共同边界、REL-07完整runner的10000源帧/2身份/4并发资源与恢复证据尚未齐备。已有serializer 10000行和四run账本不能代替完整runner。下一项先完成G2收口，不能越级验收W4/G3。REL-05/REL-06只确认当前入口局部证据，F07和F09等跨包项仍保持进行中。

原49标准、protocol-freeze、G0/G1记录与既有审计/计划/W0/W1/W2封存内容逐项hash不变。未执行真实/付费模型、训练、全量矩阵、真人标注、NAS写入或历史结果重算。原始内容复核见raw-output-review.json，封存见manifest.json；后续共享源码变化须失效相关证据并在新目录重验。
''')

registry_path=ROOT/'docs/plans/20261028_execution/acceptance-registry.json'
r=json.loads(registry_path.read_text());old=json.loads((HERE/'before/docs/plans/20261028_execution/acceptance-registry.json').read_text())
assert r['stages']==old['stages'] and r['scientific_claims']==old['scientific_claims']
for name in ('acceptance-criteria.csv','protocol-freeze.json'):assert sha(ROOT/'docs/plans/20261028_execution'/name)==before['files']['docs/plans/20261028_execution/'+name]
program=r['remediation_programs'][-1]
arts=[artifact(n) for n in ('README.md','content-review.json','raw-output-review.json','G2-criterion-review.json','commands.json','source-identity.json','source-delta.patch','test-retention.json',BATCH+'/result.json',BATCH+'/tests.log','baseline_witness/result.json')]
plan=json.loads((ROOT/'docs/plans/20261107_remediation_v1/repair-plan.json').read_text())
definitions={d['id']:d for d in plan['findings']}
common=['src/responsivegpt/evaluation/metric_observation.py','src/responsivegpt/evaluation/evaluation_clock.py','src/responsivegpt/evaluation/frame_record_schema.py','src/responsivegpt/experiments/aggregation_identity.py','src/responsivegpt/experiments/analysis_destination.py','tests/remediation_pipeline_fixture.py','tests/remediation_shard_fixture.py','scripts/run_remediation_checks.py','scripts/check_remediation_completion.py']
for issue,note in conclusions.items():
 paths=set(common+definitions[issue]['existing_code_targets']+definitions[issue]['proposed_new_modules']+definitions[issue]['planned_tests'])
 paths={p for p in paths if p in new_code}
 if issue in ('F01','F15'):paths.update(p for p in ('src/responsivegpt/interface/experiment_builder.py','src/responsivegpt/infrastructure/request_ledger.py','src/responsivegpt/application/run_recovery.py','tests/test_remediation_request_recovery.py') if p in new_code)
 assert not any(x['issue_id']==issue for x in program['evidence_records'])
 program['finding_statuses'][issue]='VERIFIED'
 program['evidence_records'].append({'issue_id':issue,'result':'VERIFIED','assessed_at':NOW,'reviewed_by':review['reviewed_by'],'notes':note,'artifacts':arts,
  'commands':[{'command':['/opt/anaconda3/bin/python',*final['command']],'environment':{'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':'src'},'exit_code':0}],
  'code_sha256':{p:new_code[p] for p in sorted(paths)}})
program['verified_finding_count']=8
program['work_packages']['W3'].update(status='VERIFIED',started_at=before['started_at'],completed_at=NOW,artifacts=arts,
 notes='405项离线测试；W3六项缺陷关闭、F01/F15重验。G2五条已实质复核但三处未满足，先G2收口，不越级W4/G3。')
program['notes']='W0—W3专项完成；F01/F10/F12/F13/F14/F15/F16/F17 VERIFIED，9项F及6项A仍待修复；G2 IN_PROGRESS。下一项G2缓存/反馈意图时钟/完整runner资源收口，无正式实验或科学状态变化。'
r['updated_date']='2026-11-07';registry_path.write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n')

p=ROOT/'README.md';s=p.read_text();a=s.index('is not frozen. C1-C5');b=s.index('\nThe [W0 contract',a)
s=s[:a]+'''is not frozen. C1-C5 remain NOT_EVALUATED. W1-W3 reliability work is verified.
F01/F10/F12/F13/F14/F15/F16/F17 are VERIFIED (8/17); the remaining nine
findings and all six architecture controls remain unfinished. G2 is
IN_PROGRESS. Final W3 offline regression: 405 tests, zero failures/errors/skips.

The [W3 evidence](docs/verification/20261107_remediation/W3_v1/README.md) records
versioned missingness, evaluation clocks, frame serialization, semantic shard
identity and exact pooled request quantiles. The next work is G2 closure:
actual-chain cache scope, feedback/intent clock boundaries and full bounded
runner resource/recovery validation. W4/G3 remains gated.
'''+s[b:]
s=s.replace('The next stage is G2, beginning with remediation W1: selection, call/cache\nidentity, and unique run creation. W0 has not implemented the frozen method.','The next work remains G2 closure after W3; see its five-criterion review.\nW0 has not implemented the frozen preference method.')
p.write_text(s)
p=ROOT/'src/responsivegpt/experiments/README.md';s=p.read_text().replace('W1/W2 are verified and G2\nis IN_PROGRESS; W3 clocks/missingness/aggregation is next.','W1-W3 are verified and G2\nis IN_PROGRESS; actual-chain cache/clock/resource closure is next.').replace('responsivegpt_replay_w2_v32','responsivegpt_replay_w3_v33')
s+='''
## Versioned Local Analysis

New metrics use responsivegpt_metrics_v2_clock_missingness and preserve missing,
invalid and censored observations with valid/total counts and explicit units.
Historical metrics stay legacy; replay diagnostics cannot establish new-method
or scientific eligibility. Source frame rate is explicit metadata or
--source_frame_rate_hz; no dataset-name rate is assumed.

aggregate_runs, aggregate_shards and weighted_estimator create a fresh local
analysis_outputs/*_metrics_v2_<id> directory by default. --output_dir must also
name a new directory. The input directory and historical derived tables remain
read-only. For shard aggregation, use the directory containing a newly produced
aggregate_summary.csv; raw run paths remain in that table. Missing required
identity or raw request latency is reported, never guessed from shard P95s.
''';p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/README.md';s=p.read_text().replace('W0—W2已完成；F01重验、F15最终验收，F06/F07/F08/F09/F14部分完成。当前G2进行中，下一项W3。','W0—W3专项完成；8/17缺陷VERIFIED，六项架构控制未验收。G2五条已复核但仍缺实际缓存作用域、反馈/意图时钟边界和完整runner资源证据，下一项先G2收口。')
s=s.replace('完成W1/W2业务修复','完成W1—W3业务修复')
s=s.replace('W2已完成378项离线回归、故障注入与内容复核，F01重验、F15最终VERIFIED；其余跨包问题按计划保留。下一项G2/W3时钟、缺失与汇总。','W3完成405项离线回归、原反例/实际日志/汇总内容复核，F01/F15重验，F10/F12/F13/F14/F16/F17最终VERIFIED，共8/17项。G2五条复核仍有未满足项，下一项G2缓存、反馈/意图时钟与完整runner资源收口；不得越级W4/G3。')
s+='\n2026-11-07 W3交付：[验收与五项门禁复核](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/'+REL+'/README.md>)。原标准/协议/科学状态未变；G2仍进行中，下一步先补齐G2而非启动W4。\n';p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/execution-log.md'
with p.open('a') as out:
 out.write('\n## 2026-11-07 · W3时钟、缺失与汇总完成，G2保留未完成项\n\n'
 '- 用户授权继续W2之后的下一项；已按G2依赖检查实施W3。原F01/F15当前证据先失效并存history，现按responsivegpt_replay_w3_v33重验；F10/F12/F13/F14/F16/F17最终VERIFIED，共8/17项，六项A仍OPEN。\n'
 '- 实际最终命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir '+REL+'/final2。405项（378保留+27新增），0failure/error/skip、0真实网络调用。两项旧夹具按严格窗口/删失契约迁移，未删测试；红测、回归失败、夹具启动错误和命令参数错误全部记录。\n'
 '- 新metric_observation/evaluation_clock/request_latency/aggregation_identity/analysis_destination；59列frame v3、当前metric v2。全缺失不为0风险/1一致率，三值与分母跨实际CLI/CSV/JSON/weighted/table保留，伪补0拒绝；严格未来窗/覆盖与源帧/步/秒分别输出。合法分片经实际源/hash/SelectionManifest/资格独立核验，异身份/重复/重叠拒绝、漏片不完整；唯一attempt原始SQL时长重算P95，200样本P95=100ms，缺原始数据不可计算。分析默认新本地目录，旧表不覆盖。\n'
 '- before源码隔离复现F10零风险/完美一致率、F12截断FP、F13列表差1、F16异方法同组及F17均值50.5；新原始内容/SQL owner/响应hash/时钟/输出复核保存。49标准、protocol-freeze、G0/G1记录、旧审计/计划/W0/W1/W2封存逐项hash保持。\n'
 '- G2按原五条复核，见'+REL+'/G2-criterion-review.json。REL-01实际内部cache_scope/私有状态传递、REL-02反馈到达与意图TTL任务钟共同边界、REL-07完整10000源帧/2身份/4并发runner资源验收尚缺；现有10000行serializer和账本并发不能替代。G2 IN_PROGRESS，下一项先补齐这三处并重验五条；不越级验收W4/G3。REL-05/REL-06确认当前入口范围证据，F07/F09跨包仍未最终关闭。\n'
 '- 未实现新偏好方法/仿真env.step，未执行真实或付费模型、训练、全量矩阵、真人标注、NAS写入或历史结果重算；科学C1—C5未评价，正式协议/预算未冻结。证据入口：'+REL+'/README.md、content-review.json、raw-output-review.json、commands.json、source-identity.json、test-retention.json及manifest.json。\n')

gates=[]
for script,args,want in [('check_route_acceptance.py',[],0),('check_route_acceptance.py',['--before','G2'],0),('check_route_acceptance.py',['--before','G3'],2),('check_route_acceptance.py',['--require','G2'],2),('check_remediation_completion.py',[],0),('check_remediation_completion.py',['--issues',','.join(sorted(conclusions))],0),('check_remediation_completion.py',['--require-all'],2)]:
 cmd=['python3','scripts/'+script,*args];result=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True)
 gates.append({'command':cmd,'exit_code':result.returncode,'expected_exit_code':want,'stdout':result.stdout,'stderr':result.stderr});assert result.returncode==want,gates[-1]
save('gates-after.json',gates)
status=json.loads(gates[0]['stdout']);(ROOT/'docs/plans/20261028_execution/current-status.json').write_text(json.dumps(status,ensure_ascii=False,indent=2)+'\n')
save('registration-verification.json',{'reviewed_at':NOW,'result':'PASS','gates_verified':7,'immutable_inputs':immutable,
 'G0_G1_records_unchanged':True,'criteria_and_protocol_unchanged':True,'verified_findings':8,'verified_architecture_controls':0,
 'stage_status':status['stage_status'],'scientific_claims':status['scientific_claims'],
 'registration_hashes':{str(p.relative_to(ROOT)):sha(p) for p in [registry_path,ROOT/'docs/plans/20261028_execution/README.md',ROOT/'docs/plans/20261028_execution/execution-log.md',ROOT/'docs/plans/20261028_execution/current-status.json',ROOT/'README.md',ROOT/'src/responsivegpt/experiments/README.md']}})
print('W3 reviewed: 405 offline tests, 8/17 findings verified; G2 remains IN_PROGRESS, next G2 closure')
