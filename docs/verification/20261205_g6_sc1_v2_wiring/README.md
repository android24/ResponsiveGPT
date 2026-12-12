# SC1 v2：缓存隔离与允许反例的批次复核

2026-12-05。**非注册工程验证通过；注册诊断仍为 0/12。** 没有使用云模型、训练、留出集或生产默认路径。不是个性化效果或安全非劣证据。

| 工程问题 | 变更与实证 |
|---|---|
| UUID 改变相同输入的缓存键 | [可选 v2 入口](../../../src/responsivegpt/application/g6_sc1_runner_v2.py)只替换帧 0 之前的语义命名空间，不改所有权回执、请求账本、每槽快慢缓存目录或已封存的 v1。真实快层单测用不同 UUID、工作目录和目标发出相同公开请求：B/B 最终模型缓存键相等，各自都发生本地请求，改为 C 后键不同。不是跨用户缓存共享或缓存收益测量。 |
| 校验器预设个人反馈必定生效 | [原始记录复核](../../../src/responsivegpt/evaluation/g6_sc1_batch.py)从独立目标、物理日志、到达/资格凭据、P2 授权和冻结记录重算，C 不用 B 的资格或掩码。以固定 15 次动作转移计分，检查全程实际偏移与安全事件。跨相反目标只要求共同物理前缀和 C 首次决策一致；不强迫两目标给出相同 P1。 |
| 混淆程序故障与科学反例 | 非注册合成网格测试：负效应正常完成 12 项判读；未激活、观测不足分别得到 NOT_EXERCISED、INCONCLUSIVE。故意更换前缀、C 动作、所有者或配对目标才停后续；已完成和未开始的槽都保留。[只读批次命令](../../../scripts/review_g6_sc1_batch.py)要求清单摘要、新报告目录，不创建研究工作区、不能启动模型。 |

**真实夹具结果。** 新建 [H 工程三组](../../../runs/g6_fixture_20261205_sc1_headway_v2)，每组 600 帧适配＋300 帧冻结。首个 P1 自然为负；B 不满足 R4 的信息资格，C 从公开车况得到负方向，但没有安全且可辨识的局部动作差。A/B/C 均为 **0 个补偿帧、0 次长期画像提交**，各组窗口平均时距约 2.594 s。这不是三组等效的统计结论，也没有为追求激活而更换工况。只读重放旧 V 三组的全部原件：A/B/C 补偿 0/15/15 帧，B/C 方向相反，未把旧产物当成新版本结果。详见[原始派生记录](review.json)、[新作业 838 个文件的摘要](raw-SHA256SUMS)、[25 个相关测试输出](tests.txt)；未运行全库测试。

**边界与下一步。** 真实原始轨迹覆盖新 H 的不激活和旧 V 的激活；12 格跨相反目标、缺测和停批控制流用的是合成测试，没有伪造 12 个完整新作业。H 新增暴露后，[重查结果](exposure-recheck.json)为历史 45 个目标/135 个情境，本批仍与可追溯历史和保留池零交集。此文件是旧只读审计器的输出，只使用其暴露/占用检查，不用其硬编码的 v1 阻塞文字评价 v2。旧准入快照的源码和暴露身份已过期，不能作为新派发凭据。下一步只需为 v2 绑定预注册 12 槽的输入、代码、命令、输出和停止策略，验证逐槽「运行→复核→才继续」的入口；重新准入后另行放行，不改工况或门槛。当前只读通用命令不等于注册派发命令。

**复核命令。** 仓库根目录，`PYTHONPATH=src:.`；本地确定性替身，无需私密配置。首条为已执行的一次性固定夹具命令，不要重跑。只读复核在运行结束后补强了提供方、本地冻结缓存、持有动作来源及首窗 R4 重放检查；没有改写任何运行原件。三个作业各自的实际源码身份保存在 run_identity.json。

```sh
export PYTHONPATH=src:.
py=/opt/anaconda3/bin/python
d=docs/verification/20261205_g6_sc1_v2_wiring
OPENBLAS_NUM_THREADS=1 "$py" -B scripts/check_g6_sc1_v2_fixture.py --new-fixture
"$py" -B scripts/check_g6_sc1_v2_fixture.py --verify
"$py" -B "$d/evidence.py" record
"$py" -B "$d/evidence.py" check
"$py" -B -m unittest -v tests.test_g6_sc1_batch_v2 tests.test_g6_sc1_admission tests.test_g6_sc1_runner tests.test_g6_sc1
"$py" -B scripts/audit_g6_sc1_admission.py --archive '/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT' --record "$d/exposure-recheck.json"
shasum -a 256 -c "$d/SHA256SUMS"
python3 scripts/check_route_acceptance.py --before G6
python3 scripts/check_route_acceptance.py
```
