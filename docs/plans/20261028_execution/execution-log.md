# 执行记录

## 2026-10-28 · 基线审计与计划建立

- 完成：G0指定范围只读审计；新审计脚本、来源哈希、329项测试、关键探针、NAS/本地17矩阵盘点、376摘要来源匹配；3项历史规划簇统计重算；旧表和原生链重核验。
- 结果：代码与前审计相同，关键缺陷仍存在；新偏好闭环未实现，协议未冻结。
- 未执行：业务代码改造、模型/API调用、训练、下载、NAS原产物改写、正式新路线实验。
- 下一项：G1，按逐项标准提交task/method/risk/feedback/control/split契约及近邻差异；通过后进入G2可靠性修复。
- 证据入口：docs/audits/20261028_route_gap/README.md 与 provenance.json。

## 后续每次执行必须补充

日期；阶段与条目ID；操作/命令；实际代码与协议版本；证据路径及SHA-256；测试/结果；未完成与失败；PASS/FAIL/HOLD理由；科学结论状态（如适用）；下一项。改变标准、阈值或方法需列旧值、新值、理由、影响的既有证据和需要失效的下游阶段。

## 2026-10-29 · 计划与门禁完成

- 交付：G0—G8计划、52条验收、逐文件工作包、旧矩阵处置、冻结项、状态registry与只读检查器。
- 当前：G0 PASS；G1—G8 NOT_STARTED；科学主张未评价；正式协议未冻结。
- 检查器10项行为验证全部通过，覆盖虚假PASS、证据/标准哈希篡改和越级执行阻断；其作用仅为结构与证据完整性。
- 根AGENTS.md记录后续执行约束；未进行业务修复、API调用或正式新实验。
- 审计脚本新增已有快照保护，防止复跑覆盖已验收证据；新审计须新目录。

## 2026-10-29 · 按用户要求清理非主线任务

- 修订ID：20261029_scope_alignment_v2。用户明确要求剔除人工标注及当前路线无关工作。本次仅修改计划、标准、状态元数据与根执行规则，不实现业务功能。
- 原因：上轮把旧动作评测的标签缺口与当前偏好路线混列，工期包含“标注问题”，旧背景文件保留真人盲评分支；虽未在52条标准中强制人工标注，仍会造成执行范围误读。
- 旧→新：52项→49项；33保留、16收窄、3移除。移除REL-03（独立inD及历史影响普查）、REL-04（旧grounding计数修复）、REL-08（过时CLI清理）；实际使用组件的正确性仍由MET-05/REL-02与集成验收覆盖。
- 明确排除：任何规模的新增人工动作/风险/偏好/CoT标注、真人招募、双人一致性/仲裁、标注UI、依赖人工标签的OOF训练；以及DiLu数值复现、Ada002恢复、额外家族扩跑、旧矩阵补齐、独立RAG/法规项目、三数据集全覆盖和通用工程清理。隐藏模拟目标与实际行为评价保留，不以少量标注变相恢复上述任务。
- 标准及协议身份：修改前文件和SHA-256见revisions/20261029_scope_alignment_v2/before-manifest.json；逐条旧/新值见criterion-changes.json；当前criteria SHA-256已在registry更新。范围更新不填入任何方法/正式参数，不放宽delta_star、安全margin或科学主张。
- G0及影响：G0三项原标准、PASS记录和证据哈希未改。G1—G8此前均NOT_STARTED且无PASS证据，故无已通过下游证据需失效；状态仍NOT_STARTED。C1—C5仍NOT_EVALUATED，方法与正式协议仍NOT_FROZEN。
- 实际检查命令：`python3 scripts/check_route_acceptance.py`（exit0）；`python3 scripts/check_route_acceptance.py --before G1`（exit0）；`python3 scripts/check_route_acceptance.py --require G1`（预期exit2）；`python3 scripts/check_route_acceptance.py --before G2`（预期exit2）。完整命令/输出见本修订verification.json。
- 另外核验：52→49逐项覆盖与去留数、G0证据不变、冻结值和主张不变、模拟来源且无人工要求、14份修改前快照哈希、161业务模块哈希。连同4项门禁检查，共10项一致性检查通过；不代表方法完成或科学效果成立。
- 未执行：人工标注、业务源码修改、NAS写入、模型/API调用、训练或正式实验。下一项仍为G1，仅冻结本车少反馈偏好适配所需契约与实际调用链。

## 2026-10-31 · 当前完成情况复核（不推进阶段）

- 审计ID：20261031_completion_v2；审查时间：2026-10-31T14:02:34.382618+08:00；审查者：Codex单代理。依据当前49条标准逐阶段核对，复核既有G0证据；未启动G1实现或后续实验。
- 完成判定：G0仍PASS（3/3），G1—G8仍NOT_STARTED（其余46条无PASS）；C1—C5仍NOT_EVALUATED；method/formal均未冻结。登记复核元数据，不改任何原验收记录、标准、协议或阈值。
- 实测：329离线测试，0failure/error/skip；161业务源码和21测试文件与10月28日SHA-256一致；11份原G0证据哈希一致。17矩阵460槽位仍377 completed、72 dry_run、1 failed、1 started、9 not_started；376摘要来源匹配，作业状态/摘要与10月28日无变化。旧结果不计新偏好主实验完成。
- 反例：跨模型planning缓存、风险流改变长期画像、scene覆盖及旧时钟探针仍复现；新增0偏好反馈合成风险诊断risk_sensitivity 0.2→1.0，时距1.2→约2.2。均为实现诊断，不是新方法科学效果。范围外旧缺陷不自动加为主线门禁。
- 实际命令：`MPLCONFIGDIR=/private/tmp/responsivegpt-completion-20261031 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python -u docs/audits/20261031_completion_v2/audit.py`；`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python docs/audits/20261031_completion_v2/review_completion.py`；门禁默认、`--before G1`预期exit0，`--require G1`、`--before G2`、`--before G7`预期exit2，均符合预期。完整参数/输出见审计commands与verification。
- 失败保留：初次系统python3为3.9.6，在类型注解处中断；v1失败记录及manifest保留。随后用原有Python3.12.4完成复核，未安装依赖，未将失败尝试记为测试通过。
- 身份与证据：Git HEAD仍245c2c8174022ec93c3a68ff7285f10fdea37116，工作树身份以source_snapshot/test-source-hashes/reviewed-sources为准；协议SHA-256 `0919b65cb3f4617263bab144af3ca3d97a24196c028c813b9f59bbe7ab95286d`。报告 `docs/audits/20261031_completion_v2/README.md` SHA-256 `a38d3de4b99427079b14853e9fbbee822e1a0e254ed20e5150d60c88e1582b70`；机器结果audit-results.json SHA-256 `6d34468fd101ecf80f5f7619480890d6ecf3ef3f074b7ef40538626a487fa0ca`；全部原始证据与脚本由该目录manifest.json封存，登记复核见registration-verification.json。
- 本次仅新增本地审计与管理登记；未改业务代码、NAS、旧审计证据，未调用模型、训练、恢复中断请求或跑正式实验。下一项仍是G1七项契约/任务/曝光与调用链冻结，之后按G2→G8推进；不添加人工标注或旧矩阵补跑任务。

## 2026-11-02 · 贡献差距审查与文档入口清理（不推进阶段）

- 用户范围：评估“LLM个性化驾驶代理适配不同驾驶风格、提高适应性”与当前实现的距离，并清理无关资料。本次实施文档入口清理与证据审查，不修改业务算法或新增实验任务。
- 结论：有工程原型与历史工具，尚缺新路线学习语义、状态/慢层提交、full执行闭环和独立效果证据。G0 PASS、G1—G8 NOT_STARTED、49项标准中原3项PASS、C1—C5 NOT_EVALUATED不变；方法/正式冻结均false，不改标准、参数或阈值。下一项仍为G1七项契约。
- 实际命令：`python3 docs/audits/20261102_contribution_gap_v1/audit.py`（exit0）；脚本内逐项执行门禁默认及`--before G1`预期exit0、`--before G2`预期exit2，源码/测试/既有证据哈希比较、局部合成探针、旧README与Git原文比较和入口链接检查。原命令、原输出、退出码与输入身份见commands.json、input-provenance.json、source-identity.json。登记后执行本目录seal.py封存复核，结果见registration-verification.json。
- 实测：161个Python业务模块与10月31日身份一致，21个基线测试文件未变；100份已有审计/范围修订快照未变；本次不复跑329业务测试。0偏好反馈、20次合成learner调用使风险敏感度0.2→1.0、时距1.2→约2.2秒，highD有效风险敏感度仍为0.2；这是局部反例，不是科学效果或全服务验收。
- 清理：根README 520→79行；实验README 495→38行；原1015行资料逐字节留在docs/reference/20261102_legacy_workflows，包括本地输出、NAS操作与旧制图指令。旧流程退出当前入口；历史源码、配置和审计依赖尚不足以安全删除，故没有删除业务文件、结果或失败记录，不宣称释放存储。
- 身份与证据：原Git HEAD及工作树、当前协议等哈希见commands与input-provenance；报告README.md SHA-256 `e9ed4f60a2f22b4e5aa2cf27b44022adbb18d723eab08bed6a8b69e416ed5146`；audit-results.json SHA-256 `77afd6960781fb70bf6d401cfc8cb255c433d17aad8ce14efe584a0d76c4b5a0`；完整审查目录由manifest.json封存。registry仅追加本次复核元数据，不覆盖原G0证据。
- 未执行：模型/API调用、训练、全量或正式矩阵、人工标注、NAS访问/写入、旧审计改写、Git提交或推送。没有将排除任务恢复为门禁。

## 2026-11-07 · 独立代码与架构审查（不推进阶段）

- 用户要求脱离既有结论重新严格审查工程；沿入口、状态、调用、恢复与评价实际追踪，未实施业务修复。
- 审计ID：20261107_independent_code_v1；17项已复现问题，20个合成反例。329项既有离线测试0failure/error/skip；真实socket连接被阻断。初次测试导入失败和首次dry_run探针失败均保留。
- 重点：零号分片失效且多层校验同错、冻结画像仍写、风险/自提调参直接改长期状态、护栏未验证动作、反馈无身份与否定误判、画像截断写、未知usage与恢复清证据、规划缓存跨模型、空输出默认低风险、unknown风险统计为安全。其余条件性/历史工具问题见报告，不自动加入主线门禁。
- 161业务Python源码、21测试、4脚本身份封存；审查阅读范围明确记录，不宣称逐行穷尽全部代码。所有原始合成证据、命令、失败记录及SHA-256见新目录manifest.json。报告SHA-256：023ffc6a4be0d42d6260edd8fbeed53f40ab25d5a7184a7d198bc591f499c29c。
- 实际命令：run_checks.py snapshot/gates/tests、probes.py、aggregation_probes.py、finalize.py，完整前缀/退出码见commands.json；门禁默认/before G1预期通过、before G2预期拒绝。
- G0原审计PASS保留；G1—G8及C1—C5不变；无新增PASS，无冻结变更。未改业务代码/测试/历史结果/旧审计，未读取业务数据或NAS，未调用付费模型、训练或实验矩阵。

## 2026-11-07 · 17项审计问题全量修复计划（未开始修复）

- 用户要求所有审计发现必须修复。专项ID：responsivegpt_remediation_20261107_v1；F01—F17全部mandatory，含F12/F13及F16/F17旧指标/工具；六项架构控制同时纳入，非新增六个已复现漏洞。仅有界修码/合成验收，不增加历史补跑、人工标注、额外模型或训练。
- 交付：详细计划、17项issue-matrix、六项architecture-matrix、repair-plan机器清单；W0—W7依赖、代码落点、20反例映射、回归与故障矩阵、事务/恢复/缓存/时钟/执行架构、迁移/影响/关闭标准齐全。初估98—152人时另留15%—25%余量，非日期承诺。计划SHA-256：eceaad01efc679e8fc2169a3457b87bba2640a391cb2917a4de19fa057ab4542。
- 状态：全部F/A为OPEN、已关闭0；G0历史PASS、G1—G8及科学状态不变；原49条标准与protocol-freeze逐字节不变。新增专项registry不代替阶段验收。
- 实际命令：prepare.py、build_plan.py、validate_plan.py、finalize.py（本地已有Python3.12）；默认/before G1门禁预期exit0，before G2预期exit2；实际参数/输出/退出码见commands.json、gates-before/after.json和verification.json。
- 未实施业务修复、未新增/修改业务测试、未重跑329测试（仅文档计划且186代码/测试/脚本hash未变），未调用模型/API、训练、实验矩阵或访问NAS；旧审计59项封存hash保持一致。计划和失败历史只读保留。

## 2026-11-07 · W0 / G1方法与接口契约完成

- 用户明确授权W0。单代理按Phase 5方法技能完成任务/状态反馈/风险约束/控制/评价时钟与缺失/身份恢复/迁移规范、15个schema定义、30个schema例、开发实例与旧17矩阵曝光登记、现有/待实现调用链、七个原始来源近邻比较及假设/反证交接。
- 方法设计responsivegpt_risk_conditioned_feedback_v1首次冻结；9个G1必需字段及证据hash已填。MET-01—07逐条内容复核PASS，G1 PASS；G0原证据未改，G2—G8仍NOT_STARTED，C1—C5仍NOT_EVALUATED。正式冻结false，G6专属字段保持null。
- 设计审查修正无作用seed假独立、jerk维度门控退化、停车实际加速度和迟到方向反馈归因，均在首次冻结前记录于design-decisions.md；没有模型/性能结果调参。
- 实际命令：prepare.py、write_contracts.py、build_schemas.py、validate_contracts.py、review_and_freeze.py（/opt/anaconda3/bin/python，PYTHONDONTWRITEBYTECODE=1）。草案87、扩展98、最终101项合同检查通过；最终101项封存前重验通过，原结果全部保留。命令/退出码/身份见本批commands.json与manifest.json。
- 限制：这些是schema/语义示例与独立解析算例，不是业务缺陷或env.step实现验收。161业务源码、21测试、4脚本未改；未重跑旧329测试、未读取NAS/私密配置或训练/调用模型；检索仅发送公开论文链接/标题，Nature入口失败改用PMC原文。
- 专项W0 VERIFIED；全部17项F与六项A仍OPEN、已关闭0。下一项为G2/W1，未在本轮执行。

## 2026-11-07 · W1身份与选择可靠性修复

- 用户授权继续下一工作包；开始前默认与before G2通过，before G3预期拒绝。W1 VERIFIED；F01 VERIFIED，F08/F15 IN_PROGRESS；其余14项F与六项A仍OPEN。G2 IN_PROGRESS，无G2标准提前PASS，G0/G1原证据和C1—C5不变。
- 修复零号分片/end=0、严格参数解析、选择全集与适配池/limit执行子集独立验证；source/census改变先拒绝恢复。规划外层/JSON/messages/RAG/embedding缓存增加模型/endpoint/设置/内容身份且保留合法命中；新namespace不删除旧缓存。UUID目录、create/resume、排他marker和单写者锁接入builder。
- 最终命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir docs/verification/20261107_remediation/W1_v1/final；353项（329保留+24新增）0failure/error/skip、0真实网络。实际CLI/runner、真实builder恢复与拒绝、4进程独立创建、缓存替身均通过；原始选择输入/输出与source/config身份封存。无付费模型、NAS、训练或矩阵。
- 修改13份既有业务文件、新增3份业务模块、2个回归模块和2个校验脚本；3份既有测试仅目录所有权夹具时机/缓存v3断言迁移，未删/跳过。原15项红测6fail/9error及首次全量1fail/19error完整保留，修正原因见content-review.json。差异相对W1 before而非Git HEAD。
- replay代码升版responsivegpt_replay_w1_v31，非新偏好方法实现；49条标准、protocol-freeze及已封存审计/计划/W0逐字节不变。旧无身份run禁止隐式恢复，当前无checkpoint保留并拒绝；_prepare_resume_run_dir完整恢复及ledger归属留W2，快慢RAG同快照/记忆隔离留W5。不能最终关闭F08/F15。
- 证据：docs/verification/20261107_remediation/W1_v1/README.md、content-review.json、commands.json、source-identity.json、raw-output-review.json及manifest.json；单代理内容复核不称独立人工评审。下一项W2；后续源码变化需失效并重验受影响F01证据。

## 2026-11-07 · W2存储、持久请求账本与故障恢复完成

- 用户授权继续W1之后的W2，并要求继续未完成验收。开始门禁默认/before G2通过、before G3预期拒绝。W2 VERIFIED；共享代码修改前F01当前记录已失效并存evidence_history，现按新源码重验；F15最终VERIFIED。当前关闭2/17，六项A仍OPEN；G2 IN_PROGRESS，无新阶段PASS或科学SUPPORTED。
- 新增atomic_io、request_ledger、run_recovery、decision_result、frame_record_schema。17份既有业务文件修复；原子JSON验证/替换/迁移、单run账本owner与锁、发送前attempt/reservation、响应先落盘、unknown保留、不自动重发/fallback/JSON修复；checkpoint不可变提交、缺失/损坏pointer恢复、原日志归档后投影；严格核心响应与47列统一命名CSV、独立资格标记。
- 实际最终命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir docs/verification/20261107_remediation/W2_v1/final2；378项（353保留+25新增）0failure/error/skip、0真实网络。七个请求断点/四个原子文件断点实际退出子进程；首次响应落盘后中断的真实CLI恢复及幂等再恢复仅两次不同帧提供商替身调用、known20/reserved0/unknown0；unknown断点保持2570预留额度。
- 固定同秒/tag四进程各独立run/ledger/响应/成本；同run双写者及关闭writer拒绝。空响应真实CLI原生成功0、降级2且画像字节不变。normal/dry_run/inspect保留VRU None，坏列validator拒绝。10,000行序列化RSS/文件大小实际记录，范围仅serializer，不替代完整系统资源验收。
- 失败保留：首批10例19子测试fail/4error、full1的2fail/42error、full2的2error、integration1夹具路径错误及基线脚本缺静态JSON启动失败；无删除/跳过既有测试。兼容夹具补齐必填核心字段，旧重试/修复/删除期待显式改为新拒绝/保留契约；非有限TTL拒绝不授予新鲜性。基线复核v2用W1 hash验证静态JSON后隔离运行，原VRU异常与43/40列、num_rag_evidence=none均重现。
- replay版本responsivegpt_replay_w2_v32，不是新偏好算法实现。F06反馈版本/CAS同事务留W4；F07新链集成留W5/W6；F09全链语义/快照留W5；F14时钟缺失汇总留W3；F08仍待W5。49标准、protocol-freeze、G0/G1、已封存审计/计划/W0/W1逐项hash不变；未调用真实模型、训练、矩阵或NAS写入，旧结果未重算。
- 证据：docs/verification/20261107_remediation/W2_v1/README.md、content-review.json、commands.json、raw-output-review.json、source-identity.json、test-retention.json及manifest.json。下一项W3；后续共享源码变更需失效并重验F01/F15，不得越级G3。

## 2026-11-07 · W3时钟、缺失与汇总完成，G2保留未完成项

- 用户授权继续W2之后的下一项；已按G2依赖检查实施W3。原F01/F15当前证据先失效并存history，现按responsivegpt_replay_w3_v33重验；F10/F12/F13/F14/F16/F17最终VERIFIED，共8/17项，六项A仍OPEN。
- 实际最终命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir docs/verification/20261107_remediation/W3_v1/final2。405项（378保留+27新增），0failure/error/skip、0真实网络调用。两项旧夹具按严格窗口/删失契约迁移，未删测试；红测、回归失败、夹具启动错误和命令参数错误全部记录。
- 新metric_observation/evaluation_clock/request_latency/aggregation_identity/analysis_destination；59列frame v3、当前metric v2。全缺失不为0风险/1一致率，三值与分母跨实际CLI/CSV/JSON/weighted/table保留，伪补0拒绝；严格未来窗/覆盖与源帧/步/秒分别输出。合法分片经实际源/hash/SelectionManifest/资格独立核验，异身份/重复/重叠拒绝、漏片不完整；唯一attempt原始SQL时长重算P95，200样本P95=100ms，缺原始数据不可计算。分析默认新本地目录，旧表不覆盖。
- before源码隔离复现F10零风险/完美一致率、F12截断FP、F13列表差1、F16异方法同组及F17均值50.5；新原始内容/SQL owner/响应hash/时钟/输出复核保存。49标准、protocol-freeze、G0/G1记录、旧审计/计划/W0/W1/W2封存逐项hash保持。
- G2按原五条复核，见docs/verification/20261107_remediation/W3_v1/G2-criterion-review.json。REL-01实际内部cache_scope/私有状态传递、REL-02反馈到达与意图TTL任务钟共同边界、REL-07完整10000源帧/2身份/4并发runner资源验收尚缺；现有10000行serializer和账本并发不能替代。G2 IN_PROGRESS，下一项先补齐这三处并重验五条；不越级验收W4/G3。REL-05/REL-06确认当前入口范围证据，F07/F09跨包仍未最终关闭。
- 未实现新偏好方法/仿真env.step，未执行真实或付费模型、训练、全量矩阵、真人标注、NAS写入或历史结果重算；科学C1—C5未评价，正式协议/预算未冻结。证据入口：docs/verification/20261107_remediation/W3_v1/README.md、content-review.json、raw-output-review.json、commands.json、source-identity.json、test-retention.json及manifest.json。

## 2026-11-07 · G2缓存／时钟／完整runner资源收口PASS

