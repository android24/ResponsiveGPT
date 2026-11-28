# ResponsiveGPT 强基线、DiLu 与实验流程联合审计

审计开始于 2026-10-24，续查完成于 2026-10-25（Asia/Shanghai）；目录保留开始日期。
对象为当前工作区 responsivegpt_bsse_v30，以及本地和 NAS 保存的实验。本文补充前次架构审计，不能用当前源码反向代表历史 v17/v22/v25 的执行版本。

## 1. 总结与优先发现

**前次审计有强基线的代码入口，但缺少实验产物联审。这是审计覆盖不足，不是这些工作没有做。** 本次确认：强基线隔离和 DiLu 复现已有实质进展；当前尚未形成与论文全部主张对应的、同任务的正式性能比较。

| 编号 | 优先级 | 联审发现 | 证据与影响 |
|---|---|---|---|
| E1 | P1 | 技术 READY 被报告成 Primary-result READY | v30 六作业验收无独立动作正确性标签，但通用报告写 READY；缺少“技术完整 / 评价有效 / 主张获支持”三层状态 |
| E2 | P1 | 风险、潜在违规、动作响应被混用 | GPT-full 的 23 次减速中 16 次 violation=false；alignment 用该布尔值判漏反应，不能把它直接解释为未减速、无风险意识或驾驶不安全 |
| E3 | P1 | 当前正式强基线没有跑齐 | 当前 45-job 配置缺三个 OOF 模型；同名旧目录是 v17 的 36 个 dry-run，不是当前强基线实验完成 |
| E4 | P1 | 已完成快慢思考消融并非全面正结果 | v17 critical-frame 消融中 no-peek 改善，而两种 peek 漏反应增加；不能写成已证明 full 快慢耦合优越 |
| E5 | P1 | 个性化更新存在，但目标效用未改善 | 180 个历史作业完成；90 个 adaptive 的基础 risk_sensitivity 均达到 1，效用差 CI 跨零；当前还存在场景覆盖学习值的问题 |
| E6 | P1 | 中断付费请求没有独立持久账本 | Claude/DiLu 有 11 条已返回原生动作，但 checkpoint 只记 9 次请求；恢复会裁掉未提交事件日志并恢复旧计数 |
| E7 | P1 | 旧统计簇与当前独立单位不一致 | 历史 planning 跨画像计 366 簇，当前共享 dataset/recording 为 122 簇；原预测无需因此全部重跑，但区间和检验需重算 |
| E8 | P2 | RAG 证据可追溯不等于法规语义正确 | 引用 ID、内部规则和 law/case/scenario 覆盖可验证；尚不足以证明法律正确性、各类知识独立增益或真实交通安全改善 |

P1 是新的正式结论或付费续跑之前需要处理/隔离的问题，不意味着全部历史数据无效。负结果也不等于代码必然有 bug，不能通过删除困难样本、放宽标签或只选有利方案“修好”。

## 2. 本次实际核验范围

- 盘点本地 6 个、NAS 11 个有 manifest 的矩阵，共 17 个、460 个配置作业槽位；不是 460 个独立样本。
- 最新状态合计：377 completed、72 dry_run、1 failed、1 started、9 not_started。started 只表示日志无结束状态，不证明现在仍在运行。
- 376 份 completed summary 与各自历史 analysis_provenance 的 SHA-256 一致；另一个 completed 是尚无完整矩阵 provenance 的 Claude/highD/full。其 checkpoint 和原生动作另行核验。
- 原样重新导出 v30 GPT 的 96 条原生动作，与原导出完全一致；完整核验了选定任务、clip/观测身份、源帧节拍、模型身份、checkpoint 与动作来源。
- 重新验证 native DiLu 训练、批准入库、留出前后比较的原始链；结果与存档完全一致。
- 执行固定上游函数差分 28/28、旧依赖/Chroma/脚本控制差分 60/60；均无模型请求。这是有限测试集兼容性，不是任意输入等价证明。
- 重新运行 329 项 Python 测试，全部通过；161 个源码文件与前次架构审计 SHA-256 一致。
- 对历史 planning 的三个 underreaction 对照重算 2,000 次共享 recording 簇 bootstrap；没有重算全部 NAS 统计，也没有重跑 LLM。
- 原生兼容检查首次因未指定已有 tokenizer cache 而尝试下载分词资源并在联网前失败；指定本地缓存后通过。未下载新资源、未调用真实 chat/embedding 服务。

