# ResponsiveGPT 全面代码架构审计

审计日期：2026-10-24。对象：当前工作目录中的代码，包括未提交修改与未跟踪源码。
方法标识：responsivegpt_bsse_v30。Git HEAD：245c2c8174022ec93c3a68ff7285f10fdea37116。
HEAD 不能单独代表本次代码；逐文件 SHA-256 保存在本审计包的 module_inventory.json 中。

**2026-10-25 补充：** 本文的强基线部分是架构审计，不是实验完成状态清单。后续已结合本地/NAS 17 个矩阵、460 个作业槽位和原生 DiLu 训练/反思/留出产物完成[实验流程联合审计](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_experiment_pipeline/README.md>)。DiLu 原生小规模训练、一次记忆批准入库和两个留出 seed 的前后比较已经实跑，不能读成仅有工具未执行；但这仍不是反思收益或原模型数值复现的证明。当前源码与本报告盘点的 161 份源码哈希一致。

## 1. 结论与问题优先级

**当前工程是“以固定窗口轨迹回放为主的 LLM 决策反馈与实验平台”，不是已经完成车辆控制闭环的自动驾驶系统。**

主干模块实际接入了数据适配、物理风险计算、RAG、快慢思考、画像更新、强基线隔离、实验矩阵、断点恢复与统计分析。问题不在于“所有模块都是空壳”，而在于部分模块接口、评价时钟、缓存身份和业务语义尚未一致。

本轮只新增审计文档、源码清单、离线复现脚本和验证记录；未修改业务代码、配置、轨迹、NAS 实验结果，未发起模型请求。329 项现有 Python 测试全部通过，但以下补充审计暴露了现有测试未覆盖的问题。

| 编号 | 优先级 | 发现 | 证据等级 | 主要影响 |
|---|---|---|---|---|
| F1 | P1 | Planning 独立缓存不区分模型、seed 等生成身份 | 合成离线复现 | 跨模型与重复实验可能复用错误规划 |
| F2 | P1 | Planning 评价使用行数窗口，未对齐预测秒数；稀疏模式还有索引错位 | 合成离线复现 | 慢思考质量与消融结论 |
| F3 | P1 | inD 缺少相对速度列时，把速度差模长当作接近速度 | 合成离线复现 | 特定输入下风险、触发、基线和评价共同偏移 |
| F4 | P1 | 学习后的基础画像会被场景绝对值覆盖 | 合成离线复现 | 个性化学习是否真正进入决策 |
| F5 | P2 | LLM 缓存命中分支覆盖原始无效引用统计 | 合成 runner 分支复现 | RAG 幻觉引用率与缓存对照 |
| F6 | P2 | 全运行逐帧大对象常驻内存，恢复时整份日志读入 | 静态调用链确认 | 大矩阵内存与启动时间，尚未做压力定量 |
| F7 | P2 | 旧 CLI 与新 service 契约脱节，默认画像路径也有异常 | 路径复现与静态确认 | README demo、旧入口可维护性 |
| B1 | 边界 | guardrails 是建议/日志，主回放不执行车辆动作 | 静态调用链确认 | 不能直接声称改善实际驾驶安全 |
| B2 | 边界 | 当前 RAG grounding 仅校验证据 ID，法规模块为内部规则库 | 源码与知识库清点 | 不能直接声称法律判定正确 |
| B3 | 边界 | 离线 DiLu 是适配基线，不等于原生闭环复现 | 显式协议与入口确认 | 基线任务与指标可比性 |
| D1 | 维护 | 多入口、类型契约漂移、未接入类与旧代码共存 | AST 与调用点核查 | 理解成本、后续回归风险 |

P1 表示应在新的正式对比实验前处理或明确隔离；不表示历史所有实验自动失效。影响必须按实际配置、代码版本、输入文件和缓存命中情况逐项追溯。

## 2. 范围与验证边界

- 全量 AST 盘点：161 个 Python 模块、37,389 行源码、79 个类、1,071 个函数/方法定义；行数包括注释与空行。
- 语义审读：主入口、装配、runner、适配器、风险计算、RAG、画像学习、planning、基线、日志、矩阵、验证、统计与 NAS 边界。
- 已运行：21 个 Python 测试文件中的 329 项测试；禁用 socket 连接，模型响应由测试替身提供。
- 已补充：规划跨模型缓存、规划评价窗口、缓存引用统计、画像覆盖、inD 相对速度、相对路径画像六组探针。
- 未执行：真实 API、真实 Ollama 推理、全部 NAS 结果重新聚合、全量轨迹重扫、浏览器测试、模拟器正式评测、外部依赖安全扫描。
- 静态导入图包含函数内部导入；“没有静态引用”不是动态不可达或可以安全删除的证明。
- 本文不是 A 会录用保证，也不将“测试通过”当作论文性能证据。

