# 冻结的方法规范：risk_conditioned_feedback_v1

本规范冻结可实现设计，不声明算法已实现、创新性已证明或效果受支持。目标和单位遵循task-contract；显式设计值见parameters.json，后续更改必须升版、记录理由并失效相关验收。

透明基线T：只做身份/时间/scope合法性检查；有效explicit_preference或behavior_comparison按dimension和direction提交单次有界step，不使用风险/局部可辨识性权重或跨片段共识。它也共享同一动作约束、版本/CAS、去重、只读评价和反馈信息，不能拿带工程bug的旧learner作对照。

候选机制R：对行为反馈，用风险约束下的局部可辨识性和跨片段有符号证据形成提交。不是降低风险阈值来接受偏好，也不是所有危险帧禁学。定义w_e=min(1,contrast_e/0.01)；contrast小于0.01时行为反馈held_uninformative，等于/大于0.01时w=1。本v1本质是二值信息门控，权重写法不构成新的连续估计理论。

对每user、dimension的pending集合B，要求至少2个不同decision_id且2个不同context_group_id，计算g=sum(w_e*direction_e)/sum(w_e)。|g|<0.5为uncertain/等待，不强制推断偏好；否则proposal_delta=step_d*g，clamp至参数界限后提交，原子消费本批全部贡献反馈ID（包含抵消的反向证据），清理pending但保留历史。distinct组由环境程序和episode实例定义，不以反馈方向分组。容量32条，淘汰留expired_not_learned。

explicit_preference是来源独立的明示受控反馈，可在高风险/不可选择时按指定scope直接提出单步更新，不要求局部对比/双组。temporary永不进入长期B，只按有界delta和TTL设置意图；environment不学习；uncertain不提交。模型反思/tuning没有反馈资格。反馈方向0只记no_change，不创建新画像版本。

快慢流程：

```
at source frame t:
  ingest only feedback whose arrived_at <= t and whose target record is complete
  materialize one immutable effective snapshot for fast/planning/RAG
  if decision tick: validated fast proposal -> fixed controller -> common check
  else: hold last valid bias; still recompute controller/check at every source frame
  if held bias has no prior valid source or exceeds 1 second: use bias=0, mark fallback
  persist candidate/final decision, execute env.step(final), persist outcome
  close ended behavior windows and record their evaluation before enabling their feedback

on new feedback / pending evidence threshold / explicit intent:
  bind source, user, original decision snapshot, time, dimension, scope
  build local action contrast from ORIGINAL observed context and allowed controller
  slow proposer returns evidence IDs, constraint assessment, scope, conflict status,
       update_decision(hold/temp/persistent/uncertain), dimension, delta, source version
  deterministic validator recomputes eligibility, counts, g and permitted delta
  reject invented references/facts/values, future/stale/wrong-user proposals
  submit legal proposal through the ONLY committer with expected_version
```

慢层最多每user一个未完成任务；新的反馈合并入pending不并发写。反馈批次触发与风险规划刷新分开：风险规划每2秒最多尝试一次、有效期2秒，风险规划输出无状态写权限。所有真实调用必须先有账本/预算，W0默认0。模型只生成可核验短结论，不收集隐藏思维链。

方向反馈针对当时状态：目标决策的profile_version必须等于提案source_profile_version；否则held_stale_evidence，等待新决策反馈，不将旧方向强套新画像。提案以处理时读取的当前版本计算，提交时再次CAS；一次提交后旧版本pending全部归档为stale，不给重复增权。临时/显式方向反馈也要核对当时版本。该保守规则可能降低反馈效率，应作为限制披露。

慢提案若与规则计算不符拒绝，不用模型自报confidence给证据增权。规则许可并不自动提交：有效慢提案决定hold或提出允许的temp/persistent，因此组织形式可能影响保守/等待和成本；若只有机械JSON转发、透明基线同样好，必须收缩“结构化推理/快慢增益”主张。

机制映射：环境强制动作使行为差异难归因→局部可辨识门控→预期减少错误长期更新→可能错过延迟效果；单片段冲突/噪声→跨context有符号共识→预期保持更稳定→可能更慢/对非平稳目标滞后。身份去重/原子提交/只读边界属于工程正确性，不算新算法优势。

复杂度：每反馈至多2次固定控制器/一维检查计算，pending每维至多32条，汇总O(32)，快层历史64帧；原始证据流式落盘，保留完整成本/失败。没有训练、权重更新、IRL或VLA微调。

反例：无反馈高风险不更新；same feedback多次检索不增票；同决策重复文本不变成两组；一正一负g=0暂缓；两组同向触发一个有界step；强制制动中的明确persistent偏好仍可提交；未知风险的behavior反馈hold；错版本慢提案拒绝；临时赶时间到期恢复。
