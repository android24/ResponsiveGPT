# G6 v3 国内直连与启动预检

根据 G6 v2 的 TCP 超时证据，G6 云端请求改用接口 AI 官方国内直连入口 `https://api.highwayapi.ai/openai`。项目根目录 `.env` 已设置 `G6_JIEKOU_BASE_URL`。G6 使用现有的 `JIEKOU_API_KEY` 和独立地址变量。旧运行入口继续读取通用 `JIEKOU_BASE_URL`。[接口 AI 官方公告](https://docs.jiekou.ai/docs/announcement/announcement)

预检和快慢层 SDK 使用同一个直连 HTTP 客户端配置。TLS 证书校验开启，连接超时为每地址 5 秒，SDK 读取超时上限为 45 秒。网关预检在批次领取单次执行标记前运行，每槽位启动前再次运行。探测使用无凭据 HEAD 访问已绑定域名的 `/openai/chat/completions`，同时读取本机 Ollama 模型清单。网络异常、重定向和不可接受的 HTTP 状态会拦截启动。派发后的 SDK 连接异常保留原错误类型和预留，并进入标准未决停止路径。

实测新版预检约 0.99 秒收到网关 HTTP 404 响应，本机 Ollama 模型摘要匹配。HEAD 结果证明从本机完成了 TLS 和 HTTP 往返。模型鉴权和真实推理仍待独立运行验证。本轮模型调用数为 0。[实测预检](live-preflight.json)

新版草案沿用原两个开发单位、五个对照、10 槽的固定顺序和资源上限。v2 封存记录及未决预留继续保留。v3 草案使用新执行路径和新代码及端点身份，真实执行待对该草案明确授权。正式协议仍处于 G6 准备阶段。

604 项离线回归通过，五对照共 4,500 帧完成复核。连接超时、重定向、403 和 503 均在启动前拦截，派发后超时在账本保留原 SDK 异常。新版本按原规则保留部分可识别结果。开发数据为原固定单位的再使用，和未使用候选池的重叠为零。[回归结果](offline-final/result.json) · [原始轨迹复核](raw-content-review.json) · [草案范围复核](plan-content-review.json)

本机复查命令可从项目根目录执行。

```sh
/opt/anaconda3/bin/python scripts/run_g6_cloud_development.py preflight --plan docs/plans/20261110_g6_cloud_development_v3/development-plan.json
```

[新版草案](../../plans/20261110_g6_cloud_development_v3/development-plan.json) · [v2 超时诊断](../20261109_g6_cloud_timeout_diagnostic_v1/README.md)