未声称完成：全部原始 clip 重新提取、全部 NAS 逐帧日志重评、全文 prompt 逐条人工语义核验、真实模型重新生成、全部图表统计重建、真实用户试验。全流程是指阶段和证据链覆盖，不是每个输入都经过穷尽验证。

主要附件：[矩阵逐作业清单](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_experiment_pipeline/run_inventory.json>)、[补充实证核验](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_experiment_pipeline/supplemental_verification.json>)、[来源哈希](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_experiment_pipeline/analysis_provenance.json>)、[补充来源哈希](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_experiment_pipeline/supplemental_provenance.json>)。

## 3. 各强基线真实状态

| 方法 | 当前实现 | 已有实跑证据 | 还不能声称 |
|---|---|---|---|
| rule_only | 物理阈值确定性控制；关闭 LLM/RAG/planning/画像学习 | 小规模 1-event smoke、0 API 请求；旧 highD smoke F1=0，不能据此判算法整体差 | 当前三数据集三画像正式比较已完成，或规则对照提供了独立驾驶真值 |
| trigger_only | 物理决策后经过 trigger 规则；关闭其他 LLM 能力 | 旧 inD 2-event smoke、0 API 请求 | 已证明触发器对偏好适配有收益 |
| simple_risk_model | 保存式逻辑回归、标准化、recording 分组 train/validation/test 与 OOF 路由、来源校验 | 测试与工具已实现；当前正式所需三个 model.json 均不存在 | 已训练、已推理、已完成强监督性能基线 |
| rule_case_memory | 规则检索记忆对照，明确与 DiLu 分开 | 旧 rounD 2-event smoke | DiLu 原版复现 |
| DiLu-style 离线 | 固定 25 源帧节拍、三条记忆 few-shot、原生动作、冻结种子库；真实多车当前观测 | GPT v30 三数据集共 48 个动作；与 full 同 48 个任务，100% 覆盖 | 离线轨迹中执行动作、在线反思产生真实驾驶结果、原版数值复现 |
| Native DiLu | 固定原版 agent/场景代码、旧 Chroma 运行环境、真实 simulator step；明确替换模型 | 真训练 1 seed、1 次反思、1 条批准入库、2 个留出 seed 的前后比较已完成 | 足够规模的反思收益、原论文模型/embedding 数值结果复现 |
| ResponsiveGPT-full | RAG、画像、规划、事件触发等组件真实接入；另有固定节拍原生动作协议 | v17 大矩阵；v30 GPT 三数据集各 2 events 的技术验收 | 最新 full 已全面胜过上述基线，或三数据集轨迹回放已经形成车辆控制闭环 |

证据：[基线隔离](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/baselines.py:57>)、[非 LLM 决策路径](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/baselines.py:499>)、[分组训练](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/experiments/train_grouped_risk_model.py:14>)、[最新配置复核](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_experiment_pipeline/readiness_recheck.json>)。

特别纠正一个历史名称误导：20261016 的 baseline_memory_smoke 虽记录 baseline_variant=dilu_style_memory，但只有 2 events、0 LLM 调用且报告风险 F1。它不能作为今天 DiLu LLM 动作基线的复现证据。当前 DiLu 不输出风险分类分数，空白不等于零，也不能把它的 action_id 强行转换为风险标签再比 F1。

### 3.1 DiLu 与原版的一致性边界

本次比较对象是本地已固定的上游 commit `74c4aa96a8f5816731d5eb5cc1d93add30674287`，不是对 2026 年 GitHub 最新 HEAD 的在线核对。

