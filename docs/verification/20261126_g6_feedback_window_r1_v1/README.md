# G6 R1 源码化设计审查证据

日期：2026-11-26（Asia/Shanghai）

本包记录 R1 的源码语义审查、既有开发证据复核、依赖门禁和版本化方法设计。它是设计审查证据，不是新运行、工程PASS或科学效果证据。

## 结论

- R1_COMPLETE_R2_DESIGN_REQUIRED。
- 当前真实反馈由 3 秒、15 帧的受控窗口指标生成；事件给出一个维度及方向，不是两条行为轨迹成对比较，也不是真人标签。
- 现行风险条件门控检查窗口起点的即时最终加速度差。25 条 held 反馈全部有相同的加减画像候选与最终加速度，但它们的完整窗口替代分支影响没有被计算。
- 完整 Full 运行中 3/6 无持久画像更新；不能归因于门控，也不支持删除门槛或双上下文共识。
- R2 候选为目标盲的 simulator-local window influence 资格探针。尺度阈值未定，候选未采纳；若分支状态与输入不可完整重建，应保留 v1。
- 生产源代码 222 个身份与 R0 复核快照一致；本轮生产源码改动数 0。模型调用 0，仿真/实验运行 0。

## 门禁与范围

执行 route checker 的 G6 前置检查，结果为 registry integrity PASS，G0–G5 PASS，G6 IN_PROGRESS，G7/G8 NOT_STARTED，formal protocol 未冻结，C1–C5 均 NOT_EVALUATED。该检查不审查设计实质；本报告与 plan 包记录实质审查。

acceptance-criteria.csv 和 active protocol-freeze.json 在 R1 前后逐字节相同。R1 没有改变 DEV-04/05/06 的 HOLD，也没有授予模型调用、正式样本或运行预算。

## 文件索引

- ../../plans/20261126_g6_feedback_window_r1_v1/README.md：R1 结论和边界。
- ../../plans/20261126_g6_feedback_window_r1_v1/method-blueprint.md：窗口级候选流程。
- ../../plans/20261126_g6_feedback_window_r1_v1/assumptions-and-risks.md：假设、反例和停止条件。
- ../../plans/20261126_g6_feedback_window_r1_v1/claim-evidence-map.md：可证伪的离线验收命题。
- source-review.md：源码时钟与语义判读。
- input-integrity.json：222 个源码身份的逐项比对结果。
- gate-before-G6.json：门禁原始输出。
- before/：执行入口文档、registry、acceptance criteria、active freeze 的审查前快照。
- manifest.json：本 evidence package 的成员哈希。

下一项为 R2：形成 v2 方法规范与离线验收契约，或者依据硬停止条件记录保留 v1。R2 仍不自动授权代码更改。
