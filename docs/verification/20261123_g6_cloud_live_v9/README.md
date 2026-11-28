# G6 v9 原28未启动槽真实续批与累计开发复核

实际开始 2026-11-23T19:50:04.867972+08:00，结束 2026-11-23T20:12:54.309622+08:00。当前批次终态：{'INTERRUPTED_OR_LAUNCH_FAILED': 1, 'NOT_STARTED_BATCH_STOP': 27}。原七单位35逻辑槽累计终态：{'COMPLETED': 4, 'FAILED': 1, 'INTERRUPTED_OR_LAUNCH_FAILED': 3, 'NOT_STARTED_BATCH_STOP': 27}。所有实际槽ID及v7/v8/v9身份分列保存。

v9实际执行900物理帧，456次尝试（云端270、本机186）；942131已知tokens、227640预留tokens、1369.442秒。未决记录0项；原始响应哈希、物理重积分及冻结状态由review_live.py和reconcile_v9.py逐项复核。

累计2686次尝试、6539962已知tokens、1363755预留tokens、9168.121秒；保留全部历史未决与缺失。原累计上限21000次、70000000 known+reserved tokens、63000秒。

## 实际v9覆盖

| 单位 | 方法 | v9终态 | 帧 | 冻结终点 |
| --- | --- | --- | ---: | --- |
| dev-cloud-v7-0002 | `transparent_update` | INTERRUPTED_OR_LAUNCH_FAILED | 900 | observed |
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

## 原七单位方差与缺失

差值为Full减对照。下表只给技术完成且冻结终点observed的配对参考统计；原七单位都保留识别区间，未按结果补样。条件SD上界采用独立单位、近似正态假设及四比较同时校正；条件精度N不是正式N。代码变化限G6供电/授权/入口和诊断，原方法与指标源码及输入字节桥接另有封存证据；未将历史版本改名为v9。

| 对照 | 实际完整观察配对 | 样本SD | 条件同时SD上界 | 条件精度N |
| --- | ---: | ---: | ---: | ---: |
| `fixed_profile` | 1/7 | 无法计算 | 无法计算 | None |
| `full_history_direct` | 1/7 | 无法计算 | 无法计算 | None |
| `transparent_update` | 0/7 | 无法计算 | 无法计算 | None |
| `respond_pattern_plus_transparent` | 1/7 | 无法计算 | 无法计算 | None |

五臂技术完整单位：[]。正式N：待定。安全margin尚无可直接迁移的权威数值依据，正式协议未冻结。G6 IN_PROGRESS，DEV04/05/06 HOLD，G7未启动，科学C1—C5 NOT_EVALUATED。

## 槽内完成与监督失败分列

首槽runner实际完成900帧、300冻结评价帧，456响应hash、300冻结状态核验、4评价反馈withheld和原画像库SHA全部复核通过。无云端未决；942131 known tokens及227640成功本机缺计数预留。批次原状态INTERRUPTED_OR_LAUNCH_FAILED保持不变：收尾进程组检查EPERM使监督未验收，27槽未启动。累计保守配对统计仍按该批次失败状态排除这槽，不修改历史标签或为通过更改排除规则。

本机零模型诊断已复现：仅含未回收Z状态子进程的组，killpg(group,0)返回EPERM；父进程waitpid回收后返回ESRCH。Apple XNU killpg1的SZOMB过滤与无可发信号成员分支解释此行为：[Apple源码](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/kern_sig.c#L1612-L1621)。该机制与本次退出尾声现象一致，但原错误瞬间未保存组成员清单，不能断言所有EPERM都是僵尸。后续进程核验确认原fast/slow/group均不存在。

修复必须有限等待并重查到ESRCH才认为组已退出，持续EPERM或实际残留仍应停批；同时保存真实子进程退出码，避免成功runner的code被收尾异常覆盖。当前无新增模型调用或自动重发。
