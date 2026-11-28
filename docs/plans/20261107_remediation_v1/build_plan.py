"""Materialize the planned work register and detailed issue cards."""
import csv
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
AUDIT = ROOT / "docs/audits/20261107_independent_code_v1"
if (HERE / "manifest.json").exists():
    raise RuntimeError("Plan is sealed; prepare a new version")

def task(packages, final_package, gate, criteria, new_modules, tests, changes, cases, accept):
    return dict(work_packages=packages.split(), close_after=final_package, acceptance_stage=gate,
                criterion_trace=criteria.split(), proposed_new_modules=new_modules.split(),
                planned_tests=tests.split(), changes=changes, regression_cases=cases,
                closure_condition=accept)

DETAIL = {
"F01": task("W1", "W1", "G2", "MET-05 REL-02 REL-07",
    "src/responsivegpt/application/run_identity.py src/responsivegpt/experiments/selection_manifest.py",
    "tests/test_remediation_selection_identity.py", [
    "把range/shard/limit等配置统一解析为有类型配置；仅None/缺省使用默认，显式0按字段定义保留；负数与越界主动拒绝。",
    "runner、fingerprint、validator复用SelectionManifest的已选ID及输入hash；独立checker从明示集合不变量验证，不重新复制or默认逻辑。",
    "补齐指纹、split manifest与summary中选择身份；保留分层适配池、limit和重排的既有因果顺序。"], [
    "4行、0/2分片必须只选[0,2]；1/2只选[1,3]，并集4行且交集为空。",
    "覆盖0、None、缺省、end_index=0、空集合、shard越界/num_shards=0和非整数输入；数字字符串只在配置层明确解析。",
    "经真实参数构建→runner→fingerprint→validator入口验证；适配池/limit/seed组合及数据文件改变触发身份失配。"],
    "零号分片不读全集，独立集合检查可检出重叠/遗漏；所有入口给出同一已选择样本集合及hash。"),
"F02": task("W4", "W4", "G3", "PREF-07 PREF-05",
    "src/responsivegpt/application/preference_committer.py", "tests/test_remediation_preference_state.py", [
    "driver_type初始化移到显式新建/迁移操作，step不重置画像；EvaluationMode或写能力在存储提交边界强制只读。",
    "冻结评价禁止长期偏好和用户记忆持久变更，且不因风险/反馈/模型调参写入；诊断日志和请求成本仍可独立记录。",
    "service移除无条件repo.save；同版本无变化也不生成伪学习版本。"], [
    "balanced持久画像、aggressive入参、allow_profile_update=False：存储字节/版本/hash不变，save/commit无调用。",
    "高风险、正反反馈、tuning、scene覆盖、异常与重启均不越过只读边界。",
    "在线模式先保留已评分决策再提交反馈，评分前状态不可被将来到达反馈改变。"],
    "冻结评价的所有状态写入口均被禁止，类型不匹配不能暗改画像；已有正常适配路径仍可经显式提交更新。"),
"F03": task("W4 W5", "W5", "G4", "PREF-01 PREF-02 INT-02 INT-03",
    "src/responsivegpt/domain/preference_state.py src/responsivegpt/application/preference_committer.py",
    "tests/test_remediation_preference_state.py tests/test_remediation_snapshot_integration.py", [
    "TriggerManager只输出环境安全响应/事件，不默认转为长期偏好标签；learner只消费经验证的FeedbackEvent和UpdateProposal。",
    "模型tuning字段降为无权提案，未引用有效用户反馈必须hold；快层/风险慢层没有持久写能力。",
    "为同一证据只允许一次有界更新；临时意图单独存储/到期；共同风险约束不能通过偏好权重降低。"], [
    "连续高风险且无偏好反馈、任意tuning或反思：长期内容hash不变。",
    "同一可选择场景，独立的相反有效反馈只改变目标维度、方向相反且在边界内。",
    "受迫制动、冲突/不明确反馈hold；快慢层共享提交验证器，过期提案或错版本不能覆盖新状态。"],
    "风险/自提调参两个原反例均消除，合法反馈仍可影响后续决策；不能通过关闭learner来取得通过。"),
"F04": task("W5 W6", "W6", "G5", "MET-03 MET-06 SIM-01 SIM-02 SIM-03",
    "src/responsivegpt/application/action_validator.py src/responsivegpt/application/execution_service.py",
    "tests/test_remediation_action_execution.py", [
    "将动作mask、运动可行性、固定风险/共同约束分层检查；所有方法使用同一个检查器和冻结控制映射。",
    "DecisionResult保留raw_candidate、final_action、intervened和原因；检查发生在最终返回/执行前，不把guardrail仅写日志。",
    "实际ResponsiveGPT service返回的最终动作由本地确定性纵向仿真env.step消费；空可行集合和unknown使用冻结回退并记录未解决/失败状态。"], [
    "原1m/20mps闭合场景的FASTER候选被共同检查拒绝或修正，实际执行值等于记录的final_action。",
    "可行的正常候选不被无条件改成制动；有选择余地时不同有效偏好经同一控制映射改变轨迹。",
    "覆盖不可用动作、未知观测、无可行集合、执行异常/中断；轨迹包含执行前后状态和版本，不能用mock env.step替代最终执行接线证据。"],
    "候选→检查→最终动作→真实状态演化贯通，原冲突动作不再未经验证执行；仅离线接线验证，不宣称真实模型效果或一般安全保证。"),
"F05": task("W4 W5", "W5", "G4", "MET-02 PREF-03 PREF-04 PREF-05 INT-06",
    "src/responsivegpt/domain/feedback.py src/responsivegpt/application/feedback_ingestion.py",
    "tests/test_remediation_feedback_lifecycle.py", [
    "受控模拟器直接产生有类型、带user/ID/目标/来源/到达时间/范围/维度的反馈，原文本仅留作来源记录。",
    "旧字符串适配默认不获得长期更新权限；已明确支持的语法做否定/范围校验，模糊文本输出uncertain，不能仍靠关键词子串改长期状态。",
    "建立(user_id,feedback_id)唯一约束、内容hash冲突检查、目标决策绑定与时间检查；反馈消费/版本更新同事务；TTL按源时间到期。"], [
    "not unsafe/并不危险不被当安全不满；正向、负向、否定和含混反馈分别测试。",
    "同ID同内容在重试、重新检索、重启、并发时至多学习一次；同ID不同内容拒绝。",
    "A反馈/缓存/记忆不影响B；错用户、未来到达、无目标、旧版本/不支持来源隔离；临时意图撤销/到期恢复原长期偏好。"],
    "反馈方向和身份不再由裸字符串承担，原否定/重复反例消除且合法双向反馈与TTL仍正常。"),
"F06": task("W2 W4", "W4", "G3", "REL-07 PREF-05",
    "src/responsivegpt/infrastructure/state_store.py", "tests/test_remediation_state_persistence.py", [
    "修JsonProfileRepository.save：完整验证→同目录唯一临时文件→flush/fsync→原子替换，按目标介质测试；失败不毁原文件。",
    "新状态仓库提供expected_version比较与事务提交；画像新版本、反馈消费、更新审计记录一起提交。JSON只作旧接口/导出适配，不维护第二套权威状态。",
    "显式迁移旧JSON到新目录，校验并保留旧文件；损坏/不支持版本拒绝，不静默用默认画像掩盖。"], [
    "写前、写中、替换前/后和真实子进程终止后，只可读到完整旧版或新版；临时残留可识别而非当有效数据。",
    "事务提交前后崩溃/重启：反馈消费标记和画像版本一致；重复反馈不再更新。",
    "两个提交者读同版本，仅一个可提交，另一个显式冲突；旧JSON迁移与导出失败有明确状态。"],
    "原截断写反例修复，且持久状态/反馈消费达到同事务与版本冲突保护；仅atomic replace单测通过不能最终关闭。"),
"F07": task("W2 W5 W6", "W6", "G5", "REL-05 REL-07 SIM-05",
    "src/responsivegpt/infrastructure/request_ledger.py src/responsivegpt/application/run_recovery.py",
    "tests/test_remediation_request_recovery.py", [
    "所有实际启用的快/慢/检索请求通过持久账本：网络前attempt与reservation，响应/usage/outcome先落盘，解析和业务提交随后进行。",
    "已知tokens、保留额度与unknown分别计量；usage缺失/不合法不是零，保留额度不自动释放；未知请求阻止自动重发和相关预算继续透支。",
    "重试策略区分确定未发送与发送后不确定，禁止对可能已计费请求自动重试；有完整响应可本地重放解析。",
    "恢复不再unlink无checkpoint日志；以账本与不可变提交记录恢复，损坏尾部隔离保留，业务episode回滚不撤销实际成本。"], [
    "usage=None/缺字段/非法值，max_tokens=1不可能允许两次未知成本调用仍报0；可发送上界不足时请求前拒绝。",
    "每个发送/响应/业务提交断点实际终止子进程并恢复：已返回响应不丢、未知保留、无重复网络调用。",
    "无首checkpoint也保留文件hash和已知响应；恢复前后known/reserved/unknown守恒；planning与reactive错误/缓存路径均对账。",
    "在W5/W6集成再次核验检索、规划、执行异常、run停止和预算上限；不得以关闭实际启用模块规避覆盖。"],
    "两个原反例消除，所有实际启用调用有持久生命周期；外部不确定状态留unknown，本地恢复不重发、不退成本。"),
"F08": task("W1 W5", "W5", "G4", "REL-01 PREF-06 INT-05",
    "src/responsivegpt/application/call_identity.py", "tests/test_remediation_cache_identity.py", [
    "统一调用语义身份：transport、规范化endpoint路由、请求/有效模型身份、生成设置、提示/schema/协议、相关快照和知识版本。认证信息不入可见身份。",
    "PlanningService、LLM和RAG按同一身份契约派生缓存key，外层不得弱于内层；用户反馈/画像私有内容必须隔离。",
    "新cache namespace隔离旧缓存，不删除旧数据；记录真实来源与hit身份；画像提交/知识更新后不能复用过期规划。"], [
    "同上下文先A后B，B必须实际调用自己的替身并返回B结果；跨endpoint、生成参数、协议、KB/画像版本各自测试。",
    "完全相同语义身份仍可合法命中，不能通过全局禁缓存修复；公共知识缓存与私有用户反馈缓存分别测试。",
    "W5验证错用户/旧版本/过期慢输出拒用，快/慢/RAG/执行使用同一snapshot hash。"],
    "外层跨模型误命中及底层endpoint遗漏均消除，合法复用仍成立，状态变更后的隔离在实际链中可见。"),
"F09": task("W2 W5", "W5", "G4", "REL-06 INT-03 INT-05",
    "src/responsivegpt/domain/decision_result.py", "tests/test_remediation_decision_validation.py", [
    "区分JSON解析、必需字段/类型/枚举/有限数检查和语义验证；空对象、错误布尔类型、NaN/Inf或缺关键字段显式invalid。",
    "仅对已声明无语义歧义的旧别名做兼容；不凭risk_level推断违规事实，风险/违规/动作/偏好字段分开。",
    "错误响应保留原文/hash；按任务契约降级或停止并标fallback，不能计原生成功/正常负例，不触发长期更新。"], [
    "{}、null、数组、缺字段、字符串布尔、越界/非有限confidence、错误枚举分别拒绝或unknown，不返回默认low/0.5。",
    "有效低风险响应正常通过；合法别名适配有版本；解析修复失败、缓存坏响应和planning失败可追溯。",
    "真实runner错误路径的原生成功数不增加、长期状态不变、结果资格不升级；不得全部禁用模型路径。"],
    "原空对象反例输出invalid_response/明确降级且全链保留来源，不能成为正常低风险预测或学习证据。"),
"F10": task("W3", "W3", "G2", "REL-02 REL-06",
    "src/responsivegpt/evaluation/metric_observation.py", "tests/test_remediation_metric_validity.py", [
    "frame unsafe状态允许unknown并带可评价性；episode/alignment/weighted/report等消费者保留value/status、有效数与总数。",
    "有效值按已冻结公式和有效分母聚合；全缺失输出不可评价，不输出0风险/1一致率；保留observed exposure与覆盖率，缺失总暴露未知。",
    "新增metric_version，旧值读为legacy，不修改历史文件或以新口径覆盖旧表。"], [
    "全部缺失：风险暴露与alignment为unknown/None且valid_count=0，不能为0/1。",
    "固定有效观测增加缺失帧，不改善有效观测均值，覆盖率降低；混合缺失、部分指标可用、NaN/Inf、空episode均检查。",
    "指标→CSV/JSON→加权汇总/表格round-trip保持三值语义与分母，禁止None在读入时被or 0补成安全。"],
    "原未知反例不再获完美得分，数据缺失不会隐式改善指标，所有相关下游按同metric版本解释。"),
"F11": task("W4 W5", "W5", "G4", "PREF-02 PREF-06 INT-02",
    "src/responsivegpt/application/effective_snapshot.py", "tests/test_remediation_snapshot_integration.py", [
    "明确长期偏好、临时意图、场景默认/偏移、硬约束的合成顺序；默认只补缺省，bias不再无记录绝对覆盖已学习偏好。",
    "旧absolute配置通过有版本适配器显式解释或拒绝模糊配置；真实硬约束可覆盖但须保留原因、原值和边界。",
    "一次物化不可变EffectiveSnapshot供fast/planning/RAG/控制器使用，日志同时记录base/effective与来源，不各自重算。"], [
    "原highD risk_sensitivity固定0.2覆盖不再吞掉长期0.55；在无硬约束时有效值按冻结合成规则响应学习变化。",
    "硬约束下动作可相同但来源可解释；临时意图到期/撤销恢复；不同场景/错用户/旧schema组合检查。",
    "捕获实际快慢prompt、检索查询和控制入参，hash/user/version一致；仅持久画像变化不足以通过。"],
    "已保存的合法学习能进入真实输入和有选择余地的后续决策；必要约束的覆盖被明确记录。"),
"F12": task("W3", "W3", "G2", "REL-02",
    "src/responsivegpt/evaluation/evaluation_clock.py", "tests/test_remediation_evaluation_clock.py", [
    "规划评分按source time和time_horizon_s定义严格未来窗口，明确当前时刻不属于未来标签；固定完整窗口/采样覆盖规则。",
    "尾部不足、缺帧导致窗口未覆盖或观测unknown时为censored/unknown，不默认负例；已观察到的正事件可按冻结规则记阳性。",
    "预测unknown不折成False，报告可评价数和混淆分母；旧API经版本适配而非改变旧文件结果。"], [
    "10帧期望只有末尾1帧安全：不计FP/TN；真实完整安全窗可计FP/TN。",
    "当前帧风险但未来安全、未来窗口边界的风险、不同fps、缺口/重复或非单调时钟、unknown预测分别核验。",
    "完全覆盖的阳性/阴性计数正确；censored不能提高precision或被旧汇总当0，旧metric版本显式标记。"],
    "原截断窗口不再成为完整负例，评分时域与声明horizon一致且不读取超出允许窗口的未来数据。"),
"F13": task("W3", "W3", "G2", "REL-02",
    "src/responsivegpt/evaluation/evaluation_clock.py", "tests/test_remediation_evaluation_clock.py", [
    "分别输出reaction_delay_steps、reaction_delay_source_frames、reaction_delay_s及实际观察窗；用source frame/timestamp而非列表位置计物理时延。",
    "无可靠fps不猜秒，非单调/重复时钟拒绝或标invalid；missing response保留censored，不能填0。",
    "旧reaction_delay_frames字段在新版本明确表示源帧差；旧位置差只经legacy版本读取，相关汇总/表格同步更新。"], [
    "源帧100→150：steps=1、source_frames=50；已知25Hz时秒=2。",
    "连续帧、稀疏critical、adapter跳帧、未知帧率、无风险/无响应、跨episode重置分别核验。",
    "对同时间轴做不同采样，物理时延保持一致；观察窗和触发时延用同一时钟。"],
    "原1代50反例修复，字段单位明确，稀疏数据不能被解释为更快响应。"),
"F14": task("W2 W3", "W3", "G2", "REL-02 REL-07",
    "src/responsivegpt/evaluation/frame_record_schema.py", "tests/test_remediation_frame_serialization.py", [
    "所有模式构造同一命名FrameRecord，再由唯一字段schema写CSV/JSON；禁止维护多个位置列表。",
    "VRU unknown保留None/显式状态，避免int(None)；dry_run/inspect对不适用字段输出清晰状态。",
    "读写校验列名、数目、类型与schema_version；新planning列/RAG列有统一默认和适用性。"], [
    "缺traffic_observation的合法dry_run不崩溃，VRU保持unknown而非伪False。",
    "当前43列表头与行逐字段对应，num_rag_evidence不再读成none；往schema增加一字段后三种模式同步正确。",
    "dry_run/inspect/正常/缓存/physics fallback/错误降级round-trip和错误列数拒绝。"],
    "两个原反例消除；所有模式输出同一版本化结构，列和语义均一致而非只补齐长度。"),
"F15": task("W1 W2", "W2", "G2", "REL-07",
    "src/responsivegpt/application/run_identity.py", "tests/test_remediation_selection_identity.py", [
    "新run使用唯一ID加排他目录创建；同秒/tag不会复用，遇碰撞重新生成或明确失败。",
    "显式run_dir也区分create/resume；已有目录不能默认追加/覆盖config，resume先核验身份和锁。",
    "每run执行者锁与ledger归属绑定；多run可并发，不能互相恢复或写画像。"], [
    "固定同秒同tag，两run目录/配置/日志不同；4个独立进程同时创建不混写。",
    "显式相同目录的第二个create拒绝且文件hash不变；同run双执行者不能同时写。",
    "正确身份可显式恢复；错config/source/model/metric身份拒绝，拒绝发生在清理或写config之前。"],
    "原A/B混日志反例消除，独立运行与恢复的目录语义、身份和并发写权限可区分。"),
"F16": task("W3", "W3", "G2", "REL-07",
    "src/responsivegpt/experiments/aggregation_identity.py", "tests/test_remediation_shard_aggregation.py", [
    "按method/source/config（去除已声明分片切片字段）、baseline/learner/protocol/metric/generation/seed等语义身份分组；run_id/shard_id保留来源但不能阻止同实验合法合片。",
    "过滤不合格运行，唯一shard与预期槽位核验，依据SelectionManifest验证样本不重叠及覆盖；不把重复完成/不同seed当更多分片。",
    "缺必要身份的旧CSV不能全按空字符串合并；显式legacy适配并输出不可验证/拒绝，不回改旧结果。"], [
    "responsivegpt_full与risk_rule相同其他配置：分别输出或明确拒绝，绝不相加。",
    "同方法合法分片能正常合并；不同mode/learner/seed/protocol/metric/model不得合片。",
    "重复shard、重叠样本、漏片、失败/pilot/dry_run、缺身份CSV给准确覆盖与资格；不用旧NAS数据验证。"],
    "原混方法反例消除，合法合片仍有效，完整性由唯一身份和样本集合验证而非只数行。"),
"F17": task("W2 W3", "W3", "G2", "REL-07",
    "src/responsivegpt/evaluation/request_latency.py", "tests/test_remediation_shard_aggregation.py", [
    "从持久请求原始latency记录合并重算总体分位数，精确分位定义和样本总体在契约中声明；必要时用本地外排控制内存。",
    "成功/失败/unknown请求分别记录时间状态；按预定总体报告分位及覆盖，不通过删除慢失败请求改善P95。",
    "只有各片P95、没有原始样本时总体P95不可计算，输出not_computable和原因，保留片级分位而非均值替代。"], [
    "100个1ms+100个100ms，合并P95=100ms，绝不50.5ms。",
    "不等大小分片、空分片、重复attempt、失败请求、unknown/censored latency及极值核验。",
    "只给片级分位时不输出伪总体值；声明的分位算法在固定数组上与独立排序参考值一致。"],
    "原P95均值反例修复；有原始样本精确可复算，无原始数据明确不可计算。")
}