- 原版提示角色、few-shot 拼接、动作解析/修复、反思选择和记忆更新逻辑有执行式差分验证，不只是文本相似。
- native 路线使用原 agent 和 Chroma 0.3.29；60 项检查包括受控向量检索、脚本动作和模型替换绑定。
- 离线 port 的精确 L2 与旧 HNSW 在两个 tie/midpoint 探针上排序不同，诊断被保留；不能把精确 L2 宣称为任意查询下的原 Chroma 等价实现。
- 当前原生实跑是 `gpt-4.1-mini` + 本地 768 维 `nomic-embed-text`；固定参考代码模型为 `gpt-4-1106-preview`。这些替换有明确 recipe，不是偷偷 fallback，但仍不等于原模型数值复现。
- 离线三数据集没有经验证的车道邻接拓扑，动作空间只保留 1/3/4；native simulator 才能使用原五动作。离线反思关闭/不可用是避免伪造反事实结果的必要边界，不是漏接开关。
- 新记忆仅在训练后批准并生成独立 22-entry 库，评价冻结；原 21-entry 库未替换。原公开记忆的历史 simulator seed 重叠未知，不能声称完全验证了其训练来源独立性。

检查附件：[28 项差分](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_experiment_pipeline/dilu_reference_recheck.json>)、[60 项兼容检查](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_experiment_pipeline/dilu_legacy_recheck.json>)、[离线协议边界](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/dilu_baseline.py:101>)。

### 3.2 原生反思实验的实测结论

训练 seed=5838：15 次驾驶决策后碰撞，进行了 1 次反思，得到 1 条经批准的记忆。episode completed 表示试验执行完毕，不表示驾驶成功。

| 留出 seed | 入库前 | 入库后 | 每次运行时长 | 新记忆命中 |
|---|---|---|---|---|
| 2421 | 无碰撞，20 decisions | 无碰撞，20 decisions | 20 秒 | 2/20 |
| 7294 | 无碰撞，20 decisions | 无碰撞，20 decisions | 20 秒 | 4/20 |

新记忆确实进入了 6/40 次检索上下文，故不是完全未使用。但碰撞率是 0/2 对 0/2，差值为 0；两个短 seed、每条件一次随机模型 rollout，存在零碰撞天花板，既不能证明有效，也不能证明无效。这里没有 ResponsiveGPT-full 的同 simulator 对照，不能作为两系统的闭环排名。

对应证据：[重新验证的原始链](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_experiment_pipeline/native_pair_recheck.json>)。原生 legacy 的 token reservation 不是 provider 实际计费 token，不与 GPT replay 的 reported usage 直接求和比较。

## 4. 实验账本

下表矩阵名使用目录原名；completed 只说明作业结束，不能替代效果判断。

