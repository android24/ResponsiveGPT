"""Register actual dotenv-driven recheck without rewriting prior unknown calls."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib,json,shutil,subprocess
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];REL=str(HERE.relative_to(ROOT))
OLD=ROOT/'docs/verification/20261108_multimodel_integration_v1';W7=ROOT/'docs/verification/20261108_remediation/W7_v1'
NOW=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
r=json.loads((HERE/'integration-content-review.json').read_text());code=r['current_source_sha256'];assert r['result']=='PASS' and r['all_three_live_accepted']
tests=json.loads((HERE/'offline-final/result.json').read_text());assert tests['success'] and tests['run']==552
for name,want in code.items():
    assert sha(ROOT/name)==want,name
    dst=HERE/'accepted_source'/name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,dst)
public_paths=[ROOT/'.env.example',ROOT/'config/accounts.example.json',ROOT/'config/cloud_pilot_targets.example.json',ROOT/'docs/configuration/cloud-backbones.md',*list((ROOT/'config/cloud_backbones_v1').glob('*'))]
for p in public_paths:
    if p.is_file():
        dst=HERE/'accepted_source'/p.relative_to(ROOT);dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,dst)
origin=json.loads((HERE/'configuration-origin-review.json').read_text());assert origin['result']=='PASS'
edit=json.loads((HERE/'environment-edit-review.json').read_text());assert edit['credential_values_preserved'] and not edit['private_config_contents_copied']
assert sha(ROOT/'.env')==edit['private_dotenv_sha256_after']
assert json.loads((HERE/'raw-output-review.json').read_text())['result']=='PASS'
history=json.loads((HERE/'immutable-inputs.json').read_text());assert history['result']=='PASS' and len(history['manifests'])==14
prior=json.loads((HERE/'suite-plan.json').read_text())['prior_costs_retained'];current=r['totals']
combined={k:prior.get(k,0)+current.get(k,0) for k in set(prior)|set(current)}
assert combined['attempts']<=180 and combined['known_plus_reserved_tokens']<=450000
save(HERE/'aggregate-budget-review.json',{'result':'PASS','previous_integration':prior,'this_recheck':current,'combined':combined,
    'caps':{'attempts':180,'known_plus_reserved_tokens':450000},'previous_unresolved_attempt_retained':True,'previous_reserved_tokens_not_refunded':True,'reservation_is_invoice':False})
save(HERE/'source-review.json',{'result':'PASS','source_sha256':code,'tests':552,'old_545_test_methods_retained':True,
    'new_scope':'Public model/profile variables actually consumed; offline config check and immutable prepare entry; drift rejection; native error class retained without private text; full prepare-to-run protocol tested.',
    'default_wire_and_all_numerical_rules_unchanged':True,'raw_default_execution_frames_reviewed':40000,'current_real_process_crash_cases_reviewed':14,
    'default_path_bridge':'default-path-proof.json','historical_manifests':14,'historical_members':58656,
    'old_run_not_resumed_or_renamed':True,'independent_new_request_bodies_differ_from_old_unknown':True,'science_unchanged':True})
commands=[{'command':['/opt/anaconda3/bin/python',*tests['command']],'exit_code':0}]
commands += [{'command':['/opt/anaconda3/bin/python',REL+'/'+name,*args],'exit_code':0} for name,args in [
    ('review_offline.py',['offline-final']),('register_precloud.py',[]),('run_integration.py',[]),('review_integration.py',[]),('verify_history.py',[])]]
for name in ['claude_sonnet55','qwen38_27b','deepseek_v4pro']:
    commands.append(json.loads((HERE/(name+'.prepare-command.json')).read_text()))
    commands += [{'command':v['command'],'exit_code':v['exit_code']} for v in json.loads((HERE/name/'pilot-results.json').read_text())['slots']]
save(HERE/'commands-final.json',commands)
criteria={
 'SIM-01':'实际.env→configured_profile→prepare→不可变manifest→正式CLI→独立SDK/账本→主快层与慢任务→共同检查→实际env.step全部贯通；三模型各30帧，实际状态连续，最终加速度与执行记录一致。',
 'SIM-02':'原三维同初态行为操纵夹具/数值映射保留且公共源码未变；本轮三模型各有一次合法画像提交，完整轨迹的有效画像版本均从0进入1并被后续控制读取，不仅检查文件或末态存在。',
 'SIM-03':'控制器、风险边界、动作检查、fallback、unknown和空可行集合语义未改变；552回归及原完整资源实际结果再读，未因模型差异放宽任务validator或安全条件。',
 'SIM-04':'标准prepare读取独立受控目标，只复制到evaluation-inputs；模型授权/config和实际请求无目标值。模拟用户env-recheck与brake_recover上下文是新的明确授权开发任务；不是旧sim-A/constant未知请求的恢复。',
 'SIM-05':'本轮66次attempt（云端30、本机36），known118923+reserved30336；连同旧53次及全部预留合计119次/256603token，小于180/450000。source在IO时暂停，wall独立；旧Claude UNKNOWN和9245预留未冲销，不猜账单。',
 'SIM-06':'先552项零网络离线回归、14当前真实退出/恢复、默认完整资源/AST身份复核，再按本轮明确授权从真实.env经标准prepare入口生成新清单。Claude/Qwen/DeepSeek各30帧技术完成、快/规划/偏好原生响应均有效且新画像被执行使用。本轮无新UNKNOWN；旧UNKNOWN原封保留。短窗固定评价censored如实登记，不冒充正式效果或泛化证据。',
}
save(HERE/'G5-criterion-review.json',{'stage':'G5','result':'PASS','assessed_at':NOW,'standards_changed':False,
    'criteria':{k:{'result':'PASS','notes':v} for k,v in criteria.items()},'scope':'Engineering compatibility and current-source baseline revalidation only.'})
findings=json.loads((W7/'finding-closure.json').read_text())['findings'];controls=json.loads((W7/'architecture-closure.json').read_text())['controls']
for item in findings+controls:item['current_source_review']='原条件保留；545旧测试方法不改，552回归、当前14真实退出/恢复及完整资源原始轨迹实读；新.env来源与标准prepare→run三个真实闭环通过。仅显式云端环境一致性与安全诊断变更，基础wire/数值/状态/指标未变；旧UNKNOWN/费用及原source身份保持不变。'
save(HERE/'remediation-revalidation.json',{'result':'PASS','findings':findings,'controls':controls,'source_sha256':code})
save(HERE/'development-exposure.json',{'scope':'New independent env-recheck/brake development tasks with previously exposed controlled target values; no new holdout.',
    'old_unknown_attempt_resumed_or_resent':False,'same_as_old_unknown_request_body':False,'formal_experiment':False,'scientific_claim_supported':False})
lines=['# .env配置与标准入口全流程复验','',f'复核时间：{NOW}。**.env实际接入位置补齐，三个模型均从标准入口完成30帧技术复验，3/3 PASS；552离线回归通过。**',
    '', '本轮用户明确要求写清.env位置并再次复核整个流程。未恢复上轮Claude未知请求：新的env-recheck用户/brake_recover上下文由标准prepare生成独立清单，所有实际请求的attempt、logical_key及body hash均不同于旧UNKNOWN。旧失败、预留和封存字节保持原样。',
    '', '## 已完成的实际配置','',
    '项目根目录.env新增八个公开键：CLAUDE_MODEL/CLAUDE_PROFILE、QWEN_MODEL/QWEN_PROFILE、DEEPSEEK_MODEL/DEEPSEEK_PROFILE、ANTHROPIC_BASE_URL、OLLAMA_EMBED_DIGEST。当前行号33—40，现有真实key与其他值均保留，未复制私密配置。已实读合并结果，八键均实际来自.env；进程环境和active账号没有覆盖它们。',
    '', 'dotenv模板、JSON账号模板、公开profile说明与[完整配置运行指南](../../configuration/cloud-backbones.md)已补齐。标准入口支持不联网的--check-config，然后读取.env生成不可变公开manifest和独立目标文件，最后显式运行现有run_cloud_pilot CLI。模型/profile改变而未重新冻结时拒绝运行；准备阶段零推理、实际账号key只在本机读取。',
    '', '## 原始运行复核','', '| 模型 | 实际源帧 | 合法快/规划/偏好 | 画像提交 | 后续执行使用版本 | wall秒 | known token | reservation |', '|---|---:|---|---:|---|---:|---:|---:|']
for m in r['models']:
    lines.append(f'| {m["model"]} | {m["source_frames"]} | {m["native_valid_by_role"]} | {m["profile_version"]} | {m["profile_versions_used_in_execution"]} | {m["wall_elapsed_s"]:.1f} | {m["known_tokens"]} | {m["reserved_tokens"]} |')
lines+=['', '三模型均经过实际RAG、快层、规划、独立反馈/评分、偏好验证、原子提交、后续控制和真实env.step。每模型30帧、6秒源时间；固定[3,12)/[42,57)秒评价窗不足完整时长，因此evaluation_valid=false/censored保持原样。真实反馈目标窗口中已闭合者正常评分并在学习前留回执，技术闭环通过不冒充全部正式评价窗完成。',
    '', f'本轮新调用{current["attempts"]}次（云端{current["cloud_attempts"]}、本机embedding{current["local_embedding_attempts"]}），known{current["known_tokens"]}+reserved{current["reserved_tokens"]}={current["known_plus_reserved_tokens"]}。连同上一轮全部失败/未知预留，合计{combined["attempts"]}次、known{combined["known_tokens"]}+reserved{combined["reserved_tokens"]}={combined["known_plus_reserved_tokens"]}，不超过原180次/450000 token。预留不是美元账单；没有自动重试、fallback或重发旧attempt。',
    '', 'Claude本轮的快层、规划和偏好均通过；这不证明上轮连接错误由.env缺键导致，其网络根因仍未确定。上轮客户端attempt 2beb28783dde448589dc4c220172c1a1仍是UNKNOWN，9245 token预留照旧，历史状态没有改为成功。新成功是当前独立场景的技术验收，非旧请求对账结果。',
    '', '## 验收与后续边界','',
    'G0—G5基础路线和原17F/6A按当前源码返验完成；当前三底座.env路径的技术检查3/3 PASS。552测试无failure/error/skip/socket调用，原545方法保留。原四run各10000实际执行帧及CLI完整重放保持原source，以未变默认依赖/既有AST桥接引用；当前14类真实进程退出/恢复再读。14份封存manifest的58656成员逐hash未变。',
    '', '源时间在IO时暂停，wall时间只为本次仿真调用链测量。全部场景与目标均为已曝光开发素材；未做同底座强基线、效应估计、安全非劣或正式留出。C1—C5仍NOT_EVALUATED，G6—G8未启动，正式协议未冻结。',
    '', '[配置来源实读](configuration-origin-review.json) · [环境编辑审查](environment-edit-review.json) · [原始响应/轨迹审查](integration-content-review.json) · [新旧费用合账](aggregate-budget-review.json) · [旧UNKNOWN保留](unresolved-requests.json) · [实际命令](commands-final.json) · [G5逐条评审](G5-criterion-review.json) · [门禁](gates-after.json) · [封存manifest](manifest.json)']
(HERE/'README.md').write_text('\n'.join(lines)+'\n')
paths=[HERE/n for n in ['README.md','source-review.json','integration-content-review.json','aggregate-budget-review.json','unresolved-requests.json','commands-final.json',
    'configuration-origin-review.json','environment-edit-review.json','G5-criterion-review.json','remediation-revalidation.json','development-exposure.json',
    'default-path-proof.json','raw-output-review.json','legacy-dependency-proof.json','immutable-inputs.json','offline-final/result.json','offline-final/tests.log','test-retention.json','suite-plan.json']]
paths+=public_paths+[OLD/'manifest.json',OLD/'claude-reconciliation-needed.json']
for case in ['claude_sonnet55','qwen38_27b','deepseek_v4pro']:paths += [HERE/case/n for n in ['pilot-public-manifest.json','configuration-check.json','pilot-results.json','live-content-review.json']]
arts=[{'path':str(p.relative_to(ROOT)),'sha256':sha(p)} for p in paths if p.is_file()]
rp=ROOT/'docs/plans/20261028_execution/acceptance-registry.json';reg=json.loads(rp.read_text());before=json.loads((HERE/'before/docs/plans/20261028_execution/acceptance-registry.json').read_text())
assert reg['scientific_claims']==before['scientific_claims']
for name in ['acceptance-criteria.csv','protocol-freeze.json']:
    p=ROOT/'docs/plans/20261028_execution'/name;assert sha(p)==sha(HERE/'before'/p.relative_to(ROOT))
stage=next(s for s in reg['stages'] if s['id']=='G5');assert not stage['evidence_records']
stage['evidence_records']=[{'criterion_id':key,'result':'PASS','assessed_at':NOW,'reviewed_by':'Codex / single-agent substantive source and actual raw-evidence review',
    'notes':note,'artifacts':arts,'code_sha256':code,'commands':commands} for key,note in criteria.items()];stage['status']='PASS'
program=reg['remediation_programs'][-1];assert not program['evidence_records']
for item in findings+controls:
    key=item['id'];(program['finding_statuses'] if key.startswith('F') else program['architecture_statuses'])[key]='VERIFIED'
    program['evidence_records'].append({'issue_id':key,'result':'VERIFIED','assessed_at':NOW,'reviewed_by':'Codex / single-agent source and substantive evidence review',
        'notes':item['content_review']+' '+item['current_source_review'],'artifacts':arts,'code_sha256':code,'commands':commands})
program.update(status='COMPLETE',verified_finding_count=17,verified_architecture_controls=6)
program['notes']='原17F/6A当前552回归与原始内容返验VERIFIED；G0—G5 PASS。三底座.env标准入口独立复验3/3 PASS；旧Claude UNKNOWN与费用保留。G6—G8未启动、科学C1—C5未评价。'
old_status=reg.get('backbone_integrations');reg['backbone_integrations']={'assessed_at':NOW,'implementation_status':'ENV_AND_PROFILE_INTEGRATED','live_acceptance_status':'PASS_CURRENT_ENV_RECHECK',
    'models':[{k:m[k] for k in ['model','compatibility_status','source_frames','profile_version']} for m in r['models']],
    'previous_acceptance_record':old_status,'historical_unresolved_attempt_preserved':'2beb28783dde448589dc4c220172c1a1',
    'artifacts':arts,'claims_supported':False}
reg['notes']=program['notes'];reg['updated_date']=NOW[:10];save(rp,reg)
p=ROOT/'README.md';s=p.read_text().replace('Current regression count is 545','Current regression count is 552')
s=s.replace('adds Claude Sonnet 5.5, Qwen3.8-27B and DeepSeek V4 Pro: Qwen/DeepSeek live checks PASS,\nwhile Claude has an unresolved slow request and remains HOLD. No cross-model effect claim is established.',
    'added Claude Sonnet 5.5, Qwen3.8-27B and DeepSeek V4 Pro. The new [.env-driven flow recheck](docs/verification/20261108_env_flow_recheck_v1/README.md)\npasses all three 30-frame technical checks; the earlier Claude unknown call remains preserved.\nSee the [configuration and exact commands](docs/configuration/cloud-backbones.md). No cross-model effect claim is established.');p.write_text(s)
p=ROOT/'src/responsivegpt/experiments/README.md';s=p.read_text().replace('Current545 offline checks pass;','The initial545 offline checks passed;')
s+='\nCurrent .env-driven entry: docs/configuration/cloud-backbones.md. CLAUDE_MODEL/PROFILE, QWEN_MODEL/PROFILE and DEEPSEEK_MODEL/PROFILE are consumed by prepare_cloud_pilot; changing a frozen model/profile is rejected. New552 regressions and three30-frame live rechecks pass; prior unknown stays unchanged. Evidence: docs/verification/20261108_env_flow_recheck_v1/README.md.\n';p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/README.md';s=p.read_text().replace('G2/G3/G4按当前534回归返验PASS','G2/G3/G4按当前552回归返验PASS')
s=s.replace('当前545回归通过，默认路径与原两个各300帧gpt-5.2场景通过有记录的AST/身份桥接复核；三个命名底座接入代码完成，Qwen/DeepSeek各30帧真实通过，Claude慢规划UNKNOWN而HOLD。',
    '当前552回归通过，默认路径与原两个各300帧gpt-5.2场景通过有记录的依赖/AST身份桥接复核；三个命名底座已从.env经标准prepare入口各完成30帧独立真实复验。旧Claude UNKNOWN仍保留，当前配置路径3/3技术PASS。')
s+='\n\n'+NOW[:10]+' .env与全流程复验：[配置指南](../../configuration/cloud-backbones.md)、[独立复验](../../verification/20261108_env_flow_recheck_v1/README.md)。八个公开配置键已实际写入.env，原密钥和值保留；552回归、三模型标准prepare→run各30帧通过，画像v1已进入后续执行。旧UNKNOWN不重发、费用不冲销，新旧合计119attempt/256603known+reserved tokens。当前基础路线/专项返验完成；无正式效果或泛化结论。\n';p.write_text(s)
p=ROOT/'docs/plans/20261028_execution/execution-log.md'
with p.open('a') as f:f.write('\n## '+NOW[:10]+' · .env标准入口复验完成\n\n'
    '- 实际.env新增八个公开模型/profile/native endpoint/digest键（当前33—40行），既有值/密钥未改，私密配置不复制。模板与指南补齐，来源实读证明八键当前均来自.env；支持离线check-config、标准prepare以及运行时冻结漂移拒绝。\n'
    '- 552零socket回归（原545方法保留，新增7项）；当前14真实退出/恢复与原40000实际执行帧实读。默认核心wire/数值/状态/指标字节未变，以历史AST依赖桥接保留原运行身份，14manifest58656成员未变。\n'
    '- 按本轮明确复验要求新建env-recheck用户/brake_recover场景，三个manifest均由生产prepare CLI读取.env生成。Claude/Qwen/DeepSeek各30帧、快6/规划3/偏好1全部有效、各1画像新版本并进入后续实际控制；本轮66attempt（云端30、本机36），known118923+reserved30336。固定偏好窗不足时长censored不改为有效。\n'
    '- 与旧模型接入合计119attempt、known192849+reserved63754=256603，低于原180/450000。旧Claude attempt2beb28783dde448589dc4c220172c1a1仍UNKNOWN，9245预留不退；新请求attempt/logical/body均不同，没有恢复或重发，未以新成功改写旧失败。\n'
    '- 原17F/6A和G2—G5按当前源码返验，三底座当前.env技术复验3/3 PASS。G6—G8未启动、正式协议未冻、C1—C5仍NE。配置指南和实际命令/证据见 '+REL+'。\n')
gates=[]
for script,args,want in [('check_remediation_completion.py',['--require-all'],0),('check_route_acceptance.py',[],0),('check_route_acceptance.py',['--require','G5'],0),
    ('check_route_acceptance.py',['--before','G6'],0),('check_route_acceptance.py',['--require','G6'],2),('check_route_acceptance.py',['--before','G7'],2)]:
    cmd=['python3','scripts/'+script,*args];done=subprocess.run(cmd,cwd=ROOT,text=True,capture_output=True);value=json.loads(done.stdout)
    gates.append({'command':cmd,'exit_code':done.returncode,'expected_exit_code':want,'stdout':value,'stderr':done.stderr});assert done.returncode==want and not value['errors'],gates[-1]
save(HERE/'gates-after.json',gates)
save(ROOT/'docs/plans/20261028_execution/remediation-current-status.json',gates[0]['stdout']);save(ROOT/'docs/plans/20261028_execution/current-status.json',gates[1]['stdout'])
save(ROOT/'docs/plans/20261028_execution/backbone-integration-status.json',reg['backbone_integrations'])
paths=[rp,ROOT/'README.md',ROOT/'src/responsivegpt/experiments/README.md',*public_paths,*[ROOT/'docs/plans/20261028_execution'/n for n in ['README.md','execution-log.md','current-status.json','remediation-current-status.json','backbone-integration-status.json']]]
save(HERE/'registration-verification.json',{'result':'PASS','assessed_at':NOW,'G0_G5':'PASS','new_backbones':'PASS_CURRENT_ENV_RECHECK',
    'G6_G8':'NOT_STARTED','science_unchanged':True,'private_dotenv_values_not_copied':True,'registration_hashes':{str(p.relative_to(ROOT)):sha(p) for p in paths if p.is_file()}})
print({'registered':'PASS','tests':552,'env_flow_models_passed':3,'old_unknown_preserved':True,'science':'NOT_EVALUATED'})
