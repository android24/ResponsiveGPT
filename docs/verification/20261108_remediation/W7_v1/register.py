"""Close the original 17 findings/six controls without scientific promotion."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib,json,subprocess
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3];W6=ROOT/'docs/verification/20261107_remediation/W6_v1';REL=str(HERE.relative_to(ROOT))
NOW=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
review=json.loads((HERE/'content-review.json').read_text());assert review['result']=='PASS'
assert review['findings_verified']==17 and review['architecture_controls_verified']==6
for n,want in review['source_sha256'].items():assert sha(ROOT/n)==want,n
rp=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';reg=json.loads(rp.read_text())
before=json.loads((HERE/'before/docs/plans/20261028_execution/acceptance-registry.json').read_text())
assert reg['scientific_claims']==before['scientific_claims']
assert reg['stages']==before['stages'],'No G-stage status or criterion evidence may change during source-unchanged W7'
assert next(s for s in reg['stages'] if s['id']=='G5')['status']=='HOLD'
findings=json.loads((HERE/'finding-closure.json').read_text())['findings'];controls=json.loads((HERE/'architecture-closure.json').read_text())['controls']
commands=[{'command':['python3',REL+'/prepare.py'],'exit_code':0},
    {'command':['python3',REL+'/audit_closure.py'],'exit_code':0},
    {'command':['/opt/anaconda3/bin/python',*json.loads((W6/'final_v4/result.json').read_text())['command']],'exit_code':0,'evidence_reuse':'Exact unchanged source, sealed W6 final test run; no duplicate model or resource run.'}]
save(HERE/'commands.json',commands)
(HERE/'README.md').write_text(f'''# W7 专项工程终验与关闭报告

复核时间：{NOW}。原专项的 **17/17缺陷与6/6架构控制全部 VERIFIED，W0—W7完成**。这里的 W7 是工程工作包，G7正式实验没有启动。

最终源代码身份与封存W6的256文件完全相同。复用同一源码的527项已通过离线回归、14类真实进程退出／恢复、4×10,000实际执行帧、4×10,000原CLI重放帧，以及最终生产CLI的300帧启动和完成后恢复。498项原测试方法/断言不变，新增29项。没有因文件名或阶段收口重复启动相同长运行，更没有付费调用、训练、人工标注或旧矩阵补跑。

逐项读取原20个反例、冻结修复计划、源码职责/类型边界、实际schema、原始请求/响应、SQLite提交/消费/回执与完整轨迹，再登记关闭；checker只验证结构，不能代替本次内容复核。两个原计划测试文件名分别由实际runtime边界测试/资源脚本和完整执行集成/真实崩溃类承担，映射明确保存在architecture-closure.json，验收条件未变。

十份既有封存manifest的44,359个成员逐SHA-256核验不变，包括W6的19,063个成员。原49条、W0数值方法/协议、正式划分和科学C1—C5状态均未修改。W7没有业务源码或指标变更；不将旧轨迹改名为新方法结果。

实际链已分离配置/选择与所有权、当前快照、模型请求/预算/恢复、共同检查、真实env.step、独立评价、慢任务、状态提交和流式导出。主/慢进程各独立客户端和128项缓存，源时钟/TTL与wall时间分开；已知原响应只本地恢复，未知保留reservation并阻断重发，用户反馈消费和版本/回执同事务。

失败与限制继续保留：两个P1 run各5帧 best_effort_infeasible；每run68个反馈目标未闭合、2个事件尚未对当前主体可见，固定评价窗67完整+1删失。P1每run580条 expired_not_learned 没有被改成成功学习。早期内存超限和中间测试失败均在W6封存；工程流程/资源通过不证明所有帧可行、一般安全、真实语言效果或科学收益。

**研究门禁仍为 G0—G4 PASS、G5 HOLD、G6—G8 NOT_STARTED。** SIM-06还缺实际授权范围内的真实小模型pilot，当前没有付费模型调用授权；G6正式预算/样本/阈值尚未冻结。C1—C5仍NOT_EVALUATED。本报告只关闭原审计专项，不能据此越级启动正式实验。

原始证据：[W6封存入口](../../20261107_remediation/W6_v1/README.md)、[完整manifest](../../20261107_remediation/W6_v1/manifest.json)。本次终验：[17项关闭矩阵](finding-closure.json)、[六项架构复核](architecture-closure.json)、[实际职责调用图](call-graph.json)、[内容评审](content-review.json)、[全部历史哈希](immutable-inputs.json)、[门禁结果](gates-after.json)、[封存清单](manifest.json)。
''')
artpaths=[HERE/n for n in ['README.md','finding-closure.json','architecture-closure.json','call-graph.json','content-review.json','immutable-inputs.json','commands.json']]
artpaths += [W6/n for n in ['manifest.json','README.md','raw-output-review.json','replay-raw-review.json','final_v4/result.json','cli-final-verification.json']]
arts=[{'path':str(p.relative_to(ROOT)),'sha256':sha(p)} for p in artpaths]
program=reg['remediation_programs'][-1]
program['evidence_history'].append({'assessed_at':NOW,'reason':'W7全链专项内容终验替换当前关闭记录；业务源码完全未变，W6记录仍为有效历史证据。','evidence_records':program['evidence_records']})
program['evidence_records']=[]
for item in findings+controls:
    issue=item['id'];(program['finding_statuses'] if issue.startswith('F') else program['architecture_statuses'])[issue]='VERIFIED'
    program['evidence_records'].append({'issue_id':issue,'result':'VERIFIED','assessed_at':NOW,'reviewed_by':review['reviewed_by'],
        'notes':item['content_review'],'artifacts':arts,'code_sha256':review['source_sha256'],'commands':commands})
program.update(verified_finding_count=17,verified_architecture_controls=6,status='COMPLETE')
program['work_packages']['W7'].update(status='VERIFIED',completed_at=NOW,artifacts=arts,
    notes='原17项缺陷及六项架构控制全部终验，源码与W6最终验收完全相同；G5因真实模型pilot继续HOLD，工程专项不替代科学实验。')
program['notes']='W0—W7专项工程完成，17/17 F与6/6 A VERIFIED。G0—G4 PASS；G5 HOLD（SIM-06真实模型pilot尚未执行），G6—G8未启动，C1—C5未评价。无付费调用。'
reg['notes']=program['notes'];reg['updated_date']=NOW[:10];save(rp,reg)
p=ROOT/'README.md';s=p.read_text().replace('All 17 findings and two of six architecture controls are VERIFIED.','All 17 findings and all six architecture controls are VERIFIED.')
s=s.replace('The next engineering work is W7, the final architecture and closure audit.','The [W7 closure audit](docs/verification/20261108_remediation/W7_v1/README.md)\ncompletes this remediation program. SIM-06 still requires a real-model pilot\nwithin explicit authorization; G6-G8 remain gated.');p.write_text(s)
p=ROOT/'src/responsivegpt/experiments/README.md';s=p.read_text().replace('G5 is HOLD for the real-model pilot; W7 is the engineering closure audit. G6-G8 are not started.','W7 closed all 17 findings and six architecture controls. G5 is HOLD for the real-model pilot;\nG6-G8 are not started and require their own gates.');p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/README.md';s=p.read_text()
s=s.replace('W0—W6专项完成；17/17缺陷与A01/A06已VERIFIED，A02—A05留W7专项终验。G2/G3/G4返验PASS；G5的SIM-01—05通过，SIM-06因真实小模型pilot未执行而HOLD。','W0—W7专项工程完成，17/17缺陷与6/6架构控制全部VERIFIED。G2/G3/G4返验PASS；G5的SIM-01—05通过，SIM-06因真实小模型pilot未执行而HOLD。专项关闭不是G7正式实验。')
s=s.replace('17/17 F关闭、A01/A06终验。下一项W7专项架构/证据终验，不是G7正式实验。','17/17 F及6/6 A均经W7专项终验关闭。当前审计工程专项完成；研究下一项仍是G5的SIM-06真实模型pilot，不是G7正式实验。')
s+='\n\n'+NOW[:10]+' W7终验：[专项关闭报告](</'+str((HERE/'README.md').relative_to(Path('/')))+'>)。原17/17缺陷与6/6架构控制全部VERIFIED，十份封存证据44359成员不变；源码未改、原49标准/协议/科学状态不变。G5仍HOLD，无真实模型pilot或正式实验启动。\n';p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/execution-log.md'
with p.open('a') as out:
    out.write('\n## '+NOW[:10]+' · W7 专项工程终验\n\n'
        '- 开始前W1—W6均VERIFIED；按原repair-plan的engineering_closure依赖，不将W7误作G7。read-only复核原20反例、17条件与六项架构边界。\n'
        '- 实际命令：python3 '+REL+'/audit_closure.py；当前256源码文件与W6 final_v4字节相同，十份封存manifest共44359文件逐hash不变。原527回归、14真实退出、4×10000实际执行和4×10000原CLI及最终生产CLI启动/恢复证据完整引用，没有重复启动相同资源矩阵。\n'
        '- 源码职责边与实际轨迹/请求对账共同复核；同事务提交/CAS、身份/复用边界、typed ports、三值/缺失语义、两主体隔离、有限资源与检查到执行六项全部通过。原计划两个测试文件名解析到实际runtime边界/资源脚本和完整集成/崩溃类，条件未删；第一次审计脚本的未解析文件名断言日志保留。\n'
        '- 全部17 F和6 A VERIFIED，工作包W0—W7 COMPLETE；正式路线G0—G4 PASS、G5 HOLD、G6—G8 NOT_STARTED，C1—C5仍未评价，原49标准和protocol-freeze不变。真实模型pilot仍缺实际授权与证据，未调用付费API、训练、真人标注、旧矩阵或NAS写入。\n')
gates=[]
for script,args,want in [('check_remediation_completion.py',['--require-all'],0),('check_route_acceptance.py',[],0),('check_route_acceptance.py',['--require','G4'],0),('check_route_acceptance.py',['--before','G5'],0),('check_route_acceptance.py',['--require','G5'],2),('check_route_acceptance.py',['--before','G6'],2)]:
    cmd=['python3','scripts/'+script,*args];r=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True);value=json.loads(r.stdout)
    gates.append({'command':cmd,'exit_code':r.returncode,'expected_exit_code':want,'stdout':r.stdout,'stderr':r.stderr});assert r.returncode==want and not value['errors'],gates[-1]
save(HERE/'gates-after.json',gates)
save(ROOT/'docs/plans/20261028_execution/remediation-current-status.json',json.loads(gates[0]['stdout']))
save(ROOT/'docs/plans/20261028_execution/current-status.json',json.loads(gates[1]['stdout']))
paths=[rp,ROOT/'README.md',ROOT/'src/responsivegpt/experiments/README.md',*[ROOT/'docs/plans/20261028_execution'/n for n in ['README.md','execution-log.md','current-status.json','remediation-current-status.json']]]
save(HERE/'registration-verification.json',{'result':'PASS','assessed_at':NOW,'findings':17,'architecture':6,'engineering_program':'COMPLETE',
    'G_stage_status_unchanged':True,'scientific_claims_unchanged':True,'G5':'HOLD','registration_hashes':{str(p.relative_to(ROOT)):sha(p) for p in paths}})
print({'result':'PASS','engineering':'COMPLETE','findings':17,'architecture':6,'G5':'HOLD','paid_calls':0})