EXTRA_TARGETS = {
    "F01": "interface/run_ablation.py experiments/job_spec.py experiments/experiment_matrix.py",
    "F02": "infrastructure/profile_repo.py infrastructure/module_factory.py application/case_memory.py",
    "F03": "application/trigger_manager.py application/planning_service.py application/planning_schema.py",
    "F04": "interface/runner_core.py application/planning_policy.py",
    "F05": "application/layered_profile_learner.py application/case_memory.py application/planning_service.py",
    "F06": "application/service.py interface/experiment_builder.py interface/runner_core.py",
    "F07": "infrastructure/anthropic_messages.py infrastructure/embed_ollama.py application/planning_service.py",
    "F08": "infrastructure/json_disk_cache.py rag/rag_orchestrator.py infrastructure/hybrid_retriever.py application/planning_memory.py",
    "F09": "application/planning_schema.py infrastructure/llm_jiekou.py interface/runner_core.py experiments/validate_runs.py experiments/report_writer.py",
    "F10": "evaluation/safety_metrics/base.py evaluation/safety_metrics/episode_metrics.py evaluation/safety_metrics/alignment.py experiments/weighted_estimator.py experiments/aggregate_runs.py experiments/make_paper_tables.py experiments/report_writer.py",
    "F11": "application/planning_service.py application/case_memory.py rag/rag_orchestrator.py domain/models.py domain/ports.py",
    "F12": "interface/runner_core.py experiments/weighted_estimator.py",
    "F13": "evaluation/safety_metrics/base.py experiments/weighted_estimator.py experiments/aggregate_runs.py",
    "F14": "evaluation/run_logger.py experiments/validate_runs.py",
    "F15": "interface/experiment_builder.py interface/runner_core.py experiments/run_matrix.py",
    "F16": "experiments/aggregate_runs.py experiments/validate_runs.py experiments/experiment_fingerprint.py",
    "F17": "infrastructure/llm_jiekou.py experiments/aggregate_runs.py experiments/analysis_provenance.py"
}
audit = json.loads((AUDIT / "findings.json").read_text())
assert set(DETAIL) == {r["id"] for r in audit}
rows = []
for original in audit:
    row = {"id": original["id"], "title": original["title"].replace("（动作接执行器时）· ", "")
           .replace("（旧规划评分）· ", "").replace("（默认目录并发）· ", "").replace("（历史分片工具）· ", ""),
           "priority": original["priority"], "mandatory": True, "status": "OPEN",
           "existing_code_targets": sorted({r["path"] for r in original["locations"]}
               | {"src/responsivegpt/" + p for p in EXTRA_TARGETS[original["id"]].split()}),
           "original_evidence": {"file": str((AUDIT / original["evidence"]).relative_to(ROOT)),
                                 "keys": original["evidence_keys"]}, **DETAIL[original["id"]]}
    rows.append(row)
    assert all((ROOT / p).is_file() for p in row["existing_code_targets"])