- 用户明确授权补齐三处缺口；先验证before G2通过、before G3拒绝，再记录失效全部八项当前VERIFIED并保留history。实际缓存作用域穿透规划/fast模型/RAG，ContextVar恢复；run独占256组合LRU，64历史及源帧上限；受控事件source-clock可见性和临时到期接入实际CLI，不实现或冒充G3学习提交。
- 最终命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir docs/verification/20261107_remediation/G2_closure_v1/final3；424项（405保留+19新增）0failure/error/skip、0真实网络调用。唯一旧断言迁移为RAG缓存v4；原回归不删不跳过。失败迭代、300帧预检及首轮10000帧结束处理RSS超限失败均保留；原1GiB/512MiB上限不变。
- 完整实际命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/validate_runner_resources.py --output-dir /private/tmp/responsivegpt_g2_resource_full4_v1_20261107；关闭后原字节复制保存在docs/verification/20261107_remediation/G2_closure_v1/resource_full4（迁移映射与逐文件哈希见relocation-verification.json）。四独立run各10000源帧，5Hz/至多60s episode、快层5帧间隔、规划10帧，两个主体A/B跨run，真实CSV适配器/builder/快慢/RAG/日志/绘图、仅外部提供商离线替身。开始屏障和父进程确认4并发；每run唯一event/frame集合、时钟/owner/响应hash/全日志和资格实读核验；history64/cache256、RSS<=1024MiB/输出<=512MiB。
- 响应落盘后真实退出，控制器先核验无未知usage/未决发送再恢复，提供商替身日志数与持久attempt相符，完整再次恢复新增0调用且资源亦达标；保留故障现场和所有恢复归档。ledger revision和轻量投影避免重复读大prompt，导入旧checkpoint不退回已发生费用。
- G2原REL-01/02/05/06/07逐条实质内容复核PASS，标准/协议没有放宽；G2 PASS、G3—G8 NOT_STARTED，下一项G3/W4。八项F按当前源码重验仍8/17，六项A未终验，F07/F08等跨包项保持原未完成状态。新画像/CAS/临时delta/有效快照/执行闭环仍待W4—W6。
- 49标准、protocol-freeze、G0/G1记录与封存审计/计划/W0/W1/W2/W3逐项SHA-256不变；重放身份responsivegpt_replay_g2_v34，新方法/控制器仍未实现、正式协议预算未冻结、科学C1—C5未评价。无真实API/付费/训练/正式矩阵/真人标注/NAS写入/历史重算。证据：docs/verification/20261107_remediation/G2_closure_v1/README.md、content-review.json、raw-output-review.json、G2-criterion-review.json、commands.json、source-identity.json、test-retention.json、resource_full4及manifest.json。

## 2026-11-07 · W4 / G3 状态与反馈事务验收

- 用户授权继续下一项；before G3通过后保存源码/注册表/标准/协议快照。共享变更前失效G2五条及八项当前VERIFIED并留history，未以高阶段名义绕过返验。
- 实现显式初始化/迁移、唯一SQLite提交器和一致读事务；受控事件来源/目标/主体/时间/范围检查、去重/冲突、pending32、共识及边界校验、临时TTL/撤销和CAS。旧service不再重置或保存画像，风险/字符串/tuning无写权限；有效反馈仍经新入口到达实际快/慢/RAG提示及建议。
- 最终命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir docs/verification/20261107_remediation/W4_v1/final7；463项=424原断言/方法原样保留+39新增，0failure/error/skip/真实网络。focused1 SQL占位符错误和full1 census夹具错误原样保留。
- 六个真实os._exit(83)事务断点在本地APFS验证完整旧/新版、反馈消费/版本/审计/回执一致；双进程同expected_version只一方提交，另一方stale_proposal。保留崩溃前恢复原字节、恢复后DB和实际进程结果。
- 在线评分由独立外部callback实际执行并先fsync回执，再mark/ingest/commit；回放不重复评分/学习。该夹具只证明顺序，不是正式行为终点。冻结DB/JSON/case memory及实际CLI/session均无学习写入。
- 首轮完整返验命令--output-dir /private/tmp/responsivegpt_w4_replay_resources_v1_20261107：四路各10000源帧完成，但期间新增在线模块/测试导致再次恢复被身份守卫拒绝，该轮FAIL完整压缩保留，不放宽检查。最终全源码冻结后完整重跑--output-dir /private/tmp/responsivegpt_w4_replay_resources_v2_20261107通过，含响应落盘退出/安全恢复/完整再恢复0新增发送。
- 补充命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. /opt/anaconda3/bin/python docs/verification/20261107_remediation/W4_v1/validate_state_resources.py --output-dir /private/tmp/responsivegpt_w4_state_resources_v2_20261107；四个独立store、每store两主体轮流、10000源观测/2000总决策tick，实际builder/快慢/RAG/SQLite，socket禁止/外部替身。两压力批次按1024MiB RSS/512MiB输出、cache256及原日志/时间边界复核；迁移保存路径与逐文件hash见relocation-verification.json。
- 完整G2批次成功后，重启反例确认未绑定协议会从online回落adaptation并越过评分门禁；仅修改未被该runner导入的StateStore/PreferenceCommitter并加一个测试文件。修后默认继承协议/规则，显式漂移拒绝；before/final见证、463回归和新状态压力重跑通过。旧状态压力压缩保留intermediate。G2的116个静态传递可执行依赖逐hash与最终相同，见G2-dependency-scope.json；保留G2原234文件源码，不用新全源码再次恢复旧run，不改身份或结果。
- G3原PREF-01..07逐条实读PASS；G2原五条依据相同实际依赖及最终回归返验PASS。原八项重验，F02/F06新增VERIFIED，共10/17；F03/F05/F11仅局部，七项F及六项A保留。下一项G4/W5；完整LLM提案/可信局部对比/记忆/执行未冒充完成。
- 原49标准、protocol-freeze、G0/G1记录与旧审计/计划/W0—W3/G2封存逐hash不变。新重放身份responsivegpt_replay_w4_v35，候选方法及控制器implemented仍false；正式冻结/科学状态不变。没有付费API/训练/正式矩阵/真人标注/NAS写入。证据：docs/verification/20261107_remediation/W4_v1/README.md、content-review.json、raw-output-review.json及manifest.json。

## 2026-11-07 · W5/G4 风险、慢提案与反馈记忆整合

- 用户授权继续；开始时 --before G4 通过并保存原源码/协议/registry。共享变更前将G2/G3当前证据移入历史，未改变原49条标准或越级启动实验。
- 接通冻结纵向风险、连续可行区间/停止积分/实际jerk、原决策三维对比；版本化推理schema与证据/约束/scope/冲突验证；direct/generic/structured同输入/接口；有界提案经唯一SQLite提交器，旧risk/tuning/字符串助手不再有写权。私有反馈记忆只读独立于公共KB。
- 慢队列分离enqueue/worker/collect，单用户一个pending，源时钟两秒TTL与当前有效状态复核；真实独立慢模型进程阻塞时快层仍完成。三个实际退出断点、原子回执恢复与超时unknown保留证明不重复学习/重发；窄窗完整执行器对账仍留W6/F07。
- 最终命令：PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir docs/verification/20261107_remediation/W5_v1/final；498通过=462原方法/断言不变+1错误关键词断言明确迁移+35新增，0failure/error/skip/socket。500预定种子独立数值参考；四类提案/伪造中间结论/跨用户/TTL/上下文/成本留痕均验证。
- 完整资源命令：scripts/validate_runner_resources.py --output-dir /private/tmp/responsivegpt_w5_replay_resources_v1_20261107；四并发各10000源帧/34片段、真实CLI/CSV/快慢/RAG/账本/日志/绘图，响应落盘退出/恢复及完成后恢复0新增发送。晚期W5-only改动不在该runner的119可执行依赖中，逐hash相同；原240文件源码和原run身份保留，未用新全源码恢复。
- 最终新入口资源命令：docs/verification/20261107_remediation/W5_v1/validate_state_resources_final.py --output-dir /private/tmp/responsivegpt_w5_state_resources_v2_20261107；四个独立store，每store两主体、10000源帧/2000快层/900风险规划/200偏好提案、850提示采用；cache≤256/history≤64/pending≤32，RSS与原始输出均在1024/512MiB界内。typed压力是单执行器顺序调用，不声称生产并发资源已验收。
- regression01/02/04/06等失败原样保留。中期压力后复核发现caller协议被覆盖、历史planning fallback吞掉unknown超时、拒用规划出处错误；保存before/after见证，修正三处仅W5文件并重跑最终测试及typed压力，中期原字节压缩封存。
- 原始命令、来源身份、响应/请求/hash、SQL状态/消费、四类结果及两压力完整源帧已实读，见 docs/verification/20261107_remediation/W5_v1/raw-output-review.json。八个旧manifest共18591文件逐hash不变；原W0参数/protocol/49标准与科学C1—C5均不变。
- G4原六项与G2/G3返验PASS，新增F03/F05/F08/F09/F11与A01终验，累计15/17和1/6；F04/F07与五项架构控制继续W6/W7。G5—G8未验收，无env.step/付费API/训练/人工标注/旧矩阵/NAS写入，也无科学收益主张。证据：docs/verification/20261107_remediation/W5_v1/README.md 与 manifest.json。

## 2026-11-08 · W6 完整纵向执行、反馈与恢复

- 进入前 --before G5 通过；共享代码变更使G2/G3/G4证据失效并移入历史，当前最终源码重新验收。原49条、W0参数、protocol-freeze与G0/G1未变。
- 实际service的ControlProposal经共同检查后由真实env.step执行；原生物理与W0 ExecutionOutcome、当前源钟和执行边界实测wall钟均保存。P1/P2独立隐藏目标先持久评分再延迟反馈，单writer提交，未闭合/未可见/删失状态不删除。
- 两进程各独立SDK/SQLite连接与128缓存，BEGIN IMMEDIATE共享全run预算。14个真实终止断点、未知不重试、prepared单次发送与已知响应本地重放；完成再恢复0新增调用。
- 最终实际命令见 docs/verification/20261107_remediation/W6_v1/commands.json：527回归=498原测试不变+29新增；新执行与原CLI各4×10000源帧。完整原始SQL、gzip轨迹、请求/响应、费用和资源监测实读，不以绿色测试或结构checker替代内容评审。
- 首次P1资源超1GiB失败原样保留；修复RAG全历史原始请求扫描与累计来源、流式usage标量读取，执行日志/轨迹无损压缩。v2通过后补齐ExecutionOutcome和gzip原子导出，最终版本再次完整重跑，并检查临时文件输出占用。恢复字段顺序/预算异常吞掉、兼容Mock来源及新增wall时间比较的中间失败日志均保留。
- 最终40,000实际源帧：每run2000决策、1932闭合行为窗、68未闭合目标；固定窗67 observed+1 censored。原CLI另40,000源帧为工程重放，不混为实际执行效果。九个封存manifest共25296文件逐hash不变。
- 17/17 F和A01/A06 VERIFIED；G2/G3/G4返验PASS。G5 SIM-01—05 PASS、SIM-06 HOLD（未做真实模型pilot）；无付费API/训练/人工标注/旧矩阵/NAS写入或科学收益主张。下一项W7专项架构终验，不能当作G7正式实验。

## 2026-11-08 · W7 专项工程终验

- 开始前W1—W6均VERIFIED；按原repair-plan的engineering_closure依赖，不将W7误作G7。read-only复核原20反例、17条件与六项架构边界。
- 实际命令：python3 docs/verification/20261108_remediation/W7_v1/audit_closure.py；当前256源码文件与W6 final_v4字节相同，十份封存manifest共44359文件逐hash不变。原527回归、14真实退出、4×10000实际执行和4×10000原CLI及最终生产CLI启动/恢复证据完整引用，没有重复启动相同资源矩阵。
- 源码职责边与实际轨迹/请求对账共同复核；同事务提交/CAS、身份/复用边界、typed ports、三值/缺失语义、两主体隔离、有限资源与检查到执行六项全部通过。原计划两个测试文件名解析到实际runtime边界/资源脚本和完整集成/崩溃类，条件未删；第一次审计脚本的未解析文件名断言日志保留。
- 全部17 F和6 A VERIFIED，工作包W0—W7 COMPLETE；正式路线G0—G4 PASS、G5 HOLD、G6—G8 NOT_STARTED，C1—C5仍未评价，原49标准和protocol-freeze不变。真实模型pilot仍缺实际授权与证据，未调用付费API、训练、真人标注、旧矩阵或NAS写入。

## 2026-11-08 · 授权云端集成pilot与G5验收

- 用户明确授权已有云端模型实验；限定两个60秒P2公开仿真开发场景，跨版本最多420attempt/100万known+reserved tokens。未启动G6/G7正式运行、训练、真人标注或旧矩阵。
- 先做零API回归与完整资源/恢复返验。当前534项、原527项文件未变；四run各10000真实执行帧复核，当前公共依赖字节/离线AST分支证据和119个旧CLI依赖身份均保留，原轨迹未换源码身份。
- v1 cheap模型404后A停止/B跳过；provider库存确认后显式新版本gpt-5.2，v2于20帧因3次native schema失败触发原停止界限。v3只补充云端system输出字段/类型约束，旧错误仍拒绝，原validator、数值、目标和停止规则不变。v3两场景各300帧技术完成。
- 实际命令、完整轨迹/SQL/原生输出、各版本已知费用及unknown reservation见 docs/verification/20261108_cloud_pilot_v1/commands-final.json、aggregate-budget-review.json与native-output-review.json。11份历史manifest44388成员不变，原49验收、方法协议、科学状态不变。
- G2/G3/G4当前源码返验PASS；SIM-01—06逐内容复核后G5 PASS，17F/6A恢复当前源码VERIFIED。G6—G8未启动，正式协议未冻结；下一项同信息同权限开发对照和规模/预算估计，C1—C5仍NOT_EVALUATED。

## 2026-11-08 · 三基础模型接入开始

用户明确授权三个命名家族接入；开始前原G0—G5 PASS、before G6检查exit 0。源码改动前失效G2—G5及专项当前关闭记录，旧证据保留。只做命名模型接入与有界公开开发模拟兼容检查，未授权全量矩阵、正式比较或新训练。实际代码/协议/命令/成本将在新版本目录保存。

## 2026-11-08 · 三底座接入结果与未对账限制

- 按明确命名授权集成Claude Sonnet 5.5、Qwen3.8-27B、DeepSeek V4 Pro；不改控制器、风险/反馈数值、更新规则、validator或49标准。新公开profile、native/兼容wire、生成身份和精确usage计量进入实际快慢链。
- 545回归、原534方法保留、新增11项；14当前真实退出/恢复及4×10000原实际轨迹实读。默认请求全生命周期经helper内联后完整AST相同，原resource和600帧GPT证据保留原源码身份；没有重复矩阵或改名。
- 三模型各预定30帧，新预算总180attempt/450000known+reserved；实际53attempt（云端22、本机31），known73926+reserved33418=107344。Qwen/DeepSeek各30帧通过、各1画像新版本；Claude执行1帧后首次慢规划APIConnectionError、无回执UNKNOWN停止，未重发或fallback。实际命令和请求ID见 docs/verification/20261108_multimodel_integration_v1/commands-final.json 与 unresolved-requests.json。
- 13份历史manifest55820成员只读hash不变，源码当前262文件；G2—G5及专项17F/6A返验恢复，新增三底座真实验收单列PARTIAL_HOLD。C1—C5仍NE，G6—G8未启动。Claude需要服务商处理/费用对账后才能安排后续验证，不猜是否已计费；不将2/3说成全部成功。

## 2026-11-08 · .env配置与独立全流程复验开始

用户明确要求把.env接入位置写清楚并再次检查流程。新增实际读取的三模型/公开profile设置和标准prepare入口；旧Claude UNKNOWN不恢复、不重发、不清reservation。独立新场景使用env-recheck用户与brake_recover上下文，实际请求须区别于旧未知调用；所有新旧调用合计保留在180次/450000token原范围内，不启动正式比较。源码编辑前失效G2—G5与专项当前记录，已有快照只读。

## 2026-11-08 · .env标准入口复验完成

- 实际.env新增八个公开模型/profile/native endpoint/digest键（当前33—40行），既有值/密钥未改，私密配置不复制。模板与指南补齐，来源实读证明八键当前均来自.env；支持离线check-config、标准prepare以及运行时冻结漂移拒绝。
- 552零socket回归（原545方法保留，新增7项）；当前14真实退出/恢复与原40000实际执行帧实读。默认核心wire/数值/状态/指标字节未变，以历史AST依赖桥接保留原运行身份，14manifest58656成员未变。
- 按本轮明确复验要求新建env-recheck用户/brake_recover场景，三个manifest均由生产prepare CLI读取.env生成。Claude/Qwen/DeepSeek各30帧、快6/规划3/偏好1全部有效、各1画像新版本并进入后续实际控制；本轮66attempt（云端30、本机36），known118923+reserved30336。固定偏好窗不足时长censored不改为有效。
- 与旧模型接入合计119attempt、known192849+reserved63754=256603，低于原180/450000。旧Claude attempt2beb28783dde448589dc4c220172c1a1仍UNKNOWN，9245预留不退；新请求attempt/logical/body均不同，没有恢复或重发，未以新成功改写旧失败。
- 原17F/6A和G2—G5按当前源码返验，三底座当前.env技术复验3/3 PASS。G6—G8未启动、正式协议未冻、C1—C5仍NE。配置指南和实际命令/证据见 docs/verification/20261108_env_flow_recheck_v1。


## 2026-11-08T21:26:19.644266+08:00 G6 匹配开发对照首轮

用户要求继续优先G6。依赖 `python3 scripts/check_route_acceptance.py --before G6` PASS 后，在 docs/verification/20261108_g6_development_v1 新目录保存快照、实际命令、代码/协议身份和原始证据。原265个已验收代码文件与原protocol-freeze未改变，G0—G5的PASS适用范围不扩张；新增G6适配器和候选评价器仅在新开发入口启用，不使其未完成证据继承旧PASS。

实际运行 `/opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir docs/verification/20261108_g6_development_v1/offline-final`：560测试、0failure/error/skip、0网络。运行 `scripts/run_g6_development.py --output-dir docs/verification/20261108_g6_development_v1/development --jobs 2`：四对照×四开发单位，16/16各600帧、8反馈机会；真实env.step共9600帧重积分，4947替身响应hash、512份完整历史核验。15份历史manifest/61544成员不变。

完整历史普通字符串会截断，已在新适配器的模型请求端完整注入，不修改既有prompt/协议；透明提交与慢层提交时刻差异披露，近邻尚未完成。候选目标策略指标通过三个维度与必要制动校准，但非原直接行为终点的同义词；16槽10 observed/6 unknown，9帧空可行集全部保留，未填零/删样本/放宽约束。初次测试入口、夹具和空WAL复核器失败保留。

登记G6 IN_PROGRESS，DEV-01—07均HOLD并逐项说明。替身不给出正式模型方差、N、delta或安全margin；原protocol-freeze仍false、正式holdout未生成，C1—C5均NOT_EVALUATED。未改.env，未新增付费推理、训练/本地模型、全量矩阵或恢复旧UNKNOWN。下一段先收口终点/unknown与近邻匹配，再进行有限真实开发与正式冻结。

封存完成：docs/verification/20261108_g6_development_v1/manifest.json，SHA-256 `ef3422ac1bf144137a64c06a93055b284d3b148c273bbc5a1f74c90e178057ef`，6747成员、289191431 bytes。G6各HOLD记录追加完整bundle hash；bundle内after快照保留封存前的登记状态，以避免manifest自引用。原49标准、正式protocol与G0—G5记录未改动。


## 2026-11-08T22:09:40.905336+08:00 G6 v2 匹配时钟、模式近邻与独立行为窗口

用户要求推进后续。先通过--before G6，保存269代码与当前计划快照；添加新v2模块，不改原生产/v1代码和49标准/正式protocol。五组×同四单位、20个新槽位各600帧；571采集前回归通过。实际复核12000帧、6171响应hash、512完整历史、64本地审批、266低风险模式部署，四组历史/透明数值轨迹完全匹配。

固定原W0[3,12)/[42,57)行为窗口和三维公式；原v1的9帧空可行集皆在该窗口之外，旧动作诊断10/6不改写。新80窗口observed，13帧全程空可行集仍报告；窗口内受迫/未知/缺失以保留分母的识别区间处理，不删单位。舒适两个上限均满足时分数相同的定向失败保留为正确无区分反例，独立可行振荡正对照证明可观测性；实际开发0/80舒适正损失，不声称恢复参数。

恢复复核发现新增模式选择不可直接继承原生响应回放，完整保存20槽原始571源码后，仅追加resume早拒绝guard和一条边界用例，当前572回归通过；fresh执行AST完全等价，source/run身份不改写。既有生产runner恢复不变，新实验入口不声明支持resume。

DEV-01/03工程内容PASS，其余DEV-02/04/05/06/07 HOLD，全部旧HOLD记录保留history。16历史manifest/68291成员核验不变。仍缺适配→冻结评价及未用split、600帧有限云端入口、真实开发方差/规模/delta/margin和正式预算/manifest；未新增付费调用、恢复UNKNOWN或启动G7，C1—C5均NOT_EVALUATED。证据位于docs/verification/20261108_g6_development_v2，准确命令/配置/原始结果/hashes齐全。

G6 v2封存：docs/verification/20261108_g6_development_v2/manifest.json，SHA-256 `a44a809fb47353dd5a45ebec37f2132c32b8b21128efac1e238fce333c67d28a`，10213成员、388669787 bytes。各当前验收记录追加bundle hash；bundle内after登记快照早于该自引用指针，实际旧采集源码与当前guard源码均封存。G0—G5记录/正式protocol/49标准不变。


## 2026-11-08T23:23:54.654646+08:00 G6 v3 适配后冻结评价与未使用候选全集

用户要求继续下一步。--before G6通过后保存274代码/计划快照，只增新阶段入口/评分包装/候选准备与12测试。最初stdin测试3个spawn初始化ERROR保留；文件入口12通过、完整584回归0failure/error/skip/网络。先锁20槽manifest和身份内阶段图、再封存256候选全集，随后仅执行20个开发900帧槽位，无自动重试/换样。

实际600适配→300冻结共18000帧，9171响应hash、752完整历史、240冻结历史包、80测试反馈withheld复核。20份原偏好库字节和原version/run/provenance保留，6000逐帧hash一致；冻结仍保留风险/快层/RAG和233次模式策略，不通过停模块冒充冻结。源时钟600..899与episode2不改写。适配数值与v2一致、历史/透明整个900帧四单位一致。

