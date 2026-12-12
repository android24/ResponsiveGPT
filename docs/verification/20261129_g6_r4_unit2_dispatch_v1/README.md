# G6 R4 第二单位：按派发预算控制的真实开发批次

**终态：已真实执行并停批，没有重试。** 运行 506.27 秒，首个固定画像槽完成 385/900 帧，冻结评价尚未开始。第 117 次云端调用为快层请求：DNS 约 11.5 ms 完成，TCP 约 5001.5 ms 超时，未到 TLS。另四槽因停批未启动。原分母为一个单位、四项比较，完整配对为 0，不能评价 Full、个性化或安全收益。

账本共 201 次尝试：117 次云端（116 次已解析）、84 次本地嵌入。已知云端用量 442,084 Token，按不计缓存优惠的原价约 $1.15。未决云端请求保留 19,724 Token，最终费用未知；另有本地未计量预留 99,130 Token，未计入云端费用。终止原因是连接超时，不是资金、电源或时长耗尽。见[逐槽终态](terminal.json)和[账本/传输交叉复核](review.json)。

2026-11-29 16:31:43 上海时间，原生监督进程启动第二单位。用户明确接受估算与结算差异并要求直接开始，不再要求个人账户设置硬止付。新增原生计划摘要为 `9019bac317ab566abb7c5f84cd7ad4e534a18a24eec9315e6168d0db4bd8b79d`。上个硬止付版本保留；相同新单位、三场景、五臂、GPT-5.2、两窗和单次停止规则，未恢复旧请求。

每槽 20 美元派发上限，不能跨槽借用；整批最多 100 美元派发预算、150 分钟、3,000 次尝试和 1,000 万账本 Token。按封存的未折扣费率计，不计缓存优惠。每次出站前计入已知用量以及所有未回报用量的云端预留；本地嵌入仍占 Token/次数预算，不计云端费用。金额为估算，不是最终账单。用量出处：[接口 AI 模型定价](https://jiekou.ai/models/model-detail/gpt-5.2)。

模型与配置只在执行进程内读取，不复制密钥。第一次沙箱内预检被网络限制拦截；一次沙箱外预检未满足电源条件，均未派发推理。其后原生 execute 通过电源、网关、嵌入检查并首次取得批次标记。无重试已派发的模型调用。启动后只读快照见 [start-observed.json](start-observed.json)，不是最终得分。

命令（在项目根目录，以 ARCHIVE 表示原工程目录）：

```sh
python3 scripts/check_route_acceptance.py --before G6
env PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python scripts/run_g6_cloud_development.py prepare-r4-unit2 --dispatch-budget --archive "$ARCHIVE"
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src:tests /opt/anaconda3/bin/python -m unittest -v tests.test_g6_r4_dispatch_budget tests.test_g6_r4_unit2_admission tests.test_g6_window_candidate tests.test_g6_r4_unit_budget tests.test_g6_mainline_calibration
env PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python scripts/run_g6_cloud_development.py authorize --plan docs/plans/20261129_g6_r4_unit2_dispatch_v1/development-plan.json --approved-plan-sha256 9019bac317ab566abb7c5f84cd7ad4e534a18a24eec9315e6168d0db4bd8b79d --approval-text '接受结算差异，请直接开始实验；第二个R4开发单位五槽，按100美元控制派发，150分钟，失败即停，不重试。'
env PYTHONDONTWRITEBYTECODE=1 /opt/anaconda3/bin/python docs/verification/20261129_g6_r4_unit2_dispatch_v1/live.py execute "$ARCHIVE"
python3 docs/verification/20261129_g6_r4_unit2_dispatch_v1/status.py
```

17 项离线回归通过。四个绑定已变动代码的既有 G6 工程 PASS 已归档。正式协议未冻结，不能用该开发批次为 G7 或任何科学主张验收。