审计附件：
- [完整模块清单](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_code_architecture/MODULES.md>)
- [结构化清单与源码哈希](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_code_architecture/module_inventory.json>)
- [离线验证结果](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_code_architecture/verification.json>)
- [测试日志](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_code_architecture/offline_verification.log>)
- [可重复审计脚本](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_code_architecture/audit_snapshot.py>)

## 3. 整体架构

| 层 | 文件数 | 行数 | 类数 | 当前职责 |
|---|---:|---:|---:|---|
| domain | 6 | 1,257 | 12 | 场景、画像、证据、触发事件、提示构造与决策规范化 |
| application | 22 | 3,861 | 18 | 单次决策、规划、画像更新、预算、记忆与基线协议 |
| infrastructure | 19 | 2,624 | 20 | 模型传输、嵌入、知识库、缓存、JSON 画像存储 |
| rag | 9 | 922 | 2 | 查询、重排、证据包、引用校验与统计 |
| interface | 31 | 9,959 | 9 | CLI、装配、轨迹适配、episode 执行、旧入口与图表 |
| evaluation | 24 | 2,004 | 9 | 风险代理指标、行为、planning、动作比较与日志 |
| experiments | 49 | 16,762 | 9 | 数据审计、矩阵、抽样、统计、基线训练、验收与导出 |
| 根包 | 1 | 0 | 0 | 包标记 |

**目录具有分层意图，但不是严格的依赖倒置架构。** 例如 application.baselines 导入 interface.llm_call_policy；service 依赖 infrastructure 的具体类型；部分 evaluation 工具依赖 experiments。因此理解工程应优先看真实调用链，不能只按文件夹名称判断职责。

~~~mermaid
flowchart TD
    Config["实验 JSON / CLI 参数"] --> Matrix["run_matrix: 展开作业、指纹、子进程、恢复"]
    Matrix --> Entry["run_ablation"]
    Entry --> Builder["experiment_builder: 装配服务与运行目录"]
    Builder --> Runner["runner_core: episode 生命周期"]
    Data["summary CSV + 固定窗口多车 clip"] --> Adapters["事件索引与逐帧适配器"]
    Adapters --> Runner
    Runner --> Obs["当前帧输入隔离 + 物理风险"]
    Obs --> Budget["BudgetGovernor"]
    Budget --> Slow["PlanningService: 同步低频调用"]
    Slow --> PM["PlanningMemory: 原始帧时钟与有效期"]
    PM --> RAG["RAGOrchestrator"]
    KB["法规/案例/场景/安全/策略知识"] --> RAG
    Obs --> RAG
    RAG --> Gate["LLM 调用门控"]
    PM --> Gate
    CM["CausalCaseMemory: 先前完成的其他 recording"] --> Gate
    Gate --> Fast["ResponsiveGPTService"]
    Gate --> Hold["复用决策 / 物理回退 / 非 LLM 基线"]
    Fast --> Learn["TriggerManager + LayeredProfileLearner"]
    Learn --> Profile["runtime_profile"]
    Profile --> Fast
    Fast --> Logs["逐帧日志 + episode 汇总 + checkpoint"]
    Hold --> Logs
    Logs --> Eval["验证、加权估计、显著性、论文表图"]
~~~

图中慢思考到快思考的箭头是真实信息流，但当前不是两个并行线程；同一帧可能等待 planning 返回之后才执行 reactive。

## 4. 一次实验的真实业务流程

主要证据：[实验装配](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/experiment_builder.py:249>)、[执行主循环](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/runner_core.py:768>)、[矩阵调度](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/experiments/run_matrix.py:300>)。

