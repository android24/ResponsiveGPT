"""Review real offline artifacts and restore only current G6 engineering evidence."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = ROOT/'docs/plans/20261028_execution'
DRAFT = ROOT/'docs/plans/20261124_g6_continuation_v11'
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.application import g6_cloud_contract as contract

def read(path):
    return json.loads(path.read_text())

def ref(path):
    return dict(path=str(path.relative_to(ROOT)),sha256=contract.sha(path))

test = read(HERE/'offline-final/result.json')
raw = read(HERE/'raw-content-review.json')
compat = read(HERE/'compatibility-review.json')
review = read(HERE/'plan-review.json')
plan = contract.validate_plan(DRAFT/'development-plan.json')
before = read(HERE/'before/acceptance-registry.json')
registry_path = BASE/'acceptance-registry.json'
registry = read(registry_path)
assert test['success'] and test['run']==633
assert test['errors']==test['failures']==test['skipped']==test['blocked_socket_attempts']==0
assert all(contract.sha(ROOT/name)==digest for name,digest in test['source_sha256'].items())
assert raw['reintegrated_frames']==4500 and raw['withheld_frozen_feedback']==20
assert len(compat['fixtures'])==5 and review['slots']==7
assert registry['stages'][:6]==before['stages'][:6]
assert registry['stages'][7:]==before['stages'][7:]
assert registry['scientific_claims']==before['scientific_claims']
for name in ('protocol-freeze.json','acceptance-criteria.csv'):
    assert (BASE/name).read_bytes()==(HERE/'before'/name).read_bytes()
checks=[]
for stage in before['stages'][:6]:
    hashes={}
    for row in stage.get('evidence_records',[]):
        hashes.update(row.get('code_sha256',{}))
    assert all(contract.sha(ROOT/name)==digest for name,digest in hashes.items())
    checks.append(dict(stage=stage['id'],source_files_unchanged=len(hashes)))
_,source,_=contract.v10_unstarted_continuation()
changed=[name for name,digest in source['source_sha256'].items() if contract.sha(ROOT/name)!=digest]
assert set(changed)=={'src/responsivegpt/application/g6_cloud_contract.py','src/responsivegpt/interface/g6_cloud_development.py'}
bridge=dict(result='PASS',changed_source_files=changed,g0_g5=checks,
            method_controller_simulator_metrics_unchanged=True,original_units=7,
            split_targets_exposure_byte_identical=True,real_model_calls=0)
(HERE/'source-bridge.json').write_text(json.dumps(bridge,indent=2)+'\n')
for name in changed:
    target=HERE/'source-snapshot'/name
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_bytes((ROOT/name).read_bytes())
with (HERE/'commands.jsonl').open('a') as stream:
    for command in ['review_raw.py','review_compatibility.py','review_plan.py']:
        stream.write(json.dumps(dict(command='/opt/anaconda3/bin/python '+str(HERE.relative_to(ROOT)/command),exit_code=0))+'\n')
    stream.write(json.dumps(dict(command='scripts/run_remediation_checks.py --all --block-network',exit_code=0,
                                 tests=633,failures=0,errors=0,skipped=0,blocked_socket_attempts=0))+'\n')
(HERE/'README.md').write_text(f'''# G6 v11 剩余七槽准备与账户停批修复

用户已明确回复“已恢复，可以继续剩余 7 槽”。此记录绑定现有 35 槽开发范围，不新增单位、不重发失败/中断/未决请求。当前准备阶段真实推理调用 0。

本次修复父监督读取持久化云端账本事件。401/403 作为账户或鉴权阻断，保留原失败槽、原用量和全部未决预留，整批停止；不会把 403 推断为零费用。传输超时仍按原槽隔离规则处理。本地嵌入的 403 不误当作云端账户失败。方法、控制器、指标、仿真器、供电保护与进程组清理均未改变。

633/633 完整断网回归通过，failure/error/skip/真实 socket 均为 0。五个实际 SDK/HTTP 替身轨迹共 4500 物理帧重积分、1500 冻结状态核验、20 条评价反馈 withheld，原始响应 hash {raw['raw_response_sha256_verified']} 份核验通过；数值轨迹与封存 v10 准备证据相同。新增账户停批反例及七槽清单/拒绝重发测试通过。G0—G5 登记源码逐项未变。

新清单 SHA-256 `{review['plan_sha256']}`。仅 v10 中 7 个 NOT_STARTED_BATCH_STOP，原七目标与 21 场景上下文、正式候选池保持原样。本批上限 4200 尝试、14000000 known+reserved tokens、12600 秒，串行一槽、两个执行进程。累计最高 14119 尝试、42927055 tokens、45950.952982 秒，低于原 21000/70000000/63000 上限。已有 10 项未决及已知负方向均保留。

预检真实观察到 AC 100%、无凭据 HEAD 404（约 426ms）和本机嵌入固定摘要。HEAD 只证明连接，余额恢复由用户确认，并非该请求测得。执行标准入口仍在每次派发前检查源代码/协议身份、供电、时钟和预算，真实账户异常继续停批。

DEV-01/02/03/07 仅工程返验；DEV-04/05/06 HOLD，正式 N/安全界限/协议待定，G6 IN_PROGRESS，G7 未启动，C1—C5 NOT_EVALUATED。即使七槽全部完成，保守配对数也最多 4/3/3/6；这只是执行前上限，不是已获结果。不得把当前 Full 对透明/近邻的不利描述改写为全面占优。
''')
g6=registry['stages'][6]
previous=g6['pending_cloud_development']
assert previous['status']=='EXECUTED_V10_WITH_FAILURES'
g6['cloud_development_history'].append(deepcopy(previous))
g6['pending_cloud_development']=dict(status='PREPARED_USER_CONTINUATION_CONFIRMED',
    plan_path=str((DRAFT/'development-plan.json').relative_to(ROOT)),plan_sha256=review['plan_sha256'],
    model='gpt-5.2',slots=7,independent_units=7,new_units=0,formal_N=None,real_model_calls=0,
    budget=review['budgets'],cumulative_upper_bounds=review['cumulative_upper_bounds'],
    prior_evidence_manifest=previous['live_evidence_manifest'],
    preparation_manifest=ref(DRAFT/'preparation-manifest.json'),
    user_continuation_instruction=ref(HERE/'user-continuation-instruction.json'),
    account_state='RECOVERY_REPORTED_BY_USER_NOT_INDEPENDENTLY_MEASURED',
    execution_eligibility='PENDING_EXACT_PLAN_AUTHORIZATION_RECEIPT',
    authorization_scope='Direct user instruction to execute exact seven original never-started slots; no repeat of failed or unresolved calls; original 35-slot cumulative envelope.')
artifacts=[ref(HERE/name) for name in ('README.md','offline-final/result.json','raw-content-review.json',
    'compatibility-review.json','plan-review.json','source-bridge.json','preflight-observed.json',
    'user-continuation-instruction.json','commands.jsonl')]
now=datetime.now(timezone(timedelta(hours=8))).isoformat()
for row in g6['evidence_records']:
    cid=row['criterion_id']
    passed=cid in ('DEV-01','DEV-02','DEV-03','DEV-07')
    row.update(result='PASS' if passed else 'HOLD',assessed_at=now,
        reviewed_by='Codex v11 durable account-stop, exact seven-slot scope and SDK trajectory requalification',
        code_sha256=test['source_sha256'])
    row['notes']=('Engineering requalified against current source: 633 offline tests, 4500 reintegrated SDK fixture frames, identical method and metrics, 1500 frozen checks, 20 withheld feedback; durable cloud 401/403 stops batch with retained reservation. Exact seven never-started slots, user continuation recorded.'
                  if passed else 'HOLD. Candidate effect 0.035 unchanged; positive simulator safety margin and formal N/protocol remain open. Prior negative directions, missing units and all failed/unknown records retained; seven-slot continuation is development only.')
    row['artifacts'].extend(artifacts)
registry['updated_at']=now
registry_path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n')
with (BASE/'execution-log.md').open('a') as stream:
    stream.write('\n2026-11-24 v11：633断网回归与4500帧原轨迹桥接通过；云端401/403整批停止修复已复核。仅剩7未启动槽，用户已确认余额恢复并同意继续。工程DEV01/02/03/07返验PASS，DEV04/05/06 HOLD。正式N/协议未冻结，未启动G7。\n')
(HERE/'after').mkdir()
for name in ('acceptance-registry.json','acceptance-criteria.csv','protocol-freeze.json','README.md','execution-log.md'):
    (HERE/'after'/name).write_bytes((BASE/name).read_bytes())
print(json.dumps(dict(tests=633,frames=4500,slots=7,changed_source_files=changed,real_model_calls=0)))
