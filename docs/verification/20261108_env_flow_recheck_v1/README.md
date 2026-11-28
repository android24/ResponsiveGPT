# .env配置与标准入口全流程复验

复核时间：2026-11-08T17:41:04.231539+08:00。**.env实际接入位置补齐，三个模型均从标准入口完成30帧技术复验，3/3 PASS；552离线回归通过。**

本轮用户明确要求写清.env位置并再次复核整个流程。未恢复上轮Claude未知请求：新的env-recheck用户/brake_recover上下文由标准prepare生成独立清单，所有实际请求的attempt、logical_key及body hash均不同于旧UNKNOWN。旧失败、预留和封存字节保持原样。

## 已完成的实际配置

项目根目录.env新增八个公开键：CLAUDE_MODEL/CLAUDE_PROFILE、QWEN_MODEL/QWEN_PROFILE、DEEPSEEK_MODEL/DEEPSEEK_PROFILE、ANTHROPIC_BASE_URL、OLLAMA_EMBED_DIGEST。当前行号33—40，现有真实key与其他值均保留，未复制私密配置。已实读合并结果，八键均实际来自.env；进程环境和active账号没有覆盖它们。

dotenv模板、JSON账号模板、公开profile说明与[完整配置运行指南](../../configuration/cloud-backbones.md)已补齐。标准入口支持不联网的--check-config，然后读取.env生成不可变公开manifest和独立目标文件，最后显式运行现有run_cloud_pilot CLI。模型/profile改变而未重新冻结时拒绝运行；准备阶段零推理、实际账号key只在本机读取。

## 原始运行复核

| 模型 | 实际源帧 | 合法快/规划/偏好 | 画像提交 | 后续执行使用版本 | wall秒 | known token | reservation |
|---|---:|---|---:|---|---:|---:|---:|
| claude-sonnet-5-5 | 30 | {'reactive': 6, 'planning': 3, 'preference': 1} | 1 | [0, 1] | 78.2 | 50113 | 10112 |
| qwen/qwen3.8-27b | 30 | {'reactive': 6, 'planning': 3, 'preference': 1} | 1 | [0, 1] | 84.0 | 35962 | 10112 |
| deepseek/deepseek-v4-pro | 30 | {'reactive': 6, 'planning': 3, 'preference': 1} | 1 | [0, 1] | 57.0 | 32848 | 10112 |

三模型均经过实际RAG、快层、规划、独立反馈/评分、偏好验证、原子提交、后续控制和真实env.step。每模型30帧、6秒源时间；固定[3,12)/[42,57)秒评价窗不足完整时长，因此evaluation_valid=false/censored保持原样。真实反馈目标窗口中已闭合者正常评分并在学习前留回执，技术闭环通过不冒充全部正式评价窗完成。

本轮新调用66次（云端30、本机embedding36），known118923+reserved30336=149259。连同上一轮全部失败/未知预留，合计119次、known192849+reserved63754=256603，不超过原180次/450000 token。预留不是美元账单；没有自动重试、fallback或重发旧attempt。

Claude本轮的快层、规划和偏好均通过；这不证明上轮连接错误由.env缺键导致，其网络根因仍未确定。上轮客户端attempt 2beb28783dde448589dc4c220172c1a1仍是UNKNOWN，9245 token预留照旧，历史状态没有改为成功。新成功是当前独立场景的技术验收，非旧请求对账结果。

## 验收与后续边界

G0—G5基础路线和原17F/6A按当前源码返验完成；当前三底座.env路径的技术检查3/3 PASS。552测试无failure/error/skip/socket调用，原545方法保留。原四run各10000实际执行帧及CLI完整重放保持原source，以未变默认依赖/既有AST桥接引用；当前14类真实进程退出/恢复再读。14份封存manifest的58656成员逐hash未变。

源时间在IO时暂停，wall时间只为本次仿真调用链测量。全部场景与目标均为已曝光开发素材；未做同底座强基线、效应估计、安全非劣或正式留出。C1—C5仍NOT_EVALUATED，G6—G8未启动，正式协议未冻结。

[配置来源实读](configuration-origin-review.json) · [环境编辑审查](environment-edit-review.json) · [原始响应/轨迹审查](integration-content-review.json) · [新旧费用合账](aggregate-budget-review.json) · [旧UNKNOWN保留](unresolved-requests.json) · [实际命令](commands-final.json) · [G5逐条评审](G5-criterion-review.json) · [门禁](gates-after.json) · [封存manifest](manifest.json)