| 位置 / 矩阵 | 方法版本 | 最新执行状态 | 用途边界 |
|---|---|---|---|
| local/paper_strong_baselines_v1 | v17 | 36 dry_run | 旧四方法配置展开，不是当前 45-job 正式实验 |
| local/action_native_acceptance_v1 | v22 | 1 failed、5 未启动 | 初始模型不可用尝试，不纳入成功性能样本 |
| local/action_native_acceptance_gpt41mini_v1 | v22 | 6 completed | 历史动作技术验收 |
| local/action_native_acceptance_gpt41mini_v25 | v25 | 6 completed | 历史动作/规划诊断；不冒充 v30 |
| local/action_backbone_acceptance_gpt_responsivegpt_bsse_v30 | v30 | 6 completed | 48 个共同任务、两方法共 96 动作，balanced 技术验收 |
| local/action_backbone_acceptance_claude_responsivegpt_bsse_v30 | v30 | 1 completed、1 started、4 未启动 | 尚不能形成完整跨家族矩阵 |
| NAS/paper_case_memory_budget_ablation_token_saver | v17 | 36 dry_run | 预演，不是正式结果 |
| NAS/paper_case_memory_budget_ablation_token_saver_v2 | v17 | 36 completed | 记忆/预算消融；case memory 收益混合 |
| NAS/paper_core_main_sampled_token_saver_final_v2 | v17 | 27 completed | 历史快照，与 v3 不能当独立重复实验相加 |
| NAS/paper_core_main_sampled_token_saver_final_v3 | v17 | 27 completed | 三数据集×三画像×三 RAG，core 样本回放 |
| NAS/paper_core_planning_ablation_sampled_token_saver_v3 | v17 | 36 completed | critical 选择帧的四 planning 方案，不是全帧在线主实验 |
| NAS/paper_core_profile_learning_ablation | v17 | 180 completed | fixed/adaptive×三数据集×三画像×十个顺序 seed |
| NAS/paper_core_rag_budget_matched | v17 | 27 completed | 同请求/Token 上限，不是实际用量严格相等 |
| NAS/paper_cornercase_token_efficiency_smoke | v17 | 4 completed | smoke |
| NAS/paper_dense_sparse_planning_calibration_v2 | v17 | 12 completed | 稠密/稀疏支持性校准 |
| NAS/paper_final_system_fullframe_showcase_v1 | v17 | 3 completed | 每数据集 limit=30 的展示，不是全候选池普查 |
| NAS/paper_mode_comparison_token_saver | v17 | 6 completed | balanced 的 batch/episode 支持性比较 |

NAS 主矩阵的 core CSV 是高风险强交互候选池的抽样，而不是把整个原始候选池全部跑遍。固定窗口前后包含低风险帧，或筛选后事件风险标签为 False，均不等于擅自增加 normal-case 数据集。需要报告候选池、core 事件、可用源帧、选择帧、原生决策 tick 五种不同分母。

## 5. 为什么没有达到预期

### 5.1 技术通过没有检验“模型更好”

`validate_summary` 检查执行完整性、计数、引用有效性和规划时效。F1 只要非空就不会因此失败；它并没有检验优于基线或满足任务性能阈值。`matrix_completion_status` 又将完整且质量门通过命名为 primary_matrix_ready，通用 report 于是写成 Primary-result status: READY。

这不表示应该把失败/负结果删掉。正确做法是另报 experiment_role、technical_complete、evaluation_valid、claim_supported，并让 pilot 禁止输出论文主结果资格。

v30 GPT-full 的现有风险代理结果确实值得警惕：

| 数据集，均 2 events | TP/FP/FN/TN | F1 | 帧级漏反应均值 |
|---|---|---|---|
| highD | 0/1/0/1 | 0 | 0.2598 |
| inD | 1/0/1/0 | 0.6667 | 0.9053 |
| rounD | 0/0/2/0 | 0 | 0.5833 |

highD 此 pilot 没有正事件，不能把 F1=0 解读成正类全部漏检；rounD 确实漏掉两个事件级警告。balanced 前两个事件并不代表总体表现。与 v17 大矩阵相比，输入隔离、样本、模型、规划协议和调用节拍均有变化，不能归因成“修 DiLu 导致 full 退化”。

证据：[现有通用报告](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/runs/experiments/action_backbone_acceptance_gpt_responsivegpt_bsse_v30/report.md:5>)、[质量门](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/experiments/validate_runs.py:289>)、[READY 计算](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/experiments/validate_runs.py:699>)。

### 5.2 “未报警”不等于“没有动作响应”

现有 schema 使用 `is_potential_violation`，提示又涵盖 potential traffic-rule violation or high-risk behavior；alignment 则将它与 unsafe TTC/DRAC/DCPA/未来距离等物理阈值直接比较。风险状态、交通违规、建议动作是不同概念。

实测 GPT-full 48 次原生决策中：23 次 action_id=4（减速），其中 16 次 violation=false；inD 和 rounD 各有 2 次 risk_level=high、action=4、violation=false。模型有时已经表述风险并建议让行，却仍被现行布尔报警一致性计作漏反应。

