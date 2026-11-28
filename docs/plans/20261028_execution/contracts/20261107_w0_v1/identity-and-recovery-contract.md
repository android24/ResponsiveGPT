# 身份、账本、资源与恢复契约

一次解析配置后生成RunIdentity及SelectionManifest。仅None/缺省用默认；end_index=0为空范围，shard_id=0合法；开启分片必须0<=id<num且num>0。不允许producer/validator各自复制or -1。manifest保存输入hash、选中样本ID、适配池/评价集合及顺序。独立验证采用明示集合不变量，分片不重叠且并集等于目标全集。

新run为UUID+排他创建，时间戳/tag仅可读标签。显式已有目录不能当create成功；resume先核对source/config/method/metric/model/schema/selection身份，再取得单执行者锁。拒绝发生在写config、画像或日志之前。

调用语义身份包括transport、endpoint scheme/host/port/path及影响路由的非认证参数、requested/effective model、生成设置、prompt/schema/协议、实际相关知识/画像/反馈版本。认证信息不写明文/可见hash来源；run_id用于溯源但不无条件破坏合法缓存复用。规划外层key至少包含底层全部语义输入。新缓存namespace只读隔离旧缓存，不能删旧缓存或改名旧结果。

所有实际启用的reactive/planning/retrieval请求都在网络前持久attempt_id、逻辑请求ID、调用身份和reservation，返回后先保存原始响应/usage/outcome，再解析提交业务。unknown usage不是0；known_tokens、reserved_tokens、unknown_requests分开。余额不足或unknown占用使额度不足时拒绝新的请求；不把保留额度当真实账单估计。当前工程模式真实请求上限0，正式模型/预算字段保持待G6，不默认读取私密环境后自动调用。

attempt状态prepared→dispatch_started→response_recorded→parsed或invalid_response；发送后断开/进程退出无响应为unknown。prepared也必须确认从未dispatch才可另行发送；不能靠本地没有响应证明提供商未计费。可能已计费请求不自动重试，有完整响应仅本地重放解析。episode rollback不退款、不删除账本，缓存返回须保留来源attempt/身份而非新网络请求。

恢复无首checkpoint也保留已有文件和hash，依据账本/事务提交记录对账；坏尾行隔离，不unlink decisions/runtime/config来假装从未运行。新恢复审查记录另写版本，不修改历史。反馈事务实现本地恰好一次，外部请求仅保证保留未知和禁止不安全重发，不保证网络恰好一次。

运行资源：每run最多10000源帧/60秒episode，最多2个模拟主体，4个独立run并发；一个run一个执行者、每user一个pending慢任务。历史64帧、每维pending32、公共KB最多4条、缓存256项；每runRSS<=1024MiB、原始输出<=512MiB。达到上限先持久状态/账本再停止为resource_limit，不裁掉已发生请求。所有大文本有输入上限，原始逐帧记录流式落盘。跨run分片聚合从磁盘有界读取。

这些是工程支持范围，不承诺任意长度或NAS事务性能。W2/W5/W7按本地实际介质用子进程故障、磁盘故障和10000帧/4run压力验证；W0只冻结合同。若运行范围变化需升版重验，而非静默放宽。
