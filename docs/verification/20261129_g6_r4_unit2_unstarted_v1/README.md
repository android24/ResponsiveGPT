# R4：仅对四个未启动组的独立开发批次

**已实际启动并按规则终止。** 上海时间 2026-11-29 17:42 左右开跑，墙钟用时 356.46 秒。第一组 full_history_direct（完整历史直接提示）完成 255/900 帧。第 82 次云端尝试 DNS 成功（1.97 ms），TCP 建连在 5001.29 ms 超时，未到 TLS 或 HTTP。与固定画像组上次中断的阶段相同；不能据此定位本机、运营商或网关责任。

| 本次开发组 | 终态 | 已落盘帧数 | 冻结评价 |
| --- | --- | ---: | --- |
| full_history_direct | 连接超时，已停止 | 255 | 未开始 |
| transparent_update | 因停批未启动 | 0 | 无 |
| respond_pattern_plus_transparent | 因停批未启动 | 0 | 无 |
| full | 因停批未启动 | 0 | 无 |

81 次云端响应已解析，已知用量 370,821 Token；最后一笔保留 26,497 Token 预留，不当作实际使用或扣费。另有 58 次本地嵌入。原固定画像组仍为 385/900 帧，原 19,724 Token 云端预留未变。两批合计 341 次云端及本地尝试，含预留共 1,025,276 个账本 Token。四项原定比较没有完整配对，不用未观测冻结帧推断安全或偏好表现。

## 本次范围

本次用户要求不以费用核清为前提，开始未完成的实验。仅绑定原清单四个从未启动的组，并使用新槽位 ID 和独立目录；不使用原授权文件，不重发旧请求。不补样，不改变 R4 方法、指标、模型或停止规则。每组最多 20 美元派发预算，不从旧组借用；四组累计不超过 80 美元。原机器时段最晚到上海时间 19:01:43。仅受控公开仿真，未进入 G7。

已归档受新入口影响的 DEV-01/02/03/07 工程 PASS，暂记 HOLD 待返验。52 项定向回归通过，不代替验收。四组清单只用一次，此次终止后不自动再开一批。后续应在不收费的网络测试中复现低频建连失败，再决定是否为未来实验预先规定有上限的发送前建连恢复策略；不重放已发送或发送状态不明的请求。

## 命令与证据

以下从工程根目录运行，A 为原工程目录（本机配置只在执行进程内加载），V 为本报告目录。付费命令是历史记录，不可重放。

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
python3 -B "$V/open_review.py"
/opt/anaconda3/bin/python -B scripts/run_g6_cloud_development.py prepare-r4-unit2-unstarted
env PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -B -m unittest -q tests.test_g6_r4_unstarted tests.test_g6_r4_dispatch_budget tests.test_g6_r4_unit2_admission tests.test_g6_window_candidate tests.test_g6_r4_unit_budget tests.test_g6_mainline_calibration tests.test_g6_development_v2 tests.test_g6_staged tests.test_risk_input_integrity
/opt/anaconda3/bin/python -B "$V/live.py" "$A" 3842bada10ff2a1ebc0ac2e935a6ac2c1c38708538290152629fe4df8c156f50 '不需要核清费用，继续开始上述未完成的实验'
python3 -B "$V/status.py" start.json
/opt/anaconda3/bin/python -B "$V/review.py"
/opt/anaconda3/bin/python -B "$V/audit_stop.py"
```

旧系统 python3 不支持终态复核里的严格 zip；使用与实验一致的 Python 3.12 后离线复核通过，无额外模型调用。[启动快照](start.json) · [逐组技术结果](review.json) · [传输与账本交叉核对](transport.json) · [原生终态](../../plans/20261129_g6_r4_unit2_unstarted_v1/batch-status.json)。
