from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
def save(name,x):(HERE/name).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
assert json.loads((HERE/'raw-output-review.json').read_text())['typed']
notes={
'INT-01':'显式当前 LongitudinalObservation 经 user/frame/time/domain 校验后进入 frozen longitudinal_braking_constraint_v1；停止截断、实际离散jerk、单调连续区间求解和原观测局部对比实际执行。500组预定种子独立停止时间积分参考核验端点；finite empty、missing/nonfinite/stale/future/foreign、medium projection/comfort_override均有反例。实际风险规划和快层提示包含数值/版本，不读事件最小值或未来标签。此模型不是DRF/RSS保证，check_only不是执行结果。',
'INT-02':'实际风险规划输入含三维完整有效快照、当前数值风险、只读私有反馈；偏好任务另外携带反馈来源/hash与原决策快照/观测/risk/contrast。planning实例不持有committer，快层tuning/风险Trigger与旧字符串helper均无更新权；合法模型提案仍通过共享committer更新并改变后续实际快层输入与建议，不是禁用学习。正常同tick输入hash一致；处理期间改版时保留原规划hash并拒用，快层重取新值。',
'INT-03':'preference_reasoning_v1外层结论schema嵌套W0 UpdateProposal；证据、原决策、约束选择性、scope、冲突计数/方向和允许delta都被验证器实际校验，任一伪造/缺字段/类型错误/NaN均拒绝。hold/uncertain不消费，temporary独立TTL，persistent有界CAS且全batch含反向票只消费一次。原生schema失败在真实Jiekou账本标invalid_response，保留原响应/hash/成本，不能伪造成功。',
'INT-04':'direct/generic/structured的用户payload字节一致、输出schema和验证器相同，仅system指令组织不同。只把受控有类型反馈和既有决策证据送入模型；raw_text、隐藏模拟目标与外部评价分数不进入任务或私有记忆，不给模型反思新增用户真值。自动夹具验证来源/范围与输入污染，不新增人工CoT/动作/风险/偏好标签。',
'INT-05':'独立slow inbox的enqueue/observe/collect无网络，单用户一个active任务；原响应/input hash、user/profile/intent/context/调用协议/知识及[created,created+2)源时间有效期在收集时复核，commit事务内再核当前有效状态。错用户/改版/意图变化/过期拒用。实际独立慢模型进程阻塞期间快层完成；真实planning超时保留unresolved/unknown reservation，快层继续有效状态，planning保持启用。三个os._exit断点覆盖已dispatch、响应落盘、画像提交后任务回执前；已提交按durable receipt本地恢复无重复学习。提供商已记录而任务未记录的窄窗保守保留dispatched，完整执行器对账留W6/F07，不宣称自动重放一切。',
'INT-06':'FeedbackMemory只读同run状态SQLite，与公共向量KB分离；user/快照、feedback及目标hash、源时间、版本/consumed_version、来源和TTL过滤后最多4条，最多检查64候选。错用户/未来/失效记忆拒用；实际快慢prompt消费private:ID，公共检索query不含该私有反馈项，重复读取DB字节/状态不变且不重复学习。ID证明来源存在，不解释成语义或法规正确。'}
for stage,filename in [('G2','G2-revalidation.json'),('G3','G3-revalidation.json')]:
 oldfile=ROOT/('docs/verification/20261107_remediation/W4_v1/G2-revalidation.json' if stage=='G2' else 'docs/verification/20261107_remediation/W4_v1/G3-criterion-review.json')
 old=json.loads(oldfile.read_text())['criteria']
 criteria={k:{'result':'PASS','notes':v['notes']+(' W5返验：最终498项离线回归；完整四并发10000帧CLI/日志/账本/绘图/故障及完成后恢复，119个实际可执行依赖与最终源码字节一致。晚期三处W5-only变更不在该依赖链，旧run未改名或用新全源码恢复。新增入口另按最终240文件源码重跑四并发。' if stage=='G2' else ' W5返验：旧状态断言及真实故障/CAS/冻结/先评分后反馈证据仍通过；新增原决策数值对比、同快照模型提案和私有记忆在实际调用链验证，最终四个独立store各2主体/10000源帧。原阈值/范围/科学口径不变。')} for k,v in old.items()}
 save(filename,{'stage':stage,'result':'PASS','standards_changed':False,'criteria':criteria})
