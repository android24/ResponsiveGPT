# 三个云端模型：.env配置、准备与完整执行

本入口用于公开受控仿真的小规模接入复核。三个模型共用当前接口平台账号；不自动发起推理、不切换模型、不恢复旧UNKNOWN请求。正式效果/泛化比较仍按G6—G7门禁。

## 1. 凭据与模型分别写在哪里

当前推荐直接维护项目根目录 `.env`。它被Git忽略；现有真实密钥保留在本机，下面只列公开字段。

```dotenv
# 已有共享平台凭据：填自己的值，不要复制进报告、Git或聊天
JIEKOU_API_KEY=<本机已有平台密钥>
JIEKOU_BASE_URL=https://api.jiekou.ai/openai

CLAUDE_MODEL=claude-sonnet-5-5
CLAUDE_PROFILE=config/cloud_backbones_v1/claude_sonnet55.json
ANTHROPIC_BASE_URL=https://api.jiekou.ai/anthropic

QWEN_MODEL=qwen/qwen3.8-27b
QWEN_PROFILE=config/cloud_backbones_v1/qwen38_27b.json

DEEPSEEK_MODEL=deepseek/deepseek-v4-pro
DEEPSEEK_PROFILE=config/cloud_backbones_v1/deepseek_v4pro.json

OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_EMBED_MODEL=nomic-embed-text
OLLAMA_EMBED_DIGEST=0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f
```

这里使用接口平台的 `JIEKOU_API_KEY`，不是Claude、Qwen、DeepSeek官网各自的key。`ANTHROPIC_BASE_URL`是同一平台的原生Messages地址，须与配置的provider同源。Ollama digest是公开模型版本摘要，不是密钥；模型更新后应从本机 `/api/tags` 获取该模型的完整digest，重新生成manifest。运行会在任何云端推理前验证实际安装版本。

`.env.example`是dotenv模板，复制为`.env`；`config/accounts.example.json`是另一种JSON账号模板，只能复制为`config/accounts.local.json`。不要把dotenv内容直接复制到JSON文件。

## 2. 实际读取顺序与职责

有效配置优先级由低到高为：`.env` → `config/accounts.local.json` → 当前进程环境变量。JSON文件内先读`local`，再由`active`账号覆盖。**空字符串也会覆盖低优先级的值**；只使用`.env`时，不要再放置带空密钥占位符的active账号配置。配置采用独立`KEY=value`行；注释放在单独一行。

| 设置 | 实际消费者 | 作用 |
|---|---|---|
| `JIEKOU_API_KEY` / `JIEKOU_BASE_URL` | account_config → cloud_settings → SDK | 共享完整凭据/地址对；不混用其他平台账号 |
| `CLAUDE_MODEL` / `CLAUDE_PROFILE` | prepare_cloud_pilot → configured_profile | 选择Claude并校验模型与公开profile一致 |
| `QWEN_MODEL` / `QWEN_PROFILE` | 同上 | 选择Qwen并固定其生成设置 |
| `DEEPSEEK_MODEL` / `DEEPSEEK_PROFILE` | 同上 | 选择DeepSeek并固定其生成设置 |
| `ANTHROPIC_BASE_URL` | prepare和运行时cloud_settings | Claude原生Messages地址；Qwen/DeepSeek不走该地址 |
| `OLLAMA_BASE_URL` / `OLLAMA_EMBED_MODEL` / `OLLAMA_EMBED_DIGEST` | prepare与运行前本机预检 | 固定实际embedding服务、模型和版本 |
| `PRIMARY_MODEL` / `CHEAP_MODEL` / `FALLBACK_MODEL` | 原有入口 | 不选择这三个命名底座；本入口不会隐式fallback |

现有历史`CHEAP_MODEL=gpt-4o-mini`曾在该服务商返回MODEL_NOT_FOUND，未用于这三个底座。修改它不等于切换本入口的模型。

公开profile定义实际传输与生成参数：Claude为between_tools/medium且不传temperature；Qwen使用chat_template_kwargs.enable_thinking=false；DeepSeek使用thinking.type=disabled。这些设置与模型名、endpoint、输出上限一起参与请求/缓存身份。它们不能称为完全相同的内部推理预算。

## 3. 先离线检查有效配置