因此当前 underreaction 更准确的名称是“物理风险代理下的警告布尔值漏报率”，不能直接翻译成驾驶动作不足。另一方面，这也暴露了模型输出未稳定满足原来的风险/违规混合契约。不能只因其减速就替模型判安全，更不能事后把 action=4 全部改标为正确。

需要预先分开风险识别、法规适用/潜在违规、动作可接受性和反馈适配四个终点，再决定哪些可以从旧结构化日志重评。原始字段和值应保持不动。

证据：[混合语义提示](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/domain/logic.py:873>)、[实际漏反应公式](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/evaluation/safety_metrics/alignment.py:54>)、[原生动作重验](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_experiment_pipeline/gpt_action_recheck.json>)。

### 5.3 个性化更像风险暴露更新，尚不是偏好适配证据

历史 180 个作业不是未跑；效用差 fixed→adaptive 为 -0.000666，报告 CI [-0.004141, 0.003380]，不能声称总体改善。漏反应和翻转率下降，但过度反应与不必要干预上升。十个 episode-order seed 是十条学习顺序，不是十个人类受试者，也不是十种交通数据集。

90 个 adaptive 作业的基础 global.risk_sensitivity 最终全部达到 1.0。当前 learner 对 risk_threshold/compliance_violation/human_feedback 加风险敏感度，高风险窗口持续触发；没有形成与用户偏好同等强度的双向纠偏机制。与此同时，scenario_bias 可以覆盖更新后的 global 值。前次合成探针已证明基础 .2→1 后，highD 提示实际仍可能是 .2。

这是两种不同问题：基础参数饱和，以及基础参数不等于实际决策输入。不能把它们简单合并成“所有画像都变一样了”。纵向、交互参数和提示仍可能不同。当前证据只支持策略改变，尚不足以证明学会不同驾驶人的安全/效率权衡。

证据：[历史效用报告](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/runs/nas/experiments/paper_results_package/profile_learning_results_report.md>)、[规则更新](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/layered_profile_learner.py:121>)、[覆盖行为](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/infrastructure/profile_loader.py:42>)。本轮复核了 summary 与基础终值；没有重新估计个性化置信区间，未重新扫其全部大体积逐帧日志。

### 5.4 快慢思考的机制、时钟和统计证据未闭合

对历史 v17 planning 消融，按当前共享 dataset/recording 簇重算的 underreaction 结果如下。基准均为 planning_off=0.089485，负差为改善。

| 方案 | Treatment Mean | 差值 | 本轮重算 95% CI |
|---|---:|---:|---|
| interval_no_peek | 0.034763 | -0.054722 | [-0.071311, -0.039851] |
| interval_peek | 0.150451 | +0.060966 | [0.045501, 0.080675] |
| adaptive_peek | 0.117736 | +0.028251 | [0.020358, 0.037568] |

三个效应方向不因簇修正改变。但这是 critical-frame 历史回放、物理代理警告终点，不能自动外推成当前全帧在线动作结果。no-peek 的改善也不能独自证明慢规划文本帮助快决策，需追查当时调用次数、缓存、预算和门控路径。

历史 v25 独立规划诊断另外发现：13 个预测中只有 7 个具有完整可评价未来窗口，按两个物理代理终点均没有 TP；这是小样本诊断，不是总体性能估计。旧版本时效问题后来已修过，不能把旧结果当成 v30 的实测结果。

当前源码仍有前次审计 F1/F2：PlanningService 的独立精确缓存未绑定模型/seed；runtime planning_quality 采用行数窗口而非预测秒数，稀疏索引和截尾也需对齐。当前调用还是同步低频 planning + reactive，不是真并行双线程实时控制。技术用上 planning 与证明快慢协同改善是两件事。

统计口径也必须更新：旧 366 个簇包含同 recording 跨画像重复，当前独立键为 dataset+recording，共 122。本轮只重算这三个 CI；未重做原统计家族全部 Holm 校正，所以不能将新的单项检验 p 值替换旧整表结论。