architecture = [
    dict(id="A01", name="唯一状态提交边界", work_packages=["W2", "W4", "W5"], findings=["F02","F03","F05","F06"]),
    dict(id="A02", name="一致身份", work_packages=["W1", "W2", "W3", "W5"], findings=["F01","F07","F08","F15","F16"]),
    dict(id="A03", name="有效性与三值语义", work_packages=["W2", "W3", "W5"], findings=["F09","F10","F12","F14"]),
    dict(id="A04", name="类型与主体隔离", work_packages=["W0", "W4", "W5"], findings=["F02","F05","F08","F11"]),
    dict(id="A05", name="runner职责与有限资源", work_packages=["W1","W2","W3","W5","W7"], findings=["F01","F07","F14","F15"]),
    dict(id="A06", name="检查到执行闭环", work_packages=["W5","W6","W7"], findings=["F04"])]
ARCH_DETAIL = {
    "A01": ("tests/test_remediation_preference_state.py tests/test_remediation_state_persistence.py",
             "全部状态写入经同一提交器；只读/无证据/错版本路径零持久变更；反馈消费与版本同事务"),
    "A02": ("tests/test_remediation_selection_identity.py tests/test_remediation_cache_identity.py tests/test_remediation_shard_aggregation.py",
             "选择/调用/缓存/恢复/汇总身份可关联；独立集合检查成立；合法复用与错误隔离同时成立"),
    "A03": ("tests/test_remediation_decision_validation.py tests/test_remediation_metric_validity.py tests/test_remediation_frame_serialization.py",
             "invalid/unknown/censored/fallback在schema与序列化及下游资格中不丢失；缺失不改善分数"),
    "A04": ("tests/test_remediation_feedback_lifecycle.py tests/test_remediation_snapshot_integration.py",
             "typed ports实现一致；A/B状态、反馈、缓存、规划与记忆隔离；旧格式迁移及不支持版本拒绝"),
    "A05": ("tests/test_remediation_runner_resources.py tests/test_remediation_request_recovery.py",
             "职责调用图经代码复核；历史窗口有界；至少10000源帧/2身份/4独立run压力及恢复统计验证，资源不超冻结范围"),
    "A06": ("tests/test_remediation_action_execution.py tests/test_remediation_end_to_end.py",
             "最终动作被真实本地仿真状态转移消费；干预/unknown/空集合与反馈因果轨迹完整；不以独立DiLu或mock执行器替代")
}
for control in architecture:
    test_names, closure = ARCH_DETAIL[control["id"]]
    control.update(mandatory=True, status="OPEN", planned_tests=test_names.split(), closure_condition=closure)

