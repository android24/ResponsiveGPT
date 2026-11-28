from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib,json,shutil,subprocess
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3];REL=str(HERE.relative_to(ROOT));NOW=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
review=json.loads((HERE/'content-review.json').read_text());assert review['result']=='PASS'
raw=json.loads((HERE/'raw-output-review.json').read_text());assert len(raw['typed'])==len(raw['replay'])==4
final=json.loads((HERE/'final/result.json').read_text());assert final['success'] and final['run']==498
code=final['source_sha256']
for p,h in code.items():assert sha(ROOT/p)==h
original=json.loads((HERE/'before/docs/plans/20261028_execution/acceptance-registry.json').read_text())
registry_path=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';registry=json.loads(registry_path.read_text())
for stage in ('G0','G1'):
 assert next(s for s in registry['stages'] if s['id']==stage)==next(s for s in original['stages'] if s['id']==stage)
assert registry['scientific_claims']==original['scientific_claims']
# Preserve mutable contracts' earlier bytes in the before snapshot and record
# the current extension rather than editing any sealed W4 evidence.
p=ROOT/'docs/plans/20261028_execution/preference-contract.md';s=p.read_text();s=s.replace('它提供状态和事务能力，不表示 G4 的 LLM 偏好提案器、局部控制对比计算或 G5 执行闭环已经完成。','G3 状态能力仍按本契约执行。G4/W5 已补充 LLM 偏好提案、原观测局部控制对比及私有记忆整合，详见 [整合契约](integration-contract.md)；G5 执行闭环仍未验收。W4 原契约字节保存在 W5/before 快照中。');p.write_text(s)
p=ROOT/'README.md';s=p.read_text();start=s.index('As of 2026-11-07');end=s.index('The [W0 contract',start)
s=s[:start]+'''As of 2026-11-07, G0-G4 are PASS. G5-G8 have not been accepted.
The typed state machine, numerical risk checks, evidence-bound slow preference
proposals, shared snapshots and private feedback memory are integrated.
Fifteen of 17 findings and one of six architecture controls are VERIFIED.
C1-C5 remain NOT_EVALUATED; the execution loop and formal protocol are pending.

The [W5 evidence](docs/verification/20261107_remediation/W5_v1/README.md)
records 498 passing offline regressions, real process-death recovery and
four-process maximum-frame runner and typed-integration stress checks.
The [integration contract](docs/plans/20261028_execution/integration-contract.md)
describes the actual entry, source-time validity and compatibility boundaries.
The next work is W6/G5 execution integration and recovery (F04/F07).

'''+s[end:]
s=s.replace('--before G4','--before G5').replace('The next work is G4/W5. Check its G3 prerequisite before implementation.','The next work is W6/G5. Check its G4 prerequisite before implementation.')
s=s.replace('Required preference state and feedback lifecycle\nchanges, a full ResponsiveGPT execution loop, and new-route experiments remain\nto be implemented and accepted in dependency order.','Typed preference state, feedback and slow inference are integrated; a full\nResponsiveGPT execution loop and new-route experiments remain to be implemented\nand accepted in dependency order.')
p.write_text(s)
p=ROOT/'src/responsivegpt/experiments/README.md';s=p.read_text().replace('G0-G3 are PASS. W4 state/feedback engineering and shared G2 reliability are verified;\nG4/W5 risk/slow-proposal/memory integration is next. G4-G8 are not accepted.','G0-G4 are PASS. W5 numerical risk, slow proposals, memory and shared G2/G3 engineering are verified;\nW6/G5 execution integration and recovery are next. G5-G8 are not accepted.').replace('--before G4','--before G5');p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/README.md';s=p.read_text().replace('W0—W4专项完成；10/17缺陷VERIFIED，六项架构控制未验收。G2返验与G3七条内容验收PASS，下一项G4/W5；跨包F03/F05/F11等不提前关闭。','W0—W5专项完成；15/17缺陷与A01已VERIFIED，其余五项架构控制未终验。G2/G3返验与G4六条内容验收PASS，下一项W6/G5；F04/F07保留未关闭。').replace('当前G0—G3已通过；G4—G8未验收。','当前G0—G4已通过；G5—G8未验收。')
start=s.index('G0—G3 PASS；G4—G8 NOT_STARTED。');end=s.index('\n检查命令',start)
s=s[:start]+'''G0—G4 PASS；G5—G8 NOT_STARTED。W5接通固定数值风险与原观测三维局部对比、慢层证据/范围/冲突提案与唯一提交器、快层规划提示和私有反馈记忆。498离线回归及两组最大帧数压力通过；共享G2/G3已返验。15/17缺陷与A01关闭，F04/F07和其余五项架构控制继续。下一项W6/G5，进入前检查G4。完整env.step与执行器恢复/并发资源协调未完成；正式协议/样本/模型预算未冻结，C1—C5未评价，不存在可直接执行的正式run manifest。
'''+s[end:]
s+='\n2026-11-07 W5交付：['+REL+'/README.md](<'+str(HERE/'README.md')+'>)。G4六条及G2/G3返验PASS；F03/F05/F08/F09/F11和A01终验；剩余F04/F07留W6，不提前验收G5。\n';p.write_text(s)
# Save a self-contained immutable copy of current mutable integration documents.
for name in ('preference-contract.md','integration-contract.md','reasoning-schema.json'):
 dest=HERE/'contracts'/name;dest.parent.mkdir(exist_ok=True);shutil.copyfile(ROOT/'docs/plans/20261028_execution'/name,dest)
