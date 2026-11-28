# W2 存储、请求账本与故障恢复验收

W2已完成。F01因共享源码变更先失效、现已按新版本重验VERIFIED；F15最终VERIFIED。专项当前关闭2/17项，六项架构控制仍未最终验收。G2保持IN_PROGRESS，G3—G8未开始；未增加科学SUPPORTED。

本批新增同目录原子JSON写入及显式迁移、SQLite持久请求账本、不可变checkpoint提交与恢复投影保全、严格响应校验、统一frame_record_v2命名序列化。builder将run_id/identity/锁与账本绑定，CLI结束释放writer；关闭writer不能继续写。快/慢chat及Ollama检索的实际网络边界先写attempt/reservation，响应先存原始内容/hash，再做解析和业务提交。unknown用量保留额度，不猜账单、不自动重发、不自动模型fallback或JSON修复；已有完整响应只做本地重放。缓存复用保留来源，不新增网络成本。

首次episode之前已有完整基线提交。恢复先验证代码/配置/数据等身份与锁，再从有效提交恢复缺失/损坏pointer；不再删除无checkpoint的文件。原始日志在投影前保存只读副本，坏尾行隔离，中间损坏拒绝。业务回滚不能退回已发生请求成本。没有可核验提交或有未解决发送时明确拒绝并保留现场。

最终命令见commands.json的final2：378项离线测试（原353全部保留，W2新增25），0failure/error/skip、0真实网络调用。七个请求断点、四个原子文件断点均实际退出子进程；真实CLI在首次响应落盘后中断，恢复与再次恢复后两个不同帧仍仅两次替身调用、20个已知tokens。空响应真实CLI为0原生成功、2降级，原始响应/成本保留且长期画像字节不变。

固定同秒/tag的四个独立进程各有独立run/账本/响应/成本；同run双writer和已关闭writer写入均拒绝。真实normal/dry_run/inspect使用同一47列schema，VRU unknown保持None；故意损坏列数的投影会被validator拒绝。输出technical_complete、evaluation_valid和claim_supported独立；本批重放/检查不具PRIMARY_READY资格。

10,000行序列化子进程的实际RSS、输出字节及范围见raw-output-review.json/resource和final2/fixtures/serializer_resource_10000/resource_observation.json。此项只验证序列化边界；完整runner/反馈状态资源与压力验收仍在W5/W7，不宣称REL-07已全部通过。

独立内容复核见content-review.json；SQL owner/状态/响应hash、原始断点成本与实际CLI输出复核见raw-output-review.json。源码差异以本轮before为基线，source-delta.patch/source-identity.json记录，不归入原有Git未提交改动。所有红测、兼容调整失败、夹具导入失败及基线脚本启动失败均保留。

基线额外复核：baseline_witness_v2以before源码隔离复现VRU int(None)崩溃与43列表头/40字段（num_rag_evidence被读成none）。仅将旧审计夹具的logger目录取得时机前移以符合W1；公共静态prompt JSON按W1封存hash补入隔离副本，未改旧审计或before快照。首次缺JSON的失败目录保留。

版本/迁移：重放版本responsivegpt_replay_w2_v32，新chat/planning/vector缓存namespace隔离旧结果；不冒充冻结的新偏好方法。旧无身份或无可对账提交的运行须显式迁移，不能隐式接着写。保守reservation与known_tokens/unknown分开；它不是提供商账单或外部tokenizer上界的实证。当前仅本地POSIX/SQLite，不承诺NAS、分布式或硬件断电性能。

F06原子文件部分完成，反馈消费/画像版本同事务和CAS留W4；F07请求/恢复部分完成，留W5/W6全链复核；F09严格响应和错误路径部分完成，留W5有效快照/提案集成；F14序列化部分完成，留W3时钟/缺失/汇总整合。F08仍待W5。下一项W3，不能跳入G3或把本批全绿当G2 PASS。后续共享源码变化必须失效并重验F01/F15当前记录。

49条标准、protocol-freeze、既有G0/G1记录及已封存审计/计划/W0/W1逐项hash不变。未启动真实模型、付费调用、训练、矩阵、NAS写入或历史结果重算。本目录由manifest.json封存，后续新审查使用新目录。
