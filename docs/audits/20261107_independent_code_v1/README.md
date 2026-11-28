# 2026-11-07 独立代码与架构审查 v1

结论：当前工程存在可复现的数据选择、状态写入、模型响应、缓存、恢复与度量错误。329项既有离线测试通过，不能证明这些模块组合后满足正确性。需要先建立并验证模块之间的契约，再复用相关组件；继续堆叠提示词不能修复这些错误。

本次从实际代码入口与数据流重新追踪，既有审计结论未作为缺陷成立的依据。计划文件用于约束授权和结果身份。发现按当前工作树定位，包含用户已有的未提交文件；Git HEAD不能单独标识本次代码。代码/测试/脚本身份见 source-snapshot.json，环境见 environment.json。

审查者：Codex单代理。工程判定：存在阻断可靠复用的问题。科学判定：本次不评价算法有效性，不产生SUPPORTED结论。G0保留历史审计PASS；G1—G8状态与全部科学主张状态不变。

## 审查范围与证据

- 索引并哈希当前业务源码、测试和脚本；实际阅读范围见 reviewed-sources.json，包含局部阅读，未宣称每个文件逐行穷尽审查。
- 重点追踪入口构建→数据选择→当前观测→规划/RAG→快层响应→触发/学习→持久化→日志/恢复→指标/汇总。
- 329项既有测试：0 failure、0 error、0 skip。真实socket连接被阻断；不执行模型调用、训练或矩阵。日志见 offline-tests.log。
- 18个主链合成探针及2个历史汇总探针全部确认，见 probe-results.json、aggregation-probes.json。合成输入及runner原始输出保存在 synthetic-raw/。这些是工程反例，不是方法实验。
- 首次测试发现环境内其他tests包遮蔽本仓库的同级导入；初次287项含6个导入error，保留 initial-offline-tests.*。只调整审计脚本的模块搜索范围后完整329项通过，未删改测试。
- 首次探针运行遇到dry_run的unknown-VRU真实崩溃；保留 initial-probe-failure.json及initial-probes.log。后续单独断言该错误，再用完整观测验证CSV错列，未把失败改写为正常行为。
- 未访问NAS和业务数据，未读取私密配置内容；旧审计只读。未修改业务代码、测试、验收标准、冻结协议或历史结果。

优先级：P1表示相关路径复用前应解决的正确性问题；P2表示有条件触发的错误或解释限制。优先级不改变现有G0→G8依赖，不将历史工具问题自动升级为必做任务。未认定可直接证明的P0远程攻击漏洞。

## 已确认问题

### F01 · P1 · 零号分片被当成未分片，校验与指纹重复同一错误

位置：[src/responsivegpt/interface/runner_core.py:1049](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/runner_core.py:1049)、[src/responsivegpt/experiments/validate_runs.py:50](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/experiments/validate_runs.py:50)、[src/responsivegpt/experiments/experiment_fingerprint.py:137](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/experiments/experiment_fingerprint.py:137)。

`int(value or -1)`把合法的数值0变为-1。真实runner输入4条记录、shard_id=0、num_shards=2，本应选择2条，实际处理4条。validator也预期4条，fingerprint也登记全部4条；三处相同错误使相互检查失去作用。end_index=0也有同类问题。其他分片再处理其各自子集时会与零号分片重叠。

影响：样本重复、费用和分母错误，分片覆盖检查可能自洽但失真。证据：`shard_zero`。

建议：仅对None/缺省赋默认值；配置只解析一次，runner、身份登记与校验消费同一个明确选择结果；另外用集合不相交与全集覆盖检查验证分片。不能只修最底层selector，调用前已经发生错误。

### F02 · P1 · 禁止画像更新仍可写入新画像

位置：[src/responsivegpt/application/service.py:86](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/service.py:86)、`:308`、`:321`。

allow_profile_update=False只阻止learner.apply；此前update_profile仍按driver_type改变画像，最后repo.save仍无条件执行。合成balanced画像在禁止更新时传aggressive，持久风险敏感度0.5→0.2，安全权重0.6→0.44。

影响：冻结评价不是只读边界。触发条件是所传类型与画像类型不一致，未声称当前默认同类型运行必然改变。现有freeze测试恰好使用相同类型，覆盖不到该条件。证据：`frozen_profile`。