256容量候选池/768场景已封存，正式N仍空。原普通rg索引漏忽略目录，本轮完整--hidden --no-ignore补审522份输入和校准13目标/28场景，候选仍零目标/环境重叠，未重生成或按效果/可行性筛样；候选零执行/模型调用。固定前N选择，未来新增开发须双向排重，规模方差需同先验独立真实开发，不能拿当前四手选单位/重复版本充总体样本。

DEV-01/03扩展到冻结工程内容，DEV-02 PASS独立候选全集与规则，旧记录入history；其他四条HOLD，原正式protocol/49标准/G0—G5记录不变。17旧封存与新池共18份/78763成员只读校验。无付费、训练、本地/额外模型、旧矩阵、UNKNOWN恢复或G7启动；C1—C5均NOT_EVALUATED。下一工作包为900帧受限真实开发入口及合格方差/阈值/规模/预算正式冻结。

G6 v3封存：docs/verification/20261108_g6_staged_v3/manifest.json，SHA-256 `bae505812d7349ccefece70f5aeba45f7fff9d3514f2ed695b4dabe2bc641b79`，7982成员、470884978 bytes；外部未用候选池manifest SHA-256 `174e21f207236f724325b9734c923b522bbbd08975c7800d31715913b1bb7cc2`。各当前验收记录追加bundle hash；包内after登记快照在该自引用指针之前保存。原G0—G5记录/正式protocol/49标准未改，G6仍IN_PROGRESS。

## 2026-11-09 G6 900帧独立云端入口准备与返验

依赖--before G6通过后新增独立contract/runtime/runner/interface/script及16测试，原279代码、300帧pilot硬边界、49标准、W0/正式protocol不变。系统Python3.9导入既有联合类型前失败留档；首轮15项3ERROR/1FAIL、后续16项PASS保留。当前实际 `/opt/anaconda3/bin/python scripts/run_remediation_checks.py --all --block-network --output-dir docs/verification/20261109_g6_cloud_entry_v1/offline-final`：600项0failure/error/skip/实际网络。285源码与实际执行源身份完全一致，完整保存无旧结果改名。

五对照SDK/HTTP外部边界替身各900帧，4500物理帧重积分、2293响应SHA、1500冻结库SHA、20反馈withheld、60冻结完整8历史复核。近邻第一窗4帧必要共同约束干预导致1个部分识别结果，None点值及区间/分母保留，不改窗口或删样。真实受控进程组超时终止快/慢两个子进程，1个模拟未决请求12345预留保留，后4槽未启动；该资源夹具不是实际云端调用或旧UNKNOWN恢复。

早期两轮夹具曾使用默认开发namespace，原完整run未保存，仅原日志/胶囊保留；重建的确定性声明输入与原胶囊context核对并明确标识，不补造轨迹。最终fixture用engineering-fixtures-only；实际准备命令 `/opt/anaconda3/bin/python docs/verification/20261109_g6_cloud_entry_v1/prepare_proposal.py` 显式指定另一个独立采样namespace，不替换任何门禁/验证函数。完整含ignored的557声明输入、6准备计划及W0/校准15目标/36context，与新2目标/6context、候选256/768均零重叠。未按效果或可行性换样。

精确草案SHA `3d48cf59eab352c8de94ee8a18ba6c61b9a1157b184e54a4b228156bac27d962`：现有gpt-5.2，2单位×5对照10个单次槽位，单槽600attempt/2000000 known+reserved tokens/1800秒，整批6000/20000000/18000，串行。CLI check通过，实际无授权execute被拒且没有run。当前没有实际authorization.json、付费调用、训练、真人/标注或正式运行；两个单位仅作可行性/成本，不足以确定总体方差或正式N。首失败/unknown/预算停止整批，不重发、替换或fallback。

DEV-01/02/03工程/划分PASS，DEV-04/05/06/07 HOLD，G6 IN_PROGRESS；G0—G5记录、正式protocol及C1—C5状态不变。19历史manifest/86745成员只读核验通过。下一步按AGENTS第8条审阅并批准该精确开发草案预算，再运行真实开发；方差/效应/安全/统计/规模和正式manifest仍须后续收口，不越级G7。

Sealed evidence: docs/verification/20261109_g6_cloud_entry_v1/manifest.json, SHA-256 `78269b8861974ce5384389599f59442c6403e563f8aca3b8a8cc7e7f4d035797`, 3882 members and 178223957 bytes. The sealed after snapshot predates this manifest pointer to avoid a self-reference. G6 remains IN_PROGRESS; exact ten-slot draft pending explicit approval; zero real inference.

## 2026-11-09 G6 云端批次启动复审

查阅两份封存真实 pilot 请求库，132 条本地 Ollama 向量全部成功解析且缺用量。旧版请求守卫会据此停批。新版单列本地成功缺用量并保留预留，对云端未知用量和未决传输保持停批。固定 HTTPS 与回环连接，关闭重定向和环境代理。单次授权绑定规范路径，批次和槽位声明持久化，首槽之前记录全批状态。

实际完整回归 602 项通过。五个 SDK/HTTP 替身槽共 4500 帧，2293 响应、1500 冻结状态、20 条隔离反馈和 930 个本地缺用量向量复核。部分可识别结果和超时夹具的模拟未决预留保留。591 份声明原始输入与新版两开发单位无重叠，候选池无重叠。两次 pilot 粗估每槽服务时间约 21 分钟，较慢情景接近 30 分钟时限。保留原上限和首停规则。

新版草案 SHA-256 `58428fe114d9c20f35b5f0422dab3070a170cc9b8420cf8567a14016c251b81c`。使用原 2 单位和 5 对照共 10 槽，6000 次尝试、2000 万已用与预留 token、5 小时。原生预检在默认沙箱中遇到回环访问限制，经批准读取本机 /api/tags 后模型摘要匹配。旧版和无授权启动被拒。真实模型调用数 0。DEV-01/02/03 工程和划分复核通过，DEV-04/05/06/07 HOLD。G6 仍在进行，正式协议和科学判定等待相应开发证据。

G6 readiness v2 sealed: docs/verification/20261109_g6_cloud_readiness_v2/manifest.json, SHA-256 `1cab5d5593415a05bb0a7b8c0eb7c3e00b7d990a2ae89769ccc36da5c6d98dc0`, 3866 members. The sealed registry snapshot precedes this pointer.

## 2026-11-09 G6 v2 真实开发单次批次

用户明确批准草案 SHA-256 `58428fe114d9c20f35b5f0422dab3070a170cc9b8420cf8567a14016c251b81c`。通过 G6 前置门禁，校验准备 manifest，记录单次授权。实际使用原生 `execute` 入口，启动时和首槽 Ollama 模型摘要检查通过。首固定画像槽 7 次本地向量成功，缺计数预留 4,044 tokens。首个 gpt-5.2 快层请求连接超时，SDK 异常为 ConnectTimeout / APITimeoutError。未收到供应商回执和用量，保留未决预留 14,387 tokens。

约 93.5 秒后监督进程按首停规则退出。1 槽失败、9 槽未启动、0 槽完成、0 物理执行帧。慢工作进程已停止。槽位异常未生成标准摘要，按原始账本、执行库与批次状态对账。单次授权已使用。DEV-04/05/06/07 继续 HOLD，G6 仍在进行，科学主张未评价。

G6 live v2 evidence sealed at docs/verification/20261109_g6_cloud_live_v2/manifest.json, SHA-256 `50d17f306d4f9ecf51f30f6111f49b54c2b81635e2093d8a1623c6526cf9b8ae`, 66 members. Registry snapshot precedes this pointer.

## 2026-11-09 G6 v2 连接超时诊断

原始异常在 TCP 建连阶段。无凭据实测复现旧域名本机两地址 TCP 超时，公开 DNS 的 IPv4 强制直连则 TCP 成功后 TLS 被重置。继承现有系统代理的旧域名和官方国内直连入口均收到 HTTP 响应。G6 v2 使用 trust_env=False，预检缺云端网关连通性验证。原调用约 90.5 秒与两个地址串行各 45 秒相符，原始地址列表没有留存。诊断没有新模型调用，历史未决预留继续保留。证据封存于 docs/verification/20261109_g6_cloud_timeout_diagnostic_v1，manifest SHA-256 `b2b0a74ce6427de76b4091fa7dc0766a1c968aaf1af38b14e3dc4a2d8949cbb9`。

## 2026-11-10 G6 v3 国内直连与启动预检

根目录 .env 配置独立 G6_JIEKOU_BASE_URL，绑定接口 AI 公布的 api.highwayapi.ai/openai。SDK 和预检共用直连 HTTP 配置，保持 TLS 校验和无重定向，每地址连接超时 5 秒。批次和槽位均复查云端及本机嵌入。派发后连接异常保留原 SDK 类型并通过未决停止路径记录。

真实预检无凭据 HEAD 约 990 毫秒收到 HTTP 404，证明 TLS/HTTP 可达，本机嵌入摘要一致。604 项离线通过，五对照 4500 帧与原始用量复核。预检故障未领取批次标记，旧版与无授权入口拒绝。曾尝试把新键加入通用 .env.example，旧门禁证据哈希随之变化。已恢复该模板字节，将新键配置仅写入本机 .env 并另存本包说明。G0–G5 前置门禁通过。

新草案 SHA-256 `a65399cb18e0e24615e7dec0d2248664de956897e4df58694b9a9996260ebd15`，原两个开发单位、五对照 10 槽及 6000 次尝试、2000 万已用与预留 token、5 小时上限均按固定方案继承。v2 证据和 14,387 tokens 未决预留保留。v3 真实执行待明确授权，本轮模型调用数 0，G6 保持 IN_PROGRESS。

G6 v3 evidence sealed: docs/verification/20261110_g6_cloud_direct_v3/manifest.json, SHA-256 `e9630e0a858c0709a9e4826764a5dc5e30c3c8a0831f606861b9fb4a6db63efb`. Sealed registry snapshot precedes the pointer.

## 2026-11-10 G6 v3 真实开发批次

用户批准精确 v3 草案 SHA-256 `a65399cb18e0e24615e7dec0d2248664de956897e4df58694b9a9996260ebd15`。前置门禁、国内直连及本机摘要预检通过。固定画像槽完成 900 帧，第 600 帧冻结，300 次状态检查通过，4 条评价反馈隔离。完整历史槽在执行 265 帧后快层遇到 SDK APITimeoutError，账本保留 26,693 tokens 未决预留，后 8 槽未启动。该槽原有两条无效响应及已知用量保留。

全批约 33 分 16 秒，复核 1165 物理帧和 600 响应哈希。601 次请求尝试含 355 次云端和 246 次本地嵌入，已知用量 1,481,047 tokens，本地缺计数预留 294,670 tokens，两槽工作进程均停止。超时的底层阶段未记录。无完整配对开发结果，DEV-04/05/06/07 继续 HOLD，G6 保持 IN_PROGRESS。

G6 v3 live evidence sealed at docs/verification/20261110_g6_cloud_live_v3/manifest.json, SHA-256 `0be9ac432e55043cfaa26fde5bc1b88d86700d8332731d66e60f3eb5bd604f03`, 526 members. Registry snapshot precedes the pointer.

2026-11-10 G6 v3 timeout review: macOS Maintenance Sleep 00:52:44 to 01:08:09 (925 s) overlaps frame-265 dispatch at 00:52:45.242. Unknown recorded at 01:08:54.065. Request wall interval 968.823 s and mach_absolute_time SDK duration 45.209 s. Batch monotonic 1995.603 s, elapsed to final status file mtime 2970.571 s. The original sealed evidence stays in place. No inference replay, vendor receipt unverified, 26693 tokens reserved. Sealed diagnostic docs/verification/20261110_g6_v3_timeout_diagnostic_v1/manifest.json SHA-256 375d9cf0fa431d2bf668b4dc0a95b5b7303f0673120d72358b62634bbc56e7e6.

2026-11-10 G6 v4 续批准备。按本轮用户授权，仅延续原 v3 八个未启动槽位。v3 第 265 帧未决与 v2 未决保留。两项 Mac 防休眠断言实测，608 项断网回归和 4,500 帧原始轨迹复核通过。DEV-01/02/03 工程返验，DEV-04/05/06/07 HOLD，正式协议未冻结。

G6 v4 准备证据已封存，docs/verification/20261110_g6_cloud_continuation_v4/manifest.json，SHA-256 `34b21d5f013296a2bcdf577583cb810e171d144233c18c1376c483671db692cc`。

2026-11-10T23:19:13.307031+08:00 G6 v4 一次性真实续批已启动，计划 SHA-256 `0279fdc3e8094ff8779598f47b5eff5f726d6c907e52929b3d470f3f9e20851d`，监督进程 26443。两个睡眠断言已验证。

2026-11-11 G6 v4 真实续批终止。8 槽中 1 完成、1 中断、6 未启动。复核 1,491 帧、759 原始响应、300 冻结状态及 4 withheld。风险规划请求 ReadTimeout，墙钟 45.310 秒，SDK 45.276 秒，运行区间无主机休眠证据。保留本次未决 10,458 tokens 及此前两笔未决。G6 仍 IN_PROGRESS，正式协议未冻结。

G6 v4 真实运行证据已封存，docs/verification/20261110_g6_cloud_live_v4/manifest.json，SHA-256 `c020b8f648d2b5914d72ecbe5131cd348700b5643967b5eb33654aa617ba3e4e`。

2026-11-11 G6 v5 续批准备。根据用户补充要求，六个未启动槽位进入同批并按原序串行。可核对的单槽失败保留预留后继续下一槽。609 项断网回归和 4,500 帧实质复核通过，DEV-01/02/03 工程返验。

G6 v5 准备证据已封存，docs/verification/20261111_g6_cloud_continuation_v5/manifest.json，SHA-256 `b9d19e8d8ef9580b41bbaaa538233c795dd454c03775df5dd73010d501aeb6f2`。

2026-11-11T22:15:19.975149+08:00 G6 v5 六槽真实续批已启动，计划 SHA-256 `e87cf25a6585b4c2a4a9ac58740589e6fc04fcb656ad2c957da60e3983063f1f`。监督进程 51088 持有两项睡眠断言。

2026-11-12 G6 v5 真实续批结束。剩余六槽全部实际启动，四槽完成，两槽达到无效响应上限后中断并成功接续下一槽。v3 至 v5 的原计划共十槽全部启动，六完成、四中断。v5 核对 4,750 帧和 2,429 响应哈希，两个派发前被拦的预留合计 2,486 tokens，新增已派发未决数为零。G6 保持 IN_PROGRESS，正式协议待冻结。

G6 v5 真实运行证据已封存，docs/verification/20261111_g6_cloud_live_v5/manifest.json，SHA-256 `fbf482687f6fc200b07f127d32e3de0434a0b33f54a6e29ac5e6f34d369f01a2`。

2026-11-16 G6 v6 准备完成。修复两个主对照的快层身份回传和完整历史提案的冗余作用域校验。610 项断网回归，封存 6 条失败响应复跑，五臂 4,500 帧物理轨迹与 v5 确定性夹具一致。DEV-01/02/03 工程返验，DEV-04 至 DEV-07 补齐草案和缺口。双槽计划使用新 ID，仅第二开发单位，等待明确授权。

G6 v6 准备证据已封存，docs/verification/20261116_g6_cloud_pair_v6/manifest.json，SHA-256 `faed11955f4adde3e25964c238e5b82b039ef95de6871f9b497856e3d5d20ad1`。

2026-11-16T23:50:39.114242+08:00 G6 v6 真实双槽开发批次已启动。计划 SHA-256 `6c7cda26031aedb33999819428a07afe800789e7c8bbe555a2131c98ed8898b8`，监督进程 6733 持有两项防休眠断言。

2026-11-17 G6 v6 真实执行完成。用户批准的两槽均为 900 帧，1,800 帧重积分、920 响应哈希、600 次冻结状态及 8 条隔离反馈核对。360 个快层数值偏置响应及两条合法冗余作用域复验，无无效响应和未决。第二开发单位形成一组跨 v5/v6 五臂工程可行性记录。DEV-07 开发可行性 PASS，DEV-04 至 DEV-06 HOLD，G6 仍为 IN_PROGRESS。

G6 v6 真实运行证据已封存，docs/verification/20261116_g6_cloud_live_v6/manifest.json，SHA-256 `01d1c9301400ea2d3540f3140093ff3ce45f95e24c20d31d6669a2633a8b67ce`。

2026-11-17 DEV-04 至 DEV-06 准备证据。复核 v3 至 v6 实际 12 槽，0 个代表性同版五臂单位。契约锚定候选 delta_star=0.035，完成联合统计、缺失与资源敏感性。256候选与当前曝光交集为零，24字段协议草案及零行清单拒绝执行。安全界限、正式 N、授权预算和正式冻结待定，三项仍 HOLD，真实新增调用 0。

G6 DEV-04 至 DEV-06 准备证据已封存，docs/verification/20261117_g6_formal_readiness_v1/manifest.json，SHA-256 `fcc78b1f266cec12bf408fe6fc661e0f5fdfa4093608fe45fe0c44dee1e1901c`。

2026-11-22 G6 v7 开发准备。依用户要求联网核实欧盟现行法规正文、ISO 公开摘要、NHTSA、RAND、NIST，记录条款与适用范围。核验来源未给本模拟任务直接适用的正概率差。五臂统一快层数值接口，612 项断网测试，4,500 帧数值轨迹及 2,293 响应哈希通过复核。七个独立目标与场景零重叠，35 槽新清单上限 21,000 次、7,000 万已用及预留 tokens、17.5 小时。新增真实模型调用 0，待新预算授权。DEV-04/05/06 HOLD。

G6 v7 开发准备已封存，docs/verification/20261122_g6_calibration_v7/manifest.json，SHA-256 `3d2d0d1952e3b0688e82f3759808ae369993dd07e65c7ce84c11bd8a7b06f69f`。

2026-11-22T20:41:56.383415+08:00 G6 v7 按本轮继续指令启动 7 单位 35 槽真实开发。计划 SHA-256 `6efe6c63fa4ada01f9e9527716669e3a035bf68b10534ac0d6bfcf09a756e7f7`，监督进程 15082。两项防休眠断言和元数据预检已验证。

## 2026-11-22 G6 v7 真实批次终止及复核

用户继续指令绑定 v7 七单位35槽单次清单。真实执行4槽900帧完成、1槽435帧连接超时、1槽300帧主机中断、29槽按整批停止未启动。2026-11-22 22:40:27 系统在电池1%时 Low Power Sleep 605秒；两项caffeinate断言仍在。2219 attempts（云端1314/本机905），5591961 known tokens，1112594 reserved tokens（1092940成功本机缺计数、18419云端未决、1235本机派发未决），7778.346秒。4335帧重积分、2217响应hash、1200冻结状态核验、16评价反馈withheld。中断WAL仅在临时副本重放，原始SQLite/WAL/SHM哈希不变。七单位保留全部缺失区间；四比较观察完整配对1/1/0/1，不能估计单位间SD。无五臂全完成单位；DEV04/05/06 HOLD，G6 IN_PROGRESS，正式协议false，科学NOT_EVALUATED。原始证据见 docs/verification/20261122_g6_cloud_live_v7/README.md。

G6 v7 真实开发证据已封存，docs/verification/20261122_g6_cloud_live_v7/manifest.json，SHA-256 `d8c8e1eacfaf86a0b7bfe75abfa21b057af24620fe7c66ca3866b810170e4698`。

2026-11-22 v7主机低电量事件后的G6调用链修复：修改仅限g6_host_runtime、g6_cloud_contract和g6_cloud_development接口，新增持续AC/20%工程储备门禁和原29未启动槽位精确选择。DEV01/DEV07当前PASS证据暂失效为HOLD，等待v8断网返验及身份桥接；原证据保留。原G0—G5源码集合未改；后续复核确认。

## 2026-11-22 G6 v8 供电修复与29未启动槽清单

原v7已终止封存。原G0—G5源码摘要不变；G6-only三源文件新增持续AC/至少20%工程储备检查及封存29未启动槽精确选择，学习方法、指标与仿真器不变。DEV02/03的当前代码证据也已一并失效后返验。618断网回归0failure/error/skip，五臂4500帧、2293原始响应、1500冻结hash、20 withheld内容复核及v7数值轨迹桥接通过。两次初始离线失败完整保留并解释，修复了旧隔离测试的供电替身。v8为原7单位29槽，无新增目标；17400 attempts/58000000 known+reserved tokens/52200秒上限，连同v7已消耗为19619/64704555/59978.346，均在原35槽预算内。新清单哈希9703808b942dfaf44e7a1527470a3cc7901ef4332cc194f3693842b25388891a，待新的单次精确清单授权；尚无推理调用。DEV01/02/03/07工程返验PASS，DEV04/05/06 HOLD，正式协议false，C1—C5未评价。

v8 续批准备证据封存：docs/verification/20261122_g6_continuation_v8/manifest.json，SHA-256 `2d884de6d626fbfb80086fd56a8b07f58c9a9eaa2473f4cefe4471500b20ff21`。

2026-11-23 用户指令“根据以上内容，请继续我们的计划”绑定已审阅v8清单9703808b942dfaf44e7a1527470a3cc7901ef4332cc194f3693842b25388891a，29原未启动槽；单次授权已生成。9221准备证据成员哈希、G6前置门禁、AC 80%、云端无凭据HEAD与本机嵌入摘要复核通过。沙箱首次ConnectError的元数据预检未执行推理；授权网络后预检通过。原预算和两项未决保留，开始受限真实续批。

2026-11-23 v8真实续批终止：首槽5帧，其他28槽未启动。07:28:40系统Using Batt(80%)，07:29:26重新AC；用户确认期间断开/切换供电，无Sleep/Wake。11尝试/5870known+23521reserved/20.333秒；新增18243 tokens云端派发未决不重发。清理PermissionError未保存errno/快层PID，后续获准进程核验无自有工作进程。原始WAL临时副本重放，原文件SHA不变。累计v7/v8为4完成1失败2中断28未启动，4340帧、2230尝试、5597831known+1136115reserved、7798.679秒；3未决保留，七单位配对1/1/0/1，无法估计SD。G6仍进行中、DEV04/05/06 HOLD、正式协议false。

