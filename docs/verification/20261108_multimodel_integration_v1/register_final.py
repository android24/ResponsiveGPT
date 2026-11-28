"""Restore baseline route evidence and separately register partial new acceptance."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib,json,shutil,subprocess
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];REL=str(HERE.relative_to(ROOT))
OLD=ROOT/'docs/verification/20261108_cloud_pilot_v1';W7=ROOT/'docs/verification/20261108_remediation/W7_v1'
NOW=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
review=json.loads((HERE/'integration-content-review.json').read_text());code=review['current_source_sha256']
assert review['models_planned']==3 and review['models_technical_complete']==2 and not review['all_three_live_accepted']
for path,want in code.items():
    assert sha(ROOT/path)==want,path
    dst=HERE/'accepted_source'/path;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/path,dst)
for p in (ROOT/'config/cloud_backbones_v1').glob('*'):
    if p.is_file():
        dst=HERE/'accepted_source'/p.relative_to(ROOT);dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,dst)
assert json.loads((HERE/'default-path-proof.json').read_text())['result']=='PASS'
assert json.loads((HERE/'raw-output-review.json').read_text())['result']=='PASS'
history=json.loads((HERE/'immutable-inputs.json').read_text());assert history['result']=='PASS' and len(history['manifests'])==13
rp=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';reg=json.loads(rp.read_text())
before=json.loads((HERE/'before/docs/plans/20261028_execution/acceptance-registry.json').read_text())
assert reg['scientific_claims']==before['scientific_claims']
for name in ['acceptance-criteria.csv','protocol-freeze.json']:
    p=ROOT/'docs/plans/20261028_execution'/name;assert sha(p)==sha(HERE/'before'/p.relative_to(ROOT))
assert all(s['status']=='PASS' for s in reg['stages'] if s['id'] in ['G0','G1','G2','G3','G4'])
commands=[{'command':['/opt/anaconda3/bin/python',*json.loads((HERE/'offline-final/result.json').read_text())['command']],'exit_code':0},
    *[{'command':['/opt/anaconda3/bin/python',REL+'/'+f,*args],'exit_code':0} for f,args in [
        ('prove_default_paths.py',[]),('review_offline.py',['offline-final']),('register_precloud.py',[]),
        ('run_integration.py',[]),('review_integration.py',[]),('verify_history.py',[])]],
    *[{'command':r['command'],'exit_code':r['exit_code'],'meaning':'Named model check status; exit2 remains unresolved, not success.'} for r in json.loads((HERE/'integration-results.json').read_text())['results']]]
save(HERE/'commands-final.json',commands)
save(HERE/'source-review.json',{'result':'PASS','source_sha256':code,'tests':545,'original_534_tests_retained':True,
    'default_wire_complete_AST_equivalence':'default-path-proof.json','raw_actual_execution_frames_reviewed':40000,'current_real_process_crash_cases_reviewed':14,
    'new_code':'Actual role factories select manifest-profiled subclass; exact native/compatible wire payloads and declared inference settings use existing durable ledger. Default hook bodies match old complete lifecycle after verified inlining. No controller, risk, feedback, task validator or metric change.',
    'resource_evidence_scope':'Original maximum-frame execution/replay and GPT pilot retain actual captured identities; current defaults bridged by complete AST proof plus unchanged dependency hashes, not relabeled reruns.',
    'history_manifests':13,'history_members':history['files_verified'],'science_unchanged':True})
findings=json.loads((W7/'finding-closure.json').read_text())['findings'];controls=json.loads((W7/'architecture-closure.json').read_text())['controls']
for v in findings+controls:
    v['current_source_review']='原条件不变，534旧测试方法保留，545项全执行；原资源完整轨迹/状态/请求及当前14退出恢复实读。共享默认模型生命周期完整AST等价；新增三个命名profile在实际快/规划/偏好/执行链离线验证，生成身份、真实载荷、usage/未知费用与无重发均有证据。Claude未知响应已正确停止，不能冒充三底座全部真实通过。'
save(HERE/'remediation-revalidation.json',{'result':'PASS','findings':findings,'controls':controls,'source_sha256':code})
save(HERE/'development-exposure.json',{'scope':'All three cases share the already exposed A_constant/P2 development initial state and controlled targets.',
    'formal_holdout':False,'new_scientific_comparison':False,'model_specific_tuning_on_results':False,
    'attempted_models':[v['model'] for v in review['models']],'failed_and_partial_case_retained':True})
t=review['totals']
lines=['# 三个命名基础模型接入与真实检查','',f'复核时间：{NOW}。**三个底座的主线接入代码及离线行为验证完成；真实完整闭环2/3通过，Claude保持HOLD_UNRESOLVED。**',
    '', '用户已明确授权Claude Sonnet 5.5、Qwen3.8-27B和DeepSeek V4 Pro的主线接入。本次只做公开KB与受控P2开发场景兼容检查，三个模型各预定30帧（6秒源时间），不是匹配强基线或正式泛化实验。G6—G8及C1—C5不因此完成。',
    '', '| 模型 | 真实状态 | 实际源帧 | 合法快/规划/偏好响应数 | 画像新版本 | wall秒 |', '|---|---|---:|---|---:|---:|']
for r in review['models']:
    lines.append(f'| {r["model"]} | {r["compatibility_status"]} | {r["source_frames"]} | {r["native_valid_by_role"]} | {r["profile_version"]} | {r["wall_elapsed_s"]:.1f} |')
lines+=['',f'三模型合计{t["attempts"]}次推理attempt，其中云端{t["cloud_attempts"]}、本机embedding {t["local_embedding_attempts"]}；已知{t["known_tokens"]} token、保留reservation {t["reserved_tokens"]}，合计{t["known_plus_reserved_tokens"]}，低于本轮180次/450000 token上限。该预算是本轮新的有界授权，不使用上一轮剩余额度；预留值不是实际账单。源时间在IO期间暂停，wall时间不解释为实时控制性能。',
    '', 'Claude首个原生快层响应有效并执行了1源帧；首次慢层规划调用于dispatch后出现APIConnectionError，没有响应/usage回执，账本状态UNKNOWN。原run按规则停止，实际已执行帧与未完成postwork分别保留，未把失败记成语言无效或零费用。没有重发、切换模型、覆盖目录或用Qwen/DeepSeek结果代替Claude。现有集成没有该请求的服务商回执/只读对账接口，故目前不能确认是否处理/计费；需要对账后再定义后续新版本验证，不能据此声称三个底座真实验收全部完成。详见[未对账请求](unresolved-requests.json)。',
    '', 'Qwen和DeepSeek分别完成30帧完整RAG→快层→数值检查→实际env.step，以及独立反馈→慢提案→验证→原子提交；两个模型均产生1个经校验的新画像版本。所有反馈held/pending、末端删失和不完整评价窗保留。这是协议/执行兼容证据，没有强对照、充分独立样本或正式留出，不能称跨模型效果泛化。',
    '', '新公开配置位于config/cloud_backbones_v1。Claude走原生Messages，声明between_tools/medium，不传temperature；Qwen声明chat_template_kwargs.enable_thinking=false；DeepSeek声明thinking.type=disabled。实际生效请求、原始模型报告与全部usage留账，配置差异进入缓存身份；三角色用相同底座，embedding和既有方法/安全数值不变。第三方provider的reported_model不是权重真实性的密码学证明。',
    '', '545离线回归通过，原534测试方法不删不改，新增11项覆盖三个底座的载荷/身份、真实协议解析、未知用量、拒绝重发、缓存隔离与完整应用链。14类当前源码真实进程退出/恢复及原四run各10000实际执行帧已实读；旧CLI四run各10000帧保留实际source。公共默认wire生命周期经完整AST等价证明连接到旧证据，没有把旧轨迹改名为新源码运行。13份已封存manifest的55820个成员逐hash不变。',
    '', 'G0—G5基础路线及原17F/6A按当前源码返验PASS/VERIFIED；G5中的旧GPT600帧仍保留原source，通过默认行为等价桥接引用，并非宣称本轮重跑。新增底座状态单列：Qwen/DeepSeek PASS，Claude HOLD。G6—G8未启动，正式协议未冻结，C1—C5仍NOT_EVALUATED。后续首先完成GPT上的公平开发对照，随后比较各底座内full相对同底座强基线的效果；P1行为反馈、风险/意图机制与未见目标/环境必须按G6设计，不能只比较字段合法率。',
    '', '[逐请求/原始内容评审](integration-content-review.json) · [实际命令](commands-final.json) · [新代码/默认路径身份](source-review.json) · [默认AST核验](default-path-proof.json) · [原资源/当前恢复内容](raw-output-review.json) · [历史不变性](immutable-inputs.json) · [门禁](gates-after.json) · [封存清单](manifest.json)',
    '', '官方接口核验：[Claude Sonnet 5.5](https://platform.claude.com/docs/en/models/sonnet-5-5/overview)、[Qwen官方模型卡](https://huggingface.co/Qwen/Qwen3.8-27B)、[DeepSeek thinking参数](https://api-docs.deepseek.com/guides/thinking_mode/)。没有新增供应商账号、复制私密配置、上传未公开数据、训练、人工标注或旧矩阵运行。']
(HERE/'README.md').write_text('\n'.join(lines)+'\n')
paths=[HERE/n for n in ['README.md','source-review.json','integration-content-review.json','unresolved-requests.json','commands-final.json',
    'remediation-revalidation.json','development-exposure.json','default-path-proof.json','raw-output-review.json','legacy-dependency-proof.json',
    'immutable-inputs.json','offline-final/result.json','offline-final/tests.log','test-retention.json','suite-plan.json']]
paths += [OLD/'manifest.json',OLD/'native-output-review.json',OLD/'aggregate-budget-review.json']
paths += list((ROOT/'config/cloud_backbones_v1').glob('*'))
for case in ['claude_sonnet55','qwen38_27b','deepseek_v4pro']:
    paths += [HERE/case/name for name in ['pilot-public-manifest.json','pilot-results.json','live-content-review.json']]
arts=[{'path':str(p.relative_to(ROOT)),'sha256':sha(p)} for p in paths if p.is_file()]
stage=next(s for s in reg['stages'] if s['id']=='G5');original=next(s for s in before['stages'] if s['id']=='G5')
assert not stage['evidence_records']
stage['evidence_records']=[{'criterion_id':v['criterion_id'],'result':'PASS','assessed_at':NOW,'reviewed_by':'Codex / single-agent substantive source and raw-content review',
    'notes':v['notes']+' 本轮默认路径完整AST/资源与545回归返验。原GPT两完整场景保留原源码身份；新Qwen/DeepSeek各30帧实际闭环通过，Claude仅首快层有效、慢规划UNKNOWN停止。新增三底座整体兼容验收尚未完成，不将其HOLD抹去或当科学泛化。',
    'artifacts':arts,'code_sha256':code,'commands':commands} for v in original['evidence_records']];stage['status']='PASS'
program=reg['remediation_programs'][-1];assert not program['evidence_records']
for item in findings+controls:
    key=item['id'];(program['finding_statuses'] if key.startswith('F') else program['architecture_statuses'])[key]='VERIFIED'
    program['evidence_records'].append({'issue_id':key,'result':'VERIFIED','assessed_at':NOW,'reviewed_by':'Codex / single-agent substantive source and raw-content review',
        'notes':item['content_review']+' '+item['current_source_review'],'artifacts':arts,'code_sha256':code,'commands':commands})
program.update(status='COMPLETE',verified_finding_count=17,verified_architecture_controls=6)
program['notes']='原17F/6A按545回归及完整默认路径AST桥接返验VERIFIED；G0—G5基础路线PASS。新增三底座主线代码完成，真实闭环Qwen/DeepSeek PASS、Claude未知请求HOLD，不替代G6/G7或科学结论。'
reg['backbone_integrations']={'assessed_at':NOW,'implementation_status':'INTEGRATED_OFFLINE_VERIFIED','live_acceptance_status':'PARTIAL_HOLD',
    'models':[{k:v[k] for k in ['model','compatibility_status','source_frames','profile_version']} for v in review['models']],
    'artifacts':arts,'claims_supported':False}
reg['updated_date']=NOW[:10];reg['notes']=program['notes'];save(rp,reg)
p=ROOT/'README.md';s=p.read_text();s=s.replace('adds 534 passing offline regressions and two real gpt-5.2 episodes; G6-G8 remain gated.',
    'records two real gpt-5.2 episodes. Current regression count is 545; G6-G8 remain gated.\nThe [three-backbone integration](docs/verification/20261108_multimodel_integration_v1/README.md)\nadds Claude Sonnet 5.5, Qwen3.8-27B and DeepSeek V4 Pro: Qwen/DeepSeek live checks PASS,\nwhile Claude has an unresolved slow request and remains HOLD. No cross-model effect claim is established.');p.write_text(s)
p=ROOT/'src/responsivegpt/experiments/README.md';s=p.read_text();s+='\n2026-11-08 named-backbone extension: config/cloud_backbones_v1 provides Claude Sonnet 5.5, Qwen3.8-27B and DeepSeek V4 Pro in the actual execution chain. Current545 offline checks pass; Qwen/DeepSeek30-frame live integration checks pass, Claude is HOLD after an unknown planning request. See docs/verification/20261108_multimodel_integration_v1/README.md. This is not a formal cross-model comparison.\n';p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/README.md';s=p.read_text()
s=s.replace('跨模型家族扩跑、旧矩阵补齐','未经明确授权的跨模型家族扩跑、旧矩阵补齐')
s=s.replace('当前534回归与两个各300帧gpt-5.2开发场景内容复核通过。',
    '当前545回归通过，默认路径与原两个各300帧gpt-5.2场景通过有记录的AST/身份桥接复核；三个命名底座接入代码完成，Qwen/DeepSeek各30帧真实通过，Claude慢规划UNKNOWN而HOLD。')
s+='\n\n'+NOW[:10]+' 三底座接入：[当前实施与实际检查](../../verification/20261108_multimodel_integration_v1/README.md)。用户明确授权三个命名模型，覆盖原范围中的家族排除；仅该范围扩展。代码/离线545验证完成，真实2/3通过；Claude首快层有效、慢层连接错误未知且不重发。基础G0—G5及17F/6A返验完成，新增兼容HOLD不冒充科学泛化，G6—G8未启动。\n';p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/execution-log.md'
with p.open('a') as f:f.write('\n## '+NOW[:10]+' · 三底座接入结果与未对账限制\n\n'
    '- 按明确命名授权集成Claude Sonnet 5.5、Qwen3.8-27B、DeepSeek V4 Pro；不改控制器、风险/反馈数值、更新规则、validator或49标准。新公开profile、native/兼容wire、生成身份和精确usage计量进入实际快慢链。\n'
    '- 545回归、原534方法保留、新增11项；14当前真实退出/恢复及4×10000原实际轨迹实读。默认请求全生命周期经helper内联后完整AST相同，原resource和600帧GPT证据保留原源码身份；没有重复矩阵或改名。\n'
    '- 三模型各预定30帧，新预算总180attempt/450000known+reserved；实际53attempt（云端22、本机31），known73926+reserved33418=107344。Qwen/DeepSeek各30帧通过、各1画像新版本；Claude执行1帧后首次慢规划APIConnectionError、无回执UNKNOWN停止，未重发或fallback。实际命令和请求ID见 '+REL+'/commands-final.json 与 unresolved-requests.json。\n'
    '- 13份历史manifest55820成员只读hash不变，源码当前262文件；G2—G5及专项17F/6A返验恢复，新增三底座真实验收单列PARTIAL_HOLD。C1—C5仍NE，G6—G8未启动。Claude需要服务商处理/费用对账后才能安排后续验证，不猜是否已计费；不将2/3说成全部成功。\n')
gates=[]
for script,args,want in [('check_remediation_completion.py',['--require-all'],0),('check_route_acceptance.py',[],0),
    ('check_route_acceptance.py',['--require','G5'],0),('check_route_acceptance.py',['--before','G6'],0),
    ('check_route_acceptance.py',['--require','G6'],2),('check_route_acceptance.py',['--before','G7'],2)]:
    cmd=['python3','scripts/'+script,*args];r=subprocess.run(cmd,cwd=ROOT,text=True,capture_output=True);value=json.loads(r.stdout)
    gates.append({'command':cmd,'exit_code':r.returncode,'expected_exit_code':want,'stdout':value,'stderr':r.stderr})
    assert r.returncode==want and not value['errors'],gates[-1]
save(HERE/'gates-after.json',gates)
save(ROOT/'docs/plans/20261028_execution/remediation-current-status.json',gates[0]['stdout'])
save(ROOT/'docs/plans/20261028_execution/current-status.json',gates[1]['stdout'])
save(ROOT/'docs/plans/20261028_execution/backbone-integration-status.json',reg['backbone_integrations'])
paths=[rp,ROOT/'README.md',ROOT/'src/responsivegpt/experiments/README.md',*[ROOT/'docs/plans/20261028_execution'/n for n in ['README.md','execution-log.md','scope-alignment-review.md','current-status.json','remediation-current-status.json','backbone-integration-status.json']]]
save(HERE/'registration-verification.json',{'result':'PASS','assessed_at':NOW,'G0_G5':'PASS','new_backbones':'PARTIAL_HOLD','all_three_live_accepted':False,
    'G6_G8':'NOT_STARTED','science_unchanged':True,'registration_hashes':{str(p.relative_to(ROOT)):sha(p) for p in paths}})
print({'registration':'COMPLETE','baseline_G5':'PASS','new_backbones':'PARTIAL_HOLD','Claude':'HOLD_UNRESOLVED','science':'NOT_EVALUATED'})
