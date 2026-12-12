# SC1 离线 runner 接线验收

2026-12-04。**非预注册的单工况工程夹具通过；不是个性化效应实验。** 三组各 600 帧适配、300 帧冻结。未启动预注册清单的 12 个槽位，未使用正式留出、云端、生产 API 或训练。原默认 R4 和原已封存代码/结果不改。

- [离线 runner](../../../src/responsivegpt/application/g6_sc1_runner.py)使用真实 staged 时钟、确定性快慢替身、原 R4 回执、按哈希加载的 CW1 写入门禁和原生执行器。C 的方向函数不订阅 P1，只使用初始设定与同一公开时钟的物理前窗；对显式否决仅提供阻止执行的权限。冻结和当前同维临时意图在动作检查时读取。当前双车模拟器每个 episode 只有一个前车，因此前车身份只是 episode 作用域的 sole-lead，不是实车跟踪 ID。
- [原始作业目录](../../../runs/g6_fixture_20261204_sc1_runner_v1_take2)保留学习和评价库、请求账本、冻结胶囊、独立工作区、受控替身轨迹；[只读复核](verify.py)从未补偿 checked、事实 outcome、独立目标、到达/资格回执和状态日志重算。[复核输出](review.json)记录原始方向、物理前缀、逐组安全计数、评价窗及请求模型。三组预补偿前缀及首个 P1 摘要相同。B/C 分别降低/提高目标速度一个步长，均仅执行于 [16,31)，A 无偏移；15 帧实际均速 B 17.860、A 18.000、C 18.140 m/s。B 的速度误差小于 A，但时距误差和 jerk RMS 高于 A；不是所有维度更好，也不是普适效果。
- 每组核对全部 12 条反馈生成：8 条进入学习器、4 条冻结只评分。长期画像首次变化不早于 P2 到达，仅 P2 支持一次 −0.5 m/s 的合法写入，300 帧冻结期间画像库未变。每组 720 个沿用快层偏置的物理帧，其来源引用原快照；补偿控制副本从未成为持有提案的来源。没有验证真实在线服务的缓存命中率或推理成本。
- 2,700 个物理帧中未观察到碰撞、硬违规、未知或不可行。这里只能描述夹具。真实轨迹触发的是超时撤销，不是提前撤销；活跃显式意图、P2 保持、时钟/冻结不匹配及禁止续跑另由端口测试覆盖，并非提交了额外实验反馈。[30 项禁网测试](tests.txt)包括新增的 4 项边界测试；未跑全库回归。
- 工程履历：首次启动在生成身份时误将字符串传给 Path 哈希函数，保留[空目录](../../../runs/g6_fixture_20261204_sc1_runner_v1)。没有 runner、物理帧或请求；修正后在 take2 独立目录执行。补充端口测试初稿误把带状态存储的 recorder 当成普通 ExecutionService，修正夹具后通过。只读审计初稿试图从反馈**最终状态**取历史资格，遇到提交后正确变为 held_stale_evidence 的旧 P1；改查原始 feedback_pending 审计事件、画像版本和源窗资格。没有修改运行数据或重跑三个作业。

## 命令及身份

从仓库根目录执行。以下首条命令是已经完成的、创建一次性的工程夹具记录，**不要重跑**。子进程仅可使用本地契约传输。
```sh
env PYTHONPATH=src:. OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261204_g6_sc1_runner_v1/fixture.py
env PYTHONPATH=src:. /opt/anaconda3/bin/python -B docs/verification/20261204_g6_sc1_runner_v1/verify.py
env PYTHONPATH=src:. /opt/anaconda3/bin/python -B -c 'import socket, sys, unittest
def deny(*args, **kwargs): raise RuntimeError("external connection prohibited")
socket.socket.connect = socket.socket.connect_ex = socket.create_connection = deny
sys.path.insert(0,"docs/verification/20261203_g6_confirm_write_v1")
suite=unittest.defaultTestLoader.loadTestsFromNames(["tests.test_g6_sc1_runner","tests.test_g6_sc1","tests.test_remediation_action_execution.ActionExecutionTests","tests.test_remediation_action_execution.IndependentFeedbackTests","test_gate"])
sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())'
shasum -a 256 -c docs/verification/20261204_g6_sc1_runner_v1/SHA256SUMS
shasum -a 256 -c docs/verification/20261204_g6_sc1_runner_v1/raw-SHA256SUMS
python3 scripts/check_route_acceptance.py --before G6
python3 scripts/check_route_acceptance.py
```

下一步仅做 12 个槽位的运行准入：核对历史暴露、正式留出隔离、公开与评价专用输入白名单、工作区一一绑定及预算；另封启动身份和命令。不得把此夹具的方向或损失用来筛选、替换用例或调整阈值。G6 仍进行中，G7 未启动。
