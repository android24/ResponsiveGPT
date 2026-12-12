# 离线复算

以下命令从工作树根目录执行。ARCHIVE 是原始开发档案根，不是输出目录。audit.py 以独占创建方式写结果，不覆盖已封存文件。运行 verify.py 会在临时目录重跑，并与已保存的 lineage.json 逐字节比较。

```sh
export ARCHIVE='/Users/gongfujun/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT'
export BUNDLE=docs/verification/20261129_g6_planning_trace_v1
export PYTHONDONTWRITEBYTECODE=1
python3 scripts/check_route_acceptance.py --before G6
/opt/anaconda3/bin/python "$BUNDLE/verify.py" "$ARCHIVE"
PYTHONPATH=src:tests /opt/anaconda3/bin/python -m unittest tests.test_w5_reasoning_integration tests.test_remediation_snapshot_integration tests.test_planning_freshness tests.test_planning_quality_audit
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

最后一条预期退出码为 2，理由只应为 G6 尚未 PASS。首次生成最终证据的命令为：

```sh
/opt/anaconda3/bin/python "$BUNDLE/audit.py" "$ARCHIVE" "$BUNDLE/lineage.json"
```

历史内容来自冻结开发队列及逐文件 SHA-256 清单。SQLite 主库及非空 WAL 一起读取；需要恢复索引时只使用临时副本。请求在生产适配器发往传输层前截获。未创建 SDK 客户端，且生成证据的进程禁止创建 socket。

离线重放验证归档模型输出在原控制器下的执行结果，不重建模型的内部思维，也不生成新的对照结果。与上一轮偏好审核不同，此处没有“有规划/无规划”的已观测配对。
