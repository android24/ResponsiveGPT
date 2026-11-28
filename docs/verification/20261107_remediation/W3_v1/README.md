# W3 时钟、缺失与汇总验收

W3专项修复完成。F10/F12/F13/F14/F16/F17最终VERIFIED，F01/F15因共享源码先失效、现按新版本重验。当前关闭8/17项、六项架构控制0/6；G0/G1 PASS，G2 IN_PROGRESS，G3—G8 NOT_STARTED，科学C1—C5 NOT_EVALUATED。

405项离线回归全部通过（原378项保留，新增27），0失败/错误/跳过，0真实网络调用。最终命令和失败迭代见commands.json；所有红测及启动/夹具错误保留。代码身份和差异以本轮before快照为基线，见source-identity.json和source-delta.patch，不归入原有Git未提交修改。

指标版本responsivegpt_metrics_v2_clock_missingness、frame_record_v3_clock_missingness（59列），重放方法版本responsivegpt_replay_w3_v33。MetricObservation保留value/status、有效/总数、coverage、单位与时钟。全缺失风险暴露、alignment和utility为None；增加缺失不改善已观测均值。真实CLI全缺失输入、CSV/JSON及加权观察/表格round-trip通过；伪补0风险被validator拒绝。旧数据明确legacy，不覆盖或改名。

规划采用严格(t,t+H]，当前帧不入未来标签；可靠时间和采样率齐全才可判完整负例，尾部/缺帧为censored，观测/预测unknown不折负例。已观测阳性可在不完整窗成立。源帧100→150为50源帧、1决策步；25Hz时2秒，不同采样物理时延不变，无可靠fps秒为None。观察窗/触发延迟使用同一源时钟；新汇总/表格分别保留源帧、步和秒。

分片身份含方法、源码、语义配置、协议、metric、model/generation、profile/KB和种子。独立核验SelectionManifest及实际源文件/hash、执行集合、唯一槽位和资格。合法模分片、声明范围分片及空槽可合并；异方法/模式/learner/seed/protocol/model、重复/重叠、失败/pilot/dry/inspect或缺身份拒绝，漏片incomplete而非凑行数。原始SQLite owner/attempt和分片输出见final2/fixtures/shard_pooling。

总体P95从唯一attempt原始已测终态时长nearest-rank重算，成功/失败均包含，unknown/censored另报覆盖；100个1ms+100个100ms的P95为100ms，独立排序核验一致。不等片、空、极值、重复与冲突均检查；仅片级P95没有原始样本时not_computable，不能用50.5ms均值替代。baseline_witness基于只读before源码重现原五类反例（含旧50.5ms），没有重跑历史矩阵。

aggregate_runs、aggregate_shards和weighted_estimator默认输出到本地analysis_outputs下的新目录；显式--output_dir也必须新建。输入结果和旧派生表不被覆盖。权重/报表版本和来源哈希保留；不具资格的重放/检查不变成PRIMARY_READY或科学SUPPORTED。

G2五条逐项内容复核见G2-criterion-review.json。REL-01实际链内部规划cache_scope传递与私有状态隔离、REL-02反馈到达/临时意图TTL与任务源时钟的共同边界、REL-07完整runner的10000源帧/2身份/4并发资源与恢复证据尚未齐备。已有serializer 10000行和四run账本不能代替完整runner。下一项先完成G2收口，不能越级验收W4/G3。REL-05/REL-06只确认当前入口局部证据，F07和F09等跨包项仍保持进行中。

原49标准、protocol-freeze、G0/G1记录与既有审计/计划/W0/W1/W2封存内容逐项hash不变。未执行真实/付费模型、训练、全量矩阵、真人标注、NAS写入或历史结果重算。原始内容复核见raw-output-review.json，封存见manifest.json；后续共享源码变化须失效相关证据并在新目录重验。