G6 v8 真实开发证据已封存，docs/verification/20261123_g6_cloud_live_v8/manifest.json，SHA-256 `2d8bb90ae9c1f5e879803d5c1e98e19145ec27d7e1fad2d7c077f6db263baa3a`。

2026-11-23 v9准备前先将G6 DEV01/02/03/07当前源码PASS失效为HOLD；拟仅增加原28未启动槽精确续批及清理错误的PID/errno诊断保存。原工程/方法证据保留，返验后按当前源码登记。

2026-11-23 v9准备及返验：仅两个G6源文件增加原28未启动槽选择及清理PID/进程组/errno/strerror保存，主机供电门禁与方法、指标、仿真器不变。621断网测试0failure/error/skip；4500物理帧、2293响应hash、1500冻结状态、20 withheld及封存v8轨迹数值桥接通过；原G0—G5源码摘要逐项不变。初次1个离线错误为旧Popen替身缺pid，失败完整保留，测试替身补齐后完整重跑。v9 SHA b78c4f43830b8d4ab7226839980d89b58a86d94309be2e0ed1338ffff1d436bc；新清单16800尝试/56000000 tokens/50400秒，与v7/v8已耗累计最高19030/62733946/58198.679，均在原预算内；待新的单次精确清单授权，真实推理0。DEV01/02/03/07按当前源码返验PASS，DEV04/05/06 HOLD，G6未冻结。

v9 续批准备证据封存：docs/verification/20261123_g6_continuation_v9/manifest.json，SHA-256 `d797a47ab39a14f7f71a22c05a07085873bbb6f7596f02cdcfc100eb5c74d4e4`。

2026-11-23 用户明确指令“那请按v9清单继续执行”绑定精确SHA b78c4f43830b8d4ab7226839980d89b58a86d94309be2e0ed1338ffff1d436bc；原28未启动槽，单次授权已生成。7123准备证据成员、G6前置门禁、AC 100%、直连HEAD与本机嵌入摘要预检通过。启动有限真实续批，不挪用前三项未决预留或启动G7。

2026-11-23 v9真实执行：首槽900帧/300冻结评价在runner内完成，456请求均返回，942131known+227640本机缺计数预留，无新增云端未决；慢层45014已记录stopped0。父监督对组45000收尾检查EPERM(1)，原终态保留INTERRUPTED_OR_LAUNCH_FAILED，27槽未启动，墙钟1369.442秒。只读核对原PID/组已消失。本机无模型复现Z-only group→EPERM，回收后→ESRCH，与Apple XNU killpg1源码一致；未捕捉原瞬间组状态，不把所有EPERM当退出。累计2686次、6539962known+1363755reserved、9168.121秒、5240帧，3旧未决保留。保守统计不更改本槽旧失败标签，SD仍无法估计。下一步修复有界进程组收尾竞态并严格验证，未启动G7或新批次。

G6 v9 真实开发证据已封存，docs/verification/20261123_g6_cloud_live_v9/manifest.json，SHA-256 `94f01b2ed35b7e14c4c995c24ee7c84b01a95a3361b097e37a7b279a10d177cb`。

2026-11-23 v10修复前使DEV01/02/03/07当前源码PASS失效；仅拟修复有界进程组退出核验、保留真实子进程退出码、以及原27未启动槽精确清单。原方法/指标不改，需本机原生Z组反例和全量断网返验。

2026-11-23 v10有界进程组收尾修复及验收：Z-only组原生EPERM→回收后ESRCH已复现；修复只在后续ESRCH时确认退出，最多2秒等待，持续EPERM/存活仍停批，保留真实退出码与失败阶段。7新增反例及628全量断网测试0failure/error/skip；2次原生Z组在约0.22/0.21秒证实退出；4500帧、2293响应、1500冻结、20 withheld及封存v9数值轨迹桥接通过。仅两个G6文件改动，原G0—G5登记源码摘要不变。新27槽清单SHA38cb4dcab551193f85ee0d55019afb869ac4c89e0dc4f8c7970584cd83e1dbe9，上限16200次/54000000 tokens/48600秒，累计18886/61903717/57768.121仍在原预算内。首900帧原监督失败标签保留且不重发；3旧未决保留。当前无新增模型调用，待新清单授权。G6未冻结，DEV04/05/06 HOLD，科学未评价。

v10 续批准备证据封存：docs/verification/20261123_g6_continuation_v10/manifest.json，SHA-256 `6dad1c311126e85d0dc4e79d3c9ea5bd1820b41f09230de70897d4fe629d79c9`。

2026-11-23 用户回答“批准按 v10 清单执行”，绑定SHA38cb4dcab551193f85ee0d55019afb869ac4c89e0dc4f8c7970584cd83e1dbe9；27原未启动槽，上限16200次/54000000 tokens/48600秒。3585准备证据成员、G6前置、AC 100%、直连HEAD和本机摘要复核通过。原v9父监督失败标签/900帧输出与3项旧未决保留；启动修复后有限真实续批，无G7。

2026-11-24 v10真实续批停于服务商余额/额度不足：13完成、7失败、7未启动。5项超时、2项账本HTTP403，最后stderr明确NOT_ENOUGH_BALANCE；03:17:38停批释放caffeinate，03:17:43才Idle Sleep，睡眠发生在批次结束后。本批20已启动槽进程组退出均核验，无新增EPERM停批。7233尝试（4283云端）、17363639known+3659699reserved、24182.832秒；98059云端未决与3561640成功本机缺计数分列。14119物理帧、7226原始响应hash、13槽3900冻结检查/52 withheld实质复核通过。累计9919尝试、23903601known+5023454reserved、33350.953秒；10旧新未决均保留，17完成/8失败/3监督中断/7未启动，19359帧。实际配对2/2/2/4，参考均值−0.011365/−0.019037/+0.045212/+0.015320，透明及近邻方向对Full不利，不能声称全面占优；极小样本条件N不能用作正式N或大付费计划。G6仍HOLD，正式协议false，无充值/替代账户/重发未决或G7启动。已向用户请求核对余额/额度，先完成本批复核。

G6 v10 真实开发证据已封存，docs/verification/20261123_g6_cloud_live_v10/manifest.json，SHA-256 `d417b5ba2eac00c13fc1d304b09b0555fbf1c898f3950d5a07f1e655966da7a2`。

v10最终清单：7未启动槽及原上限4200次/14000000 tokens/12600秒作为只读inventory保留在evidence/G6-v10-finalization-20261124.json，尚非新可执行清单/授权。供应商余额/额度恢复为必要外部前置，未自动充值、换账户、重发或启动新批次。最终门禁结构PASS，G6 IN_PROGRESS、G7未启动。

2026-11-24：按用户“请继续上述未完成的任务”准备 v11，仅原 7 个未启动槽。修改前快照已保存，DEV-01/02/03/07 当前源码证据暂置 HOLD；历史封存不变。先修复账户401/403整批停止并做离线返验。余额未确认恢复，不发起模型调用。

2026-11-24 v11：633断网回归与4500帧原轨迹桥接通过；云端401/403整批停止修复已复核。仅剩7未启动槽，用户已确认余额恢复并同意继续。工程DEV01/02/03/07返验PASS，DEV04/05/06 HOLD。正式N/协议未冻结，未启动G7。

v11准备封存：docs/verification/20261124_g6_continuation_v11/manifest.json，SHA-256 beaf2bbb17a9167ab9d8664da6384867a9598726574309b7fbb5bd43d0b94b3d，3585成员已核验。用户已明确确认余额恢复并继续剩余7槽，按该指令绑定新的精确清单，不重复请求授权。

v11真实开发续批已启动，精确7槽，用户明确确认余额恢复并同意继续。新单次授权已消耗，第一槽已收到有效云端响应。实际终态及用量待本批结束复核，不启动G7。

v11真实开发证据已封存：docs/verification/20261124_g6_cloud_live_v11/manifest.json，SHA-256 66ea6c1700add4f19267903101d5c65544f04d08895b24a44a31ff10fc1ff5b3。单次授权已消耗，全部历史失败及缺失保持原标签。

2026-11-25 v11关闭：原7未启动槽全部执行，5完成/2读取超时，新增未决24743 tokens保留；无401/403，运行窗口无休眠。原35槽累计22完成/10失败/3中断，0未启动。累计12555尝试、36643531 known+reserved tokens、42262.242秒。7个执行组及监督/实验保活均已退出；1794成员封存，SHA-256 66ea6c1700add4f19267903101d5c65544f04d08895b24a44a31ff10fc1ff5b3。最终记录 docs/plans/20261028_execution/evidence/G6-v11-finalization-20261125.json。正式N/安全界限/协议仍待定，G7未启动，不自动重发失败/未决。

2026-11-25 G6开发决策：NO_GO_FORMAL_CURRENT_EVIDENCE。35槽、七单位全部保留；24510物理帧、49反馈、8848历史成员核验，4关键输出二次复算hash相同。候选delta=.035和主比较不变；v3统一配对安全风险差与当前曝光24/65，不选择正margin、不填正式N、不生成正式run ID。当前源码222文件未改，既有门禁不越级。下一项R1反馈可辨识性与行为窗口版本化设计审查。新增模型调用0。

G6开发去留评审已封存：docs/verification/20261125_g6_decision_v1/manifest.json，SHA-256 9f1a59a48a46081218c088630c876a8b396cc72598d9291fbf106a1501d5c400。旧计划、旧封存、活动freeze及正式科学状态保持原样。

2026-11-26 G6 R1：封存即时局部动作门控与3秒行为窗口反馈的设计审查。审查了反馈评价器、执行时钟、committer资格和固定控制器；25条held事件均有相同加减即时最终动作。这不证明窗口影响为零。提出目标盲、同窗口、相同外部输入和固定proposal schedule的仿真局部可影响性候选；尺度阈值未定，未改方法、代码、protocol-freeze或历史标签，未运行实验/测试/模型调用。计划manifest SHA-256 ad6bcf1a83564723284b7fe5d56c524e8715facd0c3962117273c98c4b5c6e35；证据manifest SHA-256 fb47b0f53d42e5375ce49f305ad9c6476685fe265be51316ce2db014cf0d7ae8。下一步R2方法规范和离线验收设计。

2026-11-26 G6 R2：完成窗口行为反馈 v2 候选方法规范和 FWV2-01—14 离线验收契约。资格规则为同一15帧确定性分支、baseline与反馈方向画像各重复两次；epsilon=max(两侧重复度量差,8 ULP)，方向响应必须与反馈一致且严格大于epsilon。这只是数值控制器局部资格，不是完整LLM因果效应。未选经验阈值、未实现、未执行仿真/测试或模型调用；active v1、acceptance criteria与protocol freeze不变。计划manifest SHA-256 43e0a8418bbaa80c9abd07a3276435f8a2b35087b787cd22ed9fc52f2de090cd；证据manifest SHA-256 5b0e1e2db88f7d513b791f82df79b671eb506a8ffb347e85db976b2c0c2ed469。下一项R3先完成PASS失效范围登记，再做离线实现。

2026-11-26 R2注册后门禁复核：python3 scripts/check_route_acceptance.py exit 0，registry_integrity PASS；G0–G5 PASS，G6 IN_PROGRESS，G7/G8 NOT_STARTED；formal_protocol_frozen=false，C1–C5 NOT_EVALUATED。未改变acceptance criteria或active protocol freeze。

2026-11-26 G6 R3 [事实窗口复现和候选回退](../../verification/20261126_g6_feedback_window_r3_v1/README.md)。49 个历史反馈窗口基线准确复现。原 25 条即时暂缓中 3 条窗口方向响应可分，21 条低于数值分辨率，1 条遇到空可行集。受控夹具意图在第 65 帧到期时，固定起点有效画像基线从该帧起有 10 帧失配。FWV2-03 触发回退，v1 保持活动，v2 接入及五臂验收停止。逐帧意图时钟诊断在两夹具中复现 30/30 帧。G6 正式 NO_GO，新增外部请求 0。证据 SHA-256 为 fcb599d05a5ad684c3aacdb5b5af2b5746d73edfb2edb42764342d2409bcf89f。

2026-11-26 G6 [源时间意图契约与离线复现](../../verification/20261126_g6_intent_clock_v1/README.md)。新契约 window_intent_clock_v1 与固定画像 v2 独立。用本地 runner 在六场景执行每场 77 帧，四条分支每窗 15 帧，核验 90/90 个基线帧。第 61 帧到达、第 70 帧生效，撤销与替换按 ID 对账。中断恢复前后原动作记录及所有分支一致，15 个预期失败逐项命中，最终采集器六场景重跑一致。已核实 R0 清单绑定的 222 个源文件。既有 PASS 无失效项，G6 维持 IN_PROGRESS，G7 进入检查按预期返回 2。DEV-04/05/06 仍 HOLD。新增外部模型请求 0。计划清单 SHA-256 为 8417a6347f27d64af8bb17e16b530e05706cbfbed5540632fa8431848da7f5e9，证据清单 SHA-256 为 c0ffc8ef7494a367aa2567725ca9cf2e6efcc060a261f230dc9d0b751c7daf32。命令、模拟范围、原始证据及处置见报告。

2026-11-27 G6 [源时钟持久写入与五臂离线工程复核](../../verification/20261126_g6_window_writer_shadow_v1/README.md)。八条受控反馈中五条在双上下文下消费，进展偏好 20.0→20.5 m/s，三条继续待决。三个历史分歧窗口获新资格，一个空可行集暂缓。反向冲突、事务两侧重开、完整性异常及冻结 300 帧通过。已完整复跑五臂，4,500 帧、2,296 次离线尝试、14,590 个本地记账 token、1,500 次冻结核验。首批请求主文件副本合计 2,249 行，在独立新运行中改用一致备份完成逐笔对账。60 项回归通过，222 个运行源文件复核，新增真实模型调用 0。G6 IN_PROGRESS，DEV-04/05/06 HOLD，正式 NO_GO。清单 SHA-256 为 1151e5e6c69a8a8c36e612828203aabacc79ea86d33fedfdf56a2a01d2db35b7（计划）和 1c4e68bd7912f236ff4a42bca767178c014642adda694c768c54a4df09499bd7（205 个证据成员）。

2026-11-28 G6 [R4 候选云端入口验收](../../verification/20261127_g6_r4_cloud_entry_v1/README.md)。五臂 4,500 帧核对一致，1,500 次冻结核验，635 项断网回归通过。DEV-01、02、03、07 恢复工程 PASS，DEV-04 至 06 继续 HOLD。证据清单 SHA-256 为 a64b3de41123aed38120a208462c8a4ad69621a60d68bc32f9e833ec065d9bb9。v2 草案单单位五槽已通过零推理预检，用户已批准精确清单 066107ba27bf43b3371de0a3c61862dbb13e7d03a474ad8fd170610a34542877。正式 NO_GO。

2026-11-28 G6 [R4 v2 真实开发批次终态](../../verification/20261128_g6_r4_cloud_live_v2/README.md)。固定画像槽在已记录 725 帧后，冻结期即时控制请求发生 ConnectTimeout。监督进程执行整批停止，0 完成、1 失败、4 未启动。账本 219 次云端、152 次本地嵌入，已知 858,274 tokens，保留额 202,785，其中单笔云端未决 19,629。系统空闲睡眠发生在终态之后。Full 无真实配对，G6 正式 NO_GO，单次授权已消耗。封存 321 成员，SHA-256 为 f81f32779ebf770b40e893c5593f3dae330d29622ba51cdb8ff91fe94c6fe410。

2026-11-28 G6 [R4 连接阶段诊断](../../verification/20261128_g6_r4_transport_v1/README.md)。七种回环情形中，TCP 与 TLS 两个约五秒的超时产生相同 SDK 异常链，分阶段记录将其区分。五臂 4500 帧、1500 次冻结核验和 1366 个 SDK 账本 ID 全部复核，638 项断网回归通过。原 v2 未决 19629 tokens 及封存终态保留。DEV-01、02、03、07 返验 PASS，DEV-04 至 06 仍 HOLD，正式 NO_GO，新增云端推理 0。证据清单 SHA-256 为 71e778bb573a0b3d7e6c357a4a10d64907c7029283c08e4fda0c4e20f130bd99。

2026-11-29 G6 [提案、画像与执行动作逐项复核](../../verification/20261129_g6_trace_review_v1/README.md)。恢复本检出缺少的 23 个哈希固定依赖，51 项定向测试通过。七个旧 Full 槽全部保留：22 个慢层偏好返回与程序许可的动作类别一致，3 个持久更新均能追至下一次使用新画像的快层决策。6 个完整单位在固定原偏置下双分支共 3,600 帧；3 个更新单位的冻结损失下降，另外 3 个没有差异。此为旧画像作用诊断，不是 R4 或慢层独立增益。登记开发证据，不改 DEV-04/05/06 HOLD、正式 NO_GO 或科学状态。真实调用 0。

2026-11-29 G6 [同门控偏好审核配对重放](../../verification/20261129_g6_reviewer_pair_v1/README.md)。七个旧 Full 槽完整保留，在独立状态库重建任务，对齐 22 笔原始云端请求及 68,425 个历史 tokens。19 次暂缓、3 次持久更新，模型审核与确定性批准的状态和消费一致；六个完整单位共 3,600 帧冻结重积分，条件损失差均为 0。三组人工构造的程序性暂缓检查均阻止提交，非真实模型分歧。另核对已曝光 R4 本地夹具 8 次仅 1 次允许写入，真实配对仍为 0。独立断网复算一致、42 项相关测试通过。仅登记 G6 开发证据，DEV-04/05/06、正式 NO_GO 与科学状态不变，新增模型调用 0。

2026-11-29 G6 [慢层风险规划传递与同状态对照核查](../../verification/20261129_g6_planning_trace_v1/README.md)。旧版 Full 七槽共 547 笔规划请求，546 个可用响应各进入一次真实快层请求，1 笔未决保留。1,093 个快层决策中，534 次因过期未注入，另 13 次尚无前序计划；5,461 帧执行重放一致。遍查 35 个开发槽的 4,912 笔快层尝试，未发现同状态仅去掉当前规划的请求，不能据此认定有或没有增益。73 项定向测试通过，新增模型调用 0。仅登记开发证据，G6 正式 NO_GO、DEV-04/05/06 HOLD 和科学状态不变。清单 SHA-256：d7a0136e5d0ebff63a9f151076107a3399c7007869fbb261df1ed4fc5a179c32。

2026-11-29 G6 [同状态规划配对实验工具](../../verification/20261129_g6_planning_probe_v1/README.md)。新增 scripts 实验入口与 9 项测试，不改变驾驶源码身份。开发清单覆盖七单位中的 13 个状态，1 个缺失阶段保留。两种替身各 39 笔作答：零效应对照 0/13 加速度不同，有信号对照 9/13 不同；五项输出独立逐字节复现，82 项测试通过。仅工程证据，真实模型配对仍为 0；DEV-04/05/06 HOLD、G6 正式 NO_GO 不变。清单 SHA-256：dd481aa92a9122159346095d54999fb0b44c889ccc4e347fd3f8a241ae3be817。

2026-11-29 G6 [规划配对有限请求入口与断网验收](../../verification/20261129_g6_planning_probe_transport_v1/README.md)。独立实验入口绑定 39 笔、645,168 tokens 及 30 分钟。真实 SDK 对接本地 HTTP 替身：全批 39 笔有效；第三笔超时和偏置越界两组均只发送 3 笔，36 笔未启动。91 项测试通过。真实清单 1b8125ab04eae4734c9cb36ffb84282bdbcc36646eb103aac8d41bb519cbe0c2 仅已准备，未获新授权、未领取，外部请求 0。正式状态及科学主张不变。证据清单 SHA-256：eada66ec5319ab5e879234a57e26c578412219ce000cae2bb375c6115d82dafb。

2026-11-29 G6 [同状态规划配对真实开发结果](../../verification/20261129_g6_planning_probe_live_v1/README.md)。用户已明确授权上述单次清单；7 个开发单位、13 个状态的 39 笔请求全部有效，已知 145,723 tokens，未决预留 0，未重试。规划对照模型偏置 10/13 不同、控制加速度 8/13 不同；同提示重复两项均为 4/13。5/13 的加速度绝对差超过同状态重复差。独立断网复算一致，仅描述开发样本中的单步控制敏感性，不能证明偏好或安全收益。授权已用完，G6 正式 NO_GO、DEV-04/05/06 HOLD、科学主张不变。证据清单 SHA-256：a971b00f3ea2bcc4e24585060aa0e4422f437c9c8c00431a357d12bbe92d2f22。

2026-11-29 G6 [单步动作分支仿真](../../verification/20261129_g6_planning_rollout_v1/README.md)。7 个单位、13 个已有状态的 39 个真实首步动作，共 10,788 个条件仿真步；后续均为相同零偏置控制策略。带规划的两窗偏好损失 2 降、6 升、4 平、1 截断；同提示重复 3 降、1 升、8 平、1 截断。全部分支未观测到碰撞或硬约束违规。独立重算 75 个有值窗口、保留 3 个截断窗口，22 项定向测试通过。未见一致的条件偏好收益，不支持宣称安全非劣或完整策略效果。新增外部调用 0，正式状态不变。证据清单 SHA-256：52f25a2aa37bc2e29642f5ec34df24833cd3c234d9d4aa50f10225089c4d9faa。