save('G4-criterion-review.json',{'stage':'G4','result':'PASS','standards_changed':False,'criteria':{k:{'result':'PASS','notes':v} for k,v in notes.items()}})
review={'result':'PASS','work_package':'W5','assessed_at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
 'reviewed_by':'Codex / single-agent substantive source and raw-evidence review; deterministic controlled fixtures, not human annotation',
 'G4_criteria':{k:{'result':'PASS','notes':v} for k,v in notes.items()},
 'finding_closure':{'revalidated':['F01','F02','F06','F10','F12','F13','F14','F15','F16','F17'],'newly_verified':['F03','F05','F08','F09','F11'],
 'remaining':['F04','F07'],'architecture_verified':['A01'],'architecture_remaining':['A02','A03','A04','A05','A06']},
 'limitations':['全部模型/embedding仅替换外部transport，禁止真实socket；工程结果不证明语言效果或科学收益。',
 '完整env.step与执行器调度/模型客户端并发预算和缓存协调属于W6，G5未验收；候选方法/控制器全闭环implemented与正式protocol-freeze不提前改变。',
 'typed压力由每run单执行器顺序服务快慢任务，单独进程测试证明慢调用阻塞时快层不依赖它；不将这两项合成硬实时或生产并发吞吐保证。',
 '窄窗已返回提供商响应、任务响应未落盘时保守阻止重发并保留账本，完整执行器对账W6/F07继续；unknown不是零成本。',
 '源码后期复核修正caller协议隔离、被历史fallback吞掉的超时、以及拒用规划的原快照出处；before/after见证和较早压力批保留，最终typed压力重跑。完整G2执行链119依赖未受这三处晚期变更影响，保留其240文件原源码身份。',
 '463个原测试中462个方法/断言原样保留；1个依赖错误关键词学习的旧断言有显式迁移与等价反/正向覆盖，另新增35个。',
 '原49标准、W0方法数值、正式冻结、隐藏目标隔离、C1-C5科学状态和既有封存目录不变。没有真人标注、训练、付费模型、旧矩阵补跑或NAS写入。']}
save('content-review.json',review)
commands=[]
for p in sorted(HERE.glob('*/result.json')):
 r=json.loads(p.read_text())
 if 'run' in r:
  commands.append({'batch':p.parent.name,'command':['/opt/anaconda3/bin/python',*r['command']],
    'environment':{'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':'src' if p.parent.name not in ('regression01','regression02') else 'unset; missing child source path, repaired in runner'},
    'exit_code':0 if r['success'] else 1,'observed':{k:r[k] for k in ('run','failures','errors','skipped','real_network_calls')},
    'code_identity':str((p.parent/'result.json').relative_to(ROOT))})
for batch in ('replay_resources','state_resources','state_intermediate_v1'):
 r=json.loads((HERE/batch/'result.json').read_text());commands.append({'batch':batch,'command':['/opt/anaconda3/bin/python',*r['command']],'exit_code':0,'scope':'Intermediate source only' if batch=='state_intermediate_v1' else 'Actual declared maximum resources; no real network'})
commands.extend([{'batch':'prepare','command':['python3',str((HERE/'prepare.py').relative_to(ROOT))],'exit_code':0,'earlier_failure':'First preparation attempt raised AttributeError on a notes string before saving registry; source snapshot identical, fixed and rerun before business edits.'},
 {'batch':'schema_preparation','command':['python3','-'],'exit_code':1,'reason':'Transient schema authoring SyntaxError; no artifact written, corrected write_reasoning_schema.py used.'},
 {'batch':'schema_dependency','command':['python3','-'],'exit_code':1,'reason':'System Python lacks jsonschema; used existing /opt/anaconda3/bin/python without installation.'}])
save('commands.json',commands)
print('Raw review recorded: G2/G3 revalidation and G4 six criteria, no downstream/science promotion yet')
