# G6 v7 同版本开发批次执行记录

2026-11-22T20:41:22.686813+08:00 开始，2026-11-22T22:51:01.032979+08:00 结束。按用户继续指令绑定精确的 7 单位 35 槽清单，4/35 槽技术完成，0/7 单位五臂技术完成。

整批因主机低电量休眠停止。系统日志记录 22:40:27 电池 1% 触发 Low Power Sleep，持续 605 秒，22:50:32 唤醒；两项 caffeinate 断言此前仍存在。第六槽固定画像仅完成 300 帧，29 槽按原整批停止规则未启动。

第三槽透明更新在 435 帧遇到云端 ConnectTimeout，保留 18,419 tokens；第六槽留下本机嵌入 dispatch_started 一项，保留 1,235 tokens。两项均保持未决，未重发。另有 1,092,940 tokens 属成功本机嵌入缺用量的保守预留。

本轮复核 4,335 物理帧、2,217 原始响应哈希、1,200 次冻结状态检查及 867 个数值偏置模型输出。运行结束的未决记录 2 条，所有停止、缺失和预留均保存。

共 2,219 次尝试，含 1,314 次云端聊天与 905 次本机嵌入。已知 5,591,961 tokens，预留 1,112,594 tokens，墙钟 7,778.346 秒。原清单上限为 21,000 次、70,000,000 已用与预留 tokens、63,000 秒。

## 实际槽位覆盖

| 单位 | 方法 | 终态 | 执行帧 | 冻结终点 |
| --- | --- | --- | ---: | --- |
| dev-cloud-v7-0001 | `fixed_profile` | COMPLETED | 900 | observed |
| dev-cloud-v7-0001 | `full_history_direct` | COMPLETED | 900 | observed |
| dev-cloud-v7-0001 | `transparent_update` | FAILED | 435 | censored |
| dev-cloud-v7-0001 | `respond_pattern_plus_transparent` | COMPLETED | 900 | observed |
| dev-cloud-v7-0001 | `full` | COMPLETED | 900 | observed |
| dev-cloud-v7-0002 | `fixed_profile` | INTERRUPTED_OR_LAUNCH_FAILED | 300 | censored |
| dev-cloud-v7-0002 | `full_history_direct` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0002 | `transparent_update` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0002 | `respond_pattern_plus_transparent` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0002 | `full` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0003 | `fixed_profile` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0003 | `full_history_direct` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0003 | `transparent_update` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0003 | `respond_pattern_plus_transparent` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0003 | `full` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0004 | `fixed_profile` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0004 | `full_history_direct` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0004 | `transparent_update` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0004 | `respond_pattern_plus_transparent` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0004 | `full` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0005 | `fixed_profile` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0005 | `full_history_direct` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0005 | `transparent_update` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0005 | `respond_pattern_plus_transparent` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0005 | `full` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0006 | `fixed_profile` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0006 | `full_history_direct` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0006 | `transparent_update` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0006 | `respond_pattern_plus_transparent` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0006 | `full` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0007 | `fixed_profile` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0007 | `full_history_direct` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0007 | `transparent_update` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0007 | `respond_pattern_plus_transparent` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0007 | `full` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |

## DEV 05 方差与缺失

差值为 Full 减对照。下表只使用技术完成且终点 observed 的配对计算参考 SD。声明的七个单位全部保留原始终点区间，完整七单位识别区间及覆盖在 variance-review.json。SD 上界和精度 N 依赖独立单位和近似正态假设，并按四个比较校正。缺失、部分识别或非正态分布会限制这些条件计算的解释。

| 对照 | 观察完整配对数 | 差值样本 SD | 条件 SD 上界 | 条件精度样本数 |
| --- | ---: | ---: | ---: | ---: |
| `fixed_profile` | 1 / 7 | 无法计算 | 无法计算 | 待定 |
| `full_history_direct` | 1 / 7 | 无法计算 | 无法计算 | 待定 |
| `transparent_update` | 0 / 7 | 无法计算 | 无法计算 | 待定 |
| `respond_pattern_plus_transparent` | 1 / 7 | 无法计算 | 无法计算 | 待定 |

正式 N 仍待安全界限、缺失模式和资源审核。此前来源核对没有为本任务的碰撞或硬违例概率差提供可直接采用的正 margin。G6 仍进行中，DEV-04 至 DEV-06 保持 HOLD，正式协议待冻结。当前科学主张为 NOT_EVALUATED。
