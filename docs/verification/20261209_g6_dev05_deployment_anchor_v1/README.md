# 部署公钥核对：匹配

2026-12-09T00:08:47+08:00，从运行机的系统路径读取公钥，使用原生部署验证器与项目负责人提供的完整指纹比对。退出码 0；文件 32 字节，root 持有，权限 0444；目录 root 持有，权限 0755。原始命令与输出见 [receipt.json](receipt.json)。未打开用户私钥目录、索取口令、签名、运行模型或查询账户。本项只证明系统安装的公钥与负责人给定的指纹相符，不证明对私钥的持有，也不验证到资或占用窗口。DEV-05 HOLD，G7 未启动。

## 接下来只交接两份公钥

登记端用自己的密钥签槽位登记；独立评价端用另一把密钥签就绪证明。已有密钥时直接交接各自的 **32 字节 Ed25519 原始公钥**，不重新生成。给出两份公开文件的绝对路径及各自签名端记录的 SHA-256 即可；远程签名端只交接公钥副本及指纹，不交接私钥。不能用部署公钥充当其中之一。这个步骤不需要 sudo，也不开始计时。

若尚无密钥，可在**对应角色自己的签名端**本机终端执行下面的可选示例；登记端设 `role=enrollment`，评价端设 `role=evaluator`。示例针对本项目的 macOS/Anaconda 安装，目录必须是首次创建，每个角色分别保管口令与加密备份，不要在共享工作区生成私钥。不同密钥本身不证明操作系统级隔离。

```sh
(
  set -eu
  set -o pipefail
  umask 077
  role=enrollment  # 在独立评价端改为 evaluator
  case "$role" in enrollment|evaluator) ;; *) exit 1 ;; esac
  dir="$HOME/.responsivegpt-dev05-$role"
  mkdir -m 700 "$dir"  # 已存在即停，不覆盖、不重试生成
  cd "$dir"
  /opt/anaconda3/bin/openssl genpkey -algorithm ED25519 -aes-256-cbc -out key.encrypted.pem
  /opt/anaconda3/bin/openssl pkey -in key.encrypted.pem -pubout | /opt/anaconda3/bin/python -B -c 'import sys; from cryptography.hazmat.primitives.serialization import load_pem_public_key; key=load_pem_public_key(sys.stdin.buffer.read()); open(sys.argv[1],"xb").write(key.public_bytes_raw())' "$role.pub"
  shasum -a 256 "$dir/$role.pub"
)
```

此示例未在真实签名端代执行。若中途失败，保留目录，不覆盖、不发送 `key.encrypted.pem`。核对两个公开文件与部署公钥两两不同之后，再按[既有交接顺序](../../plans/20261208_g6_dev05_issuer_handoff_v1/README.md)核对批次资金、放行及新的五小时窗口。无需重新运行部署 setup。
