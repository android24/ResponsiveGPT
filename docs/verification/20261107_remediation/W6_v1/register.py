"""Register the reviewed W6 engineering result, preserving G5 pilot HOLD."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib,json,shutil,subprocess
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3];REL=str(HERE.relative_to(ROOT))
NOW=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
review=json.loads((HERE/'content-review.json').read_text());assert review['result']=='PASS'
final=json.loads((HERE/'final_v4/result.json').read_text());assert final['success'] and final['run']==527
code=final['source_sha256']
for n,want in code.items():assert sha(ROOT/n)==want,n
rp=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';registry=json.loads(rp.read_text())
original=json.loads((HERE/'before/docs/plans/20261028_execution/acceptance-registry.json').read_text())
for sid in ('G0','G1'):assert next(s for s in registry['stages'] if s['id']==sid)==next(s for s in original['stages'] if s['id']==sid)
assert registry['scientific_claims']==original['scientific_claims']
for name in ['acceptance-criteria.csv','protocol-freeze.json']:
    assert sha(ROOT/'docs/plans/20261028_execution'/name)==sha(HERE/'before/docs/plans/20261028_execution'/name)
(HERE/'contracts').mkdir(exist_ok=True)
for name in ['simulator-contract.md','integration-contract.md','preference-contract.md','reasoning-schema.json']:
    shutil.copyfile(ROOT/'docs/plans/20261028_execution'/name,HERE/'contracts'/name)
commands=[{'command':['/opt/anaconda3/bin/python',*final['command']],'exit_code':0},
    {'command':['/opt/anaconda3/bin/python',REL+'/validate_execution_resources.py','--output-dir','/private/tmp/responsivegpt_w6_execution_resources_v3_20261108','--tests-result',REL+'/final_v4/result.json'],'exit_code':0},
    {'command':['/opt/anaconda3/bin/python','scripts/validate_runner_resources.py','--output-dir','/private/tmp/responsivegpt_w6_replay_resources_v1_20261108'],'exit_code':0},
    {'command':['/opt/anaconda3/bin/python',REL+'/review_raw.py','final_v4'],'exit_code':0},
    {'command':['/opt/anaconda3/bin/python',REL+'/review_replay_raw.py'],'exit_code':0},
    {'command':['python3',REL+'/verify_history.py'],'exit_code':0}]
commands.extend({'command':v['command'],'exit_code':v['exit_code']} for v in json.loads((HERE/'cli-final-verification.json').read_text())['runs'])
save(HERE/'commands.json',commands)
names=['README.md','content-review.json','raw-output-review.json','replay-raw-review.json','test-retention.json','changed-files.json','source-delta.patch',
    'G2-revalidation.json','G3-revalidation.json','G4-revalidation.json','G5-criterion-review.json','implementation-status-w6.json',
    'commands.json','source-identity-v4.json','immutable-inputs.json','relocation-verification.json','final_v4/result.json','final_v4/tests.log','cli-final-verification.json',
    'execution_resources/result.json','execution_resources/manifest.json','replay_resources/result.json','replay_resources/validation-manifest.json',
    'contracts/simulator-contract.md','contracts/integration-contract.md','contracts/preference-contract.md','contracts/reasoning-schema.json']
arts=[{'path':str((HERE/n).relative_to(ROOT)),'sha256':sha(HERE/n)} for n in names]
for sid,name in [('G2','G2-revalidation.json'),('G3','G3-revalidation.json'),('G4','G4-revalidation.json'),('G5','G5-criterion-review.json')]:
    stage=next(s for s in registry['stages'] if s['id']==sid);report=json.loads((HERE/name).read_text())
    assert set(report['criteria'])==set(stage['criteria']) and not stage['evidence_records']
    stage['evidence_records']=[{'criterion_id':k,'result':v['result'],'assessed_at':NOW,'reviewed_by':review['reviewed_by'],
        'notes':v['notes'],'artifacts':arts,'code_sha256':code,'commands':commands} for k,v in report['criteria'].items()]
    stage['status']=report['result']
program=registry['remediation_programs'][-1];assert not program['evidence_records']
verified=[f'F{i:02}' for i in range(1,18)]+['A01','A06']
for issue in verified:
    (program['finding_statuses'] if issue.startswith('F') else program['architecture_statuses'])[issue]='VERIFIED'
    program['evidence_records'].append({'issue_id':issue,'result':'VERIFIED','assessed_at':NOW,'reviewed_by':review['reviewed_by'],
        'notes':('W6实际共同检查到env.step、物理后果/反馈因果、无首检查点与14类真实终止恢复、跨进程预算/cache及原始账本对账均实质复核；原冲突输入、unknown/空集合与正常选择均保留。' if issue in ('F04','F07','A06') else
                 'W6共享源码变更后以最终527回归、同版本新执行链与原CLI各四并发10000帧、原始schema/状态/身份/费用/时钟证据重新复核；未沿用旧代码身份或放宽原标准。'),
        'artifacts':arts,'commands':commands,'code_sha256':code})
for issue in ['A02','A03','A04','A05']:
    program['architecture_statuses'][issue]='IN_PROGRESS'
    program['partial_evidence_records'].append({'issue_id':issue,'work_package':'W6','result':'PARTIAL_VERIFIED','assessed_at':NOW,
        'notes':'最终实际执行、两进程预算/缓存、类型/主体/三值语义与身份已具备行为证据。','remaining':'W7按原六项架构条件作全链专项终验并封存；不等于G7正式实验。','artifacts':arts})
program['verified_finding_count']=17;program['verified_architecture_controls']=2
program['work_packages']['W6'].update(status='VERIFIED',completed_at=NOW,artifacts=arts,notes='17/17 F已关闭，A01/A06已终验；G2-G4返验PASS，G5因SIM-06真实模型pilot仍HOLD。下一项W7专项工程终验。')
program['notes']='G0—G4 PASS；G5 HOLD（真实小模型pilot未执行）；17/17缺陷及2/6架构控制VERIFIED，A02—A05继续W7专项终验。无付费调用或科学收益主张。'
registry['notes']=program['notes'];registry['updated_date']=NOW[:10];save(rp,registry)
# Update mutable entry points after concrete reviewable evidence exists.
p=ROOT/'README.md';s=p.read_text();start=s.index('As of 2026-11-07');end=s.index('The [W0 contract',start)
s=s[:start]+'''As of 2026-11-08, G0-G4 are PASS and G5 is HOLD pending the real-model pilot.
The full ResponsiveGPT service now feeds a common execution checker and a real
longitudinal environment, followed by independent controlled feedback.
All 17 findings and two of six architecture controls are VERIFIED.
C1-C5 remain NOT_EVALUATED; G6-G8 have not started.

The [W6 evidence](docs/verification/20261107_remediation/W6_v1/README.md)
contains 527 passing offline regressions, 14 actual process-death scenarios,
four maximum-frame executed runs and four complete CLI replay revalidations.
The [execution contract](docs/plans/20261028_execution/simulator-contract.md)
records source-time IO barriers, immutable logs, independent scoring and recovery.
The next engineering work is W7, the final architecture and closure audit.

'''+s[end:]
s=s.replace('The next work is W6/G5. Check its G4 prerequisite before implementation.','G5 remains HOLD for SIM-06; W7 is an engineering closure audit, not G7 formal experimentation.')
s=s.replace('Typed preference state, feedback and slow inference are integrated; a full\nResponsiveGPT execution loop and new-route experiments remain to be implemented\nand accepted in dependency order.','Typed preference state, feedback, slow inference and real local execution are integrated.\n+Real-model validation and new-route experiments still require their stage gates.').replace('\n+Real-model','\nReal-model')
p.write_text(s)
p=ROOT/'src/responsivegpt/experiments/README.md';s=p.read_text();s=s.replace('G0-G4 are PASS. W5 numerical risk, slow proposals, memory and shared G2/G3 engineering are verified;\nW6/G5 execution integration and recovery are next. G5-G8 are not accepted.','G0-G4 are PASS. W6 real longitudinal execution, independent feedback and recovery are verified.\nG5 is HOLD for the real-model pilot; W7 is the engineering closure audit. G6-G8 are not started.');p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/README.md';s=p.read_text()
s=s.replace('W0—W5专项完成；15/17缺陷与A01已VERIFIED，其余五项架构控制未终验。G2/G3返验与G4六条内容验收PASS，下一项W6/G5；F04/F07保留未关闭。','W0—W6专项完成；17/17缺陷与A01/A06已VERIFIED，A02—A05留W7专项终验。G2/G3/G4返验PASS；G5的SIM-01—05通过，SIM-06因真实小模型pilot未执行而HOLD。')
s=s.replace('当前G0—G4已通过；G5—G8未验收。','当前G0—G4已通过；G5 HOLD，G6—G8未启动。')
a=s.index('G0—G4 PASS；G5—G8 NOT_STARTED。');b=s.index('\n\n检查命令：',a)
s=s[:a]+'G0—G4 PASS；G5 HOLD，G6—G8 NOT_STARTED。W6已贯通真实env.step、共同执行检查、独立P1/P2反馈、跨进程有限预算与无重复恢复。527离线回归、新实际执行链与原CLI各四并发10000帧通过；17/17 F关闭、A01/A06终验。下一项W7专项架构/证据终验，不是G7正式实验。SIM-06尚缺真实小模型pilot，无实际付费调用授权，不能以替身结果越级进入G6；C1—C5仍未评价。'+s[b:]
s+='\n\n'+NOW[:10]+' W6交付：[完整执行与恢复证据](</'+str((HERE/'README.md').relative_to(Path('/')))+'>)。17/17缺陷及A01/A06终验；G5仍因SIM-06保持HOLD，下一项W7专项工程收口。\n'
p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/execution-log.md'
with p.open('a') as out:
    out.write('\n## '+NOW[:10]+' · W6 完整纵向执行、反馈与恢复\n\n'
        '- 进入前 --before G5 通过；共享代码变更使G2/G3/G4证据失效并移入历史，当前最终源码重新验收。原49条、W0参数、protocol-freeze与G0/G1未变。\n'
        '- 实际service的ControlProposal经共同检查后由真实env.step执行；原生物理与W0 ExecutionOutcome、当前源钟和执行边界实测wall钟均保存。P1/P2独立隐藏目标先持久评分再延迟反馈，单writer提交，未闭合/未可见/删失状态不删除。\n'
        '- 两进程各独立SDK/SQLite连接与128缓存，BEGIN IMMEDIATE共享全run预算。14个真实终止断点、未知不重试、prepared单次发送与已知响应本地重放；完成再恢复0新增调用。\n'
        '- 最终实际命令见 '+REL+'/commands.json：527回归=498原测试不变+29新增；新执行与原CLI各4×10000源帧。完整原始SQL、gzip轨迹、请求/响应、费用和资源监测实读，不以绿色测试或结构checker替代内容评审。\n'
        '- 首次P1资源超1GiB失败原样保留；修复RAG全历史原始请求扫描与累计来源、流式usage标量读取，执行日志/轨迹无损压缩。v2通过后补齐ExecutionOutcome和gzip原子导出，最终版本再次完整重跑，并检查临时文件输出占用。恢复字段顺序/预算异常吞掉、兼容Mock来源及新增wall时间比较的中间失败日志均保留。\n'
        '- 最终40,000实际源帧：每run2000决策、1932闭合行为窗、68未闭合目标；固定窗67 observed+1 censored。原CLI另40,000源帧为工程重放，不混为实际执行效果。九个封存manifest共25296文件逐hash不变。\n'
        '- 17/17 F和A01/A06 VERIFIED；G2/G3/G4返验PASS。G5 SIM-01—05 PASS、SIM-06 HOLD（未做真实模型pilot）；无付费API/训练/人工标注/旧矩阵/NAS写入或科学收益主张。下一项W7专项架构终验，不能当作G7正式实验。\n')
gates=[]
for script,args,want in [('check_route_acceptance.py',[],0),('check_route_acceptance.py',['--require','G2'],0),('check_route_acceptance.py',['--require','G3'],0),('check_route_acceptance.py',['--require','G4'],0),('check_route_acceptance.py',['--before','G5'],0),('check_route_acceptance.py',['--require','G5'],2),('check_route_acceptance.py',['--before','G6'],2),('check_remediation_completion.py',['--issues',','.join(verified)],0),('check_remediation_completion.py',['--require-all'],2)]:
    command=['python3','scripts/'+script,*args];r=subprocess.run(command,cwd=ROOT,text=True,capture_output=True);value=json.loads(r.stdout)
    gates.append({'command':command,'exit_code':r.returncode,'expected_exit_code':want,'stdout':r.stdout,'stderr':r.stderr});assert r.returncode==want and not value['errors'],gates[-1]
save(HERE/'gates-after.json',gates);status=json.loads(gates[0]['stdout']);save(ROOT/'docs/plans/20261028_execution/current-status.json',status)
paths=[rp,ROOT/'README.md',ROOT/'src/responsivegpt/experiments/README.md',*[ROOT/'docs/plans/20261028_execution'/n for n in ['README.md','execution-log.md','current-status.json','integration-contract.md','simulator-contract.md']]]
save(HERE/'registration-verification.json',{'result':'PASS','assessed_at':NOW,'stage_status':status['stage_status'],'scientific_claims':status['scientific_claims'],
    'G0_G1_unchanged':True,'criteria_protocol_unchanged':True,'verified_findings':17,'verified_architecture_controls':2,
    'registration_hashes':{str(p.relative_to(ROOT)):sha(p) for p in paths}})
print({'result':'PASS','W6':'VERIFIED','findings':17,'architecture':2,'G5':'HOLD','next':'W7'})
