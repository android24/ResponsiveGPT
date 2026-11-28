# 重构前证据归档

本归档对应源码基线 `0fd71521fcd0877fcbc972a896ac87db5aa34d39`。Git 保留验收登记表、执行日志、验证脚本和评审材料，共从原暂存区选入 656 个文件。327 个脚本路径对应 316 份不同内容；重复内容保留在调用它的批次目录下。[已发布文件与用途](published-files.tsv)

独立归档包含快照时整个 `docs/` 目录以及根目录的历史整理报告，共 166,767 个普通文件。它覆盖全部 126,740 个原暂存文件、47 个基线已跟踪文件和 39,980 个原本未暂存的本地成员。数据库及其 WAL、轨迹、历史源码副本、失败批次、留出输入和 R4 绑定记录均按原路径保存。根目录的私密配置、原始数据集、运行缓存和 NAS 位于归档范围之外。部分历史脚本记录了原机绝对路径，独立复跑这些脚本时需要对应的外部输入。

| 项目 | 值 |
| --- | --- |
| 归档文件名 | `responsivegpt-evidence.tar.zst` |
| 制作机器上的位置，相对仓库根目录 | `.evidence-archives/20261128-pre-refactor-v1/responsivegpt-evidence.tar.zst` |
| 压缩体积 | 3,088,309,610 字节 |
| 文件内容解包体积 | 26,423,105,583 字节，另需文件系统元数据空间 |
| 归档 SHA-256 | `e53e1efcc9db5cbdeabff74eb7541a5539303e5af56fa7bc737855eca35ee9cb` |

Git 中的 [checkpoint.json](checkpoint.json) 记录压缩包和成员清单的独立哈希。[members.sha256.gz](members.sha256.gz) 解压后每行是一项 SHA-256 和仓库相对路径。归档本体单独保存在制作机器上；在另一台机器恢复时，需要另行取得同一压缩包。

## 在干净检出中恢复

使用含本目录的基线分支，在仓库根目录执行。设置 `EVIDENCE_ARCHIVE` 指向取得的压缩包。需要 Python 3.9 或以上版本及支持 Zstandard 的 `bsdtar`。

```sh
EVIDENCE_ARCHIVE="/path/to/responsivegpt-evidence.tar.zst"
python3 -B docs/archives/20261128-pre-refactor-v1/restore.py \
  --archive "$EVIDENCE_ARCHIVE" --destination .
python3 -B scripts/check_route_acceptance.py --before G6
PYTHONPATH=src python3 -B -c 'from responsivegpt.application.g6_window_candidate import method_contract; print(method_contract()["method_hash"])'
```

恢复程序在解包前检查压缩包、清单和目标目录的已有同名文件。内容冲突时会报告路径并退出。内容相同的已有文件保留本机权限。中断后可再次运行相同命令，程序会在结束时重新核对所有成员。独立复核已恢复的目录可运行以下命令。

```sh
python3 -B docs/archives/20261128-pre-refactor-v1/restore.py --verify-only --destination .
```

本快照的预期门禁状态为 G0–G5 PASS、G6 IN_PROGRESS、G7–G8 NOT_STARTED。R4 `method_contract()` 的预期哈希为 `60eaf1d5bfc80d70c75cdf011ed7880c10d7828e60052e15bb68a3ae6276ae9b`。恢复操作只读取历史证据。

## 复现 638 项离线回归

全套测试还读取 16 个历史输入，包括 1 份 DiLu 种子记忆、12 份固定版本的上游参考文件（含许可证）和 3 份评估样本摘要。这些输入保存在主归档旁的 `regression-inputs.tar.zst`，大小 349,776 字节。[补充包元数据](regression-inputs.json) 和 [逐文件 SHA-256](regression-inputs.sha256.gz) 随 Git 发布。

先恢复上面的主归档，再在项目的 CPython 3.12 环境下执行。回归运行器要求输出路径尚未存在。

```sh
REGRESSION_INPUTS="/path/to/regression-inputs.tar.zst"
python3 -B docs/archives/20261128-pre-refactor-v1/restore.py \
  --regression-inputs --archive "$REGRESSION_INPUTS" --destination .
python3 -B scripts/run_remediation_checks.py --all --block-network \
  --output-dir "$(mktemp -d)/full-regression"
```

独立恢复验证先只使用主归档，门禁和 R4 身份通过，全套回归记录了 2 个失败、10 个错误和 1 个跳过。补回 16 个输入后重跑，638 项全部通过，真实网络调用为零。两次运行的 295 个源码哈希均与原基线一致。[恢复核验记录](restore-verification.json)