证据：[本轮统计重评](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/docs/audits/20261024_experiment_pipeline/planning_statistical_recheck.json>)、[当前共享簇实现](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/experiments/statistical_tests.py:323>)、[历史预测诊断](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/runs/audits/planning_quality_v25_review_20261021/audit.json>)。

### 5.5 RAG 有作用，但“可解释提升”被说得过宽

v17 主矩阵中 full RAG 的描述性 underreaction 从 no-RAG 的约 .0523 降到 .0047，overreaction 却从约 .2087 升至 .3437；F1 分别约 .8940 和 .8935。naive RAG 的漏反应约 .0048，与 full 接近。不能写“多数指标均更好”，更不能用 no-RAG 必然没有 citation 的结构性差异独自证明推理质量。

当前 law 库 27 条均为 internal_experimental_rule。存在 law/case/scenario 检索和引用，不代表法规原文权威性、司法辖区适用性、证据对结论的语义支持已被验证。全/naive/无 RAG 三条件也没有分别隔离法规、案例和场景各自的因果贡献。前次 F5 还指出缓存命中路径会覆盖原始无效引用统计。

`paper_core_rag_budget_matched` 的 budget_match_audit 记录同请求/Token 上限，但实际开销不必一致；不能把 equal caps 写成 equal realized usage。同上限设计可以保留，其论证应是相同资源约束下的表现，并同时报告实际总成本。只有 reactive token 的比较不足以证明全系统更省，必须包括 planning、reflection、embedding 和缓存冷热状态。

v30 GPT 技术样本实际总计 110 次 chat、383,500 个 reported tokens；full 为 48 reactive+14 planning，228,399 tokens；DiLu 为 48 reactive，155,101 tokens。这只描述该小样本任务的实际支出，不是正式性价比排名，且与 native legacy 预算保留量不同口径。

### 5.6 付费中断是执行问题，不是模型负结果

本轮从 Claude 原始 decisions 与 checkpoint 重新计数：full/highD 已完成 25 个原生动作和 7 次 planning；DiLu/highD 留有 11 个原生动作，9 个在已提交 event=0，2 个在未提交 event=1。checkpoint 仍是 9 次请求、35,048 tokens。

runner 恢复时会按 completed_event_indices 裁剪日志，再导入 checkpoint usage。内存内保留失败调用成本的异常处理，不能解决进程突然退出时尚未提交的返回请求。需要独立 append-only 请求账本，包含 reservation/started/returned/failed/unknown、响应 usage 和稳定 request ID；物理重试不能从账本减去已支出费用。

历史中断审计已记录当时进程不存在，原因未知；本轮只确认文件状态仍不完整，没有把 started 误读成进程正在运行，也没有将未知原因推断为 API 超时。不能自动“从头重跑剩余任务”。

证据：[恢复裁剪与旧 usage 导入](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/runner_core.py:869>)、[checkpoint 写入](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/runner_core.py:1257>)、[中断存档](</Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/runs/audits/baseline_acceptance_v30_20261023/interruption_audit/status.json>)。

## 6. 逐阶段流程审查

