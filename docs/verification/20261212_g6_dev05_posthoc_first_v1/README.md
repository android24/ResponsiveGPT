# DEV-05 首槽事后补充入口

运行命令：`./scripts/run_g6.sh --first-slot`。只有负责人实际运行才会付费派发。本轮开发和回归使用模拟传输，未签发真实批次。

- 选定 `dev05-offline-20261206-01__fixed_profile`，新开 900 帧（600 适配 + 300 冻结），参数、模型绑定、模拟目标与场景取自原首槽。结果写入 `runs/g6_dev05_fb4efeb1_01_posthoc_first_fixed_v1/batch-status.json`。
- 签发用途、账本、运行身份、请求记录均独立；原首槽的 865 帧和 1 次未决请求不续用、不清账。原十槽和补充九槽历史不变。不带参数的原入口不会进入此路线。
- 1 槽，600 次尝试（含本地嵌入）、200 万 tokens、1,800 秒；槽/单位/批次本地记账上限均为 USD 18.56，不保证供应商结算金额。失败或成功均保留；再次调用不重发。仅属事后开发诊断，不能回填缺失配对、改变 DEV-05 HOLD 或进入 G7。

## 离线复核

真实历史输入仅读取：父终态 `79fea0d33c9a10d438f8974087c6f41eaad8224b336302d9b626189881b8e650`、九槽终态 `6f36c6720bf041e85dea1b67fe87ae542db2bea01b5bca687256e944e8311678`。新清单预览 SHA-256 为 `9ff93917b563d143f2cf66f6c62385fa7eb4efcda0dca51bb73ab32b49eda7ce`。真实单槽目录未创建，旧入口只读回执为 ALREADY_COMPLETED，9/9。

在仓库根目录，用 `env PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -m pytest -q -p no:cacheprovider --tb=short -o junit_family=xunit1` 执行：

- [入口与监督器回归](routes.xml)：`tests/test_g6_dev05_followup.py tests/test_g6_dev05_batch_clock.py tests/test_g6_dev05_batch_stop.py::test_refusal_before_readiness_or_claim tests/test_g6_dev05_operator.py tests/test_g6_dev05_run_credentials.py`。原十槽和九槽模拟运行均完整通过；此轮 57 项通过、1 项失败（测试用旧错误注入针对第二槽，未令首槽丢响应）。该项以修正后的首槽专项结果为准，保留初次失败记录。
- [首槽专项](first-final.xml)：`tests/test_g6_dev05_followup.py -k first`，8 项通过。覆盖真实监督器配模拟模型 900/300、丢响应后的新账本保留未决、首次签发被中断、终态幂等、旧回执与费用记录不变、身份和预算错配。早期失败注入只作用于原第二槽；已修正测试注入目标，而非更改运行逻辑。
- [兼容性返验](compat.xml)：`docs/verification/20261209_g6_dev05_live_slot_v2/requalify.py tests/test_g6_sdk_release.py tests/test_g6_dev05_owner_setup.py tests/test_g6_dev05_native_routing_v2.py tests/test_g6_native_spend_path.py`；100 项通过，10 个旧 SDK 用例在沙箱内被进程存活检测权限阻断。[主机离线 SDK 复测](sdk-host.xml)：`tests/test_g6_sdk_release.py` 全 17 项通过，覆盖上述 10 项。旧五臂 4,500 帧、排除集、冻结得分回放通过；仅更新 DEV-01 当前 SDK 代码引用，不重发历史 PASS，不修改历史结果。

| 文件 | SHA-256 |
|---|---|
| first-final.xml | db29f4056ddbef2c0075b44ff3b8cff3708dcb507289a33c7e64ff00eedb0107 |
| routes.xml | 8de84dd3c5da91d8edf6ebc4a7b097a7128e6c38470a58159f1b00b0af088aa2 |
| compat.xml | edb1f7770da86257c4a55dac8faf75e0058b8268791624b40f396362eb0a721b |
| sdk-host.xml | adb960961a771eac631bff5bf9042f0585b60a96f72caeca0d4bd27da5cb7f9b |
| g6_sdk_release.py（旧 → 新） | 6a189470858f8a58aaa707dd50ad36f628ef6d5fe27130cc1a3c5a009174eb98 → 677bcddb729c087ff054e75321f01f1238db99ce76c08d36fbf3c783e5660cb6 |
