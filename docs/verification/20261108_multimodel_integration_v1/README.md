# 三个命名基础模型接入与真实检查

复核时间：2026-11-08T17:05:15.541457+08:00。**三个底座的主线接入代码及离线行为验证完成；真实完整闭环2/3通过，Claude保持HOLD_UNRESOLVED。**

用户已明确授权Claude Sonnet 5.5、Qwen3.8-27B和DeepSeek V4 Pro的主线接入。本次只做公开KB与受控P2开发场景兼容检查，三个模型各预定30帧（6秒源时间），不是匹配强基线或正式泛化实验。G6—G8及C1—C5不因此完成。

| 模型 | 真实状态 | 实际源帧 | 合法快/规划/偏好响应数 | 画像新版本 | wall秒 |
|---|---|---:|---|---:|---:|
| claude-sonnet-5-5 | HOLD_UNRESOLVED | 1 | {'reactive': 1} | 0 | 11.7 |
| qwen/qwen3.8-27b | PASS | 30 | {'reactive': 6, 'planning': 3, 'preference': 1} | 1 | 74.4 |
| deepseek/deepseek-v4-pro | PASS | 30 | {'reactive': 6, 'planning': 3, 'preference': 1} | 1 | 54.9 |

三模型合计53次推理attempt，其中云端22、本机embedding 31；已知73926 token、保留reservation 33418，合计107344，低于本轮180次/450000 token上限。该预算是本轮新的有界授权，不使用上一轮剩余额度；预留值不是实际账单。源时间在IO期间暂停，wall时间不解释为实时控制性能。

Claude首个原生快层响应有效并执行了1源帧；首次慢层规划调用于dispatch后出现APIConnectionError，没有响应/usage回执，账本状态UNKNOWN。原run按规则停止，实际已执行帧与未完成postwork分别保留，未把失败记成语言无效或零费用。没有重发、切换模型、覆盖目录或用Qwen/DeepSeek结果代替Claude。现有集成没有该请求的服务商回执/只读对账接口，故目前不能确认是否处理/计费；需要对账后再定义后续新版本验证，不能据此声称三个底座真实验收全部完成。详见[未对账请求](unresolved-requests.json)。

Qwen和DeepSeek分别完成30帧完整RAG→快层→数值检查→实际env.step，以及独立反馈→慢提案→验证→原子提交；两个模型均产生1个经校验的新画像版本。所有反馈held/pending、末端删失和不完整评价窗保留。这是协议/执行兼容证据，没有强对照、充分独立样本或正式留出，不能称跨模型效果泛化。

新公开配置位于config/cloud_backbones_v1。Claude走原生Messages，声明between_tools/medium，不传temperature；Qwen声明chat_template_kwargs.enable_thinking=false；DeepSeek声明thinking.type=disabled。实际生效请求、原始模型报告与全部usage留账，配置差异进入缓存身份；三角色用相同底座，embedding和既有方法/安全数值不变。第三方provider的reported_model不是权重真实性的密码学证明。

545离线回归通过，原534测试方法不删不改，新增11项覆盖三个底座的载荷/身份、真实协议解析、未知用量、拒绝重发、缓存隔离与完整应用链。14类当前源码真实进程退出/恢复及原四run各10000实际执行帧已实读；旧CLI四run各10000帧保留实际source。公共默认wire生命周期经完整AST等价证明连接到旧证据，没有把旧轨迹改名为新源码运行。13份已封存manifest的55820个成员逐hash不变。

G0—G5基础路线及原17F/6A按当前源码返验PASS/VERIFIED；G5中的旧GPT600帧仍保留原source，通过默认行为等价桥接引用，并非宣称本轮重跑。新增底座状态单列：Qwen/DeepSeek PASS，Claude HOLD。G6—G8未启动，正式协议未冻结，C1—C5仍NOT_EVALUATED。后续首先完成GPT上的公平开发对照，随后比较各底座内full相对同底座强基线的效果；P1行为反馈、风险/意图机制与未见目标/环境必须按G6设计，不能只比较字段合法率。

[逐请求/原始内容评审](integration-content-review.json) · [实际命令](commands-final.json) · [新代码/默认路径身份](source-review.json) · [默认AST核验](default-path-proof.json) · [原资源/当前恢复内容](raw-output-review.json) · [历史不变性](immutable-inputs.json) · [门禁](gates-after.json) · [封存清单](manifest.json)

官方接口核验：[Claude Sonnet 5.5](https://platform.claude.com/docs/en/models/sonnet-5-5/overview)、[Qwen官方模型卡](https://huggingface.co/Qwen/Qwen3.8-27B)、[DeepSeek thinking参数](https://api-docs.deepseek.com/guides/thinking_mode/)。没有新增供应商账号、复制私密配置、上传未公开数据、训练、人工标注或旧矩阵运行。
