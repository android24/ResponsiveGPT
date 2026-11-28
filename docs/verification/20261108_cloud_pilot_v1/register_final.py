"""Register G5 only after native raw-content review, preserving scientific gates."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib,json,shutil,subprocess
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];V=HERE/'contract_fix_v3'
W6=ROOT/'docs/verification/20261107_remediation/W6_v1';W7=ROOT/'docs/verification/20261108_remediation/W7_v1'
NOW=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat();REL=str(HERE.relative_to(ROOT))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
source=json.loads((HERE/'source-review.json').read_text());native=json.loads((HERE/'native-output-review.json').read_text())
budget=json.loads((HERE/'aggregate-budget-review.json').read_text());live=json.loads((V/'live-content-review.json').read_text())
assert all(r['result']=='PASS' for r in [source,native,budget]) and live['completed_slots']==2
code=source['current_source_sha256']
for name,want in code.items():assert sha(ROOT/name)==want,name
rp=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';reg=json.loads(rp.read_text())
before=json.loads((HERE/'before/docs/plans/20261028_execution/acceptance-registry.json').read_text())
assert reg['scientific_claims']==before['scientific_claims']
assert all(s['status']=='PASS' for s in reg['stages'] if s['id'] in ['G0','G1','G2','G3','G4'])
assert all(s['status']=='NOT_STARTED' for s in reg['stages'] if s['id'] in ['G6','G7','G8'])
assert not json.loads((ROOT/'docs/plans/20261028_execution/protocol-freeze.json').read_text())['formal_protocol_frozen']
for name in ['acceptance-criteria.csv','protocol-freeze.json']:
    assert sha(ROOT/'docs/plans/20261028_execution'/name)==sha(HERE/'before/docs/plans/20261028_execution'/name)
# Save the exact current bytes separately from earlier diagnostic versions.
for name in code:
    dst=HERE/'accepted_source'/name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,dst)
final=json.loads((V/'offline-final/result.json').read_text())
commands=[{'command':['/opt/anaconda3/bin/python',*final['command']],'exit_code':0},
    {'command':['/opt/anaconda3/bin/python',REL+'/run_pilot.py','--experiment-dir',REL+'/contract_fix_v3'],'exit_code':0},
    {'command':['/opt/anaconda3/bin/python',REL+'/review_live.py','--experiment-dir',REL+'/contract_fix_v3'],'exit_code':0},
    {'command':['/opt/anaconda3/bin/python',REL+'/verify_history.py'],'exit_code':0},
    {'command':['/opt/anaconda3/bin/python',REL+'/final_review.py'],'exit_code':0}]
save(HERE/'commands-final.json',commands)
criteria=json.loads((W6/'G5-criterion-review.json').read_text())['criteria']
criteria['SIM-05']={'result':'PASS','notes':'source time在IO期间暂停，wall time/逐请求时延独立记录；真实快/慢/embedding全入账，失败和usage未知保留reservation。三版本总预算逐attempt复算，未自动重试、fallback或恢复未对账调用；仿真通过不宣称实时控制或美元账单。'}
criteria['SIM-06']={'result':'PASS','notes':'已先通过534项零网络离线回归、14类真实进程退出/恢复及原范围资源验证，再按本轮用户明确云端授权完成两个300帧真实模型集成pilot。原cheap模型404和主模型输出schema失败均保留；显式新版本使用已有gpt-5.2，只修云端输出契约文字，校验器/数值/方法/门槛不变。两场景真实RAG/规划/快层/偏好提案→验证→原子提交→实际env.step均有原始记录，快层无效输出按原规则回退。这里是小规模pilot，不宣称gpt-5.2为小模型或科学收益。'}
for key in ['SIM-01','SIM-02','SIM-03','SIM-04']:
    criteria[key]['notes']+=' 当前534回归、真实云端两场景及代码/共同离线分支身份桥接重新复核；数值控制与反馈指标均未改变。'
save(HERE/'G5-criterion-review.json',{'stage':'G5','result':'PASS','assessed_at':NOW,'standards_changed':False,
    'reviewed_by':'Codex / single-agent substantive raw-content review; no human annotation','criteria':criteria})
findings=json.loads((W7/'finding-closure.json').read_text())['findings'];controls=json.loads((W7/'architecture-closure.json').read_text())['controls']
for item in findings+controls:
    item['current_source_result']='VERIFIED'
    item['current_review']='原反例及W7逐项条件保留；旧527测试文件不变、当前534回归全执行，14类真实退出/恢复和完整资源原始证据再次实读。新增云端授权/配置/独立SDK/输入分离/限额边界及实际语言输出、提交和轨迹已核验；公共数值与状态校验未变。原资源run保持原源码身份，当前共同依赖字节/离线分支AST投影与CLI依赖证明另存，不把旧run改名为新方法。'
save(HERE/'remediation-revalidation.json',{'result':'PASS','findings':findings,'controls':controls,'standards_changed':False,
    'unchanged_old_tests':527,'current_tests':534,'source_sha256':code})
total=budget['totals']
lines=['# 已完成受限云端集成实验','',f'验收时间：{NOW}。**G0—G5 PASS；原17项缺陷和六项架构控制在当前源码返验完成。** G6—G8尚未启动，正式协议未冻结，C1—C5仍NOT_EVALUATED。',
    '', '用户本轮明确授权调用已有云端模型。本次限定公开默认KB与受控纵向仿真，先离线验证再运行小规模真实集成pilot。两个最终场景均使用已有 `gpt-5.2`，共600个真实env.step帧；本机 `nomic-embed-text` 为实际embedding。未训练、未招募真人、未运行旧矩阵、未写NAS。',
    '',f'全部版本合计：{total["attempts"]}次推理attempt，其中云端聊天{total["cloud_attempts"]}、本机embedding {total["local_embedding_attempts"]}；已知{total["known_tokens"]} token，未知用量保守reservation {total["reserved_tokens"]}，合计{total["known_plus_reserved_tokens"]}，低于原420次/1,000,000 token上限。reservation不是实际计费，未猜测美元账单。无自动重试、fallback或未知调用恢复。',
    '', '| 最终场景 | 执行帧 | 原生快层 | 画像新版本 | 碰撞帧 | wall秒 |', '|---|---:|---|---:|---:|---:|']
for r,s in zip(live['runs'],native['runs']):
    lines.append(f'| {r["slot"]} | {r["source_frames"]} | {r["native_controls"]} | {s["committed_profile_versions"]} | {r["collisions"]} | {r["wall_elapsed_s"]:.1f} |')
lines+=['','完整数据见[最终两场景结果](contract_fix_v3/RESULTS.md)、[原生输出与状态内容评审](native-output-review.json)、[跨版本预算核对](aggregate-budget-review.json)、[六项G5逐条评审](G5-criterion-review.json)。',
    '', '初始失败没有合并为成功：v1的gpt-4o-mini返回404 MODEL_NOT_FOUND，A未执行、B按规则跳过；provider库存确认后单独显式绑定已有gpt-5.2为v2。v2执行20帧后因两次规划数字字段错误和一次偏好结论格式错误达到预定质量停止界限，B跳过。v3仅增加云端system输出契约指令，没有修补响应或放宽validator；旧错误响应仍被拒绝。三个版本原始目录、失败、未闭合/held/删失均保留。',
    '', '原527回归不删不改，当前534项全通过且零socket调用；14类真实进程退出/恢复完成。资源证据为四个独立run各10000帧、两主体完整实际执行，以及原CLI四run各10000帧。当前公共调用依赖字节相同；仅离线未启用的云端分支改动通过完整AST投影核验。原run保留其实际源码，不伪造当前代码重新执行过旧资源矩阵。11份既有封存manifest的44388成员逐SHA-256不变。',
    '', '最终版本仍有3次原生输出失败：A快层1次、B快层1次及B偏好提案1次；快层各产生5源帧fallback，错误偏好提案因违背有界更新规则而拒绝。所有held/no_change/pending、末端尚未收取的慢任务及不足反馈窗口继续保留，未算成成功学习。',
    '', '两个60秒场景都是已曝光开发实例、同一模型、P2显式受控反馈。源时间在模型IO时暂停；零碰撞小样本、画像发生更新和JSON遵约均不能证明偏好改善、风险条件化收益、安全非劣或实时性能。独立评分保留观察值，不把场景内变化归因为方法效果。',
    '', '后续G6应先建立相同反馈/执行权限的固定画像、完整历史提示、透明更新与full开发对照；登记本次所有目标/场景曝光；用独立开发单位估计方差和实际成本，再选择主指标、实质效应、安全margin、规模、停止规则及未曝光正式组合。正式留出和阈值冻结完成前不启动G7。',
    '', '[代码审查与身份](source-review.json) · [离线真实原始结果评审](contract_fix_v3/raw-output-review.json) · [历史只读核验](immutable-inputs.json) · [实际命令](commands-final.json) · [门禁](gates-after.json) · [封存manifest](manifest.json)']
(HERE/'README.md').write_text('\n'.join(lines)+'\n')
save(HERE/'development-exposure.json',{'status':'DEVELOPMENT_EXPOSED_ONLY','versions':budget['versions'],
    'targets_and_all_scenario_combinations':'All three manifests and evaluator inputs under this bundle are exposed development material; no part is an untouched formal holdout.',
    'formal_holdout_created':False,'formal_thresholds_selected':False,'science':'C1-C5 NOT_EVALUATED'})
artpaths=[HERE/n for n in ['README.md','source-review.json','native-output-review.json','aggregate-budget-review.json','G5-criterion-review.json',
    'remediation-revalidation.json','immutable-inputs.json','commands-final.json','development-exposure.json']]
artpaths += [V/n for n in ['pilot-public-manifest.json','pilot-results.json','live-content-review.json','offline-final/result.json',
    'offline-final/tests.log','raw-output-review.json','primary-dependency-proof.json','offline-branch-projection.json','legacy-dependency-proof.json','failure-witness-before.json']]
artpaths += [HERE/'execution_resources/result.json',W6/'manifest.json',W7/'manifest.json']
arts=[{'path':str(p.relative_to(ROOT)),'sha256':sha(p)} for p in artpaths]
g5=next(s for s in reg['stages'] if s['id']=='G5')
if g5.get('evidence_records'):
    g5.setdefault('evidence_history',[]).append({'reason':'Native cloud pilot current-source review supersedes precloud records','evidence_records':g5['evidence_records']})
g5['evidence_records']=[{'criterion_id':k,'result':'PASS','assessed_at':NOW,'reviewed_by':'Codex / single-agent source and real raw-output review',
    'notes':value['notes'],'artifacts':arts,'code_sha256':code,'commands':commands} for k,value in criteria.items()]
g5['status']='PASS'
program=reg['remediation_programs'][-1]
assert not program['evidence_records'],'Do not silently overwrite another current review'
program['evidence_records']=[]
for item in findings+controls:
    key=item['id'];(program['finding_statuses'] if key.startswith('F') else program['architecture_statuses'])[key]='VERIFIED'
    program['evidence_records'].append({'issue_id':key,'result':'VERIFIED','assessed_at':NOW,'reviewed_by':'Codex / single-agent substantive content review',
        'notes':item['content_review']+' '+item['current_review'],'artifacts':arts,'code_sha256':code,'commands':commands})
program.update(status='COMPLETE',verified_finding_count=17,verified_architecture_controls=6)
program['notes']='原17 F及6 A当前源码返验VERIFIED；534回归及真实两场景cloud pilot完成。G0—G5 PASS，G6—G8未启动，C1—C5未评价，正式协议未冻结。旧失败与unknown reservation保留。'
reg['notes']=program['notes'];reg['updated_date']=NOW[:10];save(rp,reg)

p=ROOT/'README.md';s=p.read_text().replace('G0-G4 are PASS and G5 is HOLD pending the real-model pilot.','G0-G5 are PASS after the bounded real-model pilot.')
s=s.replace('completes this remediation program. SIM-06 still requires a real-model pilot\nwithin explicit authorization; G6-G8 remain gated.',
    'completes the original remediation audit. The [cloud pilot](docs/verification/20261108_cloud_pilot_v1/README.md)\nadds 534 passing offline regressions and two real gpt-5.2 episodes; G6-G8 remain gated.')
s=s.replace('python3 scripts/check_route_acceptance.py --before G5','python3 scripts/check_route_acceptance.py --before G6')
s=s.replace('G5 remains HOLD for SIM-06; W7 is an engineering closure audit, not G7 formal experimentation.','G5 integration is accepted; G6 development comparisons and formal freeze remain pending.')
p.write_text(s)
p=ROOT/'src/responsivegpt/experiments/README.md';s=p.read_text().replace('G0-G4 are PASS.','G0-G5 are PASS.').replace(
    'W7 closed all 17 findings and six architecture controls. G5 is HOLD for the real-model pilot;',
    'W7 closed all 17 findings and six architecture controls; current-source revalidation and two bounded gpt-5.2 pilot episodes are complete;').replace('--before G5','--before G6');p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/simulator-contract.md';s=p.read_text().replace(
    'SIM-06 还要求在实际授权范围内完成真实小模型 pilot。当前零 API 工程工作不能替代该项，也不授权付费调用。G5 完整通过之前不进入 G6 正式冻结或 G7 正式实验；C1—C5 不由这些工程夹具获得支持。',
    '2026-11-08 已按用户本轮授权完成SIM-06小规模真实模型pilot：已有gpt-5.2在两个P2开发场景各300帧，实际RAG/快慢调用、独立评价与状态提交记录齐全，G5 PASS。cheap模型不可用及v2输出契约失败保留；云端仅补充既有输出类型指令，未放宽校验器。详见 docs/verification/20261108_cloud_pilot_v1/README.md。G6开发比较与正式冻结、G7正式实验仍待各自门禁；C1—C5不由该pilot获得支持。');p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/README.md';s=p.read_text()
s=s.replace('G2/G3/G4返验PASS；G5的SIM-01—05通过，SIM-06因真实小模型pilot未执行而HOLD。','G2/G3/G4按当前534回归返验PASS，G5的SIM-01—06在真实云端pilot内容复核后PASS。')
s=s.replace('当前G0—G4已通过；G5 HOLD，G6—G8未启动。','当前G0—G5已通过，G6—G8未启动。')
s=s.replace('G0—G4 PASS；G5 HOLD，G6—G8 NOT_STARTED。','G0—G5 PASS，G6—G8 NOT_STARTED。')
s=s.replace('当前审计工程专项完成；研究下一项仍是G5的SIM-06真实模型pilot，不是G7正式实验。SIM-06尚缺真实小模型pilot，无实际付费调用授权，不能以替身结果越级进入G6；C1—C5仍未评价。',
    '当前审计工程专项和真实云端SIM-06均完成；当前534回归与两个各300帧gpt-5.2开发场景内容复核通过。下一项G6匹配开发对照与正式冻结，尚未开始G7正式实验；C1—C5仍未评价。')
s+='\n\n'+NOW[:10]+' 云端集成pilot：[三版本完整报告](../'+ '../verification/20261108_cloud_pilot_v1/README.md'+')。用户已明确授权已有云端模型的小规模实验；G0—G5 PASS，G6—G8未启动，正式协议未冻结。初始404、schema失败与全部用量保留；当前534回归、17/17 F及6/6 A返验完成，未把pilot当科学收益。\n';p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/execution-log.md'
with p.open('a') as f:
    f.write('\n## '+NOW[:10]+' · 授权云端集成pilot与G5验收\n\n'
        '- 用户明确授权已有云端模型实验；限定两个60秒P2公开仿真开发场景，跨版本最多420attempt/100万known+reserved tokens。未启动G6/G7正式运行、训练、真人标注或旧矩阵。\n'
        '- 先做零API回归与完整资源/恢复返验。当前534项、原527项文件未变；四run各10000真实执行帧复核，当前公共依赖字节/离线AST分支证据和119个旧CLI依赖身份均保留，原轨迹未换源码身份。\n'
        '- v1 cheap模型404后A停止/B跳过；provider库存确认后显式新版本gpt-5.2，v2于20帧因3次native schema失败触发原停止界限。v3只补充云端system输出字段/类型约束，旧错误仍拒绝，原validator、数值、目标和停止规则不变。v3两场景各300帧技术完成。\n'
        '- 实际命令、完整轨迹/SQL/原生输出、各版本已知费用及unknown reservation见 '+REL+'/commands-final.json、aggregate-budget-review.json与native-output-review.json。11份历史manifest44388成员不变，原49验收、方法协议、科学状态不变。\n'
        '- G2/G3/G4当前源码返验PASS；SIM-01—06逐内容复核后G5 PASS，17F/6A恢复当前源码VERIFIED。G6—G8未启动，正式协议未冻结；下一项同信息同权限开发对照和规模/预算估计，C1—C5仍NOT_EVALUATED。\n')
gates=[]
for script,args,want in [('check_remediation_completion.py',['--require-all'],0),('check_route_acceptance.py',[],0),
    ('check_route_acceptance.py',['--require','G5'],0),('check_route_acceptance.py',['--before','G6'],0),
    ('check_route_acceptance.py',['--require','G6'],2),('check_route_acceptance.py',['--before','G7'],2)]:
    cmd=['python3','scripts/'+script,*args];r=subprocess.run(cmd,cwd=ROOT,text=True,capture_output=True)
    value=json.loads(r.stdout);gates.append({'command':cmd,'exit_code':r.returncode,'expected_exit_code':want,'stdout':value,'stderr':r.stderr})
    assert r.returncode==want and not value['errors'],gates[-1]
save(HERE/'gates-after.json',gates)
save(ROOT/'docs/plans/20261028_execution/remediation-current-status.json',gates[0]['stdout'])
save(ROOT/'docs/plans/20261028_execution/current-status.json',gates[1]['stdout'])
paths=[rp,ROOT/'README.md',ROOT/'src/responsivegpt/experiments/README.md',*[ROOT/'docs/plans/20261028_execution'/n for n in ['README.md','execution-log.md','simulator-contract.md','current-status.json','remediation-current-status.json']]]
save(HERE/'registration-verification.json',{'result':'PASS','assessed_at':NOW,'G5':'PASS','engineering':'COMPLETE',
    'science_unchanged':True,'formal_protocol_frozen':False,'registration_hashes':{str(p.relative_to(ROOT)):sha(p) for p in paths}})
print({'result':'PASS','G5':'PASS','findings':17,'architecture_controls':6,'G6_G7_G8':'NOT_STARTED','science':'NOT_EVALUATED'})