| 阶段 | 已接通的流程 | 尚需处理的风险 / 边界 |
|---|---|---|
| 数据 → 事件 | 三个 summary 索引到固定窗口多车 clip；保留前后文 | 本轮未重扫全候选池，all 指适配器有效帧，不一定每个原 CSV 帧都可用 |
| 当前帧 → 输入 | v30 current_risk_scene 清理事件级未来摘要，action observation 有哈希 | v17 未记录当前协议；critical 选择本身是回顾性，不能直接归入在线主表 |
| 输入 → 物理指标 | TTC/DRAC/DCPA 等为确定性代理 | inD 缺相对速度字段时的 fallback 有前次 F3；多车观测不等于全车对风险聚合 |
| 装配 → baseline | Non-LLM / DiLu / full 隔离真实存在 | 旧同名条件不等于当前协议，五方法输出不是同一终点 |
| profile → 决策 | 运行画像、场景物化、触发更新 | 基础/有效画像错位、饱和；全矩阵默认不等于独立 adaptation/evaluation 试验 |
| 慢规划 → 快决策 | 时效准入、hint、冲突检测和日志 | 同步执行；缓存身份和未来窗口评价仍有问题 |
| RAG → 输出 | Hybrid 检索、重排、证据包、引用校验 | ID 有效不等于语义蕴含；internal rule 不等于真实法条 |
| 动作 → 世界 | 真实 simulator step 仅在独立 native DiLu 路线 | 三数据集 replay 不更改轨迹，不能用输入 global_safety 当模型改善后的安全 |
| 输出 → 恢复 | 事件 checkpoint、fingerprint、失败状态 | 未提交的付费返回请求可能丢出计数；全量日志内存驻留仍有规模风险 |
| 评估 → 汇总 | 风险、行为、规划、画像、动作终点工具都有 | 终点语义不统一；动作标签未完成；technical READY 与论文证据状态未分层 |
| 汇总 → 论文 | weighted/CI/Holm 和报告包真实存在 | 旧簇口径、pilot 自动报告、负结果、版本混合与归因范围必须纠正 |

这解释了工作跨度：最初补的是“可执行比较器”，随后为防止任务不一致引入动作协议，再为独立评价引入标签协议，为避免伪反思引入 native simulator/训练入库，最后暴露统计和持久化问题。这条演进有技术原因，但以前没有持续区分“原论文必需项”和“新增终点所需项”，导致范围看起来不断扩张。

## 7. 标注要求不是突然出现的通用论文门槛

当前 core 动作任务为 highD 11,934、inD 9,141、rounD 5,592，合计 26,667 个/每位标注者。两个 reviewer 槽均无身份且 action/risk 标签非空数为 0。这些是任务模板，不是已完成的人类实验。

正式 simple_risk_model 管线明确要求独立人工来源，这是当前工程选择的监督协议；原来的物理风险代理实验不需要因此全部补标，也不能声称顶会普遍规定必须标完这 26,667 个任务。

原问题可以继续报告预先定义的风险代理一致性，但 rule_only 本身使用同一物理指标，不能用这类指标独立证明超越规则。若论文增加“动作更合理/更符合驾驶人偏好/法规判断更正确”，才需要相应独立目标。可以先冻结代表性 recording-disjoint 子集和任务定义，再确定标注范围；不能默认对全部模板执行标注，也不能让规则自动生成真值后当成人工 gold。

标签有三个不同用途：风险监督标签、动作可接受集合、真实人类偏好/接受度。一个用途的标签不能替代另一个；用户批准一条 DiLu 反思记忆也不是数据集动作标签。

## 8. 旧结果如何处理

| 问题类型 | 应如何处理 | 是否必须重新付费生成 |
|---|---|---|
| 旧文档误称所有证据 Complete、pilot 写 Primary READY | 更正证据状态和报告用途，保留原文件 | 否 |
| 统计簇、CI、多重检验 | 从已有逐 episode 观测离线重算，保存新的 analysis_version 与来源哈希 | 通常否 |
| planning 评价秒数/截尾错误 | 原始源帧和规划日志足够时离线重评；缺失窗口标 N/A | 通常否；不得补造未来帧 |
| 新动作终点但旧日志只有 risk/prose | 不能从 prose 回填为 native action | 该终点需要新生成或缩小到已有原生动作范围 |
| 当前模型/输入隔离/画像/规划策略改变 | 原结果保留为旧版本诊断；新版本主张需要新配置对照 | 仅受影响条件 |
| 独立标注尚未完成 | 暂不发布动作正确性/监督基线结论 | 标注本身不需要 LLM 重新生成 |
| Claude 中断账本不足 | 保留日志，核对已支付与未知请求，明确恢复策略和授权 | 不自动重跑已完成作业 |
| Native 前后零碰撞差 | 如实保留 null result；扩展实验前预定更有信息量的范围 | 只有获授权的新试验才产生新调用 |

## 9. 下一步的最小工作顺序

