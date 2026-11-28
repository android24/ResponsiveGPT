# G6 v2 云端连接超时诊断

原始异常在 `socket.connect` 和 `httpcore.connect_tcp` 抛出，尚未进入 TLS 握手和 HTTP 响应阶段。此次运行将旧网关 `api.jiekou.ai:443` 固定为直连。随后在同等权限下复现了直连超时。诊断使用无凭据 HEAD、公开 DNS 元数据及 TCP/TLS 探测，产生的模型请求数为 0。[原运行证据](../20261109_g6_cloud_live_v2/README.md)

| 对照 | 实测 |
|---|---|
| 旧域名与本机 DNS | 返回 `2a03:2880:f11a:83:face:b00c:0:25de` 和 `108.160.163.116`，IPv6 与 IPv4 各两次 TCP 超时 |
| 旧域名与继承系统代理 | 两次均收到 HTTP 404，约 1.45 秒，证明已到达可返回 HTTP 的网关路径 |
| 公开 DNS 对照 | Google Public DNS 查询返回 IPv4 `43.163.27.71`，AAAA 查询无记录 |
| 旧域名与公开 IPv4 强制直连 | TCP 约 92 毫秒建立，随后 TLS 被重置，未收到 HTTP 状态 |
| 官方国内直连入口 | `api.highwayapi.ai` 两次均完成 TCP、TLS 和 HTTP，HEAD 返回 404 |
| 公共对照 | Apple 域名所有 10 次探测均完成 TCP、TLS 和 HTTP，返回 200 |

本机对旧域名的解析与公开查询不一致，返回的两个地址均无法从本机直连。强制使用公开 IPv4 后仍遇到 TLS 重置。证据支持旧域名在当前直连路径不可用，尚无法确定异常 DNS 或重置发生在本机、上游解析器还是哪段网络设备。接口 AI 公告将旧域名列为海外或已配置 VPN 的入口，并公布了国内直连 Base URL。本次未认证的 HTTP 响应只验证网络路径，模型权限和调用兼容性仍待单独检查。[接口 AI 官方公告](https://docs.jiekou.ai/docs/announcement/announcement)

G6 v2 使用 `trust_env=False` 禁用系统代理继承。复测在允许访问网络的同等权限下识别到 HTTP 和 HTTPS 系统代理，继承时旧域名可达。此前停批诊断在默认沙箱内检查代理，显示的空列表无法代表真实批次的运行权限。历史成功 pilot 使用同一域名和 SDK 默认传输，缺少当时的 DNS 和代理记录，无法追溯其具体路径。启动预检验证了本机 Ollama 模型摘要和配置身份，缺少云端网关连通性检查。

约 90.5 秒与每地址 45 秒的串行连接机制吻合。Python `socket.create_connection` 遍历 DNS 地址，每个地址分别使用连接超时。将复测超时设为 1.5 秒后，得到两个 `TimeoutError`，合计约 3.0 秒。实际账本只有一次云端尝试，SDK 配置为零自动重试。原运行没有保存当时的地址列表，因此两地址各约 45 秒属于基于复测的解释。

后续准备应把实际网络路径和 Base URL 一起固定到新版本，并在领取单次执行声明前加上使用同一传输设置的无凭据连通性检查。当前实测支持优先验证官方国内直连入口的 API 兼容性。历史尝试仍保持未决并保留 14,387 tokens 预留。

[逐地址直连数据](direct-probe.json) · [代理与串行连接对照](transport-comparison.json) · [强制公开 IP 对照](pinned-public-ip-probe.json)