1. config_loader、dataset_registry、experiment_matrix 和 JobSpec 把实验配置展开为数据集、画像、方法、RAG、planning、调用策略等组合。
2. experiment_fingerprint 记录代码、参数、数据与相关资产身份；run_matrix 使用独立子进程按作业执行，并区分进程完成、执行有效、质量门通过。
3. experiment_builder 解析基线协议。非 full 方法会强制关闭不属于该基线的模块；每个作业有自己的初始/运行/最终画像。
4. event_adapter 读取 summary 的事件与 clip 索引。episode 模式读取 clip 的多帧轨迹；batch 模式使用事件摘要，不是等价的在线实验。
5. episode 输入隔离移除整段最小 TTC、事件类别、事件时长等回顾性字段；保留选定 ego/交互目标这一采样条件。不是从开放道路实时发现目标的系统。
6. 每帧计算 TTC、THW、DRAC、DCPA、恒速外推最小距离与综合风险；确定 approaching/conflict/recovery/stable 阶段。
7. BudgetGovernor 根据请求数、token 和时间使用情况调整调用参数。PlanningService 按源帧间隔/风险/过期状态决定是否运行。
8. PlanningMemory 仅让有效规划进入本帧；独立的 CausalCaseMemory 检索先前完成、不同 recording 的案例摘要。
9. RAGOrchestrator 构造本帧查询，检索并重排知识，形成 evidence_pack。该步骤在 reactive 是否调用 LLM 的门控之前。
10. llm_call_policy 根据风险变化、证据变化、规划变化、过期、novelty 等决定调用。动作基准分支改用固定源帧节拍，保证 full 与 DiLu 对齐。
11. 成功调用 service 后生成决策、评估触发器、在允许阶段更新画像；未调用时使用旧决策、物理回退或非 LLM 基线。
12. runner 校验证据引用、记录实际来源与指标，完成 episode 汇总、案例记忆更新和原子 checkpoint。
13. 实验结束后做汇总、验证、设计加权与统计；NAS 包装器负责本地暂存和校验后同步，不是新的推理算法。

**两个容易混淆的概念：**

- llm_call_policy 的“触发”决定本帧要不要问 LLM；TriggerManager 的 TriggerEvent 在获得决策后产生，用于反馈/画像/约束建议。它们不是同一个触发器。
- “画像反馈闭环”存在；“动作改变车辆状态再反馈”的物理闭环不在三数据集回放主线上。DiLu 模拟器另有独立闭环入口。

## 5. 数据与风险模块

### 5.1 数据入口

| 数据集 | summary 的角色 | sequence 的角色 | 主要类 |
|---|---|---|---|
| highD | 高风险强交互候选事件索引 | clips_multi_fixed_window 内逐帧多车状态 | HighDEventAdapter / HighDClipSequenceAdapter |
| inD | all_risk_events_v4 事件索引 | output_ind_risk_v4 场景窗口 | InDEventAdapter / InDSceneSequenceAdapter |
| rounD | all_high_risk_events_summary 事件索引 | output_high_risk 多车窗口 | RoundEventAdapter / RoundClipSequenceAdapter |

这些是你已有候选池及固定窗口，**并没有因为窗口中出现低风险帧就变成额外添加的 normal-case 数据集**。前后补齐窗口可以包含接近、冲突与恢复阶段；事件标签与逐帧风险不必全为正。

当前多车支持也有边界：traffic_observation 带入多对象，但 FrameSafetyMetrics 主要针对 SceneState 中的 ego 与单个目标；DiLu 文本描述最多选择最近 9 个其他对象。因此“多车输入”不等于已经对所有车辆组合做完整风险聚合。

适配器遇到 ego/目标缺失会跳过部分帧，且不同数据集的缺失处理不完全一致。frame_selection=all 表示遍历适配器产出的所有有效帧，不保证原始 CSV 每个帧号均产生决策。需要区分 raw frames、usable frames、selected frames、native decision ticks。

证据：[适配器工厂](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/adapters/adapter_factory.py:61>)、[多对象观测](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/adapters/traffic_observation.py:33>)、[输入隔离](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/online_inputs.py:17>)。

### 5.2 风险与标签

- safety_metrics 是一个包，负责确定性物理代理指标；future_risk 是当前状态的恒速外推，不是读取未来真实轨迹。
- classification、ind_labels、round_labels 与 runner 中的标签推导用于事件级风险比较。
- alignment 对比模型风险警告与物理风险；behavior 衡量响应延迟、决策翻转等。
- 同一物理阈值可能既是 rule_only 的决策依据，又是 alignment 的参照，因此该指标可以评价一致性，但不能独立证明超越规则的驾驶能力。
- is_potential_violation 混合了潜在风险/违规警告语义，不能默认视为经过法条核验的违法标签。
- global_safety 描述输入轨迹的危险程度；在不改变轨迹的回放中，它不是模型控制后的安全结果。

证据：[物理风险计算](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/evaluation/safety_metrics/frame_metrics.py:69>)、[风险一致性评价](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/evaluation/safety_metrics/alignment.py:35>)。

## 6. 个性化模块

~~~mermaid
flowchart LR
    Template["画像模板"] --> Base["运行基础画像"]
    Base --> Scene["scenario_bias / scene_preferences 覆盖"]
    Scene --> Prompt["当前决策提示"]
    Prompt --> Decision["LLM 决策"]
    Feedback["预设或外部反馈文本"] --> Triggers["TriggerManager"]
    Decision --> Triggers
    Triggers --> Learner["LayeredProfileLearner"]
    Learner --> Base
    Triggers --> Advice["guardrails 建议与日志"]
~~~