2026-11-29 G6 [冻结回合的画像替换实验](../../verification/20261129_g6_profile_transfer_v1/README.md)。7 个历史开发单位中 6 个具备完整的冻结回合，另 1 个保留为不可配对。全程零快层偏置：实际画像对初始画像 3 改善、3 持平，均损失差 −0.005135；实际画像对统一进展速度加一步 1 改善、2 变差、3 持平，均差 +0.003144。5,400 个物理步、36 个评分窗均已核对，16 项定向测试通过。仅旧版开发诊断，不支持优于统一调参的主张；新增模型调用 0，G6 正式 NO_GO，DEV-04/05/06 和科学状态不变。证据清单 SHA-256：9df2dd0378dbcba4f356a06e0d5f2ec51eb7c62d46b698d748e50ffd41e190e8。

2026-11-29 G6 [暂缓画像的决策时证据审计](../../verification/20261129_g6_hold_evidence_v1/README.md)。3 个旧 Full 单位的 24 条模拟反馈，17 条局部不可辨、2 条零方向、5 条候选。逐时重建 5 次原始审核并与请求、回复及暂缓写入对齐；每人只有一个场景提供合格正向速度反馈。0007 两条零方向不同于另两人的无速度记录，但不足以建立长期更新规则。55 项相关测试通过。新增模型调用 0；G6 正式 NO_GO，G7 与科学状态不变。清单 SHA-256：fc76fd5986512eef3f980060a2f41d0865d09d39e4c4c9259b609109bd4b0a3c。

2026-11-29 G6 [另一独立场景的速度询问窗口核查](../../verification/20261129_g6_speed_opportunity_v1/README.md)。3 个旧 Full 单位、360 个决策时点、342 个可交付窗口全部独立复核；每人第一场景分别 57/57、53/57、56/57 可辨速度窗。原来问过的 10 个合格窗均记录跟车时距，不是速度方向。每人存在单次等预算换位；不把机会当作回答。20 项定向测试通过，逐窗记录两次同摘要，新增模型调用与反馈均为 0。G6 正式 NO_GO，G7 与科学主张不变。清单 SHA-256：3f8f4a8b5e34b2e790ed3577f1e78d1e1d6525ce696e78f170651922a54a6dee。

2026-11-29 G6 [等预算询问维度对照](../../verification/20261129_g6_dimension_query_v1/README.md)。3 个已曝光模拟单位，两臂各 8 次/人，共 48 条模拟反馈。P1 复现原物理与反馈，DQ1 对两人写入相反速度更新，一人不更新。冻结综合偏好损失相对 P1 一升一降一平；跟车候选入队由 2 条降为 0 条。5,400 个物理步、12 个评分窗独立复核，25 项测试通过。新增外部模型调用 0，原 P1、正式 NO_GO 与科学状态不变。清单 SHA-256：e09534d09863dab79cef636f7d37d747c38c01d8c4d80bb9278e725bd2b60d94。

2026-11-29 G6 [提交前跟车偏好恶化预警核查](../../verification/20261129_g6_gap_warning_v1/README.md)。3 个旧 DQ1 单位、2 个速度提案。两次提交前均无合格跟车方向证据；0002 暂不判断，冻结跟车损失 +0.04367；0003 预期改善，冻结 −0.03908；0007 无提案。唯一恶化未获明确告警（0/1），不作自动门禁。180 个历史反事实分支步、6 对冻结评分窗独立复核；25 项测试通过。新增调用、反馈、写入 0，未改变 G6 正式 NO_GO 或科学状态。清单 SHA-256：5d411c12ff9036e292665a0ce250c27537563188f4d4dc9ba05525e9cb2aa207。

2026-11-29 G6 [一次等预算追问对照](../../verification/20261129_g6_clarify_once_v1/README.md)。三个已曝光单位，每组每人八次反馈；原 DQ1、只暂缓和追问三组共 72 条模拟回答。0002 在第 390 帧替换第 420 帧询问，于第 406 帧确认跨维度冲突。相对 DQ1 避开一次有害更新、保留一次有益更新；ASK 对 DEFER 三人冻结损失差均为零。8,100 物理步、18 个评分窗独立复核，26 项定向测试通过；新增外部调用 0，生产与正式门禁不变。清单 SHA-256：71594d4438b765fde763723f82ae406265207de7dbde3d1370a9d5a6e24bea2d。

2026-11-29 G6 [九单位独立开发复测](../../verification/20261129_g6_clarify_fresh_v1/README.md)。新目标 9 个、上下文 27 个，预先锁定并排除历史与预留候选指纹。三组每人八次，216 条模拟回答；8 人追问，1 人恢复有益更新，7 人仍暂缓。ASK 相对 DEFER 一改善八持平，均差 −0.001184；相对 DQ1 四改善三变差二持平，均差 +0.005136。三组共 227 帧约束投影、1 帧无可行控制，未见碰撞或硬约束违规。含不更新参考共 27,000 步、72 个冻结评分窗独立复核，30 项相关测试通过；新增外部调用 0。新增指纹已登记，不用于后续未见测试；G6、G7 与科学状态不变。清单 SHA-256：0f3670f32e2bef6a4bf16537c2e3bdc63d0a9208e4d379454fe7d84b9526456d。

2026-11-29 G6 [主线四基线校准](../../verification/20261129_g6_mainline_calibration_v1/README.md)。从历史 35 槽重建 7 个独立单位；R4 v2 与九单位机制试验对主比较新增完整配对 0。容量 256、候选半宽 0.0175 下，按完整配对 SD 上界仅 1/4 项满足条件精度；14 条未完整比较中 13 条各自超过整组可识别宽度预算。风险差在零不一致时单侧上界为 +2.228 个百分点。开发校准脚本两次结果逐字节相同；4 项定向测试和独立边界复算通过。未改生产、未启动模型或正式执行；DEV-04/05/06 HOLD。清单 SHA-256：972402eeb5987a23ab2155721eff9b2131d3ff1058ec0a1e4feea7375e09172e。

2026-11-29 G6 [R4 单单位五槽离线预算](../../verification/20261129_g6_r4_unit_budget_v1/README.md)。每槽 600 次总尝试、200 万账本 Token、30 分钟；全批 3000 次、1000 万、150 分钟。旧版唯一完整五槽单位账本占用 6,871,997，槽内计时之和 7,634 秒；R4 无完整五槽云端单位。首槽 725 帧止于连接超时，保留未决与四个未启动槽。完整历史旧槽输入增加 5% 的敏感性场景下 4/4 超上限。7 项定向测试、独立帧时钟及清单复核通过。无新调用或授权；DEV-04/05/06 HOLD，正式 NO_GO。清单 SHA-256：a59ef52f98aa518f6cf0c8724d6e6660ccbe9f6dba7c842966a00f93c88e4e1c。

2026-11-29 G6 [R4 单位美元预算决策](../../verification/20261129_g6_r4_spend_decision_v1/README.md)。以所绑定服务的两种公开费率重新计价：旧版完整单位 $13.81/$14.53，R4 中断前已知部分 $2.11/$2.22，原上限下新单位条件预算上界 $88.13/$92.77。不是账单或账户硬限额。未授权派发或预约；3 项测试通过，G6 及科学状态不变。清单 SHA-256：7ae3234faa0e5fedbe3d0ba2a60a734e8fbdd8f24ca43b3336251a8755e550f2。

2026-11-29 G6 [R4 第二单位五槽草案](../20261129_g6_r4_one_unit_costed_v1/README.md)。用户确认最高支出 $100、连续 150 分钟可用，仅预算偏好，不授权调用。首个确定性开发抽样排除已有 35/105 及预留 256/768 的目标/场景指纹，登记新指纹及五个槽，复算一致。现有入口仅允许旧单位，未验证账户金额止付；不安排开始时间、不发请求。清单 SHA-256：810ba96f96eec145c1e4085840a2e8d6ccf3814b6184f79d048ce08bb767c5f7。

2026-11-29 G6 [R4 第二单位原生离线准入](../../verification/20261129_g6_r4_unit2_admission_v1/README.md)。已实施 prepare-r4-unit2/check，绑定第二单位及其五槽。金额证明尚缺，authorize、preflight、execute、run-slot 均不放行。46 项相关测试通过；旧工程夹具 4500 帧动作偏置、物理与风险、五臂冻结评分和账本与旧证据一致。保留沙箱旧夹具进程检查失败。受影响 DEV-01/02/03/07 已返验；DEV-04/05/06 HOLD。新单位未执行，G7 未启动，清单 SHA-256：69ebb4220d6f64b94ecf0ce9e023856d69bbc843331379761fdddf74e788c18d。

2026-11-29 G6 [个人账户止付核查](../../verification/20261129_g6_r4_account_terms_v1/README.md)。用户说明为个人账户，服务商团队成员一次性预算不适用。未找到证明个人账户在途/延迟结算和必付费用均受 USD 100 上限约束的账户凭据。原清单离线检查及 6 项准入回归通过；未访问私密配置、未执行模型；正式门禁不变。清单 SHA-256：0ded67f817f031e2cabcc8affc4f9b4a30b7e96d1e1ee8269f557ed905fa59af。

2026-11-29 R4 第二单位开跑请求：用户明确批准当前五槽开发实验，原 USD 100 / 150 分钟范围未改变。G6 依赖和原生 check 通过。用本次批准原文及清单 SHA-256 `144554ca692194c149fb3f90f6a8562c5d2b542b7df00074537d64c3a72be0f2` 调用原生 `authorize`，退出 1：`USD 100 account limit/terms not verified`。未生成 authorization.json 或 batch-started.json，无 runs 目录；未执行付费请求或恢复旧未决请求。此记录是用户同意和入口拒绝的审计痕迹，不替代个人账户含费止付证明。G6/G7 状态不变。

2026-11-29 16:31:43（上海）第二单位五槽已按用户新授权真实启动。USD 100 改为本地派发预算，用户接受最终结算差异，保留 150 分钟与失败即停。新清单与一次性批准已绑定；首槽有已解析的快慢响应。见[启动与计费记录](../../verification/20261129_g6_r4_unit2_dispatch_v1/README.md)。未开启正式矩阵。

2026-11-29 G6 [第二 R4 单位真实开发批次终态](../../verification/20261129_g6_r4_unit2_dispatch_v1/README.md)。固定画像 385/900 帧，其他四槽未启动；506 秒后因快层 TCP 建连超时停批。云端 117 次、本地 84 次；已知 442,084 Token，未决预留 19,724。真实配对 0/4，不补样、不重发。清单 SHA-256：c438667bb0e4da7de7a889bd2e62933ca3674caa9353f8b7699f79f252fcf5d2。

2026-11-29 G6 [第二单位断连核查与工程返验](../../verification/20261129_g6_r4_unit2_reconcile_v1/README.md)。16:40:04 至 16:40:09（上海）快层 TCP 超时，无 TLS/HTTP/已知用量。3 次无密钥 HEAD 后测均可达，不替代服务商结算；保留 19,724 Token 预留。48 项本地测试通过，五臂历史夹具 4,500 帧与 1,500 次冻结检查完成差分。DEV-01/02/03/07 恢复工程 PASS；DEV-04/05/06 仍 HOLD。实际配对 0/4，不重发、不补槽、不启动 G7。清单 SHA-256：64f47263d538682f24de1940a3bb153f2217888b9a764467795a573b49535917。

2026-11-29 G6 [原网关网络复测](../../verification/20261129_g6_r4_network_path_v1/README.md)。17:25–17:26（上海）使用生产 HTTP 客户端，19/19 次无密钥 HEAD 收到 404；11 次新连、8 次复用，未复现 TCP 超时。短测不保证长跑，不解决未决费用。原五槽终态和 G6 门禁不变，无模型调用。清单 SHA-256：a90f96c926c68c60fd171231a47f52b8d5d75edc1e35c3ed135516fd2c6de646。

2026-11-29 G6 [四个未启动组独立运行终态](../../verification/20261129_g6_r4_unit2_unstarted_v1/README.md)。用户不要求对账后再派发；未恢复旧调用。在原机器窗口内建立独立原生清单与监督进程。第一组完整历史直接提示 255/900 帧，81/82 次云端响应已解析，第 82 笔 TCP 约 5 秒超时、未到 TLS。余三组未启动，真实配对 0/4。52 项离线回归通过，已归档受入口变动影响的四项 G6 工程 PASS，待返验。保留原失败和两笔未决云端预留，不自动派发。清单 SHA-256：fdadc24fb0203f5b6913f7d2ec2813491f471d7881f4f5e7328aa9eb013c6948。

2026-11-29 G6 [发送前 TCP 重连技术验证](../../verification/20261129_g6_presend_v1/README.md)。候选适配器在 5 秒总建连窗口内最多拨号两次，不重复 SDK 请求或账本派发。保存 9 组内存端故障观测，定向回归 65 项通过。原网关 12 次无密钥 HEAD 均收到 404，其中 2 次明确注入首拨超时；无推理或续跑。冻结候选规则供下一版清单接入，原 HOLD 和配对分母不变。SHA-256：1e14394bada18cac5c3b49a97a77891ad9fa4aaa46ad4c57418733596bad034b。

2026-11-29 G6 [发送前重连原生清单与五组禁网接入](../../verification/20261129_g6_presend_integration_v1/README.md)。先核对原证据，再以披露机械样例实跑。五组各 900 帧、300 次冻结检查，动作/物理/风险、冻结评分与用量均与封存参考一致。快层 900、慢层 466 个内存 POST，十次注入的重连均未重复派发。79 项定向回归通过；另检旧授权套件，本地 9 项通过、2 项缺档，后两项只读校验原工程归档后复测通过。无云推理、无新独立样本，G6/G7 与真实 0/4 不变。SHA-256：6bf2cab6e33c0017e28f55eb19ad185ce2715e5aedea5f9b38874ba4c9d42571。

2026-11-29 G6 [新受控单位两组技术验收准入](../../verification/20261129_g6_presend_real_pair_v1/README.md)。冻结首次抽样、组序、真实模型与本地嵌入身份、派发预算、停止规则；新入口绑定双层传输及逐笔 SDK/HTTP/账本核验。复核上轮 8/12/1438 个产物/输入/原始文件。定向测试首次 82/83；修正测试隔离后同集合 83/83。正式清单无授权收据、无启动标记、无推理；不提升任何 DEV 条目，保留两笔历史未知预留及真实配对 0/4。清单 SHA-256：5d44805637777cf61ca64cc7053fcb4e5df843e78fd296ac03442bf6038fef90；核验包：475c418f24c0437768c97426f133bc46f622817f27d275c14b8727d41b70ff03。

2026-11-30 G6 [两组真实技术验收终态](../../verification/20261129_g6_presend_real_pair_live_v1/README.md)。依用户对本清单的新授权于前日 23:20 至 23:59 串行运行。Full 900/900 帧、冻结检查 300/300、273 次云端已解析；固定画像组 841/900 帧，监督器因供电门禁停止。254 次云端尝试中 1 笔规划已进入 HTTP 交换但无持久化响应，预留 11,875 Token；保留、不重发。另有一笔快层首拨超时后第二拨成功，无 HTTP 重放。固定画像 241 帧冻结观测只覆盖一个完整窗口，无可比较点值。新完整技术组 1/2，完整新配对 0/1，历史 0/4 单列，G7 不进入。核验包：157158d01b9799d7f3a2c28ebec0e4e2a5a491ae38f9bc93bdb6c4a24b6c1102。

2026-11-30 G6 [停批电源归因及本地记录工具](../../verification/20261130_g6_power_stop_v1/README.md)。核验上批 6 个产物、576 个原始文件、229 个源文件。pmset 显示 23:59:48 使用电池且为 100%，powerd 在 23:59:48.950 记录切至电池，比推算终态早 0.304 秒。原窗口后段有切回 AC 的记录，不推断断电时长或硬件故障。30 秒本地观察 31 点均为交流电，12 项定向测试通过。未改原生守卫、未消耗云端请求、未放行 G7。清单 SHA-256：7d8c11fc747eb66fc974b94f157aa0ec97d89e32bdf03e273bd3933fd04dc866。

2026-11-30 G6 [前瞻被动供电窗口终态](../../verification/20261130_g6_power_window_v1/README.md)。07:34:48 启动，07:54:28 因 OBSERVATION_GAP 退出（码 2）。760/3601 点均为交流电、100%；系统记载 07:47:25 Maintenance Sleep、07:54:27 DarkWake，均在 AC。末两点墙钟差 421.073785 秒，不补采，不宣称完成整小时。8 项相关测试通过；零模型调用，G6/G7 不变。清单 SHA-256：9088278232dbe829894c7cf295cfe06903a49969a977ba781daa3e3915ff1383。

2026-12-01 G6 [受保护主机窗口](../../verification/20261130_g6_awake_window_v1/README.md)。11-30 23:22:02 至 12-01 00:22:02，独立观察 3,600.061 秒，全量 3,601/3,601 点均为交流电、100%，最大间隔 1.061964 秒。原生防休眠保护逐次核查通过，终态退出码 0，保护进程已退出。同期 pmset 4 条供电记录无反例，未检出睡眠事件；8 项回归通过。只通过主机检查，没有新的偏好比较、模型费用或正式门禁晋级。核验包 SHA-256：e3d924f2d70fc47a064eafc1ff02b1fc68ca205b2d826d6b43b4e866ac836d5e。

2026-12-01 G6 [独立配对 0002 离线准备](../../verification/20261201_g6_fresh_pair_prepare_v1/README.md)：先冻结首次抽样与配对差指标，再生成清单。37 个已用目标、111 个开发场景指纹及 256 个正式留出目标、768 个留出场景指纹均无重合。仅变更 G6 准入入口，保留 3 份旧入口逐字节快照；算法、两组模板、指标与单组上限未改。92/92 项组合回归通过。无授权收据、模型调用或成对估计；不追拨旧预留、不晋级 G7。新清单 SHA-256：c4d9e947a8d5683b1cee8f420c3fd54e88517c3e592db4e9cb0288221129f705；核验包：13597ddb279fd02ee366db160dd1b19830db390ed5a5df8eba0bc8ae1eb4b701。

2026-12-02 G6 [配对 0002 终态与独立复算](../../verification/20261201_g6_pair_0002_live_v1/README.md)。清单 c4d9e947 专项授权已使用。两个技术组均通过、完整配对 1/1；各收到 8 条反馈，Full 的速度偏好上调 0.5 m/s，固定画像未变。原生及独立复算冻结损失分别为 0.07827404、0.07911864，固定减 Full 为 +0.00084460。两个窗口方向相反。各自 300/300 安全帧，碰撞及硬违规均为零。批次 3031.28 秒；547 次已解析云端调用，2,136,199 已知云端 Token、零云端未决；372 次本地嵌入单列。保持 G6 进行中，不估计总体效果，不派生追加授权。5 个核验文件及 579 个运行文件已封存，manifest SHA-256：6f270a7da0c45f87d1768bb39c85aeea53bd6c40043f435eedd4fec49628a1f2。

2026-12-02 G6 [0002 事后两窗控制审计](../../verification/20261202_g6_pair_0002_window_audit_v1/README.md)：核验 584 个上游文件及 229 个执行源文件，复算两组各 300 帧。次窗跟车、平顺、速度贡献分别为 −0.008256、−0.001571、+0.000101；硬安全投影 0/75。首窗 +0.011415 主要为跟车项改善。逐帧控制输出与原记录一致；两项诊断测试通过。未改评分、方法或样本，零新模型请求，不作组件因果归因。独立复核命令见报告，7 个产物封存，SHA-256：06e88b2b4a8b5654e4bb62cdf0e700b003c4ee899c8fc04f631bb067d5a8090f。

2026-12-02 G6 [0002 P1 反馈到冻结画像的核对](../../verification/20261202_g6_pair_0002_feedback_audit_v1/README.md)：复算 16 个 15 帧反馈窗并校验两组的评分、交付、任务、提案、消费版本与实际生效帧。Full 源帧 0/180/300 的正向速度比较跨两个程序，提交 +0.5 m/s 一次，第 320 帧开始生效。0/300 起步物理条件与前车速度序列相同；未把独立场景编号当作长期偏好真值。每组 4 个冻结评价反馈被拦截，未进学习器。3 项离线回归通过，不扩跑，不晋级。6 个产物封存，SHA-256：ce977536fbd8702c2f438302ae79b85e4ea74356593157c720b458225889d627。

2026-12-02 G6 [预定两因素配对机制诊断](../../verification/20261202_g6_p1_contrasts_v1/README.md)。先固定协议 SHA-256 37af66790d0a6790533794e58851647b6d2502f777db6d191a397f59dc8cb8e6，再创建 4 个独立本地运行目录。运行 3600 帧、32 个适配窗口、16 个冻结拦截；原生 R4，确定性契约替身，零云端调用。环境对照速度差 0，目标对照高减低 +1.0 m/s 且方向均正确。次要观察：慢前车组持久时距 +0.1 秒，来源为两个完全相同的局部物理窗口；双向速度正对照也发生物理重复。3 项测试通过。8 个核验成员与 1105 个原始文件封存，SHA-256：3f698803f8a81056a3496113328affae2f05c2466e43f6f4be6c80e4234fd53a。G6 继续，正式样本量与门禁不变。

2026-12-03 G6 [CW1 对 R4 的新工况对照](../../verification/20261203_g6_confirm_write_v1/README.md)。先冻结协议 8ca970d8b3cdc518bba9ca6a452f1091278dce82dd52e47cfa0be5248c6fdb79 和执行身份 ec2a8a1b9aa5af80f3a5cf49fcff85c5b098d3de578e4500f3b1185bf8e8cef5。8/8 技术完成、7200 帧、64 条适配反馈（含 3 条替代式 P2）、32 个冻结拦截。速度双向通过，时距漂移在 R4 未触发，联合 INCONCLUSIVE。慢前车速度 R4/CW1 为 21.5/21.0，行为损失为 0.00699/0.01334。5 个核验测试通过；10 个核验成员和 2217 个原始文件封存。manifest SHA-256：e3bcf36cf5cb851c76856a284c5260c997e47227171e84f4d750fbcdcc53f904。零付费调用，不改生产入口，不提升 G6。