建议：初始化与在线状态迁移分开；评价阶段在存储提交边界禁止所有写入，并校验前后版本/哈希，而非仅禁某个函数。

### F03 · P1 · 风险和模型自提调参均能直接改变长期偏好

位置：[src/responsivegpt/application/layered_profile_learner.py:28](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/layered_profile_learner.py:28)、`:34`、`:125`、`:183`；[src/responsivegpt/application/service.py:297](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/service.py:297)。

没有任何偏好反馈时，普通compliance_violation触发使风险敏感度0.5→0.55。即便关闭trigger，只返回tuning_suggestion.risk_sensitivity=0，长期值仍0.5→0.4。profile_update虽被称为proposal，实际learner绕过它，直接应用trigger和tuning。

影响：环境风险和模型输出获得长期状态写权限；保存的是模型自我调整，不能据此解释为用户偏好学习。证据：`risk_changes_preference`、`model_self_tuning`。

建议：环境响应、临时意图、长期偏好分别建模；由唯一提交器核验反馈来源/对象/范围/版本/消费状态。模型只能提案，数值clamp不等于授权验证。

### F04 · P1（动作接执行器时）· 护栏只被记录，没有验证最终动作

位置：[src/responsivegpt/application/service.py:259](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/service.py:259)、`:297`、`:363`；[src/responsivegpt/application/action_contract.py:94](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/action_contract.py:94)；[src/responsivegpt/application/guardrails.py:12](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/guardrails.py:12)。

动作契约只检查action_id属于available_actions。合成1m、20m/s闭合速度场景中，模型选择FASTER/action_id=3，trigger产生min_ttc_threshold=3与slowdown_bias，但服务仍返回原加速动作。护栏在模型响应之后计算，随后仅随StepResult和日志输出。

影响：护栏字段存在不证明约束被执行。当前动作回放没有env.step，本次没有观察真实动作后果；如果复用为控制链，此处不能作为安全执行边界。证据：`guardrails_not_enforced`。

建议：动作候选→共同可行性/风险检查→最终动作与干预原因→执行；分别记录原候选和最终动作，不能把动作mask当作安全验证器。

### F05 · P1 · 反馈没有事件身份，否定语句与重复提交均导致学习

位置：[src/responsivegpt/application/trigger_manager.py:219](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/trigger_manager.py:219)；[src/responsivegpt/application/service.py:49](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/service.py:49)；[src/responsivegpt/interface/runner_core.py:2207](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/runner_core.py:2207)。

反馈只是字符串，靠关键词子串识别。相同帧重复提交“not unsafe”，系统两次把它当安全不满，风险敏感度0.5→0.52→0.54。trigger每次生成新UUID，无法识别相同反馈。runner可选的feedback_once_per_episode仅为内存布尔值，不能提供服务级去重或崩溃后的幂等性。

影响：正负语义颠倒、重复学习；缺少target_decision、到达时间和scope，无法可靠决定反馈应从何时影响哪次状态。证据：`feedback_negation_and_replay`。

建议：采用有类型和来源的反馈事件；消费记录与状态更新同一事务提交。字符串只作原始内容，不能直接承担身份、方向、范围和时间语义。

### F06 · P1 · 画像文件直接截断写，故障会毁掉最后有效状态

位置：[src/responsivegpt/infrastructure/profile_repo.py:83](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/infrastructure/profile_repo.py:83)。

save以w模式直接打开当前runtime文件。注入一次中途写失败后，文件仅剩`{"global":`，原有效画像已经丢失；load将JSON解析失败。没有临时文件替换、版本比较或并发写校验。

影响：一次磁盘/进程中断即可损坏画像；不能由其他位置的episode checkpoint原子写推导这里也安全。证据：`profile_interrupted_write`。

建议：验证完整状态→唯一临时文件→flush/fsync→原子替换，并使用版本比较保证反馈消费与状态提交一致。单独原子替换只能解决截断，不能解决并发覆盖。

### F07 · P1 · 请求成本没有持久事务；未知usage按零计，首次checkpoint前恢复还删除证据