| 模块 | 实际作用 | 不应误解为 |
|---|---|---|
| JsonProfileRepository | 保存分层 JSON 画像，区分模板和运行副本 | 训练后的 LLM 权重 |
| materialize_profile_for_scene | 按场景生成本次提示使用的画像 | 自动学习场景偏置 |
| TriggerManager | 根据物理量、模型警告、历史和反馈产生规则触发器 | 独立的人类偏好识别模型 |
| LayeredProfileLearner | 规则增减参数，融合可选 tuning_suggestion，归一化截断 | 梯度微调、RLHF 或已求得最优策略 |
| 画像 adaptation/evaluation 协议 | 适配阶段更新，评价阶段冻结，并隔离反馈 | 真实受试者实验 |
| offline_profile_utility | 物理风险与动作文本的代理效用 | 实际通行时间、舒适性或人类满意度 |

主线画像更新只发生在成功执行 service 的时刻，不发生在所有 held frames；因此调用节拍也会影响学习机会数。当前 planning 接收 driver_type 和反馈，但不直接接收完整的更新后画像。RAG 读取基础画像，reactive 使用场景物化画像，两者可能并不一致。

F4 的复现说明：aggressive 初始 risk_sensitivity=0.2，20 次合成 compliance trigger 后基础值达到 1.0，但 highD 场景实际画像仍为 0.2。**这不是“所有驾驶风格完全相同”的证明，而是“基础画像日志不能代表模型真正看到的画像”的明确证据。**

risk_memory_decay 目前被初始化和截断，但没有实现按时间遗忘；Trigger TTL 也没有让持久画像更新自动恢复。高风险频繁触发容易产生单向保守化，不能单凭参数发生变化声称学到了驾驶人偏好。

证据：[画像更新](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/layered_profile_learner.py:121>)、[场景覆盖](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/infrastructure/profile_loader.py:36>)、[service 的实际顺序](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/service.py:75>)。

## 7. 快慢思考与缓存

### 7.1 快慢思考

| 部分 | 输入 | 输出 | 生命周期 |
|---|---|---|---|
| Reactive | 当前场景、场景画像、物理指标、证据、有效规划提示 | JSON 风险/动作建议；可选原生 action_id | 门控命中时调用 |
| Planning | 历史场景/安全/决策摘要、当前安全快照、driver_type、反馈 | 风险预测、策略、快速提示、有效期 | 低频调用，每个 episode 独立记忆 |
| PlanningMemory | 已验证规划与原始帧号 | fresh/stale 状态与紧凑提示 | 过期抑制，不延长旧规划有效期 |
| BudgetGovernor | 已用请求/token/时间 | 放宽刷新间隔、改变检索预算等 | 作业内预算策略 |

有效期保护已经实现，不能再说“planning 完全没接入”。但同步执行意味着 planning 请求耗时会阻塞当前 reactive；“实时”“快线程”不能只依据较少 token 或较低调用频率得出。

planning_context、planning_prompts、planning_formatter 提供上下文和历史压缩；不是另一个轨迹规划控制器。当前慢思考不直接消费当前帧 RAG 证据包，主要是慢思考结果辅助 reactive 与 RAG 查询。

### 7.2 五种不同缓存/复用

| 机制 | 当前实现 | 关键限制 |
|---|---|---|
| Ollama 嵌入缓存 | 文本嵌入的内存缓存，可选磁盘 | 主装配未传磁盘缓存目录；不是分词缓存 |
| LLM exact cache | 按完整提示、模型、seed、transport 等缓存结果 | 是响应复用，不是每次重新生成 |
| RAG evidence cache | 查询、检索器身份、画像等组成 key | 含 frame_index，跨帧复用有限；门控前仍需检索/查缓存 |
| Planning output cache | 规划提示对应的验证后结果 | F1：未纳入模型与 seed |
| Held decision / PlanningMemory | 沿用旧决策或尚未过期的规划 | 不计为新的独立模型生成 |

未发现主路径实现独立的 tokenizer/KV-cache 优化模块。tiktoken 的局部用途与 provider cached_tokens 统计不等于工程实现了“分词缓存算法”。

token 预算根据已返回 usage 检查，单次请求可能超出剩余额度；它是软额度，不能作为金额硬上限。请求次数预算与 token 预算应分别报告。

## 8. RAG 与三类记忆

### 8.1 当前检索确实参与推理

真实链条：

~~~text
KB JSON
  -> KnowledgeDoc / KnowledgeBase
  -> HybridRetriever: 嵌入相似度 + 元数据 + 优先级
  -> RAGOrchestrator: 本帧查询、缓存、检索
  -> evidence_reranker
  -> evidence_pack: 数量/字符预算与类型多样性
  -> ResponsiveGPTService: 注入 prompt
  -> used_evidence_ids
  -> grounding_validator / rag_metrics
