---
title: G6：同一条澄清，只改变长期写入权限
lang: zh
template: doc
---

**工程验收通过；长期收益未获验证。** 在同一个已曝光的非注册速度夹具上，允许组实际写入，禁写组仅消费同一提案。两臂的物理和推理历史在首次提交前相同，短期个人反馈补偿均正常执行。此处不是测量驾驶风格适配效果的新样本。

## 只改哪一步

[新适配器](../../../src/responsivegpt/application/g6_persistent_write_contrast.py)仅接受新建的离线 SC1 B 速度研究。保留原生 R4 资格检查、CW1 单次 P2 澄清、快慢路径及控制器。允许组调用原提交器。禁写组在单次原生事务里设置 SQLite 临时触发器，只拦截画像值/版本的实际更新；不是事后把已改过的画像恢复原值。禁写回执、证据消费及审计在同一事务中提交，冻结后不允许通过保留的提交引用写入。

暂时意图、零方向、达到参数边界、重复证据、无效提案和中途回滚均保留原有语义。未改写封存的提交器、CW1、SC1 或生产入口；未增加可执行四槽清单。

## 两组各 900 帧

| 核查 | 允许写入 | 禁止写入 |
|---|---|---|
| 第 0–379 帧的控制、物理后果、可见历史 | 与禁写组相同 | 与允许组相同 |
| SC1 B 个人反馈短期补偿 | 第 16–30 帧，共 15 帧 | 相同 |
| 适配反馈和获准提案 | 8 条，含一条 P2，速度 −0.5 m/s | 同一 P2、同一提案哈希；不重复澄清 |
| 第 380 帧开始使用的长期速度设定 | 18.5 → 18.0 m/s，版本 1 | 始终 18.5 m/s，版本 0 |
| 回执 | committed | would_write，未产生成功写入回执 |
| 冻结检查 | 300/300；新旧提交引用均拒绝 | 300/300；新旧提交引用均拒绝 |
| 非注册夹具两窗等权损失 | 0.072454 | 0.065734 |

两臂各 278 次本地聊天替身、186 次本地嵌入替身，真实 API 为零。对照从同一份公开配置及独立模拟评价目标各自启动，未复制旧轨迹、缓存、回答或适配画像。注册槽位执行 0/4，旧十二槽没有重跑。

## 工程通过不等于改善

已知工况里，允许组减禁写组的冻结综合损失是 **+0.006720**，正数表示较差。首窗速度损失轻微降低（0.171773 对 0.175000），但时距损失升高（0.043546 对 0.022222）。次窗速度损失几乎相同，时距损失仍较高。两窗均无 jerk 超限惩罚。这是单个已曝光夹具的描述，不更换指标，不估计显著性或安全非劣。

## 复验与下一步

[逐臂核验与 561 份原件摘要](engineering-review.json)关联独立运行身份、评价窗口、反馈回执、画像版本与逐帧记录。[只读核验器](verify.py)校验原始记录哈希；前缀比较包括 380 帧执行、76 个快层输入及 44 个慢层任务。仅去除机器到达时间与运行编号；含运行编号的慢层证据摘要先与本臂原件核对，再按语义比较。另核对全程所有控制/快层快照、慢层快照和冻结画像，没有将被拦截的设定作为有效画像使用。

实际命令如下。fixture.py 和 record 仅供溯源，不要重跑；已有产物用 check。27 项针对性测试通过，未跑全工程测试。

```sh
v=docs/verification/20261205_g6_commit_permission_v1
py=/opt/anaconda3/bin/python3.12
export PYTHONPATH=src:. PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
python3 scripts/check_route_acceptance.py --before G6
"$py" -B "$v/fixture.py"
"$py" -B -m unittest tests.test_g6_persistent_write_contrast tests.test_g6_sc1_runner tests.test_g6_sc1 tests.test_g6_sc1_batch_v2 -q
"$py" -B "$v/verify.py" record
"$py" -B "$v/verify.py" check
shasum -a 256 -c "$v/SHA256SUMS"
python3 scripts/check_route_acceptance.py
```

原始结果位于 [工程夹具运行目录](../../../runs/g6_engineering_commit_permission_v1/)。下一步按[四槽草案](../../plans/20261205_g6_persistent_write_contrast_draft_v1/README.md)准备新开发输入并查重，冻结两种相反目标、运行次序、预算与失败/缺测判读。正式留出不用；另行批准离线清单后才可执行。保持 R4 默认，G6 进行中，G7 不启动。
