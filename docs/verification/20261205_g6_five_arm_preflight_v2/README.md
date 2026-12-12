# DEV-01：将五臂检查接到离线 runner 之前

**配置交接已验证；当前版本的原生五臂执行未验收。DEV-01 保持 HOLD。** 新入口是 [qualify_g6_presend_v2.py](../../../scripts/qualify_g6_presend_v2.py)。版本一脚本及其封存输入不变。v2 只接受已披露的 R4 机械夹具，不负责准备开发单位、申请授权或访问账户。

## 入口实际检查什么

1. 先校验[不可派发清单](../../plans/20261205_g6_five_arm_contract_v1/fairness-draft.json)和公开计划。五臂顺序、公共初态、方法权限、反馈与资源预算不能变；独占的输出位置和经审核的源码身份可单独绑定。
2. 在创建任何批次/槽位标记之前，对**全部五臂**调用原生 normalize_config。与封存的实际构造参数逐字段比对，只重绑计划及其工程回执的路径与哈希。核对各臂原生 study、两阶段时钟、碰撞停止规则、冻结窗与评分版本。使用的旧脚本和 SDK 替身依赖也需匹配封存摘要。
3. 保存不可变的规范化 JSON；原生准入通过后才可能领取机械夹具票据和创建标记。每个构造器仅接收核过的这份配置，不调用第二次归一化；runner 返回后再核对其保留的配置。状态表从五臂全部未启动起算，第一项失败则保留失败臂和未启动臂。

**证据层级**：

| 检查 | 结果和边界 |
|---|---|
| 当前原生归一化 vs 历史实际配置 | 5/5 相符。[每臂配置摘要](preflight.json)。继承的是同一机械夹具，过去的 4,500 帧不是本轮新样本。 |
| 建槽前负例 | 缺透明更新臂、仅 Full 增加反馈、归一化之后仅第五臂增加 token 上限，均在原生准入和首槽创建之前被拒。 |
| 验过的值是否实际传给构造器 | 在**接线替身测试**里，归一化后刻意修改五个原 dict，五次构造器调用仍逐一收到已核值；全程仅五次归一化。另注入首个构造器异常，得到一项失败、四项未启动。替身不代表五臂物理执行已完成。 |
| 原生准入、不替换校验器 | 用临时目录重绑同一公开机械夹具和当前源码。原生 validate_plan 在首槽前尝试读取正式池 manifest.json，被读取保护拒绝；没有打开该文件、没有领取票据、没有模型请求。已消费的旧目录也不允许重新开始。 |

运行了[34 项禁网测试](regression.log)，包括[8 项新入口测试](../../../tests/test_g6_five_arm_preflight.py)。[上轮主线审计](../20261205_g6_dev01_five_arm_audit_v1/README.md)重新计算后与其原快照完全一致。工程边界：没有对本版本重新走完实际快慢层进程或产生任何新的偏好/安全分数；并非网络故障，也不能靠增加预算解决。

## 下一项

把“已公开、独立样本数为零的工程夹具身份核验”与“研究样本未见性核验”分开。仅对固定的禁网五臂作用范围，在独立审核的新版身份下核验已封存的公开夹具、模拟目标和既有排除索引摘要；保留对真实配对、普通研究清单、混用作用范围的原生强校验。旧 v1 科学方法/源码身份不得被改名为新身份。必要负例是改目标、改排除索引、将夹具改作真实运行均不能取得准入。只有新入口无须打开正式池且实际五臂回执齐全，才重新评定 DEV-01 工程资格；不因本轮接线通过启动 G7。

## 本轮命令

```sh
python3 scripts/check_route_acceptance.py --before G6
/opt/anaconda3/bin/python -B scripts/qualify_g6_presend_v2.py check
env PYTHONPATH=.:src:tests OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B -c 'import unittest; from tests.g6_presend_wire import deny_network; deny_network(); unittest.main(module=None,verbosity=2)' tests.test_g6_five_arm_preflight tests.test_g6_five_arm_fairness tests.test_g6_development.G6ControlTests tests.test_g6_development_v2.MatchedTimingTests tests.test_g6_development_v2.PatternBaselineTests tests.test_g6_staged.FreezeBoundaryTests tests.test_g6_staged.PhaseMetricTests
env OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261205_g6_dev01_five_arm_audit_v1/check.py | diff - docs/verification/20261205_g6_dev01_five_arm_audit_v1/review.json
shasum -a 256 -c docs/verification/20261205_g6_five_arm_preflight_v2/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

最后一项应退出 2（依赖 G6 未 PASS），不是新运行许可。check 仅读取资料；不要在历史目录启动 qualify。