~~~

语义查询已传到 retrieve_docs_for_rag；不能以 SimpleVectorStore 没有被使用来推断整个 RAG 无效。主 RAG 使用 HybridRetriever 自己的向量评分，不依赖那个旧类。

本地默认知识库清点：law 27、case 56、scenario 46、safety 6、policy 7，共 142 条。27 条 law 的 jurisdiction 全部是 internal_experimental_rule，来源为手工规则库/通用原则。这里只描述本地资产，不对现实法律作判断。

当前 grounding 通过证据 ID 集合判断是否有效，并根据引用数量赋予 support level；它不检查推理是否被条文支持、条文是否适用于道路/司法辖区、案例是否真的相似。evidence_pack 保存 source/jurisdiction 等信息，但提示格式未完整呈现这些适用条件，类别优先挑选也不能替代相关性验证。

所以当前可以说“实现了检索增强及引用可追踪”，不能仅凭 grounded_decision_rate 接近 1 就说“解释正确、法规遵从性提高”。

证据：[RAG 编排](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/rag/rag_orchestrator.py>)、[检索接口](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/infrastructure/hybrid_retriever.py:305>)、[引用校验](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/rag/grounding_validator.py:1>)、[默认法规模块](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/data/kb/law.json>)。

### 8.2 不要把三种记忆混成一个模块

| 组件 | 数据 | 写入方式 | 本轮确认的隔离 |
|---|---|---|---|
| 静态知识 RAG | law/case/scenario/safety/policy JSON | 外部维护知识库 | 检索与 prompt 注入 |
| CausalCaseMemory | 先前 episode 的物理风险、决策、规划摘要 | episode 完成后 | 主 runner 强制排除同 recording；不直接写入真值标签 |
| DiLuMemory | 冻结种子中的场景、推理、动作与嵌入 | 单独导入/构建流程 | 嵌入身份、记忆来源、训练/评价检查 |

CausalCaseMemory 使用结构化相似性，不是 DiLu 的向量 few-shot 记忆；PlanningMemory 则仅保存短时规划，更不是上述长期案例库。

## 9. 强基线与独立闭环

主要证据：[基线协议及控制器](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/baselines.py:58>)、[离线 DiLu 服务](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/dilu_baseline.py:98>)、[独立原生入口](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/experiments/run_dilu_native.py:226>)。

| 方法 | 实际路径 | 能合理比较什么 |
|---|---|---|
| rule_only | 物理阈值 -> BaselineController | 风险代理与反馈决策一致性 |
| trigger_only | 物理阈值 -> TriggerManager -> 警告升级 | 规则触发器带来的响应差异 |
| simple_risk_model | 固定特征 -> 标准化逻辑回归；支持 recording 分组 OOF | 有独立监督与正确切分时的风险识别 |
| rule_case_memory | 规则 + 已完成案例摘要 | 规则记忆作用的消融 |
| DiLu-style | 当前多对象描述 -> 向量 few-shot -> 固定提示 -> 离散动作 | 同观测、同节拍、同动作空间的离线动作比较 |
| ResponsiveGPT-full | RAG + 可选 planning + 画像 + 触发/反馈 | 全系统及模块消融；可选动作输出 |

当前配置名是 simple_risk_model，不应将“simple_ml”当作另一个已独立实现的算法。

非 full 基线通过 baseline_protocol 强制隔离 RAG/planning/画像学习等模块，避免名为 rule_only 却调用 LLM。simple 模型验证训练/验证/评价 recording 不重叠；正式监督另有标注来源检查，规则伪标签诊断不能替代独立监督基线。

离线 DiLu 的动作空间为 1/3/4，原因是轨迹数据没有经验证的车道拓扑；未假装拥有原生五动作完整场景。其 risk_level=unknown、is_potential_violation=None，并明确 risk_classification_available=False，不能把动作硬转换为风险标签去计算同一 F1。

离线 DiLu reflection 标明 unavailable_no_closed_loop_outcome。真正接入环境 step、碰撞/成功结果和反思候选的，是 dilu_closed_loop、run_dilu_closed_loop、run_dilu_native 的独立路径。原生版本校验与替代模型配置已有工具，但本轮未重新执行外部仓库/模拟器验收，不声称与官方行为已经百分之百等价。

## 10. 实验与评价平台

### 10.1 模块组

