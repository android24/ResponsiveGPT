# W6 执行闭环与恢复验收

实际复核时间：2026-11-08T09:52:11.937583+08:00。工程工作包 W6 完成，G2/G3/G4 在最终源码上返验 PASS；G5 的 SIM-01—SIM-05 PASS，SIM-06 HOLD。真实小模型 pilot 未执行，G6—G8 与科学主张没有由本批证据完成。

实际主线已经贯通 ResponsiveGPTService → 严格 ControlProposal → 共同数值检查 → 真实纵向 env.step → 独立 P1/P2 评分 → 延迟反馈 → 唯一状态提交器。原生状态、W0 ExecutionOutcome、原始候选与最终命令、源钟及实际 wall 钟均保留；不存在 mock env.step。

527 项离线回归全部通过，498 项原测试方法/断言原样保留，新增29项；0失败/错误/跳过/真实socket。14类实际进程终止及显式恢复覆盖首检查点前、原请求 prepared、响应已落盘、物理 step、评分、状态提交、慢规划与慢偏好响应。已知只本地重放，未知保留 reservation 并阻断重发；完成后再次恢复0新增调用。

最终新链四并发，每 run 两主体及10,000源帧，合计40,000帧；原完整 CLI 又以同一最终源码四并发各10,000源帧返验。新链主/慢进程合计观测峰值最大 363.89 MiB，最大最终输出 448.16 MiB；运行临时文件也计入输出上限检查。均未放宽冻结的1024/512 MiB。源时间在慢任务 IO 屏障暂停，不提供真实实时控制或语言机制收益证据。

长运行每 run 的2,000个原生决策中，1,932个三秒行为窗闭合、68个目标未闭合仍保留。34个episode的固定评价窗共68个：67 observed、1 censored；末尾不足窗口不按零损失计入，evaluation_valid=false。尚未对当前主体可见的反馈保持未交付，不被假装消费。

两个P1 run各有5帧 best_effort_infeasible，原始状态、最强允许制动和非正常成功标志完整保留；不将资源/流程通过解释为所有帧可行或一般安全保证。P1的580条 expired_not_learned 反馈也保留原始内容与状态，没有作为已学习或负反馈重算。

中间失败完整保留：早期恢复的字段顺序身份差异、预算异常被 planning fallback 吞掉；第一次四并发 P1 内存超1 GiB，定位到 RAG 全历史请求扫描与累积来源元数据。最终改为真实向量来源、流式费用遥测及无损日志压缩。v2资源批虽通过，其后增加契约视图和 gzip 导出，未被冒充最终源码证据；最终批按新身份完整重跑。测试兼容错误及 wall 时间比较差异也保留原失败日志。

F01—F17 已逐项返验/关闭，A01和A06有本包工程证据；A02—A05留给W7专项架构终验。W7不是G7正式实验，不能绕过SIM-06。所有历史审计/计划/W0—W5封存文件逐hash不变，原49标准、协议与科学C1—C5保持原状态。

证据入口：[内容评审](content-review.json)、[原始输出复核](raw-output-review.json)、[原CLI原始复核](replay-raw-review.json)、[最终527回归](final_v4/result.json)、[新链资源](execution_resources/result.json)、[原CLI资源](replay_resources/result.json)、[原文件保留检查](immutable-inputs.json)、[最终源码身份](source-identity-v4.json)、[封存清单](manifest.json)。完整请求/响应、SQLite、轨迹与故障前后目录都在本包内；绝对原运行位置通过 relocation-verification.json 映射。

本地入口与格式、时钟、费用及恢复限制见本包 contracts/simulator-contract.md。仅为工程 PASS，没有真人反馈、付费模型、训练、旧矩阵补跑或NAS写入。
