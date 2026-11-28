# G3/W4 偏好与反馈状态接口

本实现遵循只读的 [W0 状态契约](contracts/20261107_w0_v1/state-feedback-contract.md)、[方法规范](contracts/20261107_w0_v1/method-spec-frozen.md)及 parameters.json，没有改变维度、步长、共识阈值或正式协议。G3 状态能力仍按本契约执行。G4/W5 已补充 LLM 偏好提案、原观测局部控制对比及私有记忆整合，详见 [整合契约](integration-contract.md)；G5 执行闭环仍未验收。W4 原契约字节保存在 W5/before 快照中。

实际接口为 domain/preference_state.py、domain/feedback.py、infrastructure/state_store.py、application/preference_committer.py、effective_snapshot.py、preference_session.py 和 online_feedback.py。调用图：

```text
显式新建或只读 legacy JSON 导入
  → StateStore（新目录，run owner，SQLite 单一权威）
  → PreferenceCommitter.snapshot（同一读事务内加载长期值及临时意图）
  → PreferenceSession.decide
      → PlanningService.plan(effective_snapshot=同一对象)
      → RAGOrchestrator.run(effective_snapshot=同一对象)
      → ResponsiveGPTService.step(effective_snapshot=同一对象)
      → 保存原始决策及该快照，执行状态明确为未执行

受控 FeedbackEvent → ingest（身份/来源/目标/时序/范围检查）
  → pending 或 received/held/rejected/no_change/expired_not_learned
  → prepare（规则允许的提案）→ 提案者显式批准或 hold
  → commit（再次验证证据与 expected_version）
  → 一个 SQLite 事务：画像版本 + 消费标记 + 临时意图 + 审计 + 提案回执

在线协议：原始决策 → 外部评价器 → fsync 评分日志
  → record_score 时间标记 → ingest → 提案校验与事务提交
```

StateStore 必须由调用者提供真实 run_id；create=True 只允许新文件，已有目录/错误 owner 不接管。只读 owner 旁文件在热日志恢复之前核验。SQLite synchronous=FULL、BEGIN IMMEDIATE 与 expected_version 保护写入；读快照使用显式读事务。JSON 是原文件只读迁移或新路径导出，不能成为第二套权威。画像规范化内容 hash 不含版本和诊断时钟，无内容变化不生成伪学习版本。导出失败不会退回已消费反馈或调用费用。

学习协议与更新规则在首次写能力建立时原子绑定到库元数据；重启省略参数时继承原绑定，显式切换 adaptation/online 或 transparent/risk_conditioned 须使用新 owned run。冻结视图必须使用 read_only 存储能力，不能借冻结名称请求可写句柄。这样在线重启不会因构造默认值跳过先评分门禁。

初始化仅在 initialize/migrate_legacy 中发生，driver_type 不再在推理 step 中重置画像。旧 service.step 的 feedback 字符串、风险 trigger、tuning_suggestion 和 legacy learner 不获得任何长期写权限；allow_profile_update 参数保留签名兼容，但不能绕过提交器。旧 --use_profile_learner 参数不等于接通新方法。正常学习通过显式 FeedbackEvent 与提交器继续工作，不通过关闭新学习路径取得验收。

FeedbackEvent 使用 W0 完整字段；raw_text 只作来源记录，不用关键词或否定词猜 direction。只有 controlled_simulation 有学习资格。重复 (user_id,feedback_id) 同内容返回原状态，同 ID 不同内容拒绝并审计；已消费反馈在重启、重读和重新检索后不能再次增权。未来/错主体/错目标/不支持版本或来源均留理由。行为反馈必须结束目标窗口；缺少可信局部对比或对比低于 0.01 的候选机制证据 hold，不能接受模型自报的对比值为事实。

prepare 可以检查透明规则与风险条件共识规则的允许范围。后者至少两个不同决策和两个不同环境 context_group，使用全部该维 pending 行为证据及固定 0.5 共识阈值；容量为每维 32。当前应用入口对 explicit 反馈给出可批准提案；不自动声称 LLM 已批准。transparent_proposer 是明确命名的透明确定性对照适配器。LLM 提案及局部控制对比从实际观测重算仍是 W5 工作，完整方法的 implemented 标记保持 false。

temporary 在独立 intent 表中存储有界 delta，持久版本/hash 不变，按源时间 [arrival,expiry) 生效；同维取 (arrival,id) 最后一条，不累加。expire/revoke 留审计并恢复长期值。快照顺序是完整长期状态 → 有效临时 delta → 仅填缺省的场景默认 → 参数边界；旧 absolute overlay 拒绝进入新合成规则，显式迁移时只归档 legacy_context。共同动作约束不在此处被偏好改写。

PreferenceSession 是实际决策 tick 的应用入口，接收每主体连续、单调的 source frame/time。context_group 描述环境机制，不能通过换组重置规划限流；重启或换源时钟应由新的会话/运行身份显式处理，不能将 episode 编号或无作用 seed 当独立 context。规划尝试至少间隔两源秒，失败也消耗该尝试间隔；未调度时明确输出 not_scheduled 和空规划消费身份，不复用冒充当前快照的旧结论。快/慢/RAG 均能消费同一不可变快照，真实控制器和 env.step 接入仍在 W5/W6。

frozen_evaluation 的提交器不持有写 capability，StateStore 的读取连接另有 query_only；旧 JSON 仓库和因果 case memory 在冻结评价阶段也拒绝写入。模型请求账本和诊断输出独立保留，不以业务回滚退款。online_predict_then_feedback 独立命名，OnlineFeedbackProtocol 先调用外部评价器并保存原始评分回执，再放行反馈；评分失败、坏日志、未来或其他 run 的回执不能开启学习。评分值和隐藏目标不进入反馈、提案或模型提示；当前评分回归是顺序夹具，不是正式科学终点或真实执行行为证据。

验收入口见 docs/verification/20261107_remediation/W4_v1/README.md。G3 工程证据不替代 G4 的完整慢提案、记忆隔离、风险接口或 G5 的真实执行，也不改变科学 C1—C5 与正式冻结状态。