位置：[src/responsivegpt/infrastructure/llm_jiekou.py:515](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/infrastructure/llm_jiekou.py:515)、`:539`；[src/responsivegpt/interface/runner_core.py:1257](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/runner_core.py:1257)、`:1295`；[src/responsivegpt/interface/experiment_builder.py:62](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/experiment_builder.py:62)。

请求attempt/usage只进入内存，依靠episode提交时导出。OpenAI路径收到usage=None仍算success，token保持0；合成max_tokens=1时连续两次返回均获准，账面总token仍0。无首个checkpoint的恢复函数直接unlink decisions.jsonl、runtime_profile.json等，不保留已返回未提交证据。原生动作失败路径保留内存spent_usage的改进覆盖不了进程直接退出。

影响：无法保证崩溃后请求对账、预算守恒或防止重复计费；不能把“没有usage”解释为免费。没有在本次调用任何真实提供商，实际账单影响未估计。证据：`missing_usage`、`resume_without_checkpoint`。

建议：网络前持久attempt/reservation，返回后先持久响应/usage/outcome，再提交业务状态；未知保留unknown；恢复隔离未对账请求及日志，不静默删除后重发。

### F08 · P1 · 规划缓存遗漏模型身份，外层命中绕过传输层保护

位置：[src/responsivegpt/application/planning_service.py:61](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/planning_service.py:61)；补充静态检查：[src/responsivegpt/infrastructure/llm_jiekou.py:400](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/infrastructure/llm_jiekou.py:400)。

PlanningService缓存键仅包含版本、system和user，不包含模型、生成设置或endpoint。共享目录先用模型A后用B，同一上下文时B调用数为0，得到A的rationale。底层LLM缓存虽包含模型，外层提前命中后根本不会进入底层。底层JSON缓存另外也未纳入endpoint身份。

影响：更换模型或设置可能继续用旧结果，实验身份与实际输出不符。证据：`planning_cache_cross_model`。

建议：声明统一的完整调用身份并用于所有层级缓存；服务级缓存不得削弱底层身份。用户/画像/协议版本也应在相关快照身份中显式登记。

### F09 · P1 · 缺失响应被修复成“低风险、无违规、置信0.5”

位置：[src/responsivegpt/domain/logic.py:936](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/domain/logic.py:936)、`:956`、`:1015`；[src/responsivegpt/application/service.py:262](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/service.py:262)。

validate_decision_json({})不报错，返回risk_level=low、is_potential_violation=False、confidence=0.5。complete_json只要求返回dict，因此空对象可被当作成功决策进入学习与指标。

影响：模型漏字段和协议失败可变成正常负例，故障被隐式掩盖。原生action_id模式另有严格检查，但普通风险路径仍存在。证据：`empty_decision`。

建议：必需字段缺失应产生明确invalid_response/unknown状态，保留原始响应并隔离正常评分；若允许降级，需要单独记录降级来源和覆盖率。

### F10 · P1 · 缺失安全观测被统计为零风险且可获得完美一致率

位置：[src/responsivegpt/evaluation/safety_metrics/frame_metrics.py:100](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/evaluation/safety_metrics/frame_metrics.py:100)；`episode_metrics.py:43`、`:50`；`alignment.py:56`。

全部物理指标缺失时frame风险为unknown、unsafe字段为False。episode给出physical_risk_exposure=0与各unsafe_ratio=0；与unknown/无违规决策比较时alignment_accuracy=1。部分缺失时，exposure把可用值相加后除全部帧数，增加缺失帧即可降低暴露。

影响：指标可奖励观测缺失，把unknown当安全。证据：`unknown_metrics`。

建议：保留valid/unknown状态、有效分母和覆盖率；无有效观测输出不可评价；在冻结规则中明确缺失处理，不能在正式结果后修改历史口径。

### F11 · P2 · 场景绝对覆盖使已保存的学习对决策不可见

位置：[src/responsivegpt/infrastructure/profile_loader.py:35](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/infrastructure/profile_loader.py:35)、`:43`；[src/responsivegpt/application/service.py:92](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/service.py:92)。

scenario_bias的标量直接覆盖global。合成画像保存的风险敏感度已升至0.55，highD有效值仍固定0.2。模板名称为bias，但实现是绝对优先覆盖，而非增量。

影响：日志显示画像变化不等于模型输入变化；启用这类模板时，学习可被持续遮蔽。证据：`overlay_hides_learning`。