2026-12-03 G6 [已知故障回归终态](../../verification/20261203_g6_cw1_known_fault_v1/README.md)。锁定协议 3f7279381ba8bdd511a479b6cda753a0ea5628edec8bdc09ce660f0458984d47 与启动身份 201e6a4b4e2a547757c04e3f1daebfbb7cd74eb7bc7d777f369ea75e4052a58e，仅执行新 CW1 900 帧。核对真实历史 0、300 源帧和前 315 帧物理一致；以一次 P2 替代常规 P1，答复保持，最终画像版本 0。R4/CW1 时距 2.1/2.0 秒；冻结损失差（CW1 减 R4）−0.01391069，两窗均下降。3 项回归检查通过，8 个核验成员和 278 个新运行文件封存，SHA-256：c4d59738f03cdcfa784ad0635301f8b047c267124696c20920b040b52675df75。历史目录未变，无云端调用、无正式分母增长、无门禁晋级。

2026-12-03 G6 [短期场景补偿 SC1 设计](../20261203_g6_scene_compensation_v1/README.md)，SHA-256 `9b3996e1c153991e01929a26e490c4e26f0645cfe791e1a10910096d4ea68da6`。写明触发、撤销及隔离三个条件；没有变更运行逻辑、执行新实验或晋级门禁。

2026-12-04 G6 [SC1 三组预注册](../20261203_g6_sc1_prereg_v1/README.md)；工作树 HEAD 为 0c590227c9194e7ee9d617b16a1ff56c10349e6e，以文件哈希而非 HEAD 标识本次新增设计。5 个上游契约及[本包清单](../20261203_g6_sc1_prereg_v1/SHA256SUMS)成员核对无误；清单 SHA-256 为 573718426aef31fcab7f7d5f19acfc5449172f060585441ffc4b9097a05a77e1。六项结构检查通过；仅在 stdin 将第二格符号翻成负数，检查器如期拒绝（matched_targets=false）。本次仅静态核对，无轨迹生成、模型调用、训练、门禁晋级或科学判定。

从仓库根目录复核：

```sh
p=docs/plans/20261203_g6_sc1_prereg_v1
u=docs/plans/20261028_execution/contracts/20261107_w0_v1/parameters.json
jq -es -f "$p/check-design.jq" "$p/protocol.json" "$p/evaluator-cells.json" "$u"
jq -r '.parents | to_entries[] | "\(.value)  \(.key)"' "$p/protocol.json" | shasum -a 256 -c -
shasum -a 256 -c "$p/SHA256SUMS"
# Negative fixture, expected nonzero; does not edit the file.
jq '.cells[1].expected_p1_sign = -1' "$p/evaluator-cells.json" | jq -es -f "$p/check-design.jq" "$p/protocol.json" - "$u"
python3 scripts/check_route_acceptance.py --before G6
python3 scripts/check_route_acceptance.py
```

2026-12-04 G6 SC1 离线代码：[实际命令、适用边界、待验项](../../verification/20261204_g6_sc1_offline_v1/README.md)。12 项 SC1 + 11 项原生 + 3 项 CW1 回归通过。核验代码、原始测试输出与协议身份见该目录 SHA256SUMS，清单 SHA-256 230d656b16c1c513828753e1133e5777a81dbd691f3f34fa5ae62a794cfda43f。独立组件验证，不是 runner 集成或科学效果；不升级任何验收项目，未派发、未调用真实模型。

2026-12-04 G6 SC1 [接线、命令、原始记录及已知限制](../../verification/20261204_g6_sc1_runner_v1/README.md)。非注册工程夹具各臂 900 帧，A/B/C 实际补偿 0/15/15 帧，B/C 方向相反；全程物理状态、12 条受控反馈及 P2 写入按臂复核。30 项禁网回归通过，835 个新作业文件已按 SHA-256 封存，整包清单 8a81f710147033434eb8551e778d3ea13fb60e8af38f8f31db1d28f3835c954e。首次路径错误在作业创建前停止，记录保留。0/12 注册槽启动，无真实模型调用。G6 未晋级，不作科学效果判定。

2026-12-04 G6 SC1 [十二槽首跑前审计、实际命令、原始快照和测试](../../verification/20261204_g6_sc1_admission_v1/README.md)。4 个目标、6 个物理程序情境与 44/132 历史指纹及 256/768 保留池指纹分别无交集。19 项回归通过，快照只读复算一致；清单 SHA-256 331eb89ca4b23daf9a13348d427578962e846f7ecc17bd90c71bcff7256dcc04。结论 HOLD：缓存语义键仍随运行 UUID 改变；现有正向速度夹具校验器不是双坐标、允许反例的批次命令。未动旧证据/阈值，未派发、未计分、未使用真实 API。下一步仅新版本工程修复和非注册测试。

2026-12-05 G6 [SC1 v2 工程验收、实际命令与原件](../../verification/20261205_g6_sc1_v2_wiring/README.md)。清单 SHA-256 5ce4be9b4746931fa47c016aa1fcb16b64f54c321c33377935eee9365cb500ad。新增非注册 H 3×900 帧（A/B/C 补偿 0/0/0），只读复核旧 V 0/15/15；25 项相关测试通过。缓存键跨 UUID 相同但私有存储隔离。负效应不中断、工程错误停后续；原注册批次未跑。暴露重查 45/135，与本批无交集。旧准入身份不适用于新版本；下一步重新封 v2 派发入口和清单，不重新解释既有数据。

2026-12-05 G6 [SC1 v2 顺序派发准入、命令、证据](../../verification/20261205_g6_sc1_dispatch_v2/README.md)。证据包 SHA-256 91fd07490d04af6b88eda2456946088bd970deb9920cdefbf5925facbd81d36f，注册运行清单 SHA-256 e53318fee139760f0871c0eb8290fae8971448ba46ab700daf7c88e95ffc3604。一个非注册工程输入真实执行并复核 900 帧，第二实例构造前注入异常、后续十槽未开始；32 项相关测试通过。12 槽准入复算通过，无授权、无注册作业、无付费调用，不升级阶段或科学主张。

2026-12-05 G6 [SC1 v2 经授权注册实跑、精确命令与原始结果](../../verification/20261205_g6_sc1_registered_results_v2/README.md)。清单 e53318fe 已单次消费；12/12 顺序执行并只读复算一致，10,800 帧、5,568 次本地替身请求、35,592 合成 token，0 真实 API。3,348 个原始文件逐一验 SHA，证据包清单 SHA-256 6fa7acf951db3fc509602eff69b69890f22f26af29256d28da32055f887532aa。H/V 均 PERSONAL_DIRECTION_SUPPORTED_IN_FIXTURE；两坐标上 B 与 C 正向持平、负向优于 C。保留 jerk 代价和冻结期等分结果。不是总体显著性、长期风格学习或安全非劣判定；不重跑、不作正式阶段升级。

2026-12-05 G6 [长期写入证据审计、命令及原始身份](../../verification/20261205_g6_long_term_evidence_v1/README.md)。旧版 35 槽含 13 个未完成，画像置换 6/7 完整；完整配对均差为学到减初始 −0.005135、学到减统一加速 +0.003144。已核验 16 条完整在线比较的共同契约与两窗分数；当前 SC1 的 12 个已注册槽无同规则禁写对照。两份只读复算一致、3 项异常/方向测试通过。证据包 SHA-256：2c24ff62b5f1263ee0eccc20c4251e88af51e93216c2ed4390b6991ca9e3607e。只增设速度正反目标 × 写入开关的开发设计草案，不是可执行清单。0 新实验、0 真实 API；不动旧证据、R4 默认及验收等级。

2026-12-05 G6 [持久写入开关工程验收](../../verification/20261205_g6_commit_permission_v1/README.md)：提交边界、生效版本/影子隔离、短期补偿、两臂冻结各 300 帧及重复 P2 消费已核验。非注册 2×900 帧，380 帧前缀、76 个快层输入、44 个慢层任务匹配。保存 561 项原件摘要，27 项相关测试通过。工程清单 SHA-256 9b134e8a59621794d3e62ed2d08d3554ca1aa9d254507ae17aa2852b2204b5c8。观察到允许减禁写冻结损失 +0.006720；不作为独立科学判定。零云调用；不重跑旧十二槽，未派发新四槽，默认 R4 及阶段等级不变。

2026-12-05 G6 [四槽设计、校验命令及指标](../20261205_g6_commit_permission_speed_v1/README.md)。实际执行 /opt/anaconda3/bin/python3.12 -B scripts/prepare_g6_commit_permission.py prepare；另起进程核对 SHA-256 965711ed83796be998c2891a8b14faa72a6fcacd821a3b988167f5e1569f6b31。历史 49/141、预留 256/768 个目标/情境指纹均无新交集，第 1 个候选通过。冻结原始效应方向、无激活/错维度/中断与缺窗处理；15 项定向测试通过。[原始核验输出](../../verification/20261205_g6_commit_permission_speed_freeze_v1/checks.json)，证据包 SHA-256 271b099106bfa656786eb61d9864bd14ac7d6fc7884842225ad3b3c55f289868。仅开发协议，不改正式 protocol-freeze，未执行任何新轨迹/模型调用，不改 R4 默认或验收等级。

2026-12-05 G6 [四槽派发代码、证据与精确命令](../20261205_g6_commit_permission_launch_v1/README.md)：两个新建的非注册工程批次，各 4×900 帧，旧输入重复不计为新样本。最终批次两臂首写前 380 帧一致、D=+0.006720；另一对 900 帧全前缀一致、NO_WRITE、D=0。23 项定向测试含真实进程树超时及缺失/安全停批。运行包 e32e5e62764c293f2b82a929389944bac8e7d5722b93c8db192a7a559e35ae3b 绑定设计 965711ed；证据清单 SHA-256 4f51454dc5cd155774ceb713bd0d3e5b88df2e13e1c7560f839e0d6b9dc9aa87。注册 0/4，无新授权、付费调用或科学升级；R4 默认不变。

2026-12-05 G6 [注册四槽结果及复算](../../verification/20261205_g6_commit_permission_registered_v1/README.md)。实际登记用户对 965711ed/e32e5e62 的独立批准，四槽均 VERIFIED，2/2 配对完整；3600 个槽内帧、1846 次本地请求、11764 合成 token、零云端调用。只读复算 1120 项原始摘要、1200 次冻结检查及两窗结论一致。D(allow−block)：偏慢 0 / NO_WRITE，偏快 −0.007281950713 / EXPECTED_SPEED_DIRECTION；联合 JOINT_PREDICTION_NOT_MET。保留不可行、干预与反向次窗。证据清单 SHA-256 5536c55f03f6e4ca4295a4f2dad1cae0cecc6b1c94a61b75f98640a821647d6c。生产 R4、正式科学主张与 G7 状态不变。

2026-12-05 G6 [偏慢组七个来源窗口只读审计](../../verification/20261205_g6_low_goal_signal_audit_v1/README.md)：复核已封存 s01/s02 的事实窗口、评价器归一化排序、实际反馈、慢层证据和预约时钟，两臂一致。75.2 s 有 6 条 P1、0 条速度；4 条正时距合格，87.2 s 得到中性时距答复，99.2 s 方收到加快反馈。7/7 实际均速低于 18.38033 m/s。观察事实与依赖编码规则的代数分析分开；两份复算和 2 项测试通过。证据 SHA-256 3575e463387628c24cdb91276b70645edd8b8e9778c95736796b952e7c85ec6b。无新轨迹/模型调用，原联合判定及阶段未变。

2026-12-05 G6 [等预算澄清选维设计与工程记录](../20261205_g6_question_coordinate_v1/README.md)：实际命令见 checks.json。4 项测试对照原生 CW1 和 P2；跨维答复不得授权，同维仍依原符号、死区和绑定。设计及依赖 SHA-256 清单 5c81745b7f13056ed42658c8e60a3a3344cc9410dedc4dd173c2da86a7fdfafa。非注册单元夹具不是仿真结果；本次无注册输入、无模型调用、无科学判定。下一步核验真实送达、单次消费、前缀一致、真实写入门禁与冻结隔离。

2026-12-05 G6 [非注册选维端到端证据](../../verification/20261205_g6_question_coordinate_fixture_v1/README.md)：同机会、同缓存语义，核验 376 帧、76 快层输入、43 慢层任务；原生长期时距 +0.1 s，速度问题获得负向答复但只 hold。两臂各 8 条适配反馈、300 次冻结检查，冻结损失差 B−A=+0.011984，仅工程观察。两次本地工程运行，0 注册槽，0 云端；561 个原始文件摘要、只读复算及 7 项测试，包含校验器首轮失败记录。证据 SHA-256 aeb395b17a67fe595633719564b2256c3921bdb54c11415189f06b9db05d04f9。G6 仍在进行，下一步只冻结新样本清单。

2026-12-05 G6 [澄清选维四槽开发清单](../20261205_g6_question_coordinate_manifest_v1/README.md)：固定种子第 1 对通过，跳过 0。51 个历史目标/145 个历史情境与 256/768 正式预留均未碰撞，已核验消费四槽和工程夹具的指纹在历史集合内。封存快照与实时重扫逐字节复现 1ae71ff11127a9a37332b36850e4ee394f823188bcdf549442e0ca6a5746a02e；3 项新测试及 7 项复用组件测试通过。证据 SHA-256 1a20b085ae7aabf5d748629d30c2d2522a01cd36e1a215de9b99d0e4dce839be。未调用模型、未创建注册运行目录，0/4；下步为非注册入口验收，无派发授权。

2026-12-05 G6 [方向中立审查与串行准入](../20261205_g6_question_coordinate_launch_v1/README.md)。保留初次工程轮，补强摄入与排队回执绑定后，新非注册四槽均完成；两对分别比较 376、900 帧，冻结损失差 +0.011984、0。23 项定向测试通过。封存运行包 5b5aa9e04a270391e7a4c4406193320c5054c6218778aaf2e6afc94569a060a2，证据 SHA-256 cc55fb21fef0ff26a90f9114e1af82a57bfd86b5662a6a49cb04c8b92e6161ee。审批与执行未发生；注册 0/4，无云端，不转 G7。

2026-12-05 G6 [选维注册批次及原始复算](../../verification/20261205_g6_question_coordinate_registered_v1/README.md)。按明确授权顺序完成 s01–s04，一次启动、无重试、无云端。两对完整 900 帧匹配；偏慢两臂冻结损失 0.017531，偏快两臂 0.094717，均同问速度、I=1，组内无增益。PREDICTION_NOT_MET；只读复核 1120 个原始文件、1852 次本地替身请求、11824 合成 token、1200 次冻结检查。证据 SHA-256 22e8cf4f683d48f9f68162b6edb91fe2aaa8eda4290d515dc4feec76b0f3883a。本次开发对照不升格为正式证据，不重跑。

2026-12-05 G6 [冻结控制只读复算](../../verification/20261205_g6_frozen_control_audit_v1/README.md)。4×300 连续帧，两个原登记窗口每槽 45/75 帧；4 项定向测试及字节级复核通过。前窗偏快实际均速高 0.14806 m/s；末窗差约 6.1e-9 m/s、偏快车距少 2.0 m；软跟车项抵消速度项，无冻结硬投影。分别复核选维批和写入权限批的原登记负结果，不合并效应。实际命令与摘要已存，证据 SHA-256 a0998bb32d4887ec3cae62c0c530a7ec244bbcc2696656c82d627aa7ccfcde3d。无新运行、无付费、无门禁变更。

2026-12-05 G6 [双工况写权限开发设计](../20261205_g6_write_context_design_v1/README.md)。沿用原生选维与已审计的写入边界、反馈预算及评分；预定跨工况前 600 帧的成对语义一致性、四个 D、按目标的 M、负结果及缺失保留规则。7 项设计测试通过；[实际命令](../20261205_g6_write_context_design_v1/checks.json)。设计证据 SHA-256 a88395fbf714e8210fd59c2fca90df4080fe88f82185bd1c9db1aa00e9e0c7cb，不是正式协议或运行包。未生成目标或注册清单，未运行仿真，零云端。下一项仅用独立非注册夹具验证归因与停点。

2026-12-05 G6 [双工况非注册夹具及停止证据](../../verification/20261205_g6_write_context_fixture_v1/README.md)。两次 900 帧、928 次本地替身、0 云端，600 帧匹配；偏好推理的 7/314 条输入不匹配，第 17 条源回执绑定私有身份（含未来工况身份摘要）。原件、完整性复核、故障注入、16 项定向测试已记录；verify check=0、gate=2，证据 SHA-256 2b6719b592ce85e979ddf7e58c23658e44f0aecbb56058f67b9aa8ce163fc0f7。原权限拦截与无写入路径来自历史非注册原件复核，未替代新双工况对照。八个注册槽均未启动，不提升 G6/G7。

2026-12-05 G6 [可见证据边界修复与八次工程复验](../../verification/20261205_g6_write_context_fixture_v2/README.md)。四对适配序列分别 314/314、314/314、307/307、307/307，逐条无差异；每对 600 帧与冻结画像/反馈一致。36 条偏好任务私有绑定，2,284 项原件摘要；故障注入与 24+7 项测试通过，旧 gate 仍退出 2。已写开发夹具 D 为 −0.008345 / +0.107328，中性 D=0；不作科学晋级。3,684 次本地替身、零云端、注册 0/8。证据 SHA-256 ad3bc4aa36c55f5ccb03edb21b524c84da23b10a2d9dd135c265893517c2a93d。

2026-12-05 G6 [八槽写权限 × 前车工况开发清单](../20261205_g6_write_context_manifest_v1/README.md)：第 1 个完整候选、跳过 0 个，2 个目标 / 4 个情境。复核失败与修复两版 10 个工程运行、16 份启动探针及历史与预留池；无交集。19+7 项定向测试通过，check/check-live 逐字节一致。清单 SHA-256 8149f355d5b1b3c2e07c316d4f8e93e9696047b4813477f98fac6b4a31918f04，证据 59913fc01ef787291ceb3b5a33b63e73d40bbe178628ca69194749b2908ceb4c。无模型调用、0/8 启动；无授权及 G7 晋级。

2026-12-05 G6 [双工况八槽运行包验收](../20261205_g6_write_context_launch_v1/README.md)：执行 fixture、verify.py record/check、33 项定向测试、seal 和 check --release-sha256；运行包 b17925df5f4f161d1af00415e9bf0f25eee32e387b9c612841ae89923b7c7d24；[证据清单](../../verification/20261205_g6_write_context_launch_v1/SHA256SUMS) 3b2d66d1a5b0cee43e6a69ccb4814aed59538f5887f87af1afcde9b9959246f6。已曝光夹具：7,200 帧、3,684 次本地替身请求，逐对复核真实传输及冻结状态。改善、恶化和两次未写入持平均保留；故障测试覆盖缺窗、完整性与硬超时。工程 PASS；注册 0/8，无云调用；无新科学结论和 G7 晋级。

2026-12-05 G6 一次性批准 8149f355 / b17925df 已消费；[注册开发结果](../../verification/20261205_g6_write_context_registered_v1/README.md)。按封存顺序 8/8 VERIFIED；4 个权限前缀、4 个跨工况适配历史核对通过，7,200 帧，3,702 次离线替身请求，23,628 合成 token，零云端、零重试、零替补。reconcile.py record/check 两次从原件重建一致；较低目标两个 D = +0.005864、+0.106943，较高目标两个 D = −0.012371、−0.116479（较慢、较快前车顺序）。PREDICTION_NOT_MET；保留全部反例及安全计数，正式主张未评估。[证据清单](../../verification/20261205_g6_write_context_registered_v1/SHA256SUMS) 01370c474f19e31b7c5bd5dccdb4df0d29324a03847a7881a7dd433d6256e08f。无新授权，G6 进行中。

2026-12-05 G6 对 8149f355 / b17925df 已消费八槽做事后机制审计。核验父封条与原件；audit.py record/check 两次一致，3 项诊断测试通过。54 条偏好任务回复均为本地合约回显；较快前车 0/1,200 冻结帧有负车距项，较慢前车 827/1,200 帧车距项与速度项相反。独立重算 16 个槽窗、4 个 D，无评分改动。安全投影和不可行记录在这 2,400 个冻结帧均为 0。证据：[SHA256SUMS](../../verification/20261205_g6_speed_headway_audit_v1/SHA256SUMS) 46710438dcd6382cf6e3b81c8f8d45e2c88db1a53ab493e0763a8fd4af90a9cb。零新增运行/云调用；G6 保持进行中。

2026-12-05 G6 [冲突反馈对照契约](../20261205_g6_conflict_feedback_design_v1/protocol.json) 0c57265a6e068c5616bd6de6a287951cec4334e3c141b323fc4c52b3b00dcd05。核对旧审计封条、原反馈接口、控制器、评分窗与预算；独立换序的符号真值表及 8 项静态测试通过。替换至多一个 P2 机会，不同时授予数值写入；遮蔽条件同输入应弃判，优先级正确不代表综合行为收益。无新目标、槽位、模型调用或 G7 晋级。[证据清单](../20261205_g6_conflict_feedback_design_v1/SHA256SUMS) 2a4c33cbef47ec53bba85799abdcb2726ea256a9e7ff1aedaa314441323a736e。

2026-12-05 G6 [菜单纸面可行性审查](../20261205_g6_conflict_menu_feasibility_v1/derivation.md)：核对原生控制、动作保持、物理时钟、评价器死区；预先限定同一前车不确定区间、末速度/时距误差差、RMS jerk 匹配和双侧零舒适损失。父设计 16 项符号组合复验，新精确系数及折点校验通过、8 项静态测试通过。单个一秒菜单是有条件的存在证明；非机会率、安全验证或迁移结果。未读取旧槽轨迹或留出池；零模型、训练及派发。[证据清单](../20261205_g6_conflict_menu_feasibility_v1/SHA256SUMS) c7e5e581d442c7595afaf9b8afe850b764a0fb9d238f16fb8beb8d750b58cd2d。

