# W1 身份与选择可靠性修复验收

W1已完成；F01 VERIFIED，F08/F15仅W1部分通过，最终关闭仍分别在W5/W2。G2保持IN_PROGRESS，未新增任何阶段PASS或科学SUPPORTED。

本轮统一range/shard/seed/limit解析与选择清单，修复shard_id=0和end_index=0；独立验证全集、执行子集、适配池与limit顺序。实际CLI/runner、指纹、validator及builder恢复身份均已接入。新增排他运行身份、UUID目录和单执行者锁；恢复先核对source/config/data/profile/KB/model身份，缺checkpoint保留证据并拒绝自动恢复。

规划外层、JSON/messages和RAG/向量缓存分别使用完整语义身份；更换模型、endpoint、生成设置、私有上下文、画像/KB/embedding内容身份后不会误命中，完全相同身份仍能复用。新namespace隔离旧缓存。新偏好快照贯通与记忆隔离仍待W5，当前不得将F08/REL-01最终验收。

最终离线回归353项：原329项保留、24项新增，0failure/error/skip，0真实网络调用。主进程在导入测试前阻断Python socket，provider/embedding为替身，子进程只执行本地目录创建。真实builder夹具采用rule_only/inspect，不能作科学效果或执行闭环证据。

原始命令与各轮退出码见commands.json，完整日志/最终代码身份见final/result.json及final/tests.log；原始反例和中间失败均保留。内容审查见content-review.json，实际选择输出及输入哈希核对见raw-output-review.json；源码差异以本轮before为基线，见source-delta.patch和source-identity.json，不将既有工作树修改归入W1。

兼容变更：重放代码版本responsivegpt_replay_w1_v31，不冒充冻结的新方法。旧无身份目录不能隐式恢复，留给W2显式迁移/对账；旧结果和已封存审计/计划/W0合同逐项哈希不变。三份既有测试仅调整logger取得目录所有权的时机及缓存v3断言，未删除或跳过测试。

下一项W2：原子存储、持久请求账本、未知usage/reservation、严格响应、序列化及恢复故障矩阵；特别是无首checkpoint时保留和对账。旧_prepare_resume_run_dir helper本身仍待F07/W2修复，当前不宣称完整恢复可靠。W2修改本轮已验证源码时必须失效并重新验证受影响的F01证据。

本批最终由manifest.json封存；之后新审查/变更使用新目录。本批未读取NAS/私密配置、未运行真实模型、训练、历史重算或矩阵。