| 业务模块组 | 主要模块 |
|---|---|
| 数据可用性与覆盖 | episode_data_audit、full_pool_census、full_pool_deterministic_scan |
| 配置与抽样 | experiment_content_audit、stratified_sampler、sequential_evaluator、sequential_stopping、dense_sparse_calibration |
| 作业执行 | config_loader、dataset_registry、experiment_matrix、job_spec、run_matrix |
| 身份与恢复 | experiment_fingerprint、analysis_provenance、runner checkpoint、validate_runs |
| 汇总与统计 | aggregate_runs、aggregate_shards、weighted_estimator、statistical_tests |
| 表图与案例 | make_paper_tables、report_writer、paper_figure_plotter、timeline/top-k 工具 |
| RAG 与输入审计 | rag_evidence_audit、backfill_rag_metrics、audit_risk_inputs、audit_action_inputs、audit_planning_quality |
| 简单监督基线 | prepare_baseline_features、baseline_supervision、train_simple_risk_model、train_grouped_risk_model |
| 动作标注与评测 | prepare_action_annotations、prepare_action_review_ui、annotation_progress、export_action_predictions、action_benchmark |
| DiLu 资产与兼容 | fetch/verify/import/export/build_dilu_*、run_dilu_closed_loop、run_dilu_native |
| 技术验收与模型配置 | action_pilot、backbone_profiles、probe_action_backbone、cross_family_actions、dilu_native_comparison |
| NAS 与续跑包装 | run_matrix_nas、continue_action_acceptance、update_profile_results_package |

这些工具并非每次运行都会执行。“源码存在”“配置能展开”“作业完成”“统计证据充分”是四个不同状态。本轮不把任何阶段自动标记为论文完成。

### 10.2 核心产物

| 产物 | 业务含义 |
|---|---|
| config.snapshot / job_manifest / job_fingerprints | 本次实验计划与来源身份 |
| job_status / matrix_execution | 作业启动、结束、失败与未启动状态 |
| config / initial_profile / runtime_profile / final_profile | 单作业配置与画像状态 |
| decisions.jsonl | 逐帧决策、来源、输入、证据和物理量 |
| frame_metrics.csv | 用于分析的逐帧指标投影 |
| episode_summary.jsonl | 每个窗口的汇总 |
| rag_trace / planning_trace / trigger_trace / profile_trace | 各模块的解释与状态轨迹 |
| episode_checkpoint.json | 已完成事件、画像、usage 和协议状态 |
| 汇总 CSV / 显著性表 / provenance | 跨作业统计及可追溯来源 |

checkpoint 以 episode 为恢复边界，不是远程 API 的幂等事务。进程在 episode 中途被强制结束，外部已发生费用与最后一次 checkpoint 之间可能有差距；续跑不等于自动保证零重复费用。

### 10.3 统计能力与边界

已经实现设计加权、配对比较、recording cluster 层级处理、bootstrap 区间、部分 Holm 校正、画像 order-seed 分析与数据覆盖门槛。是否有效取决于输入身份、配对、权重和实际独立单元，而不是函数数量。

要特别区分：
- summary 的逐帧统计与 native LLM 决策统计。
- adaptation 与 evaluation；旧 rag_evidence_audit 逐行读 rag_trace，而该 trace 未写 experiment_phase/decision_source，不能直接当作“评价阶段原生生成”的表。
- 事件级风险标签、逐帧风险代理、人工可接受动作、闭环驾驶结果。
- technical acceptance 与正式性能推断。
- critical 帧选择是回顾性 top-risk 抽样，不能直接替代全窗口在线节拍结果。

## 11. 问题详情与验收条件

### F1 · P1 · 规划缓存缺少生成身份

位置：[planning_service.py](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/planning_service.py:70>)。

缓存 key 只有 cache_version、system、user。CLI 默认共享规划缓存目录；切换模型、seed、transport 或输出配置时，只要规划提示相同就可能直接返回旧结果，绕过下层已有模型隔离的 LLM cache。

离线复现：合成模型 A 调用 1 次；切换为模型 B 和另一个 seed 后，B 调用 0 次、cache_hit=true、返回 A 的规划提示。

建议：统一生成身份的缓存命名空间，记录实际生成模型、provider/transport、seed、token 上限及协议；隔离或失效旧缓存。验收至少覆盖改模型、改 seed、同身份复用三个情况。显式禁用 planning cache 的历史验收不因这一缺陷自动受影响。

### F2 · P1 · 规划质量评价的时钟与样本不对齐

位置：[planning_quality.py](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/evaluation/planning_quality.py:7>)、[runner 调用处](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/runner_core.py:2635>)。

默认 horizon=10 是列表行数，起点还包含当前帧；与规划 time_horizon_s=3 不一致。critical 模式的 planning_records.frame_pos 保留原序列位置，frame_metrics_list 却只有筛选后的行，可能越界后被当作“未来无风险”。末尾不满窗口也未做删失处理。

合成复现：25 Hz 下第 50 帧发生风险，3 秒 high 预测被默认 10 行窗口判成 FP；原位置 50 对 3 行稀疏列表同样得到 FP；仅一帧的截断窗口也进入负例计数。

