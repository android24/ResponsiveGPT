---
title: G6 发送前 TCP 重连验收
template: doc
---

**结论：发送前重连的候选策略通过技术验证，未启用付费实验。** 测试使用项目的真实同步 SDK、HTTP/1.1 编码器和 SQLite 请求账本。受控 POST 仅写入内存测试端；真实网关只收到 12 次无密钥 HEAD。两个已停止的批次保持终态，原四项比较仍为 0/4。

## 允许恢复的边界

只在新建的原始 TCP 套接字执行 connect 时捕获超时。第一次失败关闭套接字，重复检查派发条件，再尝试同一数字地址一次。两次拨号共享一个 5 秒窗口，首次最多用到第 2.5 秒，且不超过槽位截止时间。DNS、授权检查和记日志占用窗口。截止时间限制的是拨号与交出连接，不是整次 TLS/HTTP 调用的耗时保证。

代码没有重新调用 SDK 或重新提交 POST。TLS 超时即使也被包装成 ConnectTimeout，仍不可恢复。写入、读取、HTTP 错误、来源不明的超时和过期槽位均不触发重发。每次拨号的事件带原账本 attempt ID。SDK 最终失败时沿用原来的未知状态和预留，不替用户推断费用。

## 实测结果

| 情形 | 观察到的结果 |
| --- | --- |
| 内存端：首拨超时，次拨成功 | 2 次拨号，1 份 POST 请求及正文，1 笔派发，返回用量入账 |
| 内存端：两次 TCP 超时 | 0 份 POST，保留 1 笔未知预留；重新进入同一逻辑请求也不重发 |
| TLS 超时、部分写入、丢失响应、HTTP 401/429/503 | 未重发；复用旧连接时丢失响应也未补发 |
| 真实网关：4 次未注入的首次 HEAD | 均首次建连成功，收到 404 |
| 真实网关：2 次注入首次 TCP 超时 | 本地模拟首拨未发任何流量；真实次拨分别于总计 2567.86、2573.39 ms 时连通。两次均通过 TLS 校验并收到 404 |
| 真实网关：6 次立即追加的 HEAD | 无新拨号，6 次均收到 404 |

DNS 超时或迟到、拒绝连接、没有剩余时间、预算检查不放行、记录失败等负例均在测试中检查。定向回归 65 项通过。HEAD 的 404 是项目允许的可达响应，不代表推理成功。两次注入是演练，不是观察到自然超时后恢复。

## 下一批的约束

[候选协议](../../plans/20261129_g6_presend_v1/transport-policy.json)和[适配器](../../../scripts/g6_presend_transport.py)只作为新 G6 开发清单的输入。原来的工程 HOLD 和科学状态不变。不得向原有 plan、slot 或未决请求动态打开重试。

下一阶段：新清单显式绑定协议与实现摘要；快慢层和所有参与比较的组使用相同策略；连接前后执行真实监督与预算检查。先在禁网五臂夹具对齐方法、预算、冻结指标和审计轨迹，再单独决定是否运行付费技术批次。此处没有拟定新样本或支出额度。

代价也应如实记录：原生单次连接最多等待 5 秒；候选将首拨限到 2.5 秒。若一个端点只是慢，这种拆分可能反而失败。候选只使用一次解析的首个地址，并非多地址故障转移。这些短测不能证明长跑成功率提高，也不能判断历史失败若重连会不会成功。

## 核查与复现

工作目录为项目根目录，项目解释器是 /opt/anaconda3/bin/python，Python 3.12.4、OpenAI SDK 2.21.0、httpx 0.27.0、httpcore 1.0.2。现场数据和受控观测文件独占创建，不覆盖旧测量。

```sh
V=docs/verification/20261129_g6_presend_v1
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -B -m unittest -v tests.test_g6_presend_transport
/opt/anaconda3/bin/python -B "$V/head_probe.py"
/opt/anaconda3/bin/python -B "$V/measure.py"
env PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -B -m unittest -v tests.test_g6_presend_transport tests.test_g6_transport_observer tests.test_g6_r4_unstarted tests.test_g6_r4_dispatch_budget tests.test_g6_r4_unit2_admission tests.test_g6_window_candidate tests.test_g6_r4_unit_budget tests.test_g6_mainline_calibration tests.test_g6_development_v2 tests.test_g6_staged tests.test_risk_input_integrity
```

初版内存夹具使用不可选择的假文件描述符模拟空闲连接，且模拟部分写失败后仍返回了 200；首次运行有 2 个错误、1 个失败。修正夹具关闭语义并单测连接复用后通过。未据此放宽恢复条件。[真实 HEAD](head.jsonl) · [受控拨号、POST 与账本事件](faults.jsonl) · [回归日志](regression.log)。
