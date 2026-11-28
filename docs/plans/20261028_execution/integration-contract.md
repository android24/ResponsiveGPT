# W5 风险、慢层提案与反馈记忆实现契约

实现版本：preference_session_w5_v1 / preference_reasoning_v1 / slow_inbox_v1。数值方法、偏好参数与共同约束仍为 W0 v1；原 49 条验收及 protocol-freeze 不变。本文件记录 G4 的运行接口；W6 的实际执行、恢复与进程资源边界见 [执行契约](simulator-contract.md)。完整阶段状态仍以 registry 为准，G6 正式规模与调用授权没有由工程集成自动取得。

实际入口为 PreferenceSession。当前源帧的显式 LongitudinalObservation 必须有 user、frame、time、gap、双方速度和上一实际加速度，拒绝隐藏字段。缺失或过期保留 unknown，不从旧事件极小值、未来轨迹或模型文本补数。纵向模型提供连续制动距离 shortfall、一维单调约束区间与版本；停止截断后的实际离散 jerk 参与可行性。候选投影造成 medium/comfort_override，A 空保留 best_effort_infeasible。检查本身不执行动作，也不构成 DRF/RSS 或道路安全保证。

每次有效输入组绑定同一不可变快照。快层、风险规划、公共 RAG 查询、私有反馈读取和控制检查使用该快照；提交和长期/临时状态改变后重新物化。处理期间状态变化时快层在请求前重取当前输入、压制旧规划；请求之后变化则保留 stale_decision，不将其记录成可执行的新决策。并发画像与意图在提交事务内再次核对。

实际调用图：

```mermaid
flowchart LR
  O[当前观测与源时钟] --> S[EffectiveSnapshot]
  S --> R[固定数值风险与控制检查]
  S --> K[公共知识检索]
  S --> M[只读私有反馈视图]
  R --> Q[风险规划任务]
  S --> Q
  M --> Q
  Q --> V[用户／状态／协议／知识／TTL 验证]
  V --> F[快层当前输入]
  S --> F
  R --> F
  K --> F
  M --> F
  F --> D[原决策证据落盘]
  D --> A[共同动作检查]
  A --> X[真实纵向 env.step]
  X --> Y[独立评分持久回执]
  Y --> E[延迟到达的有类型受控反馈]
  E --> P[偏好任务：原观测与局部动作对比]
  P --> L[direct／generic／structured 同输入与接口]
  L --> C[结论／提案验证与原子提交]
  C --> S
```

风险规划只获得模型接口和只读输入，没有提交器。快层 risk/tuning 字段和 TriggerManager 安全事件不能更新长期状态。旧 LayeredProfileLearner.apply 返回原状态的拷贝；实际偏好学习经 PreferenceReasoner 和唯一 PreferenceCommitter。裸字符串含否定、模糊或正负文本都不取得学习权限。迁移旧配置时场景值仅补缺省，不再绝对覆盖已保存值；旧 JSON 原件保持原样。

慢偏好任务携带当前完整快照、每个反馈的类型/来源/时钟/范围、原决策快照和原数值观测、风险 hash、控制 bias 与本地对比。raw_text 只保留在来源存储，隐藏评价目标从不进入任务或记忆。局部对比严格采用同一原观测、同一 bias、同一控制器与共同检查器，分别计算三维 ±step，不运行未来轨迹。原手工 scalar 对比接口仅保留旧受控状态夹具兼容，新 Session 不使用它。

输出 schema 见 reasoning-schema.json，嵌套 W0 UpdateProposal 原样保留。证据 ID、约束选择性、反馈 scope、冲突数量/方向和更新 delta 均必须与可核验事实一致；修改任一结论会拒绝提案。hold/uncertain 零更新、不消费证据；temporary 写独立 TTL 意图；persistent 只经有界更新。行为共识必须包含同维度的完整合格 batch，包括相反方向；模型置信度、反思或重复检索不会增加权重。三种推理变体仅系统指令组织不同，用户 payload、输出格式和验证器完全相同。此接口的有效性不等于语言推理质量或科学效果已验证。

SlowTaskStore 是独立的运行任务账本，不是第二个偏好权威。enqueue/observe/collect 不调用模型；显式 worker 的 execute 才执行风险或偏好模型。部署调用者须在 worker 内创建独立 transport/SQLite ledger 连接，不能跨线程复用现有 Jiekou 实例。每用户至多一个 active 慢任务；忙时反馈保留 pending，风险任务完成后优先调度反馈。相同已暂缓证据不自动重发。任务 envelope 采用两秒源时间有效期 [created,created+2)，并复核用户、profile/intent、有效值和上下文；调用方协议与知识身份进入缓存及任务输入 hash，Session 收集与规划采用时再次复核。worker 的模型配置由运行者显式绑定；临时反馈自身 TTL 仍独立校验。这是本实现显式记录的慢任务运行上限，不调整 W0 更新阈值或正式科学标准。队列不以 wall time 猜源时间。

已 dispatched 的未知调用不自动领取/重发，异常保留 unresolved 和原请求账本；该用户慢任务等待明确对账，快层继续当前状态。响应落盘后可无网络 collect/replay；画像已提交但任务回执未提交时，按 immutable proposal receipt 恢复，不重复学习。W6 完整执行器在显式恢复时可凭已校验的请求 scope、原输入与提供商响应 hash，本地重建任务回执而不重发；无完整响应的 dispatch 仍保留 unknown/reservation 并阻断新发送。prepared 且从未 dispatch 的原 attempt 只能经显式恢复授权和 dispatch CAS 继续。这里不声称外部服务请求恰好一次。

公共 KB 仅提供支持知识；私有 FeedbackMemory 从同 run 的 SQLite 只读读取，最多返回四条、最多检查 64 条候选。视图绑定 user 和快照；错用户、未来、旧版本、过期/撤销、无来源或 hash 不符均不进入有效记忆。私有内容不索引到公共向量库；检索不能 ingest 或 commit。引用 ID 只表明存在/来源，不声称语义或法规正确。

W5 原资源证据覆盖单执行器和共享 256 项缓存，保留在封存快照中。W6 新入口使用真正独立的慢任务进程、各 128 项缓存分区及共享全 run 预算，源时间 IO 屏障在当前帧实际执行之后等待。当前实现与资源实测见执行契约及 W6 证据；既有 W5 候选检查本身仍不能替代实际执行或真实模型效果。

复核补充：规划超时没有完整提供商响应时，worker adapter 不接受 PlanningService 的历史 fallback 为正常响应，队列保持 unresolved。版本变化导致重新物化时，consumer_identity 保留原规划输入 hash，planning_advisory_origin_hash 仅在提示真正被采用时存在；不把拒用的旧规划改记为新快照。
