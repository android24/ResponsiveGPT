---
title: G6 SC1：个人反馈纠正了仅凭车况选错的方向
template: doc
lang: zh
---

**预注册判读：两个坐标均为 PERSONAL_DIRECTION_SUPPORTED_IN_FIXTURE。** 在两个固定的离线模拟情境中，保持车况不变、反转隐藏偏好，B 组随反馈反转补偿方向，C 组仍选择正向。在负向目标上 B 优于 C；在正向目标上两组持平。这是短期反馈方向的证据，不是对长期风格适配或真实驾驶人效果的验证。

## 预注册结果

A 不补偿，B 按个人模拟反馈补偿，C 只按公开车况纠偏。从预定到达时刻起取 15 帧，计算实际平均时距或速度。主指标是该均值与隐藏目标的绝对误差，越小越好。表中保留四位小数，冻结判读使用未取整值。

| 情境与隐藏目标 | A 误差 | B 误差 | C 误差 | B 比 A 少 | B 比 C 少 |
|---|---:|---:|---:|---:|---:|
| 时距 1.55 s | 0.4214 | 0.3743 | 0.4691 | 0.0471 s | 0.0948 s |
| 时距 2.45 s | 0.4786 | 0.4309 | 0.4309 | 0.0476 s | 0 |
| 速度 20 m/s | 2.0223 | 1.8809 | 2.1637 | 0.1414 m/s | 0.2828 m/s |
| 速度 25 m/s | 2.9777 | 2.8363 | 2.8363 | 0.1414 m/s | 0 |

正负目标等权时，B 相对 C 的平均误差降幅为 0.0474 s 和 0.1414 m/s。两者分别超过预定工程分辨界限 0.01 s 和 0.05 m/s。四个用例的首个原生反馈方向均符合预期且通过资格检查；B、C 在每个用例均执行 15 帧，A 为 0。仅在预先给定维度、同一时钟和可执行动作的条件下解释该结果。[未取整差值、全部动作审计与分项指标](results.json)。

## 收益的边界

- **平顺性有代价。** B 在四格的 jerk RMS 均高于 A。时距负向格为 0.4163 对 0.0032 m/s³；速度负向格为 0.2738 对 0.0010 m/s³。不能把主坐标误差下降写成整体舒适度改善。
- **未观察到冻结期额外收益。** 各用例内，三组在两个预声明冻结窗口的综合损失均相同。每槽各有一次受 CW1 授权的持久写入；写入次数不是短期补偿产生长期收益的证据。
- **安全只作描述。** A/B/C 各计 8 个约束干预帧；三组均未记录碰撞、硬违规、未知或不可行。不据此主张安全非劣。
- **外推受限。** 12 槽是两个公开情境 × 两种隐藏目标 × 三组，不是 12 个独立驾驶人。按预注册不对这批确定性帧计算总体显著性或置信区间。未检验真实模型、真人反馈、自然交通数据集效果或跨人群泛化。

## 执行与复算

批准的[清单](../../plans/20261205_g6_sc1_dispatch_v2/manifest.json) SHA-256：`e53318fee139760f0871c0eb8290fae8971448ba46ab700daf7c88e95ffc3604`。完成 12/12 槽，共 10,800 帧，无重试、替换或提前截短。[授权原件](../../plans/20261205_g6_sc1_dispatch_v2/authorization.json)、[单次启动记录](../../../runs/g6_sc1_direction_diagnostic_v2/start.json)、[逐槽运行判读](../../../runs/g6_sc1_direction_diagnostic_v2/batch.json)均保留。该清单已使用，不可续跑或再次授权执行。

本地替身调用 5,568 次（3,336 次聊天、2,232 次嵌入），合成 token 35,592，真实 API 调用 0。共核对 3,600 个冻结帧的状态。独立启动的[只读复算](../../plans/20261205_g6_sc1_dispatch_v2/postrun-review/review.json)与全部运行时槽位报告、最终判读一致；这是同一份数据的复算，不是独立样本重复。[对账脚本](reconcile.py)按槽核对 3,348 份原始文件的集合和 SHA-256。

以下为已执行命令。authorize、run 和新建报告命令均为历史记录，不要重复。当前可用最后两条做只读复核。

```sh
export PYTHONPATH=src:. OPENBLAS_NUM_THREADS=1
py=/opt/anaconda3/bin/python
p=docs/plans/20261205_g6_sc1_dispatch_v2
v=docs/verification/20261205_g6_sc1_registered_results_v2
d=e53318fee139760f0871c0eb8290fae8971448ba46ab700daf7c88e95ffc3604
python3 scripts/check_route_acceptance.py --before G6
"$py" -B scripts/run_g6_sc1_registered_v2.py authorize --sha256 "$d" --user-statement '批准按清单 `e53318fe` 顺序执行 12 个 G6 离线槽位'
"$py" -B scripts/run_g6_sc1_registered_v2.py run --sha256 "$d"
"$py" -B scripts/review_g6_sc1_batch.py --manifest "$p/manifest.json" --sha256 "$d" --new-report "$p/postrun-review"
"$py" -B "$v/reconcile.py" record
"$py" -B "$v/reconcile.py" check
shasum -a 256 -c "$v/SHA256SUMS"
```
