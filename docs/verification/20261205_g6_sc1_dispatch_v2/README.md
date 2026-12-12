# SC1 v2 顺序执行准入

2026-12-05。结论是 **ADMISSION_PASS / NOT_AUTHORIZED**，而非 G6 整阶段通过或科学结论。[准入输出](admission.txt)与[冻结的十二槽清单](../../plans/20261205_g6_sc1_dispatch_v2/manifest.json)绑定同一完整 SHA。历史可追溯输入 45 个目标、135 个物理情境，保留池 256/768；注册输入与两者均无交集。正式协议未冻结，G7 未启动。

**实机交接检验。** 在全新的[非注册工作区](../../../runs/g6_fixture_20261205_sc1_ordered_handoff_v2)使用一个此前已暴露的 H 工程输入，仅为测试新入口，不宣称是独立样本。第一槽真实执行 900 帧；关闭子进程和工作区后，复核原始动作、反馈、快照和冻结，再封存 [279 个原始文件的逐文件摘要](../../../runs/g6_fixture_20261205_sc1_ordered_handoff_v2/probe-00/raw-sha256.json)。第二槽回调先核对第一槽已持久化 VERIFIED，再在构造第二个研究实例前主动注入测试异常。最终[批次状态](../../../runs/g6_fixture_20261205_sc1_ordered_handoff_v2/batch.json)为 VERIFIED / ENGINEERING_FAILURE / 其余十槽 NOT_STARTED；只有一个实际研究工作区。该 STOPPED 是预期故障测试，不是注册批次失败。[只读复算](probe-review.json)与原件一致。

**控制流检验。** [32 项定向测试](tests.txt)通过，其中 7 项覆盖新入口。包含前一槽物理前缀不匹配时不启动第三槽、负效应时仍逐槽完成合成网格、捕获中断、拒绝二次启动、缺少授权、换摘要绕不过原设计、源代码漂移和云端配置。合成网格不是 12 个实跑；未跑全库。运行器、既有评分器和历史原件不改。新代码仅编排离线派发和审计。相关代码/环境/输入或历史暴露改变后须重新准入，不能复用此凭据。

**实际命令。** 仓库根目录下执行；exercise、prepare 是已完成的一次性动作，不应重跑。check 均为只读。没有对注册批次执行 authorize 或 run。

```sh
export PYTHONPATH=src:. OPENBLAS_NUM_THREADS=1
py=/opt/anaconda3/bin/python
v=docs/verification/20261205_g6_sc1_dispatch_v2
cli=scripts/run_g6_sc1_registered_v2.py
d=e53318fee139760f0871c0eb8290fae8971448ba46ab700daf7c88e95ffc3604
python3 scripts/check_route_acceptance.py --before G6
"$py" -B "$v/probe.py" exercise
"$py" -B "$v/probe.py" check
"$py" -B -m unittest -v tests.test_g6_sc1_dispatch_v2 tests.test_g6_sc1_batch_v2 tests.test_g6_sc1_admission tests.test_g6_sc1_runner tests.test_g6_sc1
"$py" -B "$cli" prepare
"$py" -B "$cli" check --sha256 "$d"
shasum -a 256 -c "$v/SHA256SUMS"
python3 scripts/check_route_acceptance.py
```
