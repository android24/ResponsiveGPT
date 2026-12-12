# 证据来源与复核边界

[主报告](README.md)回答三个不同的问题：是否进入控制、是否产生不同轨迹、是否让给定目标获得更好且风险不增加的结果。前两项不能替代后一项。此次工作是对 G6 开发材料的二次汇总，不是项目 G7/G8 验收，不是新试验、系统综述或全 NAS 复审。

| 报告内容 | 直接来源与核对方式 | 分母与例外 |
|---|---|---|
| 槽位与模型用量 | [原首槽批](../../../runs/g6_dev05_fb4efeb1_01/batch-status.json)、[九槽批](../../../runs/g6_dev05_fb4efeb1_01_untouched_nine_v1/batch-status.json)、[事后固定画像](../../../runs/g6_dev05_fb4efeb1_01_posthoc_first_fixed_v1/batch-status.json)。核对父子终态摘要、槽 ID、技术终态、冻结帧，按方法加总已知云端 token。 | 原失败留在分母；十个完整槽用于描述，不能恢复原配对资格。 |
| Full 对照损失与反馈 | 从[公开两窗分项](../20261212_g6_dev05_window_diagnostic_v1/output/window-breakdown.csv)对 Full、固定、透明分别按目标等权重算；用[已验证回执](../20261212_g6_dev05_full_feedback_audit_v1/output/audit.json)核实 Full 的运行 ID、版本、窗口、任务数和去向。 | 目标 01 Full 为 `91eaba4ac4484b94bed7c56d8d6b7a60`，02 为 `86013a5c30424b72b6976cb20dccb5fd`。16 个反馈不是 16 个目标。 |
| 五臂排名、直接指令变化、安全、历史反例 | 引用[先前已签名复核的联合报告](../20261212_g6_dev05_joint_results_v1/README.md)及其中的[分析代码](../20261212_g6_dev05_joint_results_v1/analyze.py)；较早反例见[七目标决策记录](../20261125_g6_decision_v1/README.md)。本轮校验联合报告的文件身份，**不声称重新验证私有签名导出或全部历史安全帧**。 | 原版本、工况、缺失不同，不能拼成跨版本 CI。 |
| 控制映射与拒写候选 | [双工况结果](../20261212_g6_dev05_speed_regime_pair_v1/output/result.json)、[暂缓结果](../20261212_g6_dev05_attribution_pair_v1/output/summary.json)。核对控制器轨迹数和处置结论；汇总中的差是候选减当前规则。 | 确定性控制和模拟提案，不是 LLM 拒绝率。 |
| 排程与询问 | [排程](../20261212_g6_dev05_schedule_pair_v1/output/summary.json)、[询问](../20261212_g6_dev05_single_query_v1/output/summary.json)。两次均核对 4 个目标 × 2 个顺序的唯一配对及 R4 身份；重算平均差、二次写入和互换匹配数量。所引用的 runs 和 frames 文件核对 SHA。 | 两研究复用目标；2/4 个互换单元对应同一目标对的两个顺序，不是两类目标都匹配成功。 |
| 冻结四格负例 | [四格结果](../20261212_g6_dev05_frozen_factorial_v1/output/summary.json)。核对归因之和等于端点差，并与时距 1.6 s 目标两个顺序的询问差分别相符。 | 只是一个已见目标，只有四种参数组合，未发生新学习。 |
| 主张与门槛 | [C1–C5 设计](../../plans/20261028_execution/claim-evidence-plan.md)、[DEV-04 锁定规则](../../plans/20261205_g6_dev04_policy_v1/criteria.json)、[正式协议状态](../../plans/20261028_execution/protocol-freeze.json)。登记依赖检查与内容结论分开。 | 计划有判据不等于已通过判据；正式 N 未定。 |

本次没有请求外部模型、执行仿真或重放任何学习槽位。复算只读既有终态与公开审计产物；不会打开私有评价目录或目标池。历史运行时的模拟目标对学习方法隐藏，不表示公开夹具的开发者未见过这些设置。

仓库根目录实际使用的命令：

```sh
python3 -B scripts/check_route_acceptance.py
python3 -B scripts/check_route_acceptance.py --before G6
python3 -B docs/verification/20261212_g6_dev05_evidence_synthesis_v1/check.py --out docs/verification/20261212_g6_dev05_evidence_synthesis_v1/evidence.json
python3 -B docs/verification/20261212_g6_dev05_evidence_synthesis_v1/check.py
```

第三条仅用于首次生成，新文件排他创建；复核只需第四条。快照及其 21 个输入文件身份见 [evidence.json](evidence.json)，快照 SHA-256 `9ea099df190b45b78722ddf1d4e86487c228043128135be8d1a0684379bbc4e9`，复核脚本 SHA-256 `4fb7840f14f4eaefc216f25d15c70a20483954baac4faa0f016bc1bd66e675b0`。本次未更新 registry、历史证据或科学状态。
