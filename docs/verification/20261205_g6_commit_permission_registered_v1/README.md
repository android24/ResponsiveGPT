---
title: G6 四槽开发结果：偏快目标改善，偏慢目标未写入
lang: zh
template: doc
---

**工程完成 4/4；预注册联合预测未达到（JOINT_PREDICTION_NOT_MET）。** 同一套公开初态和控制器下，允许长期写入只在偏快目标上带来了可观察的冻结行为净改善。偏慢目标没有发生长期写入，两组持平。没有缺失、换样或重跑。

## 两个目标分别发生了什么

| 独立评价器速度目标 | 允许组损失 | 禁写组损失 | D：允许减禁写 | 实际机制 |
|---|---:|---:|---:|---|
| 偏慢 18.380330 m/s | 0.05590149 | 0.05590149 | 0 | NO_WRITE；两臂 900 帧匹配，速度设定始终为 20.880330 m/s |
| 偏快 23.380330 m/s | 0.09860614 | 0.10588809 | −0.00728195 | EXPECTED_SPEED_DIRECTION；前 440 帧匹配，允许组设定升至 21.380330 m/s，禁写组消费同一提案但未升版 |

每槽均为 600 帧适配＋300 帧冻结。主指标是两窗综合偏好损失等权均值，负差有利于允许组。每个目标只比较同目标两臂；不直接横比两个不同目标的损失。一个共享工况、两个目标配对，不估计总体显著性，不声称已适配激进型/保守型真人。

## 为什么不是“双向都有效”

每臂收到 7 条行为反馈（P1）和一次明确澄清（P2）。偏慢允许组的 7 条 P1 中，6 条关于时距，1 条关于增加速度。第 420 帧对应的 P2 问的是是否增加时距，而非期望速度，回答为 0，故未授权持久写入。它不是一次“已经降低速度但行为未变”的试验。偏快允许组有 5 条 P1 指向增加速度，P2 明确同意，最终写入 +0.5 m/s。四槽均未执行 SC1 短期补偿，不把偏快组差异归因于短期补偿。

偏快组并非两窗均改善。首窗（3–12 秒，45 帧）D = −0.021776：允许组的平均车速和时距都更接近目标；次窗（42–57 秒，75 帧）D = +0.007212：车速近乎相同，允许组时距 1.7952 s 比禁写组 1.8493 s 更偏离 2.0 s。首窗 jerk RMS 为 0.2296 对 0.1954 m/s³，两组两窗均未产生 jerk 超限惩罚。偏慢组两窗 D 均为零。

## 安全与用量

每臂观察 900 帧，均为 0 碰撞、0 模拟硬违规、0 未知风险，**各有 1 个不可行帧、2 个约束干预帧**。四臂合计 3,600 个槽内观察帧，不是 3,600 个独立案例，也不证明安全非劣。

共 1,846 次本地替身请求、11,764 个合成 token，0 未对账请求、0 真实 API。完成 1,200 次冻结检查；1,120 项原件哈希与逐槽报告一致。独立进程使用同一冻结评价器从原始轨迹重算，不是独立样本重复。

## 执行与复验

原件：[冻结设计](../../plans/20261205_g6_commit_permission_speed_v1/frozen/manifest.json)、[运行包](../../plans/20261205_g6_commit_permission_launch_v1/release.json)、[一次性授权](../../plans/20261205_g6_commit_permission_launch_v1/authorization.json)、[启动回执](../../../runs/g6_commit_permission_speed_v1/start.json)、[批次终态](../../../runs/g6_commit_permission_speed_v1/batch.json)及[逐目标复算表](result.json)。授权已经消费。以下 authorize、run、record 为实际执行历史，不要重复；已有结果用 reconcile.py check。启动前的检查不再用于已占用的运行目录。

```sh
export PYTHONPATH=src:. OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
py=/opt/anaconda3/bin/python3.12
h=e32e5e62764c293f2b82a929389944bac8e7d5722b93c8db192a7a559e35ae3b
v=docs/verification/20261205_g6_commit_permission_registered_v1
python3 scripts/check_route_acceptance.py --before G6
"$py" -B scripts/run_g6_commit_permission.py check --release-sha256 "$h"
"$py" -B scripts/run_g6_commit_permission.py authorize --release-sha256 "$h" --user-statement '批准按清单 965711ed 和运行包 e32e5e62 顺序执行 4 个 G6 离线开发槽位'
"$py" -B scripts/run_g6_commit_permission.py run --release-sha256 "$h"
"$py" -B "$v/reconcile.py" record
"$py" -B "$v/reconcile.py" check
shasum -a 256 -c "$v/SHA256SUMS"
python3 scripts/check_route_acceptance.py
```

下一步建议只读核查偏慢组 7 个 P1 来源窗口：按时间对照实际速度、时距、反馈维度选择及在当时可见的证据。区分“未提供降低速度的观察依据”和“有可用信号但澄清选错维度”。不根据这四槽修改旧评分、门槛或既有结果，不续跑已用清单。R4 默认不变，G6 继续，G7 未启动。
