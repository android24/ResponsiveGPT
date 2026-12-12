# DEV-05 本机操作：计划 fb4efeb1

适用版本：2026-12-10，当前工作树。仅限负责人本机交互终端。本文不是已签发授权；不要传送私钥、口令或 .env。请不要用 12 月 9 日的旧账本，也不要在测试目录中启动。

## 准备终端（不签发、不调用模型）

```zsh
cd "$HOME/.codex/worktrees/1441/ResponsiveGPT"
g6() {
  env PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 /opt/anaconda3/bin/python -B \
    -m responsivegpt.interface.g6_dev05_operator "$@" \
    --env-file "$HOME/Documents/Obsidian Vault/Papers/202606/ResponsiveGPT/.env"
}
batch=g6_dev05_fb4efeb1_01
g6 check --probe
```

返回 `PUBLIC_PLAN_ONLY`、三把公钥 `MATCH`、五项主机检查 `PASS`，并核对下方的完整清单摘要。若不一致请停止。探测只查询本地 Ollama 模型元数据和固定网关的无凭据 HEAD，不证明付费请求一定可用。去掉 `--probe` 可完全离线检查。工作树配置完整时可去掉整个 `--env-file` 选项。

## 签发（不启动）

仅在能连续使用机器 5 小时、确认本批资金和计费条件时执行。窗口从本命令展示的时间开始，不因解锁、等待或中断而延长。10 槽按两个单位各五臂串行，整批最多 6,000 次尝试、2,000 万 token。按每百万输入/输出 1.75/14 美元保守记账，单槽 18.56、单单位 92.77、整批 185.53 美元；不是供应商实际结算硬上限。

```zsh
g6 issue "$batch" --plan-sha256 fb4efeb148ba7a6627463290f26a8dfbb060b233e4473b1cf3713fc127feaed7 --start now
```

核对显示内容后在本机按提示确认和解锁签发密钥。只有返回 `ISSUED_NOT_STARTED` 才能继续。记下此次输出的 `release_sha256` 和过期时间。可用 `g6 check "$batch" --probe` 复核未使用的签名与账本。不要把清单或账本摘要当成执行授权摘要。

## 启动（会产生费用）

同一终端中，将下方占位符替换成刚才打印的完整 `release_sha256`。默认使用两个角色专属目录中的 `enrollment.encrypted.pem` 和 `evaluator.encrypted.pem`。若实际文件名不同，增加 `--enrollment-pem 文件名 --evaluator-pem 文件名`，只传文件名。要求加密的 Ed25519 PKCS#8 PEM，目录和私钥仅账户本人可访问，不能使用链接。

```zsh
g6 start "$batch" --release-sha256 '<本次签发的64位摘要>'
```

按提示分别解锁登记、评价密钥各一次。首错停止，保留失败及未决；开始后不允许恢复或补跑。状态见 `runs/$batch/batch-status.json`。如签发或启动中断，保留目录和错误记录，不要删除账本、自动换批重试或重复启动。未签发、未启动和合成回归都不能算作真实开发结果。
