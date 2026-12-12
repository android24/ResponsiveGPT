# 实际命令与验收边界

工作目录为仓库根目录。只在本轮新目录生成一次 inventory.json；已封存后只需 check，不要重做 snapshot。

```sh
python3 scripts/check_route_acceptance.py --before G6
python3 -B scripts/audit_g6_development_exposure.py snapshot
python3 -B scripts/audit_g6_development_exposure.py check
python3 -B -c 'import unittest,sys; from scripts.audit_g6_development_exposure import guard; sys.addaudithook(guard); unittest.main(module=None,verbosity=2)' tests.test_g6_development_exposure_audit
shasum -a 256 -c docs/verification/20261205_g6_dev02_exposure_v1/SHA256SUMS
python3 scripts/check_route_acceptance.py
python3 scripts/check_route_acceptance.py --before G7
```

check 重新发现与核对本地运行、准备输入并与完整快照逐字段比较，输入增减或文件身份漂移都会要求复审。snapshot 使用排他创建，不能覆盖历史记录。两者都禁止访问正式池目录、网络、账户配置和子进程。最后一行预期只因 G6 未 PASS 而退出 2。没有执行 prepare、抽样、训练、推理或计费派发。范围不包含对全部开发源码、任意未知命名的数据产品、NAS 的全盘清点。