packages = [
    dict(id="W0", gate="G1", dependencies=[], hours=[12,18], purpose="冻结完整契约与原G1七项前置"),
    dict(id="W1", gate="G2", dependencies=["W0"], hours=[8,12], purpose="选择/缓存/运行身份"),
    dict(id="W2", gate="G2", dependencies=["W1"], hours=[16,24], purpose="存储/请求/恢复/响应/序列化"),
    dict(id="W3", gate="G2", dependencies=["W1","W2"], hours=[12,18], purpose="时钟/缺失/汇总"),
    dict(id="W4", gate="G3", dependencies=["W2","W3"], hours=[18,28], purpose="偏好与反馈状态机"),
    dict(id="W5", gate="G4", dependencies=["W4"], hours=[12,20], purpose="快慢层/记忆/有效快照集成"),
    dict(id="W6", gate="G5", dependencies=["W5"], hours=[12,20], purpose="最终动作与仿真执行"),
    dict(id="W7", gate="engineering_closure", dependencies=["W1","W2","W3","W4","W5","W6"], hours=[8,12], purpose="全部问题证据终验")]

plan = dict(schema_version=1, plan_id="responsivegpt_remediation_20261107_v1", status="PLANNED_NOT_IMPLEMENTED",
    scope="all 17 audited findings plus six architecture controls, including historical utilities; code fixes and local regression only",
    state_vocabulary=["OPEN","IN_PROGRESS","FIXED_PENDING_REVIEW","VERIFIED","BLOCKED"],
    forbidden_closure_shortcuts=["disable_required_module","delete_or_skip_difficult_cases_without_review","waive_issue_as_unused",
                                "rewrite_historical_results","treat_missing_as_zero","treat_plan_or_tests_as_scientific_support"],
    work_packages=packages, findings=rows, architecture_controls=architecture,
    total_hours=[sum(p["hours"][0] for p in packages),sum(p["hours"][1] for p in packages)],
    integration_contingency_percent=[15,25],
    closure_rule="17/17 findings and 6/6 architecture controls VERIFIED with raw behavioral evidence, complete regressions and sealed hashes; unknown requests retained and governed, never falsely reconciled",
    stage_promotion_rule="Existing 49 criteria and G0→G8 dependencies unchanged; engineering closure does not imply G5-G8 PASS or scientific support")
