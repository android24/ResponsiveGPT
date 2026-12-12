# 复核命令

在仓库根执行；环境为本地 Python。review.py 为本次有固定时间和输入身份的只读复核，不是通用签发工具。复现时如已有新的覆盖文件或生产路由发生变化，应开新复审而不是覆盖本包。

```sh
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G6
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261208_g6_dev05_pilot_admission_review_v1/review.py
env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B docs/verification/20261208_g6_dev05_pilot_admission_review_v1/review.py | diff - docs/verification/20261208_g6_dev05_pilot_admission_review_v1/decision.json
shasum -a 256 -c docs/verification/20261208_g6_dev05_pilot_admission_review_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py --before G7
git diff --check
```

路由探查时安装禁止网络、子进程和读取前瞻目标的审计钩子，并将 slot_config 替换为触达即报错的哨兵。未执行 execute_batch、正式预检、五臂夹具、账户查询、生产签发或时间预约。G7 检查预期退出码 2，原因是 G6 未 PASS。