1. **先固定问题和终点，不加新模型。** 将风险代理、法规判断、原生动作、偏好适配分开；矩阵角色标成 smoke/pilot/main/ablation。验收：一张基线-任务-标签-指标表中不存在把 DiLu 空分类分数或回放 TTC 当驾驶提升的条目。
2. **优先修离线可验证问题。** 请求持久账本、规划缓存身份、规划秒级评价和截尾、基础/有效画像一致性、inD fallback、缓存引用统计。验收：失败注入恢复、跨模型缓存、密/稀帧时间窗、偏好方向/场景覆盖等确定性回归测试；不以调低风险阈值追求漂亮指标。
3. **先重做旧结果的分析层。** 独立新目录更新统计簇和多重检验、重评可恢复的 planning 窗口、纠正报告状态；保留 v17/v25/v30 和样本条件。验收：每个结论有 source/version/endpoint/denominator，负结果同样列出。
4. **补最小公平比较的数据前提。** 现有非 LLM 方法先做当前协议的无 API 技术检查；明确 simple ML 是独立监督还是明示的 proxy diagnostic。若坚持现有正式监督方案，先完成批准范围内的标签、分组训练和模型产物校验；无需先跑 45 个昂贵作业才发现缺模型。
5. **再申请有范围的新实验。** 先修复并冻结一组小规模相同录制/画像/模型/节拍的 full/DiLu 动作对照；若主张事件触发节省成本，另用事件触发效率实验，不能拿固定一秒节拍替代。Claude 先处理已发生中断，不重跑 GPT；native DiLu 扩大反思收益试验是独立目标，不自动升级成论文主线。

本轮没有实施上述业务修复或启动这些新实验。先完成审计、明确验收条件，才能避免再从“修强基线”无限扩展到新功能。

## 10. 审稿视角与局限

目前可支持：存在可运行的分层反馈系统；RAG、画像更新、planning 和可隔离基线真实接通；历史回放存在部分代理指标收益和明确权衡；DiLu 声明模型替换的原生小规模训练/反思/入库/留出链已运行。

尚不能支持：已在当前版本全面超越规则/学习/DiLu；已经学会真实驾驶人偏好；快慢耦合稳定优于无规划；法规判断经过独立正确性验证；回放系统改善真实驾驶轨迹安全；已达到某一 A 会的录用要求。

统计与解释的必要检查如下。这是风险筛查，不是已经证明所有偏差被消除。

| 检查 | 本项目的处理或剩余边界 |
|---|---|
| Simpson / 子组异质性 | 三数据集和三画像分层展示，不用 pooled 提升掩盖 aggressive/highD 等负差 |
| 生态谬误 | 画像模板和顺序 seed 不是独立人类群体 |
| 选择偏差 / Berkson | 高风险强交互候选池内推断，不能推广到道路总体 |
| Collider / 事后条件选择 | critical 选帧、只分析完成作业或成功反应者会改变目标总体，须报告覆盖和删失 |
| 基础发生率 | highD 两事件无正例的 F1 不能与全正 inD/rounD 直接排名 |
| 回归均值 | 单次碰撞 seed 训练后短留出比较不能证明泛化改善 |
| 幸存者偏差 | Claude 未完成和首次模型失败保留在账本，不取完成交集冒充全矩阵 |
| 多重比较 / look-elsewhere | 不从四个 planning 方案里事后挑最佳再当唯一预设主假设 |
| 分析分叉 | 统计/标签/指标版本冻结；新重评结果与旧结果并列，不静默替换 |
| 相关不等于因果 | 新记忆被检索、引用增多、画像改变都不直接等于性能增益 |
| 反向因果 | 风险上升会触发更多 LLM/更保守画像，不能把相关性误读为调用造成危险或偏好学习 |

总体判断：**工程基础比“基线未实现”更完整，但论文证据比“矩阵 READY”更不完整。当前最关键的是纠正评价语义、修复已证实的流程问题，并以同任务证据闭合主张，而不是继续堆模块。**
