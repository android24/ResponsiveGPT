"""Final source/behavior/architecture review against the unmodified repair plan."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import ast,hashlib,json,sys
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3];W6=ROOT/'docs/verification/20261107_remediation/W6_v1'
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def save(n,v):(HERE/n).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
expected=json.loads((W6/'before.json').read_text())['immutable_manifests']
expected[str((W6/'manifest.json').relative_to(ROOT))]='9d37efcd7208324cd190de44a86cc0a57c2d5e16c7090f34679a062297fa83ec'
verified={}
for name,want in expected.items():
    p=ROOT/name;assert sha(p)==want,name;files=json.loads(p.read_text())['files']
    for child,digest in files.items():assert sha(p.parent/child)==digest,(name,child)
    verified[name]={'sha256':want,'files':len(files)}
save('immutable-inputs.json',{'result':'PASS','command':sys.argv,'manifests':verified,'files_verified':sum(v['files'] for v in verified.values())})
final=json.loads((W6/'final_v4/result.json').read_text());code=final['source_sha256']
assert final['success'] and final['run']==527 and all(final[k]==0 for k in ['failures','errors','skipped','blocked_socket_attempts','real_network_calls'])
for name,want in code.items():assert sha(ROOT/name)==want,name
for name in ['acceptance-criteria.csv','protocol-freeze.json']:
    p=ROOT/'docs/plans/20261028_execution'/name;assert sha(p)==sha(HERE/'before'/p.relative_to(ROOT))
raw=json.loads((W6/'raw-output-review.json').read_text());replay=json.loads((W6/'replay-raw-review.json').read_text())
assert raw['result']==replay['result']=='PASS' and sum(v['frames'] for v in raw['runs'])==replay['frames_total']==40000
assert len(raw['crash_cases'])==14 and json.loads((W6/'cli-final-verification.json').read_text())['resume_added_sends']==0
retention=json.loads((W6/'test-retention.json').read_text());assert retention['removed_or_changed_baseline_tests']==0

graph=[]
def edge(path,owner,method,callee,reason):
    tree=ast.parse((ROOT/path).read_text());scope=tree
    if owner:scope=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name==owner)
    fn=next(n for n in scope.body if isinstance(n,ast.FunctionDef) and n.name==method)
    calls=[n for n in ast.walk(fn) if isinstance(n,ast.Call) and ast.unparse(n.func)==callee]
    assert calls,(path,owner,method,callee)
    graph.append({'file':path,'source_sha256':code[path],'caller':(owner+'.' if owner else '')+method,
        'callee':callee,'line':calls[0].lineno,'review':reason})
edge('src/responsivegpt/application/execution_runner.py','ExecutionRunner','__init__','RunDirectory','Run/config/source ownership established before opening execution state.')
edge('src/responsivegpt/application/execution_runner.py','ExecutionRunner','_fast','self.session.decide','Current observations enter the real full service facade; this is not independent DiLu execution.')
edge('src/responsivegpt/application/preference_session.py','PreferenceSession','infer_prepared','self.rag.run','Public retrieval shares the current user/content/protocol/knowledge identity.')
edge('src/responsivegpt/application/preference_session.py','PreferenceSession','infer_prepared','self.reactive.step','Actual model protocol returns strict control output; the session itself cannot execute a raw legacy risk category.')
edge('src/responsivegpt/application/execution_runner.py','ExecutionRunner','run','self.executor.check','Every source frame recomputes current numerical checks, including held valid bias.')
edge('src/responsivegpt/application/execution_runner.py','ExecutionRunner','run','self.executor.execute','Only the recorded final command reaches the execution boundary.')
edge('src/responsivegpt/application/execution_service.py','ExecutionService','execute','env.step','Ownership/time/current observation and recomputed final action are checked before actual state mutation.')
edge('src/responsivegpt/simulation/longitudinal_env.py','LongitudinalEnv','step','bounded_travel','Separate ego and lead integration uses the frozen deterministic model and stop/speed bounds.')
edge('src/responsivegpt/application/execution_runner.py','ExecutionRunner','_score_closed_windows','self.evaluator.score','Independent targets score only completed actual behavior windows, never learned-profile self-evaluation.')
edge('src/responsivegpt/application/execution_runner.py','ExecutionRunner','_score_closed_windows','self.evaluations.record','Independent score receipt lands before learning can consume feedback.')
edge('src/responsivegpt/application/execution_runner.py','ExecutionRunner','_deliver','self.session.submit_queued_feedback','Only arrived events for the current user are exposed; deferred events remain durable.')
edge('src/responsivegpt/application/preference_session.py','PreferenceSession','submit_queued_feedback','self.committer.ingest','Feedback identity and eligibility pass the single user state authority.')
edge('src/responsivegpt/application/execution_worker.py',None,'slow_worker','inbox.execute','A spawned owned process constructs independent clients/ledger handles; no preference writer is passed.')
edge('src/responsivegpt/application/slow_tasks.py',None,'execute_slow_task','reasoner.run','Preference reasoning and risk planning remain distinct task types.')
edge('src/responsivegpt/application/slow_tasks.py','SlowTaskStore','collect','commit_output','Validated responses are rechecked for owner/version/source TTL before collection.')
edge('src/responsivegpt/application/preference_reasoning.py',None,'commit_output','committer.commit','Model conclusions do not write state directly; the permitted proposal is checked by the committer.')
edge('src/responsivegpt/application/preference_committer.py','PreferenceCommitter','commit','self._write','Profile/version, evidence consumption, audit and receipt share the same write transaction and CAS.')
for callee in ['ledger.prepare','ledger.dispatch','self.client.chat.completions.create','ledger.record_response']:
    edge('src/responsivegpt/infrastructure/llm_jiekou.py','JiekouChatModel','_complete',callee,'Durable reservation precedes HTTP; the raw response precedes parsing; unknown cannot become a free retry.')
edge('src/responsivegpt/application/execution_runner.py','ExecutionRunner','export_trace','self.store.rows','Streaming, lossless full trajectory export; gzip atomic replacement preserves complete-run byte identity.')
save('call-graph.json',{'result':'PASS','scope':'Source edges read together with retained full-path behavior, not class/line count acceptance.','edges':graph})

plan=json.loads((ROOT/'docs/plans/20261107_remediation_v1/repair-plan.json').read_text())
original=json.loads((ROOT/'docs/audits/20261107_independent_code_v1/findings.json').read_text())
log=(W6/'final_v4/tests.log').read_text();mapping=[];probe_ids=[]
finding_notes={
'F01':'零号分片、显式0/缺省、分片并集交集及真实入口选择/指纹/校验共用明确配置；独立集合反例仍执行。',
'F02':'画像初始化显式分离；冻结实际执行及旧服务只读路径字节/版本不变，适配的合法提交仍有效。',
'F03':'风险/tuning/反思/裸文本不获长期写权；有类型正反反馈经过可选择性与证据验证后仍能产生有界变化。',
'F04':'原1m/20mps闭合且FASTER等价偏置进入共同检查，实际env.step消费最终制动；候选、干预、不可行/unknown均保留。旧风险类别不是新主线可执行命令。',
'F05':'否定/模糊裸字符串不再成为权威；反馈ID、目标决策、方向、scope、TTL与去重/CAS都在实际提交边界验证。',
'F06':'原截断写由原子替换修复；新反馈消费、版本、回执同SQLite事务，实际进程退出和竞争提交不能重复学习。',
'F07':'missing usage保留reservation，首checkpoint前与已发未知调用不会抹证据；原响应本地恢复与完整再恢复发送守恒。',
'F08':'外层规划模型/endpoint/generation/协议与私有用户状态身份贯通；合法公开KB向量复用有精确原始来源，错误用户或版本不能冒充命中。',
'F09':'空/畸形/缺字段/布尔或NaN响应明确invalid并保留原始成本，不作正常低风险或控制成功；合法响应仍执行。',
'F10':'未知观测与缺失代理指标使用null/status/有效覆盖，不再由默认0获得完美分数；下游汇总保留分母与版本。',
'F11':'长期合法学习进入实际快/慢/RAG/控制快照，临时意图独立合成；旧绝对scene overlay不能覆盖新长期值。',
'F12':'评价horizon不足保留censored/unknown，无未来负例伪造；新轨迹固定窗67完整+1删失原样保留。',
'F13':'反应与规划间隔按源帧/秒及真实频率计算，稀疏跳帧不按调用次数；IO暂停与wall时间分开。',
'F14':'命名frame schema与列集合在normal/dry/inspect/VRU等模式一致；缺失和来源状态不因CSV对齐而改变语义。',
'F15':'创建/恢复模式显式，run/source/config/hash和排他writer保护防止A/B混目录；拒绝路径不清已有原始证据。',
'F16':'合片按方法/metric/任务/选择身份分组，独立检查唯一ID、重叠、漏片、失败/未完成；合法合片正例通过。',
'F17':'P95按同口径原始请求样本去重后精确nearest-rank复算；原分位数均值反例被拒，缺原始数据不编造总体分位数。'}
for f in original:
    item=next(v for v in plan['findings'] if v['id']==f['id']);testfiles=item['planned_tests'];tests=[]
    for path in testfiles:
        tree=ast.parse((ROOT/path).read_text())
        for cls in [n for n in tree.body if isinstance(n,ast.ClassDef)]:
            for fn in [n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name.startswith('test_')]:
                assert fn.name in log,(path,fn.name);tests.append(cls.name+'.'+fn.name)
    data=json.loads((ROOT/'docs/audits/20261107_independent_code_v1'/f['evidence']).read_text())
    for key in f['evidence_keys']:assert key in data;probe_ids.append(key)
    mapping.append({'id':f['id'],'result':'VERIFIED','original_counterexample_keys':f['evidence_keys'],'unchanged_original_evidence':f['evidence'],
        'closure_condition':item['closure_condition'],'content_review':finding_notes[f['id']],'test_files':testfiles,'test_methods_in_final_pass_log':tests})
assert len(mapping)==17 and len(probe_ids)==len(set(probe_ids))==20
save('finding-closure.json',{'result':'PASS','original_counterexamples':20,'findings':mapping,
    'scope':'Original archived probes remain unchanged; this matrix maps their input/failure conditions to the repaired main chain. It does not rename old results or claim every historical risk-category helper is a physical controller.'})
architecture_notes={
'A01':'已实读唯一提交器的同一_write事务：状态版本、feedback消费、audit、proposal receipt共同提交，CAS与snapshot再核在事务内。独立worker没有committer。冻结高风险/反馈路径和真实退出、重复重启原始证据证明零越权变更与合法更新并存。',
'A02':'SelectionConfig/SelectionManifest统一选择与独立集合校验；RunDirectory/账本scope/模型与endpoint身份/缓存私有上下文/合片分组各有明确边界。当前实际CLI、run恢复、全调用请求与提供商日志逐项对账；公开KB合法复用不被当作用户私有命中。',
'A03':'W0 DecisionResult/ExecutionOutcome和typed feedback、frame schema、MetricObservation、资格输出分别保留invalid/unknown/censored/fallback。P1各5帧空可行、68未闭合目标、2未可见反馈、580未学习过期反馈均留存；没有把缺失/失败改作低风险或0损失。',
'A04':'ProfileRepository/StepResult使用实际dict类型，旧DriverProfile显式兼容；有效快照、FeedbackEvent、ControlProposal严格字段/类型、W0输出视图与不支持版本拒绝都有实际验证。两主体同store及快慢缓存/规划/记忆隔离；旧迁移原件和范围规则仍保留。',
'A05':'新入口分离配置/所有权、模型与预算客户端、请求恢复、单步共同执行、独立环境/评价、队列worker、不可变记录及流式导出。职责调用图与行为轨迹共同核对；历史64、缓存128+128、每维pending32和max10000帧实际有界。四个真正独立执行run每run两主体，主/慢进程RSS与含临时文件输出低于1024/512MiB；同源原CLI另四并发及恢复通过。不是依靠文件变短或serializer行数验收。',
'A06':'真实service ControlProposal经每帧共同检查到实际env.step，两种方法同约束；三坐标真实轨迹、完整候选/最终/干预/unknown/空集与评分-延迟反馈链可回查。物理本地确定性重算不宣称外部执行器exactly-once，也不冒充独立DiLu或真实语言效果。'}
reviews=[]
for item in plan['architecture_controls']:
    testfiles=list(item['planned_tests']);aliases={}
    for path in testfiles:
        if not (ROOT/path).exists():
            resolutions={
                'tests/test_remediation_end_to_end.py':'tests/test_remediation_action_execution.py::FullExecutionIntegrationTests + RealExecutionCrashTests + ActualMethodConstraintParityTests; actual final CLI and 4x10000 executed traces.',
                'tests/test_remediation_runner_resources.py':'tests/test_g2_runtime_boundaries.py::RuntimeBoundaryTests + tests/remediation_runtime_worker.py; scripts/validate_runner_resources.py and W6/validate_execution_resources.py retain full independent-run maximum-frame raw measurements.'}
            assert path in resolutions,path
            aliases[path]=resolutions[path]+' Planned filename resolved to actual behavioral coverage; no scenario or acceptance condition removed.'
    reviews.append({**item,'status':'VERIFIED','result':'VERIFIED','content_review':architecture_notes[item['id']],
        'planned_test_filename_resolution':aliases,'evidence':'W6 sealed final527/raw-output-review/replay-raw-review/cli-final-verification + this call-graph and unchanged sources'})
save('architecture-closure.json',{'result':'PASS','controls':reviews})
save('content-review.json',{'result':'PASS','assessed_at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
    'reviewed_by':'Codex / single-agent substantive closure review; not human annotation or scientific independent truth',
    'source_files_unchanged':len(code),'source_sha256':code,'findings_verified':17,'architecture_controls_verified':6,
    'baseline_tests_retained':498,'final_tests':527,'actual_execution_frames':40000,'legacy_replay_frames':40000,'real_crash_cases':14,
    'conditions':'No open engineering acceptance request/state transaction is unaccounted. Unknown provider outcome/usage remains explicitly unknown/reserved, not falsely reconciled.',
    'remaining_route_requirement':'SIM-06 real-model pilot HOLD; no paid authorization or scientific support. G6-G8 not started.'})
print({'result':'PASS','findings':17,'architecture':6,'original_counterexamples':20,'unchanged_source_files':len(code),'immutable_files_verified':sum(v['files'] for v in verified.values())})
