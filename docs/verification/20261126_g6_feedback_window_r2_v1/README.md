# G6 R2 方法候选与离线验收契约证据

日期：2026-11-26（Asia/Shanghai）

本包封存窗口级反馈可影响性 v2 候选规范。它只证明规范文档和项目身份/门禁完整；没有实现、仿真、测试或科学效果证据。

## R2 决定

- active v1 方法保持不变，candidate_adopted=false。
- v2 候选对合法 persistent 行为反馈运行四次确定性 15 帧分支：baseline 两次、反馈方向的一步画像两次。
- 按对应原始行为量单位计算 epsilon=max(两侧重复差, 8 ULP)，只有反馈方向的行为量变化严格超过 epsilon 才获得资格。
- epsilon 达到相应 P1 feedback deadzone，分支 unknown/不可行/不完整，baseline 不能逐帧复现，或必须读取 hidden target 时，整个候选停下。
- 资格不是额外反馈票；两独立决策、两独立 context group、方向共识、原始身份/时间/版本检查和 bounded atomic commit 全保留。
- 222 个先前源码身份相同；活动 acceptance criteria 和 protocol-freeze 逐字节不变；G6仍IN_PROGRESS，正式协议仍未冻结，C1—C5仍NOT_EVALUATED。

## 重要限制

同 bias schedule 分支仅测固定数值 controller 下的 simulator-local 影响，不能识别 LLM 在分叉状态下会如何反应，也不能证明模型效果、真实驾驶或安全。FWV2-01—14 是尚未执行的 R3 离线验收要求。

## 文件

- ../../plans/20261126_g6_feedback_window_r2_v1/README.md：决定摘要。
- ../../plans/20261126_g6_feedback_window_r2_v1/method-spec-v2-candidate.md：可执行算法定义。
- ../../plans/20261126_g6_feedback_window_r2_v1/offline-acceptance-contract.md：工程验收条目。
- ../../plans/20261126_g6_feedback_window_r2_v1/risk-and-invalidation.md：停止条件、源变更门禁和证据影响。
- gate-before-G6.json：R2设计前置门禁。
- input-integrity.json：222个源身份与旧快照对比。
- before/：R2前 registry、criteria、active freeze、execution README/log快照。
- manifest.json：本包不可变成员哈希。

下一步仅为 R3：先逐项确认实际源码影响，再登记会失效的 PASS 证据，之后才可离线实现。若分支重建、数值界或隔离条件未满足，保留 v1。
