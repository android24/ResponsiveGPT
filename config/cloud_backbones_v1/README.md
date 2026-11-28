# 当前完整执行链的三个命名云端底座

这些公开配置不含凭据；账号继续从原本的本地私密配置读取，不覆盖PRIMARY/CHEAP或其他历史配置。三模型的.env设置、覆盖顺序、离线配置检查及prepare→run完整命令见[配置与运行指南](../../docs/configuration/cloud-backbones.md)。

`.env`中的CLAUDE_MODEL/CLAUDE_PROFILE、QWEN_MODEL/QWEN_PROFILE、DEEPSEEK_MODEL/DEEPSEEK_PROFILE由标准prepare入口实际读取，模型/profile漂移会在运行时拒绝。共享JIEKOU_API_KEY/JIEKOU_BASE_URL；Claude另用同源ANTHROPIC_BASE_URL；embedding版本用OLLAMA_EMBED_DIGEST固定。先离线检查，再在新目录冻结manifest，最后显式运行，不需要复制任何密钥到公开配置。

| 配置 | 模型ID | 传输与声明的推理设置 |
|---|---|---|
| claude_sonnet55.json | claude-sonnet-5-5 | 原生Anthropic Messages；between_tools、medium effort；不传temperature |
| qwen38_27b.json | qwen/qwen3.8-27b | OpenAI兼容；chat_template_kwargs.enable_thinking=false；temperature=0.4 |
| deepseek_v4pro.json | deepseek/deepseek-v4-pro | OpenAI兼容；thinking.type=disabled；temperature=0.4 |

它们是不同模型的实际生成配置，不能称完全相同的内部推理预算。所有角色共用选定底座，embedding与公共KB保持原先身份。模型内部推理不是独立用户真值；响应中的隐藏推理不进入偏好学习或评价。

运行前必须在新目录冻结公开manifest、独立evaluation-inputs、源代码身份与有限预算。manifest.binding增加backbone_profile（上述JSON完整内容）和native_endpoint：Claude使用与已配置provider同源的/anthropic身份，其他模型为null。模型名、传输、生成设置、允许的reported_model映射与实际输出限额均参与请求/缓存身份。schema示例在本次验收目录的各模型pilot-public-manifest.json中。

实际入口仍为：

```bash
python -m responsivegpt.interface.run_cloud_pilot \
  --manifest /absolute/path/to/new/pilot-public-manifest.json \
  --run-slot A_constant \
  --targets-json /absolute/path/to/new/evaluation-inputs.json \
  --authorized
```

现有CLI保持小规模硬上限与单次使用目录，不自动重试、切换模型或恢复unknown请求。不要对已封存目录执行上述命令；后续正式研究需按G6准备匹配基线、规模、划分和预算并冻结协议。新增底座接入或技术完成不等于泛化结论。

本次原始证据与每模型实际状态：docs/verification/20261108_multimodel_integration_v1/README.md。只对完成的模型标真实闭环PASS；发生未知响应的模型单独保留HOLD，不拿另一个底座的成功覆盖它。