artnames=['README.md','content-review.json','raw-output-review.json','G4-criterion-review.json','G2-revalidation.json','G3-revalidation.json',
 'test-retention.json','commands.json','source-identity.json','source-delta.patch','G2-dependency-scope.json','immutable-inputs.json',
 'relocation-verification.json','schema-validation-final.json','baseline-witness-before.json','baseline-witness-after.json','late-boundary-before.json','late-boundary-after.json',
 'final/result.json','final/tests.log','replay_resources/result.json','replay_resources/validation-manifest.json','state_resources/result.json','state_resources/source-identity.json',
 'contracts/preference-contract.md','contracts/integration-contract.md','contracts/reasoning-schema.json']
arts=[{'path':str((HERE/n).relative_to(ROOT)),'sha256':sha(HERE/n)} for n in artnames]
commands=[{'command':['/opt/anaconda3/bin/python',*final['command']],'exit_code':0},
 {'command':['/opt/anaconda3/bin/python','scripts/validate_runner_resources.py','--output-dir','/private/tmp/responsivegpt_w5_replay_resources_v1_20261107'],'exit_code':0},
 {'command':['/opt/anaconda3/bin/python',REL+'/validate_state_resources_final.py','--output-dir','/private/tmp/responsivegpt_w5_state_resources_v2_20261107'],'exit_code':0},
 {'command':['/opt/anaconda3/bin/python',REL+'/review_raw.py'],'exit_code':0}]
scope=json.loads((HERE/'G2-dependency-scope.json').read_text())
for sid,filename in [('G2','G2-revalidation.json'),('G3','G3-revalidation.json'),('G4','G4-criterion-review.json')]:
 stage=next(s for s in registry['stages'] if s['id']==sid);assert not stage['evidence_records']
 criteria=json.loads((HERE/filename).read_text())['criteria'];assert set(criteria)==set(stage['criteria'])
 stage['evidence_records']=[{'criterion_id':key,'result':'PASS','assessed_at':NOW,'reviewed_by':review['reviewed_by'],'notes':v['notes'],
    'artifacts':arts,'code_sha256':scope['static_transitive_imports_including_function_local_imports'] if sid=='G2' else code,'commands':commands} for key,v in criteria.items()]
 stage['status']='PASS'
