# 开发分析核验

## Material Passport

- Origin Skill: academic-research-suite / phase-7-analyze-results-codex
- Origin Mode: validate
- Origin Date: 2026-11-25
- Verification Status: ANALYZED; numerical recomputation and raw consistency verified, scientific claims not confirmed
- Version Label: g6_development_decision_v1

本轮在G6内完成统计分析，不是项目G7/G8验收。输入5份manifest/8848成员逐项核验；222个当前源码摘要与v11执行身份一致；259候选池成员hash一致。主均值/SD/识别区间重算与封存v11一致；44窗口损失逐成分分解后重合；正态SD上界与最小精度N重新求解；二项界由逆分布复算，并核对零事件闭式及最低N前一整数反例。

49条Full反馈的原局部差值重算一致；25条held_uninformative全部是相同即时候选和最终加速度。原始outcome扫描24510帧与累计记录一致，3帧硬违例分类重现。生产代码、固定评价器、协议活动冻结、效应阈值、历史状态不变。633回归是v11已封存工程证据的引用，本轮没有重新运行或冒充新的633测试。

统计/方法谬误11/11项已检查；CAUTION保留，不把“检查过”写成“均无风险”。

| 项 | 结论 | 处置 |
| --- | --- | --- |
| Simpson反转 | CAUTION | 不同对照使用不同完成子集；逐单位差值全部保留，不对四行均值直接排名。 |
| 生态谬误 | CONTROLLED | 推断限于模拟目标/环境单位，不推断真人或相邻帧独立性。 |
| Berkson选择偏差 | CAUTION | 运行成功可能由上下文和服务状态共同影响；未证明缺失随机。 |
| 碰撞变量偏差 | CAUTION | 完成是处理后变量；完整配对只描述，主分母仍为七单位。 |
| 基率忽略 | CONTROLLED | 0碰撞、3硬违例与未观测部分分开；不以帧数作为独立事件试验数。 |
| 均值回归 | CONTROLLED | 七单位为事前清单，不挑最差目标补跑；不把适配前后变化作单独因果结论。 |
| 幸存者偏差 | CAUTION | 13非完成槽保留，识别界逐项计算，不填零或删除。 |
| 多处寻找显著 | CONTROLLED | 四主比较及八端点家族保留；成分与门控诊断为事后探索。 |
| 分析分叉路径 | DISCLOSED | v3只修正未冻结草案的一致性和陈旧身份；保留原版本与本轮全部计算，不改变.035门槛。 |
| 相关当因果 | CAUTION | 未用现有完整矩阵分解CoT/快慢/门控的独立因果效应。 |
| 反向因果 | CONTROLLED | 只核验原反馈对应的已记录决策及到达时间；没有未来目标反馈回流。 |

完整数值见analysis.json，来源与角色范围见analysis-provenance.md。
