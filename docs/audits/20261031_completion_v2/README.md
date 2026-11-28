# ResponsiveGPT 当前完成情况审计

审计日期：2026-10-31（Asia/Shanghai）。审查者：Codex，单代理。执行依据：`20261028_execution`，范围修订 `20261029_scope_alignment_v2`。对象为当前工作区、现有验收证据，以及本次可读的本地/NAS历史矩阵；本次仅做审计。

**结论：已有可复用工程与历史实验资产，但当前“风险约束下的少反馈本车偏好适配”路线仍停在G0审计通过、G1待完成的位置。没有证据可将G1—G8升级为PASS；当前还不能称方法实现完成、正式实验完成或论文实证闭环完成。** 与10月28日基线相比，161个业务源码文件和21个测试文件完全一致，已盘点历史矩阵的作业状态及摘要哈希也无变化。10月29日完成的是范围与计划校正，没有转化为新方法实现或新正式结果。

**完成度按验收计数，不按代码量或作业数估计。** 当前49项必需标准，登记PASS为G0的3项，其余46项没有PASS记录。这个3/49只表示验收条目覆盖，条目工作量不同，不能解释为整个项目只做了6.1%的工作。

| 阶段 | 当前状态 / 已通过条目 | 实际完成与缺口 |
|---|---|---|
| G0 基线审计 | PASS，3/3 | 11份原验收artifact哈希保持一致；本次复核源码、329测试、关键反例和17个历史矩阵，原结论仍适用。 |
| G1 任务与方法契约 | NOT_STARTED，0/7 | 有方法背景、路线说明和工作包；没有已验收的冻结契约。G1要求的9个方法字段全部为null，任务数据/曝光/调用链也未正式冻结。 |
| G2 主线可靠性 | NOT_STARTED，0/5 | 有缓存、预算计数、checkpoint、资格检查等基础；跨模型缓存反例仍存在，持久请求账本及新协议三层资格未验收。G1未通过，不能进入G2验收。 |
| G3 偏好与反馈状态机 | NOT_STARTED，0/7 | 旧learner可改画像，但风险会改变长期参数，场景覆盖会吞掉学习值；用户身份、反馈去重、临时意图、版本与原子提交没有完整受验收链。 |
| G4 风险与快慢推理整合 | NOT_STARTED，0/6 | 有风险预测planning和提示消费；没有新路线所需的同版本偏好快照、证据整合、更新提案、校验及提交闭环。 |
| G5 完整系统最小闭环 | NOT_STARTED，0/6 | 有独立DiLu仿真经验；未发现full service输出进入纵向控制并驱动env.step的验收轨迹，也没有隐藏模拟目标闭环验收。 |
| G6 开发试验与正式冻结 | NOT_STARTED，0/7 | 没有新路线开发结果和正式manifest冻结；正式协议24字段全部为null。主指标、效应、安全margin、独立单位、样本与预算应在此阶段完成冻结。 |
| G7 正式实验 | NOT_STARTED，0/4 | G6未通过；当前17个矩阵均按历史身份保留，无新偏好路线正式运行验收。 |
| G8 分析与稿件 | NOT_STARTED，0/4 | 有设计与分析基础；C1—C5均NOT_EVALUATED，没有新路线正式证据到稿件主张的闭环。本次没有审阅稿件正文，不判定其文字完成比例。 |

逐项登记核对见[criterion-review.csv](criterion-review.csv)，机器结果见[audit-results.json](audit-results.json)。NOT_STARTED是现有验收状态，不表示没有可复用代码，也不等于这些科学假设已被否定。

**本次实际核验。**

| 检查 | 实测结果 | 结论边界 |
|---|---|---|
| 门禁完整性 | PASS；`--before G1`成功；`--require G1`、`--before G2`、`--before G7`均按预期exit 2 | 结构一致，下一阶段是G1；不代表方法完成。 |
| 源码身份 | 161个Python模块可解析，与10月28日SHA-256完全一致，新增/删除/变更均0 | 本轮未发现业务实现推进；不是全部路径的运行覆盖证明。 |
| 测试身份与复跑 | 21个测试文件哈希一致；329 tests，0 failure、0 error、0 skip | 验证已有行为回归；尚未实现的新契约不能由旧测试全绿替代。 |
| 原验收证据 | 11/11份G0 artifact哈希一致 | 原审计快照保留；不扩张原审计范围。 |
| 当前历史矩阵 | 本地6、NAS11，共17矩阵、460槽位；377 completed、72 dry_run、1 failed、1 started、9 not_started | completed是技术状态；started不证明进程仍在运行。 |
| 摘要来源 | 376份摘要匹配历史provenance；无哈希不符；与10月28日状态/摘要无变化 | 另1个completed缺同类完整来源链；其余无摘要/无对应来源的槽位不算哈希失败。 |
| 网络与业务运行 | 离线测试/探针期间Python连接被阻断，实际阻断尝试数0；未启动模型、训练或矩阵 | 没有产生新的科学实验结果或费用账单。 |

原始证据：[baseline-comparison.json](baseline-comparison.json)、[offline_verification.log](offline_verification.log)、[mechanism_probes.json](mechanism_probes.json)、[run_inventory.json](run_inventory.json)、[input-provenance.json](input-provenance.json)。运行环境及包版本见[environment.json](environment.json)。工作树原先已有大量未提交修改/文件，审计以逐文件哈希固定身份，不能仅凭Git HEAD代表当前代码。

**影响当前完成判定的实际断点。**

