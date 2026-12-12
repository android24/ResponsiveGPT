# SC1 离线组件与边界夹具

2026-12-04，G6。按[锁定的三组预注册](../../plans/20261203_g6_sc1_prereg_v1/README.md)实现，未触动其协议、CW1 写入器、生产执行器或 R4 默认。仅限独立组件工程验证。12 个计划槽位均未派发，未初始化真实传输，没有个性化效果、安全非劣或门禁通过的新结论。

[控制适配器](../../../src/responsivegpt/application/g6_sc1.py)接受原生零偏置 checked action。每次实际执行前验证当帧身份，以只读有效快照派生控制副本，同时保留原快照、原决策、控制哈希与来源。沿用公共控制器的方向、双向对比、投影和可行性检查以及原生执行器的末端动作复算，不把副本送入画像写入器。B 校验已到达的 P1 与 R4 窗口回执；C 只使用白名单物理窗口与公开初始设定。首个原生窗口收尾 3.0 秒，预定到达 3.2 秒（源帧 16），控制机会仅 [16,31)。重启、缺帧或撤销不能延长机会。

[评分器](../../../src/responsivegpt/simulation/g6_sc1_score.py)按动作源帧取后状态，计物理误差、jerk RMS 和缺失覆盖；从独立的原始控制检查与仲裁许可复算可执行机会。按正负目标分别比较 A/B/C，联合推荐还需要两坐标均支持及各格完整安全计数。工程夹具只证明实现按规则判读，不证明预注册情境存在合格机会。

**实际核验：** [12 个 SC1 单测](../../../tests/test_g6_sc1.py)，11 个原生执行/反馈回归及 3 个 CW1 回归，限本地确定性非预注册夹具。禁用 socket connect/connect_ex/create_connection。[原始测试输出](tests.txt)，退出码 0。执行命令（仓库根目录）：

```sh
env PYTHONPATH=src:. /opt/anaconda3/bin/python -B -c 'import socket, sys, unittest
def deny(*args, **kwargs): raise RuntimeError("network disabled")
socket.socket.connect = socket.socket.connect_ex = socket.create_connection = deny
sys.path.insert(0, "docs/verification/20261203_g6_confirm_write_v1")
suite = unittest.defaultTestLoader.loadTestsFromNames(["tests.test_g6_sc1", "tests.test_remediation_action_execution.ActionExecutionTests", "tests.test_remediation_action_execution.IndependentFeedbackTests", "test_gate"])
sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())'
```

**下一步，仍不派发：** 把组件只接到离线 runner；在非预注册夹具核对 run/前车身份、首个窗口实际投递及原生 R4 回执、在每个控制步提供当前显式意图/冻结 veto；保留原始 checked 与事实执行分开记录。证实 cache、held bias、恢复、画像提交与冻结分界不能绕过适配器，并从原始日志独立产生配对前缀、后续反馈、全程安全计数及判读输入。本次单测使用构造的回执和仲裁输入，不替代上述集成验收。之后核对历史暴露、12 个独立工作区和输入/命令封存；不得接通付费运行或 G7。