建议：源帧/时间戳统一窗口、排除当前帧或明确 nowcast 任务、覆盖检查与删失标记、统一风险定义；将独立 planning 审计中的口径整合到正式汇总。验收覆盖密集、缺帧、稀疏、尾部截断，且报告有效窗口数量。不是删除 planning 功能。

### F3 · P1 · inD 相对速度 fallback 丢失方向

位置：[ind_scene_sequence_adapter.py](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/adapters/ind_scene_sequence_adapter.py:147>)。

schema 接受不含 rel_speed_to_ego/rel_speed 的输入。fallback 使用速度差的模长，恒为非负，但下游将正值解释为正在接近。

合成复现：ego 在 x=0 静止，目标在 x=10 以 +10 m/s 远离。正确径向接近速度为 -10；适配器输出 +10，TTC=1 秒且 unsafe_ttc=true。

建议：使用位置差与速度差的投影定义有符号接近速度；必要时对二维交叉场景停用一维 TTC，优先使用明确的二维碰撞代理。先检查真实数据缺列/空值比例，再判断历史影响，不能据此宣布所有 inD 结果错误。

### F4 · P1 · 基础画像与有效画像不一致

位置：[profile_loader.py](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/infrastructure/profile_loader.py:36>)、[service.py](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/service.py:90>)。

scenario_bias 的标量值直接覆盖 global 字段，可能掩盖已学参数；日志主要记录更新后基础画像，不是本帧送入提示的有效画像。长期偏好和短时安全调节混在同一持久参数上，又缺少实际遗忘机制。

建议先明确场景项是“绝对覆盖”还是“偏置”，记录 base/effective/delta 三种状态；再决定有界偏置或临时安全状态的行为设计。验收应证明在同一可行动作安全集合中，偏好更新能进入提示和决策；危险帧上不同风格都采取安全动作不是失败。

该项是方法行为变更，不能静默用旧画像实验作为修改后的效果证据。

### F5 · P2 · 缓存命中后原始引用错误被抹掉

位置：[runner_core.py](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/runner_core.py:2375>)。

前面先 validate raw、再 repair；后面的 decision_source != "llm" 包含 llm_cache_hit，于是又拿修复后的 decision 覆盖 grounding。原始无效引用消失，而 raw_invalid_count 声称统计原始尝试。

同一合成 runner 场景注入 6 个无效原生回答：fresh 分支报告 6，模拟 cache-hit 分支报告 0。该探针控制来源标记以隔离分支行为，不是一次实际模型性能评测。

建议原始 raw_grounding 不可变，并区分新生成/缓存/held；两种原生来源对同一原始回答应得到相同的引用正确性统计。引用修复后的零错误不能代表模型从未编造引用。

### F6 · P2 · 全量帧记录常驻内存

位置：[runner_core.py](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/runner_core.py:2513>)、[恢复日志读取](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/runner_core.py:1339>)。

global_frame_records_for_rag 保存完整 frame_record，含 scene、多对象、画像、证据、规划等，直到作业结束；恢复还会整份读取 decisions.jsonl。它不只是少量计数器。

大窗口/全量矩阵内存随总帧数增长。当前没有测量它是否就是某次“卡住”的直接原因，不能把它写成已经证实的 OOM。

建议把 RAG/规划新鲜度/动作翻转统计改为增量累加或日志流式扫描，保留所需的最小状态。先做固定合成输入的内存曲线与输出等价测试，避免为省内存改变指标含义。

### F7 · P2 · 旧 CLI 没有跟随当前 service 契约

位置：[cli.py](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/cli.py:118>)、[画像存储](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/infrastructure/profile_repo.py>)。

默认 driver_profile.json 的 dirname 为空，创建目录会 FileNotFoundError；CLI 没有调用 RAGOrchestrator/传 evidence_pack；service 返回 dict 触发器和 guardrails，而 CLI 继续读取 __dict__。

建议将 demo 收敛为主装配的薄封装，或明确归档并移除正式运行指引。不要让两个入口分别维护服务对象和参数。验收用无网络替身跑通 demo，并断言证据真实注入。

## 12. 未接入与历史代码清单