在项目根目录，使用已安装项目依赖的解释器：

```bash
PYTHONPATH=src /opt/anaconda3/bin/python -m responsivegpt.interface.prepare_cloud_pilot --backbone claude --check-config
PYTHONPATH=src /opt/anaconda3/bin/python -m responsivegpt.interface.prepare_cloud_pilot --backbone qwen --check-config
PYTHONPATH=src /opt/anaconda3/bin/python -m responsivegpt.interface.prepare_cloud_pilot --backbone deepseek --check-config
```

该步骤不联网、不推理、不生成账单，只输出有效模型、profile路径/摘要、公开endpoint身份、embedding版本及“凭据已配置”布尔值，不输出key。入口自动读取配置，无需导出整个`.env`。

## 4. 从.env生成新manifest，再显式运行

下面以Claude为例。另两个模型将`--backbone`和输出目录分别改为`qwen`、`deepseek`。每次复核使用新的批次目录；曾发送请求的目录和封存目录不能重复使用。

```bash
PYTHONPATH=src /opt/anaconda3/bin/python -m responsivegpt.interface.prepare_cloud_pilot \
  --backbone claude \
  --output-dir data/runs/envcheck_YYYYMMDD_HHMM/claude \
  --targets-json config/cloud_pilot_targets.example.json \
  --max-frames 30 --max-attempts 40 --max-tokens 110000 \
  --authorized
```

prepare不联网、不推理。它读取.env和公开profile，检查隐藏模拟目标的用户/量纲，写入不可变的`pilot-public-manifest.json`、独立`evaluation-inputs.json`和无密钥`configuration-check.json`。示例目标属于已曝光的开发模拟素材，不能作为正式留出。

运行前执行依赖门禁：

```bash
python3 scripts/check_route_acceptance.py --before G5
```

只有依赖通过且该次调用已获实际授权，才执行：

```bash
PYTHONPATH=src /opt/anaconda3/bin/python -m responsivegpt.interface.run_cloud_pilot \
  --manifest data/runs/envcheck_YYYYMMDD_HHMM/claude/pilot-public-manifest.json \
  --run-slot env_recheck \
  --targets-json data/runs/envcheck_YYYYMMDD_HHMM/claude/evaluation-inputs.json \
  --authorized
```

`--authorized`不能代替实际用户授权，也不授权全量矩阵。默认每模型30帧、40次全角色attempt、110000个known+reserved tokens、360秒wall上限；HTTP超时45秒、输出上限2048、3次已知无效响应即停止新发送。`LLM_MAX_RETRIES`等历史入口变量不会打开本入口的自动重试。源时间在模型IO时暂停。

准备后若修改.env中的模型名或公开profile，运行会拒绝与冻结manifest不一致的设置，须重新准备新目录。凭据不写入manifest或缓存身份。

## 5. 怎样判断整个流程跑通

检查新目录中：

1. `configuration-check.json`：有效模型、profile与目标隔离检查一致，`inference_calls=0`属于准备阶段。
2. `*.embedding-preflight.json`：实际安装embedding版本匹配。
3. `runs/env_recheck/requests.sqlite`：快层、规划、偏好与检索均有原始账本；失败和unknown保留。
4. `summary.json`与完整`trajectory.jsonl.gz`：`technical_complete=true`、source_frames达到计划数，真实env.step消费最终动作。
5. `preferences.sqlite`、慢任务和轨迹：合法反馈产生经校验提交，且后续控制读取新画像；只看到JSON或画像文件存在不足以证明全链路完成。

本机推理预检失败、HTTP连接/超时、模型身份变化、无效/截断响应、usage缺失或预算停止都要单独报告。UNKNOWN不是零费用，也不是已成功；不得靠换模型、重发旧attempt或删除失败得到“通过”。原生连接错误的后续记录会附连接异常类型，避免只剩笼统Connection error。

本轮用户再次要求复核流程，使用新的env-recheck模拟用户及brake_recover上下文，是独立的新任务；上轮Claude旧UNKNOWN不恢复、不重发、不清reservation。新旧费用合并保守核对，旧失败不会被新成功改写。

当前复核证据入口：docs/verification/20261108_env_flow_recheck_v1/README.md。工程流程通过仍不代表偏好收益、安全非劣或跨模型泛化获得支持。
