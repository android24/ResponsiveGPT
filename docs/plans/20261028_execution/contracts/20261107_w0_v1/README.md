# W0 / G1 契约交付入口

日期：2026-11-07。合同版本responsivegpt_preference_contract_v1；方法设计版本responsivegpt_risk_conditioned_feedback_v1。仅设计/接口与内容复核，不表示业务实现或科学效果已完成。最终验收状态以criterion-review.json、当前registry与门禁输出为准。

本任务选择双车单车道纵向确定性仿真，三个维度为跟车余量、舒适jerk上限与进展目标速度。旧交通回放不进入新主结果，也不作为执行后果证据。开发实例和正式候选严格区分，正式holdout未生成/封存；模型调用上限当前为0。

| 原G1条目 | 主要交付 | 核验内容 |
|---|---|---|
| MET-01 | task-contract.md、state-feedback-contract.md、parameters.json | 四类语义、状态所有权、单位、边界、unknown |
| MET-02 | schemas.json、schema-cases.json、migration-contract.md | 反馈来源/ID/目标/时间/scope/version，禁止隐藏目标泄漏 |
| MET-03 | risk-and-constraint-contract.md、parameters.json | 制动模型公式、参数/单位/时钟、不可调低的共同约束、UPRI/DRF边界 |
| MET-04 | method-spec-frozen.md、design-decisions.md | 透明起点与候选R、伪代码、冲突/暂缓/有界更新、反例 |
| MET-05 | enabled-call-chain.json、prior-exposure-manifest.json | 已有/待实现模块、缺陷处置、六个开发实例、实际轨迹身份、旧资产曝光 |
| MET-06 | controller-mapping.md、evaluation-clock-and-missingness.md | 三维控制映射、实际step契约、独立行为损失/缺失和固定评价窗口 |
| MET-07 | near-neighbor-review.md、neighbor-differences.csv、references.json | 七个原始来源、直接近邻机制、假设与可推翻结果 |

补充交付：method-blueprint.md、method-spec.md索引、assumptions-and-risks.md、claim-evidence-map.md、phase5-handoff.md、identity-and-recovery-contract.md、engineering-validation-plan.json。

15个schema定义覆盖时钟、交通观测、状态、反馈、提案、快照、动作、风险、决策、实际执行后果、请求、指标、运行与选择身份，以及仅评价器可见的HiddenTarget。它们是版本化接口，不是已实现生产类型。30个schema示例与更多跨字段语义/解析算例由validate_contracts.py检查；最终101项通过记录见contract-checks-final.json及封存前重验结果。

设计审查中修正了仅换无作用seed的假独立轨迹、使平顺反馈永远不可辨识的阈值、停车积分/实际jerk语义和迟到方向反馈的版本归因。修改发生在首次冻结前，理由与范围见design-decisions.md；未运行模型或试验选择效果。

阶段边界：G1通过只允许进入W1/G2，F01—F17和六项架构控制仍OPEN；G2—G8未通过。formal_protocol_frozen保持false，正式指标/效应/安全margin/样本规模/模型预算待G6；现有源码仍是待修基线。后续方法/协议变更必须升版重验，本目录封存后只读。