| 项目 | 本轮证据 | 建议 |
|---|---|---|
| SimpleVectorStore | 全 src 未发现该类的加载使用；主 RAG 自有评分路径 | 旧实现候选，确认外部脚本后归档 |
| KnowledgeChunk | 类未发现加载使用；同文件 normalize_doc 活跃 | 不要整文件删除 |
| domain.ports.VectorStore / ChatModel / ProfileRepository | 静态接口未被实际消费 | 统一契约时接入或移除；不是运行功能 |
| domain.ports.Embedder | HybridRetriever 实际使用的类型接口 | 保留，不属于上述未接入类 |
| module_factory / rules / kb_exporter | 全 src 无入向 import，部分可能是外部手工工具 | 明确工具入口，核对外部消费者后处理 |
| TriggerStateStore | CLI/legacy 使用；主 builder 明确置 None；未发现 get_active/tick_episode 消费 | 不计入当前论文机制，不急于删除旧兼容 |
| LayeredProfileLearner._apply_profile_delta | 未调用；当前故意避免 proposal 与 trigger 双计数 | 标注弃用或移除，不能擅自重新接入 |
| legacy batch/episode 入口 | 独立旧流水线 | 与主 runner 区分，先做迁移再归档 |
| NullRetriever / NullTriggerManager / NullProfileLearner / NoOpLLM | 消融与基线装配实际使用 | 不是“没用的类” |
| SafetyThresholds、FrameSafetyMetrics、StepResult 等数据类 | 主链传递对象 | 不能以没有复杂方法判为无用 |

StepResult 仍把 profile/rules 标注为旧 DriverProfile/RetrievedRule，而主服务实际使用分层 dict/list[dict]；部分 ports/retriever 注解同样落后。这类契约漂移是旧 CLI 出错的结构性原因。应先统一类型与边界测试，再清理实现，不建议直接批量删类。

## 13. 与论文目标的对应关系

| 目标 | 已有实现 | 尚不能从当前实现直接推出 |
|---|---|---|
| 高风险强交互场景适应 | 三数据集固定窗口、输入隔离、风险阶段、数据审计 | 开放道路全场景泛化、所有原始帧全可用 |
| 个性化反馈 | 画像模板、规则学习、适配/冻结协议 | 真实用户偏好学习、效率安全最优平衡 |
| 快慢思考 | 低频规划、高频/事件门控决策、有效期保护 | 并行实时保证；未修口径的 planning 质量结论 |
| RAG 可解释 | 五类知识检索、证据注入、引用轨迹、消融 | 语义解释正确、权威法规遵从 |
| 强基线 | 非 LLM 隔离、逻辑回归、离线 DiLu、独立原生工具 | 所有方法天然同任务可比、基线效果已经充分 |
| 统计显著性 | 配对/加权/cluster/bootstrap 等工具 | 任意小样本/种子结果都支持人群泛化 |
| 安全驾驶提升 | 风险提醒与建议、动作输出接口 | 回放中动作真的改变轨迹，实际事故率下降 |

## 14. 建议的执行顺序

本节是审计后的收敛计划，不是本轮自动实施授权。

1. **冻结当前状态。** 保留现有结果与缓存，建立 run -> 方法指纹 -> 数据 -> 评价器映射。先不删除类、不重跑主矩阵。
2. **修正可比性与评价错误。** 优先 F1、F2、F5；把六组离线探针中相关情形加入正式回归测试。新评价产物另存，不覆盖旧表。
3. **检查输入影响范围。** 针对 F3 查真实数据列和值，建立几何单测。若推理输入受影响，则只重新生成受影响运行，不能靠重算指标修复模型已看到的错误输入。
4. **单独修个性化语义。** 处理 F4，冻结 base/effective 画像和临时安全状态定义；先做合成响应与现有输入小样本，不同时更换 RAG、模型、阈值和实验数据。
5. **减小工程耦合。** 从 runner 提取 EpisodeState、调度、日志/统计，但保持原有 CLI、产物 schema 与行为等价；同时解决 F6、F7 和类型契约。
6. **再做有边界的真实验收。** 新请求需要确认模型、费用与范围；先验证技术协议，再进入正式矩阵。不要因一个测试通过而自动启动大规模付费实验。

关于旧实验：
- 若仅评价器错误且原始必要轨迹齐全，可重新评价并保留旧结果。
- 若缓存错模型或模型输入本身有误，需要先定位受影响 run，不能用新汇总掩盖。
- 若改变画像学习机制，则属于方法版本变更，旧实验保留为旧版本/消融证据。
- 本次只做审计，不会使原实验文件发生改变。

## 15. 推荐阅读顺序

先读本报告第 3、4 节理解总流程；再按第 6、7、8 节理解个性化、快慢思考、RAG；最后看第 9、10 节的基线和实验平台。逐文件和类的定位使用 MODULES.md，避免直接从 3,323 行 runner 开始逐行追踪。

重复离线验证可运行：

~~~bash
/opt/anaconda3/bin/python "/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_code_architecture/audit_snapshot.py"
~~~

请从项目根目录运行。脚本仅更新本审计目录及临时合成夹具；不会启动真实模型或矩阵。verification 中探针记录的是当前缺陷的观察值，不是“全部修复通过”的报告。