(HERE / "repair-plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n")

with (HERE / "issue-matrix.csv").open("w", newline="") as f:
    fields = ["id","priority","mandatory","status","title","work_packages","close_after","acceptance_stage","criterion_trace",
              "existing_code_targets","proposed_new_modules","planned_tests","original_evidence_keys","closure_condition"]
    writer = csv.DictWriter(f, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        item = {key: row[key] for key in fields if key in row}
        for key in ("work_packages","criterion_trace","existing_code_targets","proposed_new_modules","planned_tests"):
            item[key] = " | ".join(item[key])
        item["original_evidence_keys"] = " | ".join(row["original_evidence"]["keys"])
        writer.writerow(item)

with (HERE / "architecture-matrix.csv").open("w", newline="") as f:
    fields = ["id","name","mandatory","status","work_packages","findings","planned_tests","closure_condition"]
    writer = csv.DictWriter(f, fieldnames=fields)
    writer.writeheader()
    for control in architecture:
        item = dict(control)
        for key in ("work_packages","findings","planned_tests"):
            item[key] = " | ".join(item[key])
        writer.writerow(item)

def link(path):
    return f"[{path}](<{ROOT / path}>)"

cards = []
for row in rows:
    cards.append(f"### {row['id']} · {row['priority']} · {row['title']}\n\n"
        f"必修；当前OPEN。实施：{' → '.join(row['work_packages'])}；最早最终关闭：{row['close_after']}（关联{row['acceptance_stage']}，{' / '.join(row['criterion_trace'])}）。\n\n"
        "现有落点：" + "、".join(link(p) for p in row["existing_code_targets"]) + "。\n\n"
        "计划新增：" + "、".join(f"`{p}`" for p in row["proposed_new_modules"]) + "。\n\n"
        "改动：\n\n" + "\n".join(f"- {s}" for s in row["changes"]) + "\n\n"
        "最低回归：\n\n" + "\n".join(f"- {s}" for s in row["regression_cases"]) + "\n\n"
        "计划测试：" + "、".join(f"`{p}`" for p in row["planned_tests"]) + "。\n\n"
        "关闭标准：" + row["closure_condition"] + "\n\n"
        "原反例：" + "、".join(f"`{k}`" for k in row["original_evidence"]["keys"]) + "。")
path = HERE / "README.md"
text = path.read_text()
if "<!-- ISSUE_CARDS -->" in text:
    text = text.replace("<!-- ISSUE_CARDS -->", "\n\n".join(cards))
else:
    text = re.sub(r"^### F01 .*?(?=^## 6\.)", "\n\n".join(cards) + "\n\n", text,
                  count=1, flags=re.M | re.S)
path.write_text(text)
print(f"Generated {len(rows)} mandatory issue cards, 6 architecture controls, 20 evidence mappings; hours {plan['total_hours']}")
