"""Write substantive criterion conclusions only after final raw review succeeds."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import json
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[3]
def save(n,v):(HERE/n).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
raw=json.loads((HERE/'raw-output-review.json').read_text());assert raw['result']=='PASS'
replay=json.loads((HERE/'replay-raw-review.json').read_text());assert replay['result']=='PASS'
final=json.loads((HERE/'final_v4/result.json').read_text());assert final['success'] and final['run']==527
assert json.loads((HERE/'cli-final-verification.json').read_text())['result']=='PASS'
who='Codex / single-agent substantive source and raw-evidence review; controlled simulation, no human annotation'
now=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
notes={
'G2':{
'REL-01':'实际快层/慢层/RAG/embedding/规划缓存使用用户、调用协议、状态内容、知识及模型身份；合法复用和错误隔离均保留。RAG 只记录本次查询与实际复用的 KB 向量来源，不再扫描所有原始历史请求。两进程的 128+128 LRU 分区、KB memo/来源共同淘汰；当前源码的完整新链及原 CLI 均重新实测，未借用旧版本资源 PASS。',
'REL-02':'源时间严格由整数帧/5 得到；反馈先评分后到达、到达延后一源帧，当前主体未再次出现的事件仍保留待见。临时意图左闭右开到期、跳帧与 wall/source 分离、未知与删失原回归仍通过。执行边界 TrafficObservation 另存真实 wall 到达时间，IO 暂停不冒充真实实时控制。',
'REL-05':'主/慢进程持有独立 SDK/SQLite 连接，共享不可变全 run 预算，在 BEGIN IMMEDIATE 中原子检查并占用。14 个实际退出断点验证无首 checkpoint 恢复、原 prepared 单次 CAS 发送、已知原响应本地重放、未知不重试且不清 reservation。完整源帧账本与提供商替身日志逐项一一对应，完整再次恢复新增发送为零。',
'REL-06':'technical_complete/evaluation_valid/claim_supported 分开：300 帧完整夹具可评价但不产生科学支持；10,000 帧末尾不完整 episode 的窗口 censored，evaluation_valid=false。历史 CLI 仍为工程重放；新链所有固定传输替身均 ENGINEERING_ONLY，不把技术完成或无碰撞改作 PRIMARY_READY。',
'REL-07':'最终源码四个独立 run，每 run 两主体、10,000 源帧，主/慢进程合计 RSS、运行临时输出与最终输出均按冻结 1024/512 MiB 核验。历史64、总缓存256、每维 pending32，真实慢进程、当前动作执行及恢复均启用；另重跑原完整 CLI 的四并发最大帧数链。原失败批保留，未缩小帧数或剔除 P1。'},
'G3':{
'PREF-01':'实际服务的风险与自提 tuning 没有长期写权；新执行器只读有效快照。适配唯一写入者仍为 PreferenceCommitter，受控有效反馈经证据/选择性/版本验证后才提交，普通风险流不能转成偏好真值。原498测试完整保留且在新实际轨迹与请求中复核。',
'PREF-02':'三个有量纲偏好坐标沿用 W0 范围和步长；六个同物理初态、各300帧的真实轨迹保存完整 before/after、命令、实际加速度/jerk。仅改变指定坐标可改变有选择余地的行为；正反向有类型反馈及实际快慢/RAG消费原断言仍通过，不把固定传输响应宣称真实语言效果。',
'PREF-03':'临时意图独立于长期参数，TTL/撤销恢复原长期内容 hash，版本与当前有效值共同进入快慢、缓存和执行检查。原半开边界、到达次序、重复与重启用例在最终源码通过；慢提案与 held bias 不能跨用户/episode/版本继续生效。',
'PREF-04':'FeedbackEvent 使用原 W0 schema，run/user/目标决策/来源/时间/维度和范围完整；评分回执属于独立评价数据库。两主体在同一 run 的真实反馈、目标决策与状态逐一关联，raw_text 或风险文本无学习权限。全部模拟反馈明确标 controlled_simulation。',
'PREF-05':'画像版本、反馈消费、审计与提案回执同事务 CAS；已有持久回执的 worker 响应只本地恢复。原存储断点、竞争进程和重复学习回归与新增 after_commit/响应窄窗实际退出共同通过，完整恢复不重复提交或退款。',
'PREF-06':'当前不可变有效快照贯通 service、规划/RAG/记忆、决策与最终共同检查；控制执行前再次校验当前 hash、实际观测及最终动作，拒绝检查后的篡改。真实 env.step 消耗最终命令；旧场景绝对 overlay 不能覆盖新长期值。',
'PREF-07':'frozen_evaluation 先显式初始化再以只读能力执行，实际环境、评分与诊断可运行而画像/用户记忆字节不变。online 协议与更新规则仍原子 pin；独立评分回执先持久化，再开放延迟反馈与提交。正式冻结与科学状态不变。'},
'G4':{
'INT-01':'原固定纵向制动风险、连续可行区间、停止积分与实际 jerk 模型不变；原500组独立数值参考全部仍执行。新纵向环境按冻结三个前车程序真实积分，方法只接收当前观测；无可行/unknown 不改成低风险或安全保证。',
'INT-02':'风险规划没有提交能力，偏好任务必须带原决策快照、原观测与同控制器局部对比，三维有效状态进入实际所有消费者。新独立 worker 只持模型与任务账本，用户提交仍在父进程唯一提交器，未关闭慢任务或合法学习来通过测试。',
'INT-03':'direct/generic/structured 仍共享输入与验证器；结论、证据、scope、冲突和允许提案必须完全匹配。响应 hash/类型不符与伪造中间结论拒绝且成本保留；hold/uncertain 不消费，persistent 才经有界 CAS，temporary 走独立 TTL。',
'INT-04':'模拟目标只由独立评价器持有；所有实际提供商请求与缓存逐项核对目标 canary 不存在。任务只含允许的受控反馈及原决策事实，反思不新增独立真值；真实语言质量与机制收益仍未评价，没有人工标签或人工 CoT 工作。',
'INT-05':'真正独立的慢进程与父进程客户端/账本句柄隔离，单主体最多一个 active 慢任务；有效期与用户/profile/intent/context/protocol/KB 在收集和使用时复核。源时间 IO 屏障明确暂停仿真，不能外推硬实时；已知响应窄窗显式恢复本地重建，未知阻断不自动重发。',
'INT-06':'FeedbackMemory 仍只读当前 run、同主体和有效版本的记录，最多4项、最多64候选，与公开 KB 分离。重复读取不学习；错用户、未来、旧版本、过期、篡改来源拒用。公开 RAG 不索引私有反馈内容；ID 仅证明来源存在。'},
'G5':{
'SIM-01':'完整实际 ResponsiveGPTService 经公开 RAG/数值风险/私有记忆及规划调用，返回严格 ControlProposal；ExecutionService 在每个源帧共同检查，再由真实 LongitudinalEnv.step 改变位置/速度。原生物理记录与原 W0 ExecutionOutcome 两视图、源码/配置/协议身份和完整 gzip 轨迹均逐项读取；不是独立 DiLu 或 mock env.step。',
'SIM-02':'跟车余量、平顺 jerk、进展速度分别有同初态三百帧双水平真实轨迹，保留量纲、范围与完整实际行为。受迫/无选择场景仍受共同约束；正常可行候选不会被无条件制动。该操纵检查不提供真实模型语言收益、偏好学习优越性或一般安全结论。',
'SIM-03':'risk_conditioned 与 transparent 实际服务经同一个数值控制器和执行检查器；原1m/20mps闭合且FASTER等价偏置候选被约束，实际执行值等于 final_action。unknown 有先前加速度时保守制动，缺失先前加速度拒绝 step；空可行集合标 best_effort_infeasible，碰撞/干预/无保证状态保留。',
'SIM-04':'P1/P2 和隐藏目标独立于 learned profile，目标持久在 evaluation 专用目录/SQLite，提供商与缓存无泄漏。目标改变而反馈尚未到达时，可见控制输入不变。反馈绑定原决策/快照、先闭合实际行为窗并持久评分后延迟一源帧；窗口未闭合与尚未对当前主体可见的反馈保留原状态，不伪造负例或零损失。',
'SIM-05':'source、wall、请求延迟、候选/最终动作、预算状态与过期均保留。真实执行边界 wall 时间与源帧钟分开，仿真 IO 暂停明确；跨进程全 run 预算含快/慢/embedding，missing usage 继续占用 reservation 并停止。替身 usage 是工程账本夹具，真实 API 调用为0，没有真实账单或实时性能宣称。',
'SIM-06':'HOLD：零API替身、真实进程故障/中断/恢复及最大范围工程集成已验证；真实小模型 pilot 尚未执行，当前没有实际付费调用授权。不能用固定传输响应替代真实语言效果，也不能据此进入 G6/G7 正式研究阶段。'}
}
for stage,criteria in notes.items():
    report={'stage':stage,'result':'HOLD' if stage=='G5' else 'PASS','standards_changed':False,
        'assessed_at':now,'reviewed_by':who,'criteria':{k:{'result':'HOLD' if k=='SIM-06' else 'PASS','notes':v} for k,v in criteria.items()}}
    save({'G2':'G2-revalidation.json','G3':'G3-revalidation.json','G4':'G4-revalidation.json','G5':'G5-criterion-review.json'}[stage],report)
limitations=['All external transports are deterministic fixtures and sockets are denied; no real language effect or scientific support.',
    'Source time pauses at explicit IO barriers; this is local deterministic simulation, not hard real-time or physical external exactly-once.',
    'Trailing unclosed feedback targets and censored evaluation windows remain in raw evidence; no difficult sample is removed.',
    'Original49 criteria, W0 method parameters, formal freeze and C1-C5 outcomes are unchanged; no paid API, training, human annotation, old matrix or NAS writes.',
    'W7 is the separate engineering closure audit; it is not G7 formal experimentation.']
save('content-review.json',{'result':'PASS','work_package':'W6','assessed_at':now,'reviewed_by':who,
    'findings_revalidated_or_closed':[f'F{i:02}' for i in range(1,18)],'architecture_verified':['A01','A06'],
    'architecture_final_audit_remaining':['A02','A03','A04','A05'],'stage_results':{'G2':'PASS','G3':'PASS','G4':'PASS','G5':'HOLD'},'limitations':limitations})
save('implementation-status-w6.json',{'schema_version':'engineering_implementation_status_v1','source_sha256':final['source_sha256'],
    'execution_integrated':True,'actual_env_step':True,'independent_controlled_feedback':True,'shared_run_cost_and_recovery':True,
    'real_model_pilot':'NOT_EXECUTED','formal_protocol_frozen':False,'G5_status':'HOLD','claim_supported':False,
    'note':'Live implementation status, separate from immutable W0 design-time implemented flags. No freeze or scientific criterion is redefined.'})
peak=max(r['rss_peak_bytes_including_worker'] for r in raw['runs']);size=max(r['output_bytes'] for r in raw['runs'])
(HERE/'README.md').write_text(f'''# W6 执行闭环与恢复验收

实际复核时间：{now}。工程工作包 W6 完成，G2/G3/G4 在最终源码上返验 PASS；G5 的 SIM-01—SIM-05 PASS，SIM-06 HOLD。真实小模型 pilot 未执行，G6—G8 与科学主张没有由本批证据完成。

实际主线已经贯通 ResponsiveGPTService → 严格 ControlProposal → 共同数值检查 → 真实纵向 env.step → 独立 P1/P2 评分 → 延迟反馈 → 唯一状态提交器。原生状态、W0 ExecutionOutcome、原始候选与最终命令、源钟及实际 wall 钟均保留；不存在 mock env.step。

527 项离线回归全部通过，498 项原测试方法/断言原样保留，新增29项；0失败/错误/跳过/真实socket。14类实际进程终止及显式恢复覆盖首检查点前、原请求 prepared、响应已落盘、物理 step、评分、状态提交、慢规划与慢偏好响应。已知只本地重放，未知保留 reservation 并阻断重发；完成后再次恢复0新增调用。

最终新链四并发，每 run 两主体及10,000源帧，合计40,000帧；原完整 CLI 又以同一最终源码四并发各10,000源帧返验。新链主/慢进程合计观测峰值最大 {peak/1024**2:.2f} MiB，最大最终输出 {size/1024**2:.2f} MiB；运行临时文件也计入输出上限检查。均未放宽冻结的1024/512 MiB。源时间在慢任务 IO 屏障暂停，不提供真实实时控制或语言机制收益证据。

长运行每 run 的2,000个原生决策中，1,932个三秒行为窗闭合、68个目标未闭合仍保留。34个episode的固定评价窗共68个：67 observed、1 censored；末尾不足窗口不按零损失计入，evaluation_valid=false。尚未对当前主体可见的反馈保持未交付，不被假装消费。

两个P1 run各有5帧 best_effort_infeasible，原始状态、最强允许制动和非正常成功标志完整保留；不将资源/流程通过解释为所有帧可行或一般安全保证。P1的580条 expired_not_learned 反馈也保留原始内容与状态，没有作为已学习或负反馈重算。

中间失败完整保留：早期恢复的字段顺序身份差异、预算异常被 planning fallback 吞掉；第一次四并发 P1 内存超1 GiB，定位到 RAG 全历史请求扫描与累积来源元数据。最终改为真实向量来源、流式费用遥测及无损日志压缩。v2资源批虽通过，其后增加契约视图和 gzip 导出，未被冒充最终源码证据；最终批按新身份完整重跑。测试兼容错误及 wall 时间比较差异也保留原失败日志。

F01—F17 已逐项返验/关闭，A01和A06有本包工程证据；A02—A05留给W7专项架构终验。W7不是G7正式实验，不能绕过SIM-06。所有历史审计/计划/W0—W5封存文件逐hash不变，原49标准、协议与科学C1—C5保持原状态。

证据入口：[内容评审](content-review.json)、[原始输出复核](raw-output-review.json)、[原CLI原始复核](replay-raw-review.json)、[最终527回归](final_v4/result.json)、[新链资源](execution_resources/result.json)、[原CLI资源](replay_resources/result.json)、[原文件保留检查](immutable-inputs.json)、[最终源码身份](source-identity-v4.json)、[封存清单](manifest.json)。完整请求/响应、SQLite、轨迹与故障前后目录都在本包内；绝对原运行位置通过 relocation-verification.json 映射。

本地入口与格式、时钟、费用及恢复限制见本包 contracts/simulator-contract.md。仅为工程 PASS，没有真人反馈、付费模型、训练、旧矩阵补跑或NAS写入。
''')
print({'result':'PASS','tests':527,'G5':'HOLD','findings':17,'architecture_current':2,'next':'W7 engineering audit'})