2026-12-05 G6 [反向冲突必要条件与分支否证](../20261205_g6_active_headway_review_v1/derivation.md)。保留原一秒时域、阈值、同一前车及硬约束。精确前缀系数、第二步宽度界、舍入上界及 6 项静态测试通过。未限幅活跃分支无法在保守外包中形成所需速度差；混合分支未取得证书，迁移研究暂搁置。本轮没有新状态、轨迹抽样、模型调用或科学结果；历史 PREDICTION_NOT_MET 不变。[证据清单](../20261205_g6_active_headway_review_v1/SHA256SUMS) 1338f8949c06d6add3919951acb13c620f66cc7c790770bd52e74b69d462f19b。

2026-12-05 G6 [少反馈偏好适配证据与七项验收复核](../../verification/20261205_g6_mainline_evidence_audit_v1/README.md)。历史五臂 7 单位中 1 个五臂全齐；当前单个真实双臂对照、短期补偿与写入许可开发诊断分别判读，未合并样本。归档 PASS 的 298 个绑定文件有 4 个哈希改变。独立复算已有摘要，未重跑实验、未读取正式池；49 条结构核验及 G6 前置通过，G7 前置如期拒绝。7 项 HOLD、正式 N 为空、C1 至 C5 未评价。[30 项证据摘要](../../verification/20261205_g6_mainline_evidence_audit_v1/SHA256SUMS) 61ce0f969db8cbcbd1bc1399c3aa931d7a1e7010d5fb94fce81f3ac483b98a6d。

2026-12-05 G6 [DEV-01 当前入口覆盖差分](../../verification/20261205_g6_dev01_five_arm_audit_v1/README.md)。42 个封存成员绑定；5 臂各 8 次适配反馈、4 次冻结扣留；4,500 个控制帧及 10 个冻结窗口复算匹配，17 项禁网回归通过。原生校验拒绝五臂旧夹具清单与 0002 双臂旧清单的源码身份，未读取正式预留池。保留历史 0/4 和未启动分母，不启动任何槽位。DEV-01 HOLD，G7 未开始。[证据清单](../../verification/20261205_g6_dev01_five_arm_audit_v1/SHA256SUMS) a5b2421de6ce6b2e389bdf723654f6cb1dac2b56d13c75c91e6c3715eb60ae98。

2026-12-05 G6 [C1 五臂非执行契约](../20261205_g6_five_arm_contract_v1/README.md)：独立 show/check 工具，不修改 Agent 和原生派发入口。已核 9 项契约测试、17 项历史回归及上次审计快照。两个负例退出 2；五种原生云端动作均拒绝合格草案和反例，未产生授权、运行 ID、实验帧或请求。正式留出未读取。DEV-01 HOLD。[证据清单](../20261205_g6_five_arm_contract_v1/SHA256SUMS) 12a74255367fb4023cb4cbe6270e22b9a926c4f8dec76cf8f7705ddb8e7769ba。

2026-12-05 G6 [DEV-01 运行前配置交接](../../verification/20261205_g6_five_arm_preflight_v2/README.md)。原生配置 5/5 与封存回执一致；34 项禁网测试通过，含 8 项新入口测试。受控替身验证五个构造参数无二次生成；实走原生准入则在打开正式池 manifest.json 前停止，0 个研究槽启动。旧五臂审计快照可复算，保留 DEV-01 HOLD。未修改旧清单、生产授权、科学状态。[证据清单](../../verification/20261205_g6_five_arm_preflight_v2/SHA256SUMS) 5ef6689d104c3249b548a2bc993cea2b0fc44f79307e7caac9a2f6454637c49c。

2026-12-05 G6 [五臂离线工程验收](../../verification/20261205_g6_fixture_admission_v1/README.md)。DEV-01 工程 PASS：5/5 臂、4,500 帧逐帧匹配、1,500 次冻结核验、41 项定向测试通过。仅修复公开夹具准入，正式留出池未打开。模拟传输 1,366 次，外部调用和新增独立单位均为 0。DEV-02 至 07 仍 HOLD；下一项核验分组、既往曝光与留出独立性，G7 不启动。证据 SHA-256：a9f6c7d4299346269e2df9eb1bf82921592dd396436f3afad812b84fead3bf27。

2026-12-05 G6 [DEV-02 开发与预留隔离复核](../../verification/20261205_g6_dev02_exposure_v1/README.md)。7 份准备计划、114 份本地运行配置与封存曝光证据核对；55 个开发目标／157 个情境与预留指纹 256／768 分别零交集。DEV-02 在已登记仿真范围内 PASS；不计入新独立单位、不读取正式池，不能声称跨人群泛化。DEV-01 保持 PASS，DEV-03 至 07 仍 HOLD。下一项是 DEV-03 模拟评价校准；G7 不启动。证据 SHA-256：5afef9747c78c98a465d24c61b605d25aeac02cd4aebf19bbd8ed473f8789c82。

2026-12-05 G6 [DEV-03 独立模拟评价校准](../../verification/20261205_g6_dev03_calibration_v1/README.md)。15 槽 30 窗原分数均能复算。必要制动反例：首窗 18 帧被约束修正，主线无点估计，八槽报告归约却给出 0.236623；混合低速窗可测 37/45 却报告 0/45。DEV-03 保持 HOLD。下一项版本化修正报告资格与有效帧计数，保留历史结果；DEV-01/02 不变，不启动 G7。证据 SHA-256：04d6d7916a88ff5f724a0b362f2e815b92e0aec7859d6e6d9ebf92bbc6a9b1a8。

2026-12-05 G6 [DEV-03 新版冻结偏好报告](../../verification/20261205_g6_dev03_qualified_report_v2/README.md)。DEV-03 工程 PASS：必要制动保留原始偏差 0.236623，偏好点估计为空；低速窗计 37/45，未补零。20 项定向回归，15 槽 30 窗及四个配对差与封存结果一致。新开发报告使用 scripts/report_g6_frozen_preference.py，旧原始报告不改写。DEV-01/02 不变，下一项 DEV-04 核对实质效应、安全界限及多重比较依据；G7 不启动。证据 SHA-256：67148e2c35bb55a4ded53beeae37584d415e05b95bdddfb7555788afbaa843d6。

2026-12-05 G6 [DEV-04 实质效应与安全界限复核](../../verification/20261205_g6_dev04_criteria_v1/README.md)。15 槽 13,500 帧的全程事件均为 [0,0]；另保留旧版 3 个硬违规帧及全部不完整单位。单个新版配对偏好差 −0.000845，不证明超过候选改善 0.035。四臂八上界口径不变，零额外风险政策待决定；DEV-04 继续 HOLD，DEV-01 至 03 不变，G7 不启动。证据 SHA-256：d1df9850eae1f0196457b2d7c7ec10344788ffae9b2338d27f232613f3fbe94d。

2026-12-05 G6 [DEV-04 判定规则锁定](../../verification/20261205_g6_dev04_policy_lock_v1/README.md)。负责人采纳零额外风险政策并接受“未证实”；冻结受控仿真 DEV-04 的效应锚点、四对照八上界及拒判规则，仅该项工程 PASS。38 项测试和 7 个子测试通过。未设正式 N，未触及正式结果，未调用模型。DEV-05/06/07 仍 HOLD，G7 未启动；下一步为 DEV-05 零调用的规模、精度及停止规则核算。证据 SHA-256：a1b65bac618eaffacc118a063e3a53165f27758227332ba653b76fc9ee12420b。

2026-12-05 G6 [DEV-05 规模、精度与停批核算](../../verification/20261205_g6_dev05_feasibility_v1/README.md)。同 R4 方法五臂开发四项各 0/2 完整，独立列示的两臂开发仅固定画像 1/2 完整；四项方差均不可估。历史一次中断的识别宽度即使分摊至 256 对仍贡献 0.4751。已记录逐臂与整批上限、停止和失败分母；正式 N 为空，DEV-05 保持 HOLD。37 项及 11 个子测试通过。下一步只准备不可派发的五臂开发试点设计，不抽样、不调用模型、不启动 G7。证据 SHA-256：43c98b4d337ab7f4de70d366141d7948e0c52460b73c1154927561cbb2bba687。

2026-12-05 G6 [DEV-05 五臂开发试点设计](../../verification/20261205_g6_dev05_pilot_design_v1/README.md)。两目标十个串行位置、八次预定配对机会；全部首停位置已核算，末槽中断仍无跨目标 SD。原生计划校验器拒绝该方案。55 项测试和 4 个子测试通过；抽样、模型请求、授权支出均为零，DEV-05 仍 HOLD，G7 未启动。下一步由负责人选择暂停或单独同意仅离线抽样准备，绝不含派发。证据 SHA-256：2a6f72aee86bac5ef1ba094e59f72cdde2b8bf106a3402eb32b2833dbb659564。

2026-12-06 G6 [DEV-05 两目标离线首抽](../../verification/20261206_g6_dev05_first_draw_v1/README.md)。按负责人仅离线准备的批准刷新 7 份计划、114 份运行配置及关联输入。先承诺后取索引 1/2，零重抽；2 目标、6 情境内部及与开发历史、预留指纹均无重复。后续累计开发排除入口为 [57 目标／163 情境](../20261206_g6_dev05_first_draw_v1/exposure-after.json)。43 项测试及 4 个子测试通过。未启动任何槽或模型调用，DEV-05 仍 HOLD，G7 未启动。下一步只对同一批输入作十槽资源与停批就绪审查。证据 SHA-256：af04d028ac1a32d5caca5d54ebada298cb8339e4e770a0cb1d13c753f86db6ad。

2026-12-06 G6 [DEV-05 十槽就绪审查](../../verification/20261206_g6_dev05_ten_slot_readiness_v1/README.md)。两个已封存目标与五臂输入匹配；原生监督器在十个注入失败位置均能停批，但虚拟时钟实测第 9,004 秒仍启动第二目标，第 18,002 秒仍报告整批成功。58 项离线测试通过，含两个缺陷复现；研究槽、模型调用、新配对均为零。DEV-05 保持 HOLD，G7 未启动。下一步只离线修复逐目标与整批截止时间，覆盖检查、对账及终态。证据 SHA-256：48a82a464d459396745e5f8ffd3923b6661ae98c6553e4baac5f1935c801869c。

2026-12-06 G6 [DEV-05 原生截止时间修复](../../verification/20261206_g6_dev05_deadlines_v1/README.md)。离线复现中第一目标 9,004 秒阻止第六槽；末槽 18,002 秒保留账本并返回失败。84 项测试及 7 个子测试通过。DEV-01/02/03 仅按原有公平性、曝光与评分范围复核，旧清单不能复用。无新配对、模型调用或正式样本量；DEV-05 仍 HOLD。下一步仅审查已封存两目标的 R4 五臂与冻结评分绑定，不派发。证据 SHA-256：90e2fbbb83270060e7cbd0cd7911c9058a2e6e0e38d8cb850b868b4c79f39059。

2026-12-06 G6 [DEV-05 五臂、传输与评分绑定审查](../../verification/20261206_g6_dev05_arm_bindings_v1/README.md)。两目标十槽的模式与规则吻合，但原生方法与预发送传输双绑定为 0/10。旧双臂复算仅为阳性对照；移除偏好窗后技术仍通过而配对点为空。103 项离线测试及 3 个子测试通过。DEV-05 仍 HOLD，零新研究配对、零外部调用，G7 未启动。下一步仅实现禁网的显式单位与臂绑定，不开放派发。证据 SHA-256：455624c5b8b59595ff3b0adab14d76163f01d43e320a8dbe2e8ae615a3b77b0e。

2026-12-06 G6 [DEV-05 离线显式绑定实现](../../verification/20261206_g6_dev05_offline_resolver_v1/README.md)。10/10 个位置构造正确，20 个快慢角色替身，8 个合成配对契约验证；旧回执、普通传输回退、缺窗均拒绝。157 项测试及 3 个子测试通过。仅工程构造 PASS；无真实调用或新配对，DEV-05 仍 HOLD。下一步仅做禁网原生工厂参数兼容性验证。证据 SHA-256：67ecd859e3c6721c4d3483ad1c41f70980170ceea3fe0d201b766455ddaa8b9a。

2026-12-06 G6 [DEV-05 原生工厂兼容性](../../verification/20261206_g6_dev05_native_factory_v1/README.md)。在已披露夹具下，10 个绑定的 20 个快慢角色构造参数吻合。未修改的旧嵌入配置、普通 R4 回退均拒绝。五份旧轨迹缺窗后全部拒给点值。49 项测试及 3 个子测试通过。新开发运行与模型调用均为零，DEV-05 仍 HOLD。下一步仅整合两单位原生准入缺口、资源上限和停批条件供决策。证据 SHA-256：7242dca1d6814950e4b13c52a2af44453801ebcc6b920db140b40a8c682df7df。

2026-12-06 G6 [DEV-05 两目标试点决策](../../verification/20261206_g6_dev05_pilot_decision_v1/README.md)。暂不派发：原生方法及传输双绑定仍为 0/10；十槽最多 6,000 次尝试、2,000 万账本 token、5 小时。历史未折扣价的条件情景为 USD 185.53，非本批金额上限；授权 0 美元。保留首停与删失分母，零新实验及新配对。下一步仅做原生入口的只读准入差异检查，不接通派发。证据 SHA-256：bb579e42774fd360b5cf026dbd9fc20331ce7aa4a3f23f9644c0732c18a05f9a。

2026-12-06 G6 [DEV-05 原生准入逐槽差异](../../verification/20261206_g6_dev05_native_admission_diff_v1/README.md)。只读检查 10/10 个位置：模式、规则与三个单槽资源数值匹配，0/10 可准入。通用路径不提供规定的运行器、双角色传输、专项技术验收与美元检查；两个 Full 也缺专用写入器。45 项定向测试通过。仅配置归一化实际运行，分支为源码投影，未创建客户端或研究运行。DEV-05 仍 HOLD；下一步修版本化原生选择逻辑，保持派发关闭并复核受影响证据。证据 SHA-256：7edbd701dcaad1c5a0cf8f57da11ed356c232c055a947979530cdee206e1807e。

2026-12-06 G6 [DEV-05 原生方法路由 v2](../../verification/20261206_g6_dev05_native_routing_v2/README.md)。配置、运行器与双角色传输共用显式绑定，10/10 匹配、0/10 允许派发。拦截构造中两个 Full 调用专用安装器、八个对照均未调用。旧七份配置一致，1,438 个原始成员和 30 个冻结评分窗复核一致，DEV-01/02/03 仅原工程范围复核。62 项及 3 个子测试通过；1 项需访问正式池的历史测试被守卫拒绝，未纳入通过数。无新研究配对或付费调用。DEV-05 仍 HOLD；下一步只验证本批费用预留门禁。证据 SHA-256：de18b04774d98f2fa7a2d338e1c1a0ed66ffd0200467bb5466a1794951ec8949。

2026-12-06 G6 [DEV-05 合成费用预留验证](../../verification/20261206_g6_dev05_spend_fixture_v1/README.md)。共享 SQLite 账本在槽、目标、整批三层阻止并发超额；原生记录未知或未同步时不释放预留，实耗超额如实入账并停批。75 项定向测试通过，六场景独立重建 20 次一致。未接入生产发送路径，真实预算为空，授权 0 美元；无模型调用或新配对，DEV-05 仍 HOLD。下一步仅验证原生技术回执与独立冻结评分交接。证据 SHA-256：e519d0935c566fcf16781d1555f90edc52d45711af017fa997780a4d178df8da。

2026-12-06 G6 [DEV-05 技术回执与独立冻结评分交接](../../verification/20261206_g6_dev05_evaluator_handoff_v1/README.md)：原始账本及轨迹复核后，历史 Full 对固定画像仅 1/2 可给出配对点值。另 1 组中断保留 241/300 冻结帧、缺失点值和识别区间。现行定向测试 99 项通过；旧版指纹拒绝的 17 项未计入。新设计四组对照仍各 0/2。DEV-05 仍 HOLD；在仅离线范围内停止，不启动试点或 G7。证据 SHA-256：f5d4319a63337d724e87d7d4bf963004ba194bfd341e27c2837615b57fc88dd3。

2026-12-06 G6 [DEV-05 原生发送前金额保护](../../verification/20261206_g6_dev05_native_spend_path_v1/README.md)。快慢角色在 SDK 前共享金额预留，三层额度不足不发送，用量未知保留预留并停批。合成金额及本地 SDK 替身回归 127 项通过；三层并发额外各重复 6 次。原有 DEV-01 指纹告警已按旧五臂工程范围复核，1,438 个历史成员未变。两个前瞻单位仍未运行，本批无实际费率、金额或调用授权。DEV-05 HOLD，G7 未启动。证据 SHA-256：1a1941238592b5e533c333cc17405e3be804b8c36da1ddff70c8e1c8e4c7b423。

2026-12-06 G6 [DEV-05 十槽预算草案](../../verification/20261206_g6_dev05_funding_proposal_v1/README.md)。较高公开价下，覆盖原资源情景的分级候选额为 USD 18.56/92.77/185.53，较低止损选项为 10/50/100；均未选择或授权。历史五臂用量翻倍仅供参照，约 USD 29.09、4 小时 14 分，机器按 5 小时时限安排。记录政策摘要与运行身份互相引用的启动缺口。原生读取器拒收本草案；零调用、零新配对，DEV-05 仍 HOLD。证据 SHA-256：dc07bbcd206bae46c0029f7546ad21e53769b54c2eea1c57cb091783a16a6af3。

2026-12-06 G6 [DEV-05 脱离研究配置的签名槽位回执](../../verification/20261206_g6_dev05_detached_binding_v1/README.md)。先固定批次政策，再为实际生成的本地合成运行身份验签；第二槽身份可在第一槽完成后生成，两者不改政策。失签、错配、过期和账本重建反例拒绝发送。156 项定向测试通过，旧五臂 1,438 个成员原样保留。未选预算、未打开两前瞻单位、未调用外部模型；DEV-05 仍 HOLD，G7 未启动。证据 SHA-256：9cc33270daad563ed195acedffc1444e7fbe3e2d16aa67062eeee218d8fd0311。

2026-12-06 G6 [DEV-05 预算偏好 A](../../verification/20261206_g6_dev05_funding_preference_v1/preference.json)：单槽 / 单位 / 全批偏好上限为 USD 18.56 / 92.77 / 185.53。上海时间连续 5 小时时段待定，未预约；调用及支出授权均为零，DEV-05 仍 HOLD。记录 SHA-256：6c7c7ae28d1832aa6cc1d3183b7519d819070d886323b741f9d0060cb816e53d。

2026-12-06 G6 [DEV-05 启动检查](../../verification/20261206_g6_dev05_start_window_v1/window-review.json)：上海时间 17:29 至 22:29 可用，不顺延。按冻结顺序检查两个单位的五种方法，原生入口全部拒绝；0/10 启动、零模型调用。预算选项 A 已记录，账户条款可凭控制台或客服核实，无须本地费率文件。真实签发及该批次放行仍缺，DEV-05 HOLD。

2026-12-06 G6 [DEV-05 账户挂牌价与十槽估算](../../verification/20261206_g6_dev05_account_display_v1/display-review.json)：按登录态官方资源 gpt-5.2 卡片，输入/输出/缓存读取为每百万 token USD 1.6625/13.3/0.1663。无缓存优惠、无附加费假设下，历史用量翻倍约 USD 27.64，高用量情景按分向上取整为 USD 176.26；截图余额不覆盖 A 的全批上限。未变更运行费率、预算或协议，未启动试点，DEV-05 HOLD。

2026-12-06 G6 [DEV-05 独立建账与外部签名交接](../../verification/20261206_g6_dev05_owner_setup_v1/README.md)：新增项目侧准备工具，单次创建账本、绑定完整槽位配置、导出待签字节并验签导入。十槽离线集成用例共 10 个不同身份、20 条模拟结算；188 项定向测试通过。真实派发仍关闭，未创建本批生产账本、未用真实密钥、无付费调用或新研究配对。下一步是原生启动与双进程交接，不重选 A 或沿用已过期窗口。DEV-05 HOLD。

2026-12-06 G6 [DEV-05 启动器双进程交接](../../verification/20261206_g6_dev05_launcher_handoff_v1/README.md)：新增只验不发子命令，共用原生身份生成器，在快端构造函数与实际 spawn 慢 worker 独立核验签名。十槽交接通过，首错停批与卡死回收按预期；203 项定向测试通过，历史五臂研究定义不变。未调用模型，未获得可执行批次放行；DEV-01 仅保留旧工程范围，DEV-05 HOLD。

2026-12-06 G6 [DEV-05 SDK 离线验收](../../verification/20261206_g6_dev05_sdk_release_v1/README.md)：原生快端一次请求、同一常驻慢进程两次规划均命中本地替身；220 项定向回归和 7 项开发隔离检查通过。五臂研究定义、累计排除集合不变；本轮付费调用与新增研究配对均为 0。下一步是批次监督进程端到端离线交接，DEV-05 HOLD，G7 未开启。

2026-12-06 G6 [DEV-05 原生批次监督进程离线验收](../../verification/20261206_g6_dev05_sdk_supervisor_v1/README.md)：十个工程槽顺序完成，成功批共 30 次本地 SDK 响应；坏签名、结算不一致和 watchdog 三种第二槽故障均保留第一槽、停止后八槽、拒绝重启。DEV-01/02/03 原工程范围复核，DEV-05 HOLD；未增加研究样本、未计费。下一步是把同一运行身份交给实际实验 runner，用公开合成目标完成帧循环与冻结评分，不重复测批次调度。

2026-12-06 G6 [DEV-05 原生 full 臂 900 帧离线验收](../../verification/20261206_g6_dev05_full_path_v1/README.md)：同一运行身份覆盖适配 600 帧、冻结 300 帧及独立重算；8 条模拟反馈对应 1 次长期提交，冻结期 4 条评价反馈未写入。228 项定向回归、20 项评分回归通过。研究槽 0/10、零付费调用，DEV-05 HOLD；下一步审查五臂匹配试点入口及独立评价输入，不重复单臂夹具。