1. **G1契约仍未完成。** `protocol-freeze.json`的`method_contract_frozen`和`formal_protocol_frozen`均为false。方法版本、状态/反馈schema、风险来源、共同约束、三维偏好单位、更新规则、控制映射、端点语义、既往曝光/划分9项全空。现有总体说明自称草案；没有证据把它当冻结实现。其余正式阈值和规模在G6确定，不要求现在凭空填数。
2. **长期状态仍由风险驱动，且有效值可能不变。** `layered_profile_learner.py:121`起的风险/违规触发可直接增加长期风险敏感度和跟车时距。新增纯合成诊断中，0条偏好反馈、20次风险触发令risk_sensitivity从0.2到1.0、preferred_time_headway从1.2到约2.2；这只证明当前learner行为。复跑原探针又显示基础risk_sensitivity从0.2到1.0后，highD有效值仍为0.2，原因见`profile_loader.py:36`起的场景绝对覆盖。不能将画像数值改变作为已学得偏好的证据。见[risk-only-probe.json](risk-only-probe.json)。
3. **规划缓存仍可混用模型身份。** `planning_service.py:64`的key只含版本与system/user文本；合成A、B模型依次请求时，B调用0次却取得A提示，`observed_defect=true`。这是REL-01待修行为。时钟探针仍将3秒窗口按默认10行处理，并把稀疏/截断窗口计入FP；这里只保留诊断，不安排重评旧NAS预测。
4. **旧调用链缺少新状态机和请求恢复验收。** `service.py:49`的反馈仍为字符串，`:295`起走trigger→learner→repo.save；`profile_repo.py:83`起直接写JSON，没有本轮要求的身份、反馈消费与版本原子事务。`llm_jiekou.py:515`起在内存增加attempt再请求，持久usage由`runner_core.py:1257`的episode checkpoint保存，不能据此证明响应后checkpoint前崩溃可对账。存在预算/恢复基础，但REL-05/PREF-05需要实际故障注入证据；本次不虚构已经完成这些验收。
5. **风险planning尚非偏好巩固器，full尚非已接通的执行闭环。** `planning_service.py:20`输入为driver_type、反馈及风险/场景摘要；`planning_schema.py:21`主要定义风险预测、策略与有效期，没有新偏好提案提交协议。全源码`.step()`调用核对中，真正`env.step`在`dilu_closed_loop.py:48`的独立DiLu链；full现有主入口仍在runner中消费轨迹生成建议。不能用独立DiLu或脚本替身证明full实际行为收益。
6. **新科学证据尚不存在。** 没有新路线冻结主比较、开发/留出清单、独立隐藏目标、正式运行manifest及主指标结果。旧`formal_inference_eligible`主要由profile pilot开关决定（`runner_core.py:1242`），旧报告的READY取决于`primary_matrix_ready`（`report_writer.py:43`），都不能替代新协议的technical_complete/evaluation_valid/claim_supported。C1少反馈、C2偏好保持、C3结构化推理、C4快慢成本、C5实际行为均仍待评价；不能写成SUPPORTED，也不能因未做实验标成NOT_SUPPORTED。

源码审阅身份、方法签名与产物查找边界见[reviewed-sources.json](reviewed-sources.json)。未找到计划名下的task-contract、method-spec-frozen等交付文件是补充线索；结论同时依据冻结项、状态记录与实际代码，不只依据文件命名。

**历史资产的可用价值。** 适配器、风险计算、RAG支持、快慢调用、预算/checkpoint、实验编排、统计/来源链及DiLu技术经验可复用。17个历史矩阵在现行`legacy-results-disposition.csv`中全部`new_preference_primary_eligible=false`。历史画像utility的旧CI跨零、旧规划比较方向混合、实际token预算不匹配等限制仍保留；本次没有重新估计历史统计，更没有把旧结果改名为新方法结果。它们是工程及诊断资产，不是新路线正式完成的分子。

**下一项严格按现行计划推进。** 先完成G1的7项验收：冻结一个纵向任务、三个偏好维度、模拟反馈/隐藏目标、风险与共同约束、可执行更新规则、控制接口、实际调用链与既往曝光/留出政策，提交完整证据后再进入G2。随后依次完成主线可靠性、偏好状态机、慢层整合、full最小仿真闭环，才进入开发与正式协议冻结。当前不具备启动新路线正式实验的条件。

这些工作不包含人工标注、真人招募、标注UI、依赖人工标签的OOF风险训练、DiLu数值复现、Ada002恢复、更多模型家族、旧矩阵补齐或强制三数据集覆盖。原探针顺带复现的inD fallback、grounding旧计数与相对路径问题只保留为历史诊断；未被G1选入主线的组件不作为当前阻点或新增任务。

**审计执行与限制。** 首次使用系统`python3`（3.9.6）复跑，在`str | None`类型注解处中断，不能计入通过测试；失败记录与原脚本封存于[../20261031_completion_v1/failed-attempt.json](../20261031_completion_v1/failed-attempt.json)。随后使用既有`/opt/anaconda3/bin/python`（3.12.4）完成上述核验，没有安装依赖或改业务代码。当前该环境未安装gymnasium/highway-env，不等于独立历史仿真环境不存在；本次未验收仿真运行环境。

实际命令见[commands.json](commands.json)及[supplemental-commands.json](supplemental-commands.json)。本次不改验收标准、协议、阶段状态、科学状态、旧审计快照或NAS原产物；仅新增本地审计证据，并在registry及execution-log登记这次复核。全量逐帧语义重评、原始轨迹再生成、外部文献更新、稿件正文审阅和科学统计重算不在本次审计范围内。最终文件身份由本目录`manifest.json`固定；登记后的门禁复核见`registration-verification.json`。