program=registry['remediation_programs'][-1]
program.setdefault('evidence_history',[]).append({'reason':'W5 shared code invalidation and full revalidation; earlier current records retain historical identities only. Mutable contract bytes map to W5/before.','invalidated_at':NOW,'evidence_records':program['evidence_records']})
program['evidence_records']=[]
verified=[f'F{i:02d}' for i in range(1,18) if i not in (4,7)]
for issue in verified+['A01']:
 if issue.startswith('F'):program['finding_statuses'][issue]='VERIFIED'
 else:program['architecture_statuses'][issue]='VERIFIED'
 program['evidence_records'].append({'issue_id':issue,'result':'VERIFIED','assessed_at':NOW,'reviewed_by':review['reviewed_by'],
  'notes':('W5实际风险/快慢任务、原观测对比、提案验证/唯一提交、记忆隔离与过期/异常入口终验；原before反例与合法反馈正例及最大范围原始证据均复核。' if issue in ('F03','F05','F08','F09','F11','A01') else 'W5共享源码变更后按最终498回归、完整G2原始资源/恢复及最终W5四并发入口压力重新验收；不沿用已失效代码身份。'),
  'artifacts':arts,'commands':commands,'code_sha256':code})
program['finding_statuses']['F04']='OPEN';program['finding_statuses']['F07']='IN_PROGRESS'
for issue in ('A02','A03','A04','A05'):program['architecture_statuses'][issue]='IN_PROGRESS'
program['architecture_statuses']['A06']='OPEN';program['verified_finding_count']=15;program['verified_architecture_controls']=1
for issue in ('A02','A03','A04','A05'):
 program['partial_evidence_records'].append({'issue_id':issue,'work_package':'W5','result':'PARTIAL_VERIFIED','assessed_at':NOW,
 'notes':'G4 typed输入/输出、缓存协议/记忆/规划、未知/错误语义及资源边界在实际调用链通过。','remaining':'按既定W6执行器与env.step接线、并发资源协调/恢复及W7全链终验后关闭；不把candidate_only工程证据外推为实际执行。','artifacts':arts})
program['work_packages']['W5'].update(status='VERIFIED',completed_at=NOW,artifacts=arts,
 notes='原G4六项PASS，G2/G3返验PASS；498回归、500独立数值参考、实际慢任务进程终止与两组最大范围压力。15/17与A01已终验，下一项W6/G5，科学状态不变。')