2026-12-06 G6 [DEV-05 五臂匹配入口审查](../../verification/20261206_g6_dev05_matched_entry_v1/README.md)：两单位十份公开配置的情境、反馈机会、资源与冻结评价合同一致。普通研究入口 10/10 拒绝；旧工程目标不等于任一冻结目标，真实运行绑定未证实，研究配对仍为 0。39 项只读测试通过，零付费、零新运行。下一步是评价侧绑定回执接入统一五臂入口，不再重复单臂探针；DEV-05 HOLD。

2026-12-06 G6 [五臂评价目标交接](../../verification/20261206_g6_dev05_evaluator_owner_v1/README.md)：两个不同公开目标、十个独立运行的评价回执均成功消费，组内同分、组间异分。123 项定向测试及 3 个子测试通过；两个依赖保留池的历史测试未在本轮验证。无研究槽或付费调用。下一步仅在离线批次中把同一评价器和评分库交接至冻结评分导出；DEV-05 HOLD。

2026-12-06 G6 [离线评价器交接至冻结导出](../../verification/20261206_g6_dev05_bound_export_v1/README.md)：首个公开 full 臂同一运行、同一评价器和评分库完成 600+300 帧；58 条冻结在线评分逐条重算相符，两报告窗口均可观测。错运行回执在第五槽建账前失败，后五槽未启动。146 个不同定向测试有通过记录。其余九个成功槽仅为传输检查。DEV-05 HOLD，研究槽 0/10，未计费；下一步在同一公开单位补齐四个原生对照臂的冻结导出，不读研究目标。

2026-12-06 G6 [首个公开单位五臂冻结评分](../../verification/20261206_g6_dev05_five_arm_export_v1/README.md)：五臂各 600+300 帧，窗口 10/10 可观测，冻结在线评分 290/290 复算相符；实际处理与错签名批次保留分母经核对。121 个定向测试通过。一个确定性夹具、研究槽 0/10、无付费；DEV-01 仍为工程 PASS，DEV-05 HOLD。下一步只读核对同八次反馈在 full 和更新型对照中的处理差异，不据此调阈值或开启 G7。

2026-12-06 G6 [五臂八次反馈的处理审计](../../verification/20261206_g6_dev05_feedback_opportunities_v1/README.md)：40 条已封存记录对齐。完整方法的 5 条跨两个情境合并写入一次，2 条期末待处理，1 条因归因窗口不可行被暂缓。冻结损失比透明更新高 0.08195，其中时距贡献 0.07252；不作因果或安全收益解释。11 项定向检查通过。无新模型调用、研究槽或合格配对。DEV-05 HOLD；下一步只复核前瞻开发试点的准入与阻断项，不调参、不启动。

2026-12-06 G6 [两单位十槽开发试点准入复核](../../verification/20261206_g6_dev05_prospective_admission_v1/README.md)：HOLD_NO_DISPATCH。十个普通入口全部拒绝，十份公开评价签名都不属于研究目标。本批无已验证的生产放行及资金覆盖，复核时原窗口剩 5,517/18,000 秒。四项新对照各 0/2，保留首抽、零额外风险门槛和首停规则。39 项定向测试通过，无研究槽、付费或 G7。下一项实现只验证不派发的研究评价交接；不重复公开样例或要求重新提交展示价格。

2026-12-06 G6 [研究评价器只验证交接](../../verification/20261206_g6_dev05_research_evaluator_v1/README.md)：替代目标在独立评价进程中打开，十槽均由原生运行所有者独占消费回执。30 个未发送的快层控制、慢层偏好和规划请求样例未暴露目标坐标。26 项新检查及 89 项相邻回归通过。普通研究入口 10/10 仍拒绝，无研究样本或付费；DEV-05 HOLD。下一步在受监督的原生帧循环中以独立评价进程交付允许的 P1 反馈和冻结评分，不将目标带入学习器。

2026-12-06 G6 [原生帧循环接入独立评价进程](../../verification/20261206_g6_dev05_isolated_loop_v1/README.md)：一个公开替代目标、完整方法 600+300 帧。学习端收到 8 条适配反馈；冻结期 4 条均未交付，两个评分窗口独立复算一致。三种首停故障均保留前三帧及九个未启动槽，56 项不同定向测试通过。仅工程验证，研究槽 0/10，付费请求 0，DEV-05 HOLD。下一步在同一替代目标复用完整方法轨迹，核对四个原生对照臂，不开启 G7。

2026-12-06 G6 [隔离评价路径五臂同口径比较](../../verification/20261206_g6_dev05_isolated_controls_v1/README.md)：四个对照新增 3,600 帧，复用已封存 full 的 900 帧。各臂 8 次适配机会、4 次冻结扣留；60 条 P1 信号和 10 个冻结窗口独立复算一致。固定/历史/透明/模式/full 持久写入 0/8/8/8/1 次。full 在此替代目标上好于固定画像、未优于三个更新型对照。28 项不同定向测试通过，无科研推断、无新增研究槽或付费，DEV-05 HOLD。下一步一次性核对真实开发试点的剩余准入条件，不重跑同类夹具。

2026-12-06 G6 [真实开发试点准入决定](../../verification/20261206_g6_dev05_pilot_gate_v1/README.md)：不启动。十槽均在读取配置前被拒；评价只验不发清单与 SDK 执行清单的精确字段不兼容。工程侧下一项是共同运行身份校验，不放开旧入口，不重跑五臂。历史选择 A 和启动意愿保留；新研究槽、请求及合格配对均为零。DEV-05 HOLD，G7 未启动。

2026-12-06 G6 [不派发的共同运行身份校验](../../verification/20261206_g6_dev05_shared_identity_v1/README.md)：同一 SDK 清单摘要，十个原生测试运行，独立评价进程与持锁监督端分别核对。SDK 批次签名、槽位登记、评价证明用途隔离；快慢两角色均拒绝将匹配回执用于派发。76 项定向测试通过。零研究槽、帧、客户端及付费，DEV-05 HOLD。下一步把校验器接入监督器准备步骤，仍不放开普通入口。

2026-12-06 G6 [首槽监督器准备验收](../../verification/20261206_g6_dev05_identity_supervisor_v1/README.md)：匹配仅生成不可派发回执，签名有效但运行 ID 不匹配则首槽停批，其余九槽保留未启动状态。54 项定向测试通过；未读取研究目标、运行研究帧或发起付费调用。DEV-05 仍 HOLD。下一项在同一持锁运行上联调隔离评价和快慢角色权限，仅用公开替代目标及不发送请求的测试端。

2026-12-06 G6 [首槽评价与快慢角色联调](../../verification/20261206_g6_dev05_disconnected_ports_v1/README.md)：同一持锁运行，独立评价进程仅打开公开替代 P1；快层准备反应样例，慢层准备偏好和规划样例，三份均未发送。七种错误许可在打开前被拒，两种中途故障均首停。70 项定向测试通过；无研究槽、费用或新增配对，DEV-05 HOLD。下一项复用原生费用预留与首错对账验证未知结果不重发，再判定开发试点能否启动。

2026-12-06 G6 [首错费用对账与开发试点 NO-GO](../../verification/20261206_g6_dev05_supervised_spend_v1/README.md)：首槽快层已预留 9,010 tokens、11,058 模拟 nano-USD，本地接收一次后丢失响应，实际费用保留 null，余九槽未启动，重启被拒。40 项不同定向测试最终通过，首次环境失败有记录。真实入口十槽仍拒，旧五小时窗口已结束，未核实生产放行和资金覆盖；未启动试点或 G7，DEV-05 HOLD。下一项是接通默认关闭的研究执行入口，不再新增独立探针。

2026-12-06 22:52 +08:00 | G6 DEV-05 HOLD | 原生 execute_slot 新增有签名、默认关闭的离线首槽交接。固定画像完成 900 帧、快层 180/慢层 90 次本地请求、独立复算两窗；另测错签和丢回复，保留一笔未决 16,289 模拟 nano-USD。两组回归 123+27 项，归档三种轨迹的实际产物并复算；DEV-01/02/03 依据比较组、排除表、历史评分分别返验。研究槽/外部请求/新增配对均 0，G7 未启动；需先验同入口 full 臂，生产放行、到资覆盖、连续五小时不得推定。[命令与证据](../../verification/20261206_g6_dev05_research_entry_v1/commands.md)。

2026-12-07 G6 [完整臂反馈到动作的离线验收](../../verification/20261207_g6_dev05_full_entry_v1/README.md)：同一入口下 fixed/full 各 900 帧。full 用五条受控反馈把期望跟车时距从 2.0 调为 2.1 秒，第 320 帧开始使用；冻结后 266/300 帧在相同状态和模型偏置下改变最终控制量，未写入学习库。三项中间传输检查不是三个对照实验。136 项不同定向测试通过；DEV-01/02/03 已复核，DEV-05 HOLD，新增研究配对 0。下一步在相同入口验证余下三个对照；未启动真实试点或 G7。

2026-12-07 G6 [首单位五种方法的同入口离线验收](../../verification/20261207_g6_dev05_five_isolated_v1/README.md)：5×900 帧、60 个反馈机会、10 个冻结窗口均可复算。完整历史 180 次可核实提示；两透明臂各 8 次本地审批；模式选择 144 次改变提案。full 损失 0.2011，优于固定画像 0.2088，未优于其他三种对照，不作科学推断。88 项不同定向测试通过，历史评分不变。DEV-01 工程返验 PASS；DEV-05 HOLD，无付费请求、真实开发槽或新增配对。下一步复审真实试点准入，不重复该公开夹具或启动 G7。

2026-12-08 G6 [真实开发试点准入复审](../../verification/20261208_g6_dev05_pilot_admission_review_v1/README.md)：NO-GO，不派发。普通入口 10/10 在读取配置前拒绝；当前监督分支只准公开替代目标与本地模型。预算 A 保留，但所核记录未见本批生产放行及到资覆盖，原五小时窗口已结束。先处理生产监督交接，再同时核验本批放行、资金和新窗口。不重复公开矩阵，不重抽，真实研究槽及外部请求 0；DEV-05 HOLD，G7 未启动。

2026-12-08 G6 [生产交接的派发前验证](../../verification/20261208_g6_dev05_prod_handoff_v1/README.md)：原生持锁槽生成待签请求；独立评价进程与快慢角色绑定同一放行、运行和登记。仅测试公钥，正例不可派发，十三种反例被拒。199 项测试及 3 项子测试通过；旧五臂归档、排除表和冻结评分返验一致。未开研究目标、未付费、无新增配对。DEV-05 HOLD，G7 未启动。下一步接入外部监督器的一次性建槽和签名往返，再核对本批放行、到资和新五小时窗口。

2026-12-08 G6 [首槽监督器与停止验收](../../verification/20261208_g6_dev05_first_supervisor_v1/README.md)：从空目录一次性建槽，独立评价签名往返，父进程复核快慢回执。仅测试身份；1 次正向也不算实验完成，6 种故障首停，7 次均保留其余九槽未启动。另 5 项批前拒绝；78 项定向测试通过。此机未安装生产公钥，公开登记未见本批放行、到资覆盖及新五小时窗口，不派发。DEV-05 HOLD，无新增配对，G7 未启动。

2026-12-08 G6 [签发方交接：未签名十槽清单](../20261208_g6_dev05_issuer_handoff_v1/README.md)：冻结公开槽与当前代码复算一致（`8d019c46`）；预算选择 A 保留。仅标准公钥位置、公开资金标记、已登记时段只读复核，未证实本批放行、到资和新窗口。不产生执行许可，不开新研究槽，不重复夹具；DEV-05 HOLD。

2026-12-08 G6 [负责人本机签发身份配置](../20261208_g6_dev05_owner_bootstrap_v1/README.md)：本人确认担任签发方，目前未配置。新增交互式部署公钥引导及只读验签检查，6 项临时目录测试通过；未执行真实密钥创建或系统安装，未签 grant、未付费、未开窗。DEV-05 HOLD，G7 未启动。

2026-12-09 G6 [部署公钥已安装并匹配](../../verification/20261209_g6_dev05_deployment_anchor_v1/README.md)：本机原生验证器与负责人完整指纹一致（0b306b33…6693e8），32 字节、root 持有、0444。仅公钥身份核对，无私钥访问、签名或费用。下一项核对登记和评价两份独立公钥；DEV-05 HOLD，G7 未启动。

2026-12-09 G6 [三角色公钥核对](../../verification/20261209_g6_dev05_role_keys_v1/receipt.json)：三份原始公钥均 32 字节，与各自完整指纹一致，字节两两不同。只核对公钥，不推断私钥持有或系统隔离；未签发本批授权、未开窗、未付费。下一项为本批资金覆盖核对。DEV-05 HOLD，G7 未启动。

2026-12-09 G6 [本批余额覆盖核对](../../verification/20261209_g6_dev05_balance_coverage_v1/receipt.json)：负责人确认资金覆盖，截图可用 USD 188.8955，方案 A 整批上限 USD 185.53，余量 USD 3.3655。仅截图时点，未计体验券，原图未归档；不代表资金冻结或运行授权。下一项为登记新的连续五小时时段及新批次计划位置，再准备签发材料。DEV-05 HOLD，未启动研究槽或 G7。

2026-12-09 G6 [即时开窗与本批签发材料](../20261209_g6_dev05_window_002938_v1/README.md)：上海时间 00:29:38 至 05:29:38，不滚动。新目录固定十槽清单 8d019c46，费用账本待签 grant 0e309816；当时未签、未建账、无研究槽和模型请求。普通入口在读取配置前拒绝，不用测试路径替代。DEV-05 HOLD，G7 未启动。

2026-12-09T00:39:52+08:00 | G6 DEV-05 HOLD | 已验建账签名与本机账本，费用及登记记录均为 0。运行本批真实首槽命令退出 1：原生入口仅限离线，读取配置前拒绝。未开研究槽、未付费，窗口不变，不反复要求用户签名或重试。[实际命令、错误与身份](../../verification/20261209_g6_dev05_live_start_0037/attempt.json)。

2026-12-09 G6 DEV-05：[新版原生槽位验证](../../verification/20261209_g6_dev05_live_slot_v2/review.json)。在临时目标和模拟 HTTP 上，fixed_profile 完成 900 帧、300 次冻结检查，270 次替身聊天逐笔对账；篡改一笔即拒收。97 项定向测试及 3 项历史复核通过。首槽工程验证不能视为两个独立单位的开发结果。旧准备账本及窗口不续用，无真实目标读取、云端请求或费用。下一项为批次监督器对接及多槽首错停止验证，DEV-05 保持 HOLD，G7 未启动。

2026-12-10 G6 DEV-05 [串行批次监督器与负责人签名交接](../../verification/20261210_g6_dev05_serial_v1/review.json)：最终代码 19 项定向回归和 6 项时钟测试通过。合成双单位各五臂，依序完成 9,000 帧、3,000 次冻结检查，2,731 次模拟聊天和 1,860 次嵌入替身请求。故障批另计，第二槽丢响应后保留 1 笔未决和 14,745 个预留 token，余 8 槽未启动。无真实调用、费用或新增研究配对。旧批不续用，DEV-05 HOLD，G7 未启动。

2026-12-10 G6 DEV-05 [负责人命令与主机预检](../../verification/20261210_g6_dev05_operator_v1/review.json)：新增 check、issue、start，清单 fb4efeb1。主项目配置通过 --env-file 按需加载，三公钥及五项主机检查通过。临时签名端到端正常批 10/10 槽完成，另批第二槽丢响应即停、拒绝重跑。保留测试终端模拟问题；两项集成通过，修正取消回显后其余 32 项通过。仅元数据和无凭据 HEAD 探测，未访问真实签名私钥、未签发、无模型推理或费用。下一项为负责人在新五小时窗口本机签发并按执行摘要单次启动，见[操作说明](../../verification/20261210_g6_dev05_operator_v1/README.md)。DEV-05 HOLD，G7 未启动。

2026-12-11 G6 DEV-05：真实批次 fb4efeb1 首槽完成 865/900 帧后 TLS 握手超时。1 笔云端未决、0 个完整槽位、余 9 槽未启动，不恢复。继首轮 16 次握手复核后，[首字节与 TCP 重传观测](../../verification/20261211_g6_dev05_tls_observability_v1/review.json)另做 12 次独立握手，12/12 成功，无一超过 5 秒，均未观察到握手期间本端发送重传。7 项离线检查通过；两轮诊断都没有 HTTP 或模型请求。无法追溯原连接迟延责任方；[支持工单草稿](../../verification/20261211_g6_dev05_tls_observability_v1/provider-inquiry.md)未发送。冻结配置与账本未改，DEV-05 HOLD，G7 未启动。

2026-12-11 G6 DEV-05 [单命令入口](../../verification/20261211_g6_one_command_v1/review.json)：移除签发确认文字，run 自动绑定清单、建账、签名并启动。新版清单 8903e46d 不沿用旧版放行。36+4 项离线回归通过；对当前已使用的研究单位执行真实入口，在联网和签名前被拒，零新增模型调用。DEV-05 HOLD；未重跑历史批次或启动 G7。

2026-12-12 G6 DEV-05 [同一命令自动选择九个未启动槽](../../verification/20261212_g6_dev05_tail9_v1/review.json)：补充批另签、另记账，不续跑原首槽。模拟完整执行 9/9 槽、8100 帧和 2700 次冻结检查；丢响应试验保留未决且不重发。原十槽路径回归通过，DEV-01 历史五臂及旧 SDK 路径返验后更新一项代码身份，原研究结果不变。本机只读预检选择第 2–10 槽，真实签发、付费请求及新增研究配对均为零。

2026-12-12 G6 DEV-05 [只运行首槽的事后诊断](../../verification/20261212_g6_dev05_posthoc_first_v1/README.md)：负责人显式运行 `./scripts/run_g6.sh --first-slot` 时才从零启动同目标固定画像，独立目录、账本、签名用途；保留原 865 帧、未决请求及九槽真实终态，不补入原设计。8 项首槽模拟测试通过，含完整 900/300、丢响应和重复调用；旧五臂、评分及 SDK 返验，G6 依赖通过。研发期间未启动真实实验；DEV-05 HOLD。

2026-12-12 G6 DEV-05 [自由行驶与稳定跟车配对诊断](../../verification/20261212_g6_dev05_speed_regime_pair_v1/README.md)：在原生控制器上按事前协议完成 12 条合成轨迹、3,600 帧。期望速度 +0.5 m/s 在自由行驶中使实际速度提高 0.5 m/s，在 16/18 m/s 跟车时使车速近乎不变、时距分别缩短 0.0625/0.0556 s；更改期望时距的独立对照符合预测。已从逐帧记录复算并逐字节复现。无新增独立研究单位、无云端调用；未检验慢层学习效果，DEV-05 HOLD，G7 未启动。

2026-12-12 G6 DEV-05 [慢层归因与暂缓对照](../../verification/20261212_g6_dev05_attribution_pair_v1/README.md)：20 组合成配对，相同证据比较原生许可即提交与局部双敏感时暂缓。跟车组少 5 次目标维度/方向不符，亦少 3 次正确更新；明确反馈保留，冻结平均损失由 0.16203 升至 0.18677。独立物理分项复算与逐字节重跑通过。事前判据 DO_NOT_ADOPT。未运行 LLM、未改生产慢层或既有研究结果。DEV-05 HOLD，G7 未启动。

2026-12-12 G6 DEV-05 [两个既有 Full 槽的真实反馈链](../../verification/20261212_g6_dev05_full_feedback_audit_v1/README.md)：只读对齐 16 条模拟反馈、15 个真实偏好任务及写入记录。13 个规则无许可，均因缺少不同场景；2 个获准、2 个提交。两槽均在第 320 帧首次执行新版画像，此后 280 个适配帧只有一个场景组。两个目标冻结窗口沿用原评分；独立分组、逐帧及摘要复核通过。未读取隐藏目标、无新增调用、无生产变更。DEV-05 HOLD，G7 未启动。

2026-12-12 G6 DEV-05 [等预算场景排程对照](../../verification/20261212_g6_dev05_schedule_pair_v1/README.md)：4 个公开合成目标、双起始顺序，8 组配对均完成；复用 R4 窗口资格判定和 G6 冻结评分。在 4/8 组（两种目标）中交错排程使第二次获准更新实际执行，另 4 组均无写入。平均冻结损失差 −0.01931，稳定跟车平均差 −0.00016，含变差的个例。两对不同目标各自在四种排程上产生逐条相同的 P1 反馈，不能宣称已识别不同驾驶风格。独立逐帧复算与重跑通过，无云端调用及生产变更。DEV-05 HOLD，G7 未启动。

2026-12-12 G6 DEV-05 [单次明确时距询问](../../verification/20261212_g6_dev05_single_query_v1/README.md)：16 个等预算离线运行；8 P1 对 7 P1 + 1 固定 P2。两对原先不可区分的目标均出现不同回答和不同冻结行为，但整体损失差 +0.00003640；仅一对在冻结轨迹互换评分中有匹配优势。原基线逐帧一致，两种评分独立复算及逐字节重跑通过。不采纳为生产策略，无云端调用，DEV-05 HOLD。

2026-12-12 G6 DEV-05 [短时距目标四格冻结归因](../../verification/20261212_g6_dev05_frozen_factorial_v1/README.md)：先逐帧匹配两个原端点再运行两个中间设置，4 画像 × 2 工况共 2,400 帧。跨工况纯 P1 至混合画像损失 +0.006166；两条路径等权归因，速度设定 +0.006678、时距设定 −0.000512。时距效应依赖速度及工况，不能归咎于单次回答。逐帧独立复核及逐字节重跑通过，未重跑适配或模型，未增研究单位，DEV-05 HOLD。

2026-12-12 G6 [反馈、执行与个性化收益证据总结](../../verification/20261212_g6_dev05_evidence_synthesis_v1/README.md)：归并两个真实模型开发目标和分开记账的合成机制对照；21 项输入身份、运行/窗口配对、主要差值与事后首槽边界已核对。反馈到控制有事实证据；持续、实质且零额外风险的普遍收益仍未证实。结束本批已见个例诊断，不据此改策略、扩付费实验或启动 G7。DEV-05 HOLD，正式 N 未定；本轮无新样本、模型或仿真调用。
