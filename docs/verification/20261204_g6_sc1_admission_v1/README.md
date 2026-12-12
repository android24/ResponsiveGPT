# SC1 十二槽准入核查（未派发）

**结论：HOLD。** 预注册用例在本次审计范围内未见复用，可以保留原设计。不接受把单工况工程夹具改名为十二槽实验。G6 仍在开发，不能从本核查判断短期个人反馈比车况纠偏更有效。

| 核查 | 结果与边界 |
|---|---|
| 历史暴露 | 按三个目标坐标的完整数值、前车程序与四维物理初态分别取既定指纹，不用槽名、用户或种子判新。4 个目标与 6 个情境对已发现的 44 个历史目标、132 个历史情境均为零交集。组内配对重复是设计要求。 |
| 保留候选池 | 复核原 manifest 与成员；256 个候选目标、768 个情境均与本批不重叠。只用于排除；没有运行留出集，不等于正式样本量或 G7 冻结。 |
| 输入分工 | H、V 各只有一份公开配置，对面的两种隐藏目标及 A/B/C 共用。所有槽使用同一公开用户别名。受控回应器和评价器独占完整目标；期望符号不进入调用。C 的方向只读预定坐标、公开设定和 15 帧公开物理投影。B 可以读经 R4 回执验证、已经到达的 P1，不能读目标。 |
| 工作区与预算 | 12 个槽各绑定一条不含用例名的工作区路径；批根目录不存在，未创建。每槽 600 帧适配＋300 帧冻结、最多 1,200 次本地替身请求、300 万合成 token。整批 10,800 帧、14,400 次本地请求、3,600 万合成 token **均为上限，不是消耗**。真实调用 0，不重试、不补样。 |

**阻止首跑的两个工程条件：**

1. [SC1 接线](../../../src/responsivegpt/application/g6_sc1_runner.py)把含随机所有权 UUID 的 binding 一并哈希进 reactive cache namespace。没有发现目标值、期望符号或实验槽名进入该键；问题是它仍依赖运行身份。应把日志/回执的所有权与语义缓存命名分开，保留每槽独立物理缓存。用相同公开输入、不同 UUID 的非注册单测验证；不得改旧 runner 封存件后仍沿用旧身份。
2. [上一轮 verify.py](../20261204_g6_sc1_runner_v1/verify.py)专门验证速度夹具，包括 C 正向、一次 P2 提交和同组首个 P1 相同等预期。不能把这些断言搬到隐藏目标相反、可能未激活的用例上。[计分组件](../../../src/responsivegpt/simulation/g6_sc1_score.py)已存在；还需批次入口把原始回执、跨臂和跨目标的决策前物理前缀、独立机会复算与计分组件连接。应在非注册数据上验证：工程错停后续并保全记录；未激活、相反效应、碰撞导致截短或缺测按协议报告，不能为科学反例重试。随后另封可执行命令和新源码/环境身份。本次只绑定构造调用签名，明确保留 `dispatch_command=null`，不提供绕过命令。

**证据范围。** [结构化快照](admission.json)仅供调度审计与评价侧读取，不能整份传入方法。扫描当前工作树及主检出 `docs/verification`、`docs/plans`、`runs` 中的纵向配置、目标、关联 study 与已准备计划；另并入两个已哈希的历史指纹索引。历史索引声明的 1,067 个唯一路径按摘要从主检出核回，重复来源不增加样本量。保留池包含原始候选，在比较后只输出数量、交集与预注册输入自身的指纹。这里的“未复用”指这些可追溯输入，不是全 NAS、任意早期轨迹或未归档内存实验的穷尽性证明。不对注册工况做轨迹预演、方向预测或效果筛选。

**复核命令。** 从当前工作树根目录运行；记录命令只创建一个新报告，不建实验目录，重放用 `--check`。先前的系统 Python 版本不支持项目类型注解，改用以下解释器；首次预检遇到工作树缺少保留池 README，按同一封存摘要从主检出只读核回，没有改写历史原件。

```sh
d=docs/verification/20261204_g6_sc1_admission_v1
archive='/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT'
env PYTHONPATH=src:. /opt/anaconda3/bin/python -B scripts/audit_g6_sc1_admission.py --archive "$archive" --record "$d/admission.json"
env PYTHONPATH=src:. /opt/anaconda3/bin/python -B scripts/audit_g6_sc1_admission.py --archive "$archive" --check "$d/admission.json"
env PYTHONPATH=src:. /opt/anaconda3/bin/python -B -m unittest -v tests.test_g6_sc1_admission tests.test_g6_sc1_runner tests.test_g6_sc1
python3 scripts/check_route_acceptance.py --before G6
python3 scripts/check_route_acceptance.py
shasum -a 256 -c "$d/SHA256SUMS"
```