program['notes']='G0—G4 PASS；15/17缺陷与1/6架构控制VERIFIED；F04/F07与五项A仍未终验，下一项W6/G5。工程与科学分开，正式协议未冻结，无付费调用。'
registry['notes']=program['notes'];registry['updated_date']=NOW[:10];save(registry_path,registry)
p=ROOT/'docs/plans/20261028_execution/execution-log.md'
with p.open('a') as f:
 f.write('\n## '+NOW[:10]+' · W5/G4 风险、慢提案与反馈记忆整合\n\n'
 '- 用户授权继续；开始时 --before G4 通过并保存原源码/协议/registry。共享变更前将G2/G3当前证据移入历史，未改变原49条标准或越级启动实验。\n'
 '- 接通冻结纵向风险、连续可行区间/停止积分/实际jerk、原决策三维对比；版本化推理schema与证据/约束/scope/冲突验证；direct/generic/structured同输入/接口；有界提案经唯一SQLite提交器，旧risk/tuning/字符串助手不再有写权。私有反馈记忆只读独立于公共KB。\n'
 '- 慢队列分离enqueue/worker/collect，单用户一个pending，源时钟两秒TTL与当前有效状态复核；真实独立慢模型进程阻塞时快层仍完成。三个实际退出断点、原子回执恢复与超时unknown保留证明不重复学习/重发；窄窗完整执行器对账仍留W6/F07。\n'
 '- 最终命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir '+REL+'/final；498通过=462原方法/断言不变+1错误关键词断言明确迁移+35新增，0failure/error/skip/socket。500预定种子独立数值参考；四类提案/伪造中间结论/跨用户/TTL/上下文/成本留痕均验证。\n'
 '- 完整资源命令：scripts/validate_runner_resources.py --output-dir /private/tmp/responsivegpt_w5_replay_resources_v1_20261107；四并发各10000源帧/34片段、真实CLI/CSV/快慢/RAG/账本/日志/绘图，响应落盘退出/恢复及完成后恢复0新增发送。晚期W5-only改动不在该runner的119可执行依赖中，逐hash相同；原240文件源码和原run身份保留，未用新全源码恢复。\n'
 '- 最终新入口资源命令：'+REL+'/validate_state_resources_final.py --output-dir /private/tmp/responsivegpt_w5_state_resources_v2_20261107；四个独立store，每store两主体、10000源帧/2000快层/900风险规划/200偏好提案、850提示采用；cache≤256/history≤64/pending≤32，RSS与原始输出均在1024/512MiB界内。typed压力是单执行器顺序调用，不声称生产并发资源已验收。\n'
 '- regression01/02/04/06等失败原样保留。中期压力后复核发现caller协议被覆盖、历史planning fallback吞掉unknown超时、拒用规划出处错误；保存before/after见证，修正三处仅W5文件并重跑最终测试及typed压力，中期原字节压缩封存。\n'
 '- 原始命令、来源身份、响应/请求/hash、SQL状态/消费、四类结果及两压力完整源帧已实读，见 '+REL+'/raw-output-review.json。八个旧manifest共18591文件逐hash不变；原W0参数/protocol/49标准与科学C1—C5均不变。\n'
 '- G4原六项与G2/G3返验PASS，新增F03/F05/F08/F09/F11与A01终验，累计15/17和1/6；F04/F07与五项架构控制继续W6/W7。G5—G8未验收，无env.step/付费API/训练/人工标注/旧矩阵/NAS写入，也无科学收益主张。证据：'+REL+'/README.md 与 manifest.json。\n')
# Check the concrete reviewable registration, including expected remaining gates.
gates=[]
for script,args,want in [('check_route_acceptance.py',[],0),('check_route_acceptance.py',['--require','G2'],0),('check_route_acceptance.py',['--require','G3'],0),('check_route_acceptance.py',['--require','G4'],0),('check_route_acceptance.py',['--before','G5'],0),('check_route_acceptance.py',['--before','G6'],2),('check_remediation_completion.py',[],0),('check_remediation_completion.py',['--issues',','.join(verified+['A01'])],0),('check_remediation_completion.py',['--require-all'],2)]:
 cmd=['python3','scripts/'+script,*args];r=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True);body=json.loads(r.stdout)
 gates.append({'command':cmd,'exit_code':r.returncode,'expected_exit_code':want,'stdout':r.stdout,'stderr':r.stderr})
 assert r.returncode==want and not body['errors'],gates[-1]
save(HERE/'gates-after.json',gates)
status=json.loads(gates[0]['stdout']);save(ROOT/'docs/plans/20261028_execution/current-status.json',status)
save(HERE/'registration-verification.json',{'result':'PASS','assessed_at':NOW,'gates_verified':len(gates),'stage_status':status['stage_status'],
 'scientific_claims':status['scientific_claims'],'G0_G1_unchanged':True,'criteria_protocol_unchanged':True,'verified_findings':15,'verified_architecture_controls':1,
 'mutable_history_mapping':{'docs/plans/20261028_execution/preference-contract.md':str((HERE/'before/docs/plans/20261028_execution/preference-contract.md').relative_to(ROOT))},
 'registration_hashes':{str(p.relative_to(ROOT)):sha(p) for p in [registry_path,ROOT/'README.md',ROOT/'src/responsivegpt/experiments/README.md',*[ROOT/'docs/plans/20261028_execution'/n for n in ('README.md','execution-log.md','current-status.json','preference-contract.md','integration-contract.md','reasoning-schema.json')]]}})
print('G4 PASS; G2/G3 revalidated; 498 offline tests; 15/17 findings + A01; next W6/G5')