建议：明确基础偏好与场景适配的合成规则，记录base/effective状态及来源；回归应检查最终输入与选择，而非只检查持久值。

### F12 · P2（旧规划评分）· 不完整未来窗口被当成完整负例

位置：[src/responsivegpt/evaluation/planning_quality.py:7](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/evaluation/planning_quality.py:7)、`:58`。

请求未来10位置，仅剩1个安全观测，high预测直接计fp=1，没有censored或窗口覆盖字段；窗口还包含当前位置，且不使用规划time_horizon_s。unknown预测也被二值映射为False。

影响：尾部/缺帧窗口和未来长度不同仍混入同一混淆矩阵；不能解释成一致时域的预测质量。证据：`truncated_future_window`。

建议：按时间定义窗口并明确是否包含当前时刻，保留截断/unknown状态。属于旧指标诊断；不要求为当前主线重评旧NAS结果。

### F13 · P2 · 反应时延用列表位置差冒充源帧差

位置：[src/responsivegpt/evaluation/safety_metrics/behavior_metrics.py:58](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/evaluation/safety_metrics/behavior_metrics.py:58)；[src/responsivegpt/interface/runner_core.py:1643](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/runner_core.py:1643)。

源帧100首次风险、150首次反应，返回reaction_delay_frames=1而非50。适配器可以跳过缺失actor的帧，critical选择也会稀疏保留，因此列表位置不等于源帧时间。观察窗口长度也有同类问题。

影响：帧缺口/选择不同的结果不可按当前字段直接比较真实时延。证据：`reaction_clock`。

建议：区分决策步、源帧和秒，并保留帧率；按冻结任务时钟计时。未使用该旧指标时不因此扩展当前工作。

### F14 · P2 · dry_run既可因unknown崩溃，也会静默写错CSV列

位置：[src/responsivegpt/interface/runner_core.py:1577](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/interface/runner_core.py:1577)、`:1584`；表头`:949`；[src/responsivegpt/application/online_inputs.py:19](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/application/online_inputs.py:19)。

合法的缺traffic_observation场景被清理为vrus_present=None，dry_run调用int(None)抛TypeError。补齐观测后仍有独立错误：表头43列，数据行40列，缺少planning_hint_admitted、planning_freshness_state、planning_refresh_blocked_reason，后面的RAG字段整体错位；num_rag_evidence实际读成字符串none。

影响：预检失败或产生外观可读但语义错误的度量文件。证据：`dry_run_unknown_vru`、`dry_run_csv`，raw CSV完整保存。

建议：所有模式从同一命名记录/字段表序列化，列数和类型验证应覆盖dry_run；unknown保留独立值。

### F15 · P2（默认目录并发）· 同秒同tag的独立运行共用一个目录

位置：[src/responsivegpt/evaluation/run_logger.py:12](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/evaluation/run_logger.py:12)。

默认目录只有秒级时间戳与tag，exist_ok=True。固定同一秒构造两个独立RunLogger，得到相同目录，A/B决策追加进同一文件；write_config还会覆盖相同配置路径。显式稳定目录的矩阵作业不一定触发此条件。

影响：独立运行身份混合，主日志、画像、checkpoint及配置可能不再属于同次运行。证据：`run_directory_collision`。

建议：新运行使用唯一run_id和排他创建；resume必须显式指定且验证原身份，不把目录已存在自动解释为可复用。

### F16 · P2（历史分片工具）· 分组键遗漏方法和协议身份

位置：[src/responsivegpt/experiments/aggregate_shards.py:143](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/experiments/aggregate_shards.py:143)、`:392`。

_group_key没有baseline_variant、use_profile_learner、mode、种子/调用身份。构造相同场景配置、不同方法的两行，工具把responsivegpt_full与risk_rule合成一个rollup，总事件数相加。它消费CSV时也未按运行资格排除行。

影响：历史工具可能把对照组当分片求和，输出的覆盖率和指标失去方法归属。证据：aggregation-probes.json的method_mixing。

建议：如果未来确实复用此工具，按完整方法身份分组，并校验唯一shard_id及样本不重叠。当前不因此启动旧矩阵、清理或补跑。

### F17 · P2（历史分片工具）· 对分片P95求均值不是总体P95

