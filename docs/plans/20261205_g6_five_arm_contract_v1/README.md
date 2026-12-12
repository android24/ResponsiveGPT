# C1 / DEV-01：R4 五臂公平清单（不可派发）

**已完成清单层工程检查，DEV-01 仍为 HOLD。** 这份[草案](fairness-draft.json)描述一个已公开的机械夹具如何公平比较；它不是正式协议、授权或可执行的运行计划。不生成新目标、运行 ID 或槽位。这里的请求和 token 上限只是共同实验条件，本轮实际授权的请求数是 0。

入口为 [g6_five_arm_fairness.py](../../../scripts/g6_five_arm_fairness.py)。只提供 `show` 和 `check`。按封存的公开配置生成，不加载账户，不沿原清单中的目标、曝光索引或正式池路径取数。它不加入生产派发入口，也不修改旧协议。

| 共同条件 | 清单规定 |
|---|---|
| 比较单位 | 固定画像、完整历史直接提示、透明更新、模式近邻加透明更新、R4 Full，顺序固定。Full 对四个基线。各臂的记忆与写入方式分别声明。 |
| 信息与时钟 | 同一本车公开初态、程序及反馈来源。前 600 帧适配，两个片段各在查询序号 0、12、24、36 获得机会；每臂 8 次。后 300 帧冻结，4 次反馈机会只评分、不进入学习。 |
| 控制与评价 | 共用控制器、风险模型及两个冻结评分窗 [3,12)、[42,57) 秒。实际动作、得到的反馈内容、画像更新次数和分数无需相同。 |
| 资源与分母 | 相同快慢层传输策略、每臂最多 600 次尝试、200 万 token、1,800 秒。首个不完整或不确定槽等停批条件沿用原协议；失败、未启动均保留，不替补。 |

**身份。** R4 方法及其证据哈希来自封存的五臂机械清单；草案另绑定当前原生 235 个源码文件的聚合哈希及传输适配器和策略哈希。原文件 SHA-256 为 `bc64f07413138474360b85ccefd8d7d6e9f009ec5935e9d26aa192106b06b998`（指本目录的 fairness-draft.json）；规范化 JSON 内容 SHA-256 为 `16e5b73e8b78cf6ad4c20b84bb58dafc683ecc94016d4a1636fc4210a1702464`。二者用途不同，都不是运行授权。

## 验证结果

- 合格清单：`VALID_NON_DISPATCHABLE_DRAFT`。逐一删去五臂中的任一臂均拒绝；只给 Full 第九次反馈也拒绝。命令入口对缺透明更新臂和 Full 第九次反馈两个用例均只打开所给草案，退出码为 2。
- 原生云端 `check`、`preflight`、`authorize`、`execute`、`run-slot` 对合格草案和两个反例均在清单类型检查处拒绝。不读取第二个文件，不创建授权或开跑回执。这里没有进行真实派发。
- [26 项禁网测试](regression.log)通过：9 项新增契约测试和 17 项历史定向回归。重算上次五臂审计与原快照逐字节一致，无需重跑旧实验。没有获得新的偏好损失或安全观测。

## 下一交付

将本契约对接到**仅限已披露机械夹具**的五臂配置生成及运行前校验：逐臂将实际将要送入 runner 的配置、反馈时钟、冻结评分及停批分母与清单对齐；负例必须在创建槽位前失败。然后用现有封存回执或必要的禁网夹具确认实际执行路径与清单一致，再单独判断 DEV-01 工程资格。不得为了接入而放宽真实入口校验，或把本草案转成真实授权。G7 不进入。

## 实际命令

工作目录为仓库根目录。禁网测试同时装载上一轮的账户文件/预留池访问保护。

```sh
python3 scripts/check_route_acceptance.py --before G6
/opt/anaconda3/bin/python -B scripts/g6_five_arm_fairness.py show
/opt/anaconda3/bin/python -B scripts/g6_five_arm_fairness.py check
env PYTHONPATH=.:src:tests OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import runpy,sys,unittest; sys.addaudithook(runpy.run_path("docs/verification/20261205_g6_dev01_five_arm_audit_v1/check.py")["guard"]); unittest.main(module=None,verbosity=2)' tests.test_g6_five_arm_fairness tests.test_g6_development.G6ControlTests tests.test_g6_development_v2.MatchedTimingTests tests.test_g6_development_v2.PatternBaselineTests tests.test_g6_staged.FreezeBoundaryTests tests.test_g6_staged.PhaseMetricTests
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261205_g6_dev01_five_arm_audit_v1/check.py | diff - docs/verification/20261205_g6_dev01_five_arm_audit_v1/review.json
shasum -a 256 -c docs/plans/20261205_g6_five_arm_contract_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

最后一条预期退出 2：G6 未 PASS。不得把该预期拒绝计为测试失败或 G7 已开始。
