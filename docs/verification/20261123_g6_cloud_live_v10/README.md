# G6 v10 原27未启动槽真实续批与累计开发复核

实际开始 2026-11-23T20:34:35.539132+08:00，结束 2026-11-24T03:17:38.371039+08:00。当前批次终态：{'COMPLETED': 13, 'FAILED': 7, 'NOT_STARTED_BATCH_STOP': 7}。原七单位35逻辑槽累计终态：{'COMPLETED': 17, 'FAILED': 8, 'INTERRUPTED_OR_LAUNCH_FAILED': 3, 'NOT_STARTED_BATCH_STOP': 7}。所有实际槽ID及v7/v8/v9/v10身份分列保存。

v10实际执行14119物理帧，7233次尝试（云端4283、本机2950）；17363639已知tokens、3659699预留tokens、24182.832秒。未决记录7项；原始响应哈希、物理重积分及冻结状态由review_live.py和reconcile_v10.py逐项复核。

累计9919次尝试、23903601已知tokens、5023454预留tokens、33350.953秒；保留全部历史未决与缺失。原累计上限21000次、70000000 known+reserved tokens、63000秒。

## 实际v10覆盖

| 单位 | 方法 | v10终态 | 帧 | 冻结终点 |
| --- | --- | --- | ---: | --- |
| dev-cloud-v7-0002 | `respond_pattern_plus_transparent` | COMPLETED | 900 | observed |
| dev-cloud-v7-0002 | `full` | COMPLETED | 900 | observed |
| dev-cloud-v7-0003 | `fixed_profile` | FAILED | 821 | censored |
| dev-cloud-v7-0003 | `full_history_direct` | FAILED | 255 | censored |
| dev-cloud-v7-0003 | `transparent_update` | COMPLETED | 900 | observed |
| dev-cloud-v7-0003 | `respond_pattern_plus_transparent` | COMPLETED | 900 | observed |
| dev-cloud-v7-0003 | `full` | COMPLETED | 900 | observed |
| dev-cloud-v7-0004 | `fixed_profile` | COMPLETED | 900 | observed |
| dev-cloud-v7-0004 | `full_history_direct` | COMPLETED | 900 | observed |
| dev-cloud-v7-0004 | `transparent_update` | FAILED | 111 | censored |
| dev-cloud-v7-0004 | `respond_pattern_plus_transparent` | FAILED | 700 | censored |
| dev-cloud-v7-0004 | `full` | FAILED | 61 | censored |
| dev-cloud-v7-0005 | `fixed_profile` | COMPLETED | 900 | observed |
| dev-cloud-v7-0005 | `full_history_direct` | COMPLETED | 900 | observed |
| dev-cloud-v7-0005 | `transparent_update` | COMPLETED | 900 | observed |
| dev-cloud-v7-0005 | `respond_pattern_plus_transparent` | COMPLETED | 900 | observed |
| dev-cloud-v7-0005 | `full` | COMPLETED | 900 | observed |
| dev-cloud-v7-0006 | `fixed_profile` | COMPLETED | 900 | observed |
| dev-cloud-v7-0006 | `full_history_direct` | FAILED | 471 | censored |
| dev-cloud-v7-0006 | `transparent_update` | FAILED | 0 | censored |
| dev-cloud-v7-0006 | `respond_pattern_plus_transparent` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0006 | `full` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0007 | `fixed_profile` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0007 | `full_history_direct` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0007 | `transparent_update` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0007 | `respond_pattern_plus_transparent` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |
| dev-cloud-v7-0007 | `full` | NOT_STARTED_BATCH_STOP | 0 | 缺失 |

## 原七单位方差与缺失

差值为Full减对照。下表只给技术完成且冻结终点observed的配对参考统计；原七单位都保留识别区间，未按结果补样。条件SD上界采用独立单位、近似正态假设及四比较同时校正；条件精度N不是正式N。代码变化限G6供电/授权/入口、有界进程组收尾和诊断，原方法与指标源码及输入字节桥接另有封存证据；未将历史版本改名为v9。

| 对照 | 实际完整观察配对 | 样本SD | 条件同时SD上界 | 条件精度N |
| --- | ---: | ---: | ---: | ---: |
| `fixed_profile` | 2/7 | 0.006924 | 0.441925 | 3982 |
| `full_history_direct` | 2/7 | 0.044880 | 2.864598 | 167165 |
| `transparent_update` | 2/7 | 0.040658 | 2.595139 | 137196 |
| `respond_pattern_plus_transparent` | 4/7 | 0.052670 | 0.249445 | 1272 |

五臂技术完整单位：['dev-cloud-v7-0005']。正式N：待定。安全margin尚无可直接迁移的权威数值依据，正式协议未冻结。G6 IN_PROGRESS，DEV04/05/06 HOLD，G7未启动，科学C1—C5 NOT_EVALUATED。

## 整批停止根因及时间顺序

最后两槽的持久账本均记录PermissionDeniedError / HTTP403，最后一槽原始stderr明确返回NOT_ENOUGH_BALANCE。原v10监督在2026-11-24 03:17:38结束，墙钟24182.832秒；caffeinate断言随后释放，系统03:17:43才进入Idle Sleep。当前停批原因是服务商报告余额/额度不足；运行窗口内没有主机睡眠导致此次停批。原生进程组收尾修复在本批20个已启动槽上均完成核验，没有再次因EPERM退出。

v10为13完成、7失败、7未启动；7失败中5项连接/读取超时、2项HTTP403。7233次尝试（云端4283/本机2950），17363639已知tokens、3659699预留tokens。其中3561640为成功本机缺计数预留，98059为7项云端未决预留；未把403费用猜为零，全部保留待服务商对账。还有1条已返回但偏好校验失败，原文与用量保留。

本批和原批累计9919次尝试、23903601已知tokens、5023454预留tokens、33350.953秒，仍在21000次/70000000 tokens/63000秒包络内。累计10条未决（含一条旧本机派发）全部保留。token授权上限不代表服务商账户现有可用余额。

## 开发结果的限制

实际完整观察配对仅2/2/2/4，只有第五单位五臂技术完整。Full减对照的完整配对参考均值依次为−0.011365、−0.019037、+0.045212、+0.015320；损失越低越好，因此透明更新和近邻两个比较的当前参考方向对Full不利。必须保留这些负方向结果，不能据此宣称Full全面占优，也不能按结果替换目标或重跑困难样本。

配对数极少，缺失和中断未消除；正式科学结论仍NOT_EVALUATED。表内条件精度N使用近似正态与极宽SD上界，其巨大数值反映当前不确定性，不是正式样本量，也不是建议启动大规模付费运行。正式N、安全margin和协议仍未冻结。接续需先处理现用API key对应的服务商余额/额度，再对剩余未启动槽形成新的单次授权；不自动充值、不使用其他账户或重发未决请求。