位置：[src/responsivegpt/experiments/aggregate_shards.py:360](/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/src/responsivegpt/experiments/aggregate_shards.py:360)。

两片分别100次请求，延迟全为1ms和100ms，各片P95为1和100。工具按attempt权重平均得50.5ms；合并200次请求后的真实P95为100ms。

影响：尾延迟被低估，不能把rollup的P95视作总体尾延迟。证据：aggregation-probes.json的percentile_averaging。

建议：从原始请求时延合并重算，或保留可合并分位摘要；若只有各片分位数，应保留各片结果。仅为历史工具诊断。

## 架构判断

实际主链是runner集中编排，而非各层独立承担明确契约：

```mermaid
flowchart LR
  A[入口与参数] --> B[runner: 选择与当前观测]
  B --> C[规划与RAG]
  C --> D[service: 模型响应与宽松修复]
  D --> E[trigger 与 learner]
  E --> F[直接保存画像]
  F --> G[runner: grounding修复与日志]
  G --> H[episode checkpoint]
  G --> I[评价与汇总]
```

1. **写权限混在生成链内。** service在runner做grounding验证之前已经保存画像；allow_profile_update是局部分支而非提交边界。要新增偏好机制，先界定快照、反馈事件、状态提案和唯一提交权限，避免每个模块各自写状态。对应F02—F07。
2. **身份在不同层各自定义。** 数据选择在runner/validator/fingerprint重复解析；规划与传输缓存不同键；日志默认目录身份不足。这些不是单纯代码冗余，已经导致自洽错误和运行混合。对应F01、F08、F15、F16。
3. **“可解析”与“有效”混用。** schema修复默认低风险，布尔unsafe字段丢失unknown，CSV人工按位置拼接。错误信息在边界被压成正常值。应在类型/结果状态层保留invalid、unknown、censored、fallback及有效分母。对应F09、F10、F12—F14。
4. **抽象接口未反映真实数据。** domain.ports.ProfileRepository标注DriverProfile，实际repo与learner使用多层dict，StepResult.profile也标注扁平DriverProfile。没有统一的版本化快照类型，实际业务靠动态字典传递。当前service入口、profile和case memory也没有可靠用户身份字段；本次未模拟跨真实用户攻击，故将多用户隔离列为尚未实现的结构边界，不冒充已经发生的泄漏。
5. **runner职责及资源生命周期过于集中。** runner_core共3323行，同时承担选择、学习许可、请求调度、错误降级、日志、恢复和统计；例如表头与dry_run序列化相隔数百行，产生F14。scene/safety history及全局frame records持续累积，prompt截断不限制内存持有量。这里只确认保留方式，未做最长运行压测或声称已经OOM；若实际主线复用，应按声明运行范围验证。
6. **动作返回与约束执行尚不等价。** 当前ResponsiveGPT回放链没有消费最终动作的env.step；已有单独DiLu闭环不自动构成full系统闭环。必须在实际控制接口验证F04，而非以返回guardrail或action_id认定完成执行保护。

也有有效边界：当前观测清理显式去掉回溯标签；规划新鲜度会拒绝过期hint；原生动作会拒绝缺失/不可用action_id；run validation区分执行与质量；成对统计代码按dataset/recording共享bootstrap权重。这些已存在的实现不应被笼统否定，但不能替代上述缺失的跨模块检查。

## 处理顺序与本次范围

先在G1固定实际选用链与状态/时间/控制契约；在所选组件的G2—G5中优先处理F01、F02、F06—F10，再建立F03—F05的提交/执行语义，验证F11是否进入最终输入。顺序仅是工程依赖建议，不推进任何阶段，不新增科学成功标准。

F12、F13以及F16、F17只有实际启用相应旧指标/工具时才需处理；F14/F15按实际入口复用情况安排。多用户隔离与完整full闭环属于已声明但尚缺的能力，不以新增人工标签、额外模型家族、DiLu复现或旧矩阵补跑弥补。

本次交付为审查报告、复现脚本、原始合成证据与哈希封存；业务修复未实施。门禁默认和before G1通过、before G2按预期拒绝。命令、退出码、复核与来源身份见 commands.json、gate-checks.json、verification.json和manifest.json。
