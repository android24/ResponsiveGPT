"""Write a non-executable decision package using the recomputed evidence."""
from copy import deepcopy
import hashlib,json,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
PLAN=ROOT/'docs/plans/20261125_g6_decision_v1';BASE=ROOT/'docs/plans/20261028_execution'
def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def ref(p):return dict(path=str(p.relative_to(ROOT)),sha256=sha(p))
def text(name,value):(HERE/name).write_text(value)
def js(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')

a=read(HERE/'analysis.json');feedback=read(HERE/'feedback-chain-diagnostic.json');safety=read(HERE/'safety-frame-audit.json')
latest=ROOT/'docs/verification/20261124_g6_cloud_live_v11/raw';p=read(latest/'development-plan.json')
exposure=read(latest/p['exposure_index']);split=read(latest/p['split'])
prior_targets=set(exposure['target_fingerprints']);prior_contexts=set(exposure['context_fingerprints'])
new_targets={u['target_fingerprint'] for u in split['units']};new_contexts={c for u in split['units'] for c in u['context_fingerprints']}
targets=prior_targets|new_targets;contexts=prior_contexts|new_contexts
assert len(targets)==24 and len(contexts)==65
assert not targets.intersection(exposure['holdout_target_fingerprints'])
assert not contexts.intersection(exposure['holdout_context_fingerprints'])
pool=ROOT/p['holdout_manifest']['path'];assert sha(pool)==p['holdout_manifest']['sha256']
pool_manifest=read(pool)
for name,digest in pool_manifest['files'].items():assert sha(pool.parent/name)==digest
assert len(pool_manifest['files'])==259
pool_review=dict(status='PASS_CURRENT_RECORDED_EXPOSURE_UNION',candidate_pool_manifest=ref(pool),capacity=256,
    members_verified=259,prior_targets=len(prior_targets),prior_contexts=len(prior_contexts),
    newly_exposed_targets=7,newly_exposed_contexts=21,current_recorded_target_groups=len(targets),
    current_recorded_context_groups=len(contexts),target_overlap=0,context_overlap=0,
    registered_formal_executions=0,formal_split_materialized=False,
    scope='Union of the sealed pre-v7 exposure index and all seven v7-v11 development units; not a claim to detect unregistered external executions.')
js(HERE/'holdout-integrity.json',pool_review)
sources=[
 dict(title='EU 2022/1426 consolidated 2026-03-24',url='https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02022R1426-20260324',sections=['Annex II 7.1.1','Annex III Part 2 3.5.5.4.1(a)-(b)','Footnote 1: fatalities per operating hour example'],
      supports='ODD-specific validation and non-increase principles compared with manual driving; it does not directly set a positive risk-difference tolerance for our two-car simulator or our automated baselines.',inference='Zero excess risk is a conservative policy candidate, not a statutory numerical simulator margin.'),
 dict(title='NIST exact binomial confidence limits',url='https://www.itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbici.htm',supports='Invert binomial tails for exact probability limits; derive paired risk-difference bound by a union bound on its two discordant probabilities.',inference='Our p10-p01 construction and internal alpha allocation are the project design, not a vehicle safety standard.'),
 dict(title='NIST Bonferroni method',url='https://www.itl.nist.gov/div898/handbook/prc/section4/prc473.htm',supports='Overall noncoverage is bounded by the sum of individual noncoverage probabilities.'),
 dict(title='NIST one-sided SD confidence limits',url='https://www.itl.nist.gov/div898/handbook/prc/section2/prc231.htm',supports='Chi-square upper bound on SD.'),
 dict(title='NIST normality sensitivity of SD limits',url='https://itl.nist.gov/div898/software/dataplot/refman1/auxillar/sdconfli.htm',supports='The chi-square SD limits require approximately normal data and are highly sensitive to deviations from normality.')]
js(HERE/'source-review.json',dict(accessed_date='2026-11-25',sources=sources,no_positive_simulator_margin_in_reviewed_sources=True))

oldpath=ROOT/'docs/verification/20261122_g6_calibration_v7/formal-protocol-draft-v2.json'
draft=deepcopy(read(oldpath));draft.update(schema_version='g6_formal_protocol_draft_v3',status='NO_GO_FORMAL_CURRENT_EVIDENCE',
    executable=False,formal_protocol_frozen=False,paid_model_calls_authorized=False,formal_N=None,
    active_freeze=ref(BASE/'protocol-freeze.json'),source=ref(HERE/'analysis.json'),previous_draft=ref(oldpath),
    development_decision=deepcopy(a['decision']),pool=pool_review)
fields=draft['fields']
for key in ('candidate_update_rule','controller_mapping_and_fallback'):
    fields[key]['value']['implemented']=True
    fields[key]['value']['implementation_evidence']=ref(ROOT/'docs/verification/20261124_g6_cloud_live_v11/manifest.json')
    fields[key]['reason']='Historical v1 contract plus current actual 900-frame execution; implementation metadata updated only in this new draft.'
fields['prior_exposure_and_split_policy']['value']['formal_holdout']='Sealed 256-candidate pool, unexecuted in registered runs; no formal prefix assigned.'
fields['prior_exposure_and_split_policy']['value']['current_exposure']=ref(HERE/'holdout-integrity.json')
fields['safety_margin_and_rationale']=dict(status='PENDING_DEFENSIBLE_SAFETY_CRITERION',value=None,
    candidate_zero_excess_risk=dict(margin=0,adopted=False,basis='Conservative research policy consistent with non-increase principle; not transferred statutory simulator tolerance.'),
    reason='No reviewed authoritative source supplies a directly transferable positive margin. Current missingness and model-event data do not certify zero population risk difference.',
    sources=ref(HERE/'source-review.json'))
family=fields['primary_comparisons_and_multiplicity']['value']
family.update(safety_bound='U_CP(p10_possible; alpha_family/16) - L_CP(p01_certain; alpha_family/16)',
    safety_estimand=a['safety']['estimand'],safety_internal_one_sided_alpha=.003125,
    substantive_if='Candidate only: preference_U < -0.035 AND paired_safety_U <= an independently justified frozen margin.',
    formal_adoption=False)
fields['primary_comparisons_and_multiplicity']['reason']='Four comparisons and eight endpoint upper bounds retained. Paired risk difference now consistently defined; incomplete runs contribute worst-case discordances. No formal inference is enabled.'
fields['sample_size_and_independent_unit_rationale']=dict(status='NO_GO_UNCONDITIONAL_N_NOT_IDENTIFIED',value=None,
    evidence=ref(HERE/'analysis.json'),reason='Original 7 units retained, 4/3/2/5 complete pairs; complete-case normal-theory planning cannot identify unconditional formal N. Conditional SD-upper precision sizes 26/1864/137196/696 are sensitivities, not authorized study sizes.')
fields['model_and_generation_settings']['value']=p['binding']
fields['source_data_kb_metric_hashes']=dict(status='CURRENT_DEVELOPMENT_IDENTITY_ONLY',value=dict(
    latest_development_plan=ref(latest/'development-plan.json'),source_sha256=p['source_sha256'],
    evaluation_contract=ref(BASE/'contracts/20261107_w0_v1/evaluation-clock-and-missingness.md'),
    development_evidence=ref(ROOT/'docs/verification/20261124_g6_cloud_live_v11/manifest.json')),
    reason='Current identity replaces stale v3-v6 source references in this new draft only. Formal run identity is not materialized.')
for key in ('max_model_requests','max_total_tokens','max_wall_time_seconds','split_manifest_path','run_manifest_path','formal_frozen_at'):
    fields[key]=dict(status='BLOCKED_BY_NO_GO',value=None,reason='No formal N or executable formal manifest. Current v11 single-use authorization is consumed.')
draft['revision_notes']=[
 'v1/v2 historical files and active freeze remain byte-identical.',
 'Current seven-unit calibration replaces old mixed-revision variance references.',
 'Paired safety difference uses both discordant probabilities consistently. Old Full-only probability upper bound was conservative but could never certify non-increase at margin zero.',
 'Exposure inventory advances from pre-v7 17/44 to current recorded 24/65 target/context groups, with zero candidate-pool overlap.',
 'No effect, threshold, observed event label, missing-run status, primary comparison or test allocation is tuned to pass results.']
js(PLAN/'protocol-draft-v3.json',draft)
js(PLAN/'development-decision.json',dict(**a['decision'],analysis=ref(HERE/'analysis.json'),
    diagnostic=ref(HERE/'feedback-chain-diagnostic.json'),safety_audit=ref(HERE/'safety-frame-audit.json'),
    original_cohort_closed=True,remaining_never_started_slots=0,active_route='risk-constrained sparse-feedback own-vehicle preference adaptation'))

passport='## Material Passport\n\n- Origin Skill: academic-research-suite / phase-7-analyze-results-codex\n- Origin Mode: validate\n- Origin Date: 2026-11-25\n- Verification Status: ANALYZED; numerical recomputation and raw consistency verified, scientific claims not confirmed\n- Version Label: g6_development_decision_v1\n\n'
table='| 对照 | 完整配对/原七单位 | Full−对照损失 | 条件正态上界 | 全七单位识别区间 |\n| --- | --- | --- | --- | --- |\n'
for arm,r in a['comparisons'].items():table+=f"| {arm} | {r['observed_pairs']}/7 | {r['mean']:.9f} | {r['conditional_normal_theory_one_sided_upper']:.9f} | {r['full_cohort_identification_interval']} |\n"
precision_table='| 对照 | 插入样本SD的N敏感性 | 使用条件联合SD上界的N敏感性 | 后者在256单位的半宽 |\n| --- | --- | --- | --- |\n'
for arm,r in a['precision'].items():precision_table+=f"| {arm} | {r['plugin_n']} | {r['conditional_sd_upper_precision_n']} | {r['halfwidth_at_256_using_sd_upper']:.6f} |\n"
text('README.md','# G6 开发结果去留与正式可行性决策\n\n'+passport+'''当前决策为 **NO_GO_FORMAL_CURRENT_EVIDENCE**：当前证据不具备进入G7的条件。原35槽开发队列已关闭，没有未启动槽；本次不追加付费调用、不重发未决、不生成正式run ID。G0—G5及四项工程PASS不变，DEV-04/05/06仍HOLD。此结论是开发阶段去留决策，不是正式假设检验失败，也不否定整个研究方向。

## 实际发现

35槽22完成、10失败、3中断。失败分类为连接超时4、读取超时4、账户403两项、供电/休眠两项、进程组监督一项。五份原始封存共8848成员逐项hash匹配，当前222个开发入口源码身份未变。35槽全部保留，6个完整Full运行有3个画像版本始终为0；另3个只形成一次持久更新。六个Full均未改变跟车余量2.0和舒适阈值1.5。

原上下文重算49条Full反馈，其中25条held_uninformative的局部动作差均为0，与存档值和实现一致。完整Full六运行的48条反馈中：24条因局部不可辨识暂缓、13条反馈被提交批次消费、9条仍pending、2条零方向；13条已消费反馈不等于13次画像更新。当前证据支持“即时动作门控与多秒行为反馈可能不匹配”的局限假设，不能证明改变门控必然改善效果，也不能直接归咎于云端模型接入。

44个已完整观测冻结窗口的舒适正损失全为0，不能据此主张恢复了舒适偏好。全部24510已记录物理帧无碰撞，但存在3个模型硬违例帧；它们发生在接近停驶、实际离散加速度与硬jerk约束没有共同可行值时。三帧原分类均可复现，不改名成碰撞，不删为数值噪声，未观测部分不填零事件。

## 偏好与不确定性

'''+table+'''
负值倾向Full，正值倾向对照。每行配对来自不同的完成子集，不能互相排名或假定缺失随机。全七单位识别区间是缺失导致的有限开发队列范围，不是置信区间；条件正态上界假定完整配对独立同分布且近似正态，当前2—5对不足以确认这些假设。四项即使按该条件推演，也均未达到候选实质改善上界小于−0.035的规则。正式C1—C5状态仍NOT_EVALUATED。

## 样本量与安全口径

'''+precision_table+'''
这些N只是旧有正态精度公式在现有数值下的复算。3/4项条件SD上界对应规模超出256候选池，且失访机制未被识别，不能将137196写成正式N或据此追加预算。[NIST明确说明SD区间依赖近似正态且对偏离敏感](https://itl.nist.gov/div898/software/dataplot/refman1/auxillar/sdconfli.htm)。

新v3草案统一风险差为p10−p01，上界为U_CP(p10_possible)−L_CP(p01_certain)。保留四项比较、偏好/安全八项联合家族α=.05，每项安全上界内两尾各.003125。它修正了旧草案“只估Full独有概率”与安全来源复核“估配对风险差”的不一致；全零不一致事件时，256单位的该上界仍为2.228054%。1%/2%正margin的理想零不一致事件敏感性规模为574/286，均超过池容量；3%/5%虽在容量内，也不能据此选择安全margin。零margin在全零不一致事件下没有有限样本认证解，但有明确的对照独有事件时，配对风险差上界可以利用该信息。详见analysis.json，而不是一概声称任何数据都无法检验零margin。[NIST二项精确区间](https://www.itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbici.htm)与[Bonferroni联合覆盖](https://www.itl.nist.gov/div898/handbook/prc/section4/prc473.htm)支持所用统计构造。

欧盟2022/1426要求按ODD论证验收目标，并相对手动驾驶评估整体与相关场景风险不增加；它不直接规定本两车仿真对四个自动化对照的正风险差容许值。10^-7死亡/小时示例不能转作每900帧碰撞或模型硬违例容许差。零margin仅作为本研究保守政策候选，未冻结。[官方合并文本：Annex II 7.1.1、Annex III Part 2 3.5.5.4.1及附注1](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:02022R1426-20260324)。

## 具体接续

当前版本不转正式实验。下一工作包先做已有主线的版本化方法修订准备：核对“原决策即时动作差”对多秒行为反馈的适用性，先固定反例和保护条件，再形成v2方法规范与离线验收；不得直接降低0.01门槛或取消双上下文要求来迎合本次分数。无新增数据集、模型家族、人类标注或训练任务。任何后续方法修改必须新版本、新证据及受影响门禁返验；旧结果不改标签。只有新的开发证据与可辩护安全/精度/预算决定完成后，才重新讨论正式N与冻结。

新草案见 ../../plans/20261125_g6_decision_v1/protocol-draft-v3.json；下一步工作包见 ../../plans/20261125_g6_decision_v1/README.md。活动protocol-freeze.json未改，256候选池259成员hash一致，已登记曝光由17目标/44上下文更新为24/65，候选池交集仍为0。
''')
text('analysis-provenance.md','# 分析来源\n\n'+passport+'''analysis.py读取v7—v11五份不可变manifest并验证全部8848成员；每条记录保留原slot_id、source_batch和batch_status。主对比只用COMPLETED且冻结终点observed的配对作描述，所有原七单位用识别区间保留。来源及SHA见input-integrity.json。

- analysis.json：35槽、偏好重算、条件精度、缺失和安全风险差界。
- feedback-chain-diagnostic.json：49条原反馈及其原决策/动作差复算，含完整48反馈子集。
- safety-frame-audit.json：24510物理帧扫描，3帧硬违例完整位置与数值。
- holdout-integrity.json：当前记录曝光并集24/65与候选池排重；未执行正式池。
- source-review.json：本轮复核的一手来源、准确适用范围及研究推论。

主终点为每个冻结窗口三个无量纲行为损失的等权均值，再对两个窗口等权平均。逐窗/逐成分重算与封存结果一致。局部动作差复算调用当前未修改生产函数，只证明存档分类一致，不证明反事实动作的长期后果。没有模型重跑、训练或旧结果标签更改。
''')
text('hypothesis-evaluation.md','# 开发假设评价\n\n'+passport+'''| 固定问题 | 开发判断 | 证据与限制 |
| --- | --- | --- |
| Full在少反馈下相对四对照有实质持续改善 | INCONCLUSIVE | 4/3/2/5配对，四个完整队列区间均跨0；透明与近邻完整配对均值对Full不利。 |
| 风险约束下保持偏好且总体风险不增加 | INCONCLUSIVE | 0已观察碰撞、3模型硬违例、13非完成槽；没有认证零总体风险差。 |
| 结构化推理独立带来收益 | UNTESTED | 本矩阵未隔离结构化流程与门控/状态算法/调用成本的贡献。 |
| 快慢分工独立改善质量成本 | UNTESTED | 真实快慢闭环已接通，但未执行识别其独立效果的匹配消融。 |
| 动作进入实际仿真并支持泛化 | 工程链路可核验；泛化UNTESTED | 真实动作改变仿真状态；只验证当前受控纵向仿真和一个调用模型，未执行正式留出。 |

以上不是G7/G8正式科学判定；全局C1—C5保持NOT_EVALUATED。零舒适损失不是舒适参数恢复。门控可能过于保守为待验证方法局限，不作新因果结论。
''')
text('evidence-to-claim-map.md','# 证据—主张映射\n\n'+passport+'''| 主张 | 分档 | 对应证据 | 可写边界 |
| --- | --- | --- | --- |
| 主线快慢/反馈/执行闭环已运行 | supported（工程） | v11及前序原始轨迹/调用账本，24510物理帧 | 仅当前版本、受控仿真、实际配置 |
| 当前Full全面优于强对照 | unsupported by current evidence | analysis.json四比较及全部七单位缺失界 | 不声称广泛占优，不把缺乏支持等同真实效果为零 |
| 门控限制了部分可见反馈进入持久状态 | qualified（机制观察） | feedback-chain-diagnostic.json | 49条反馈可复核；未证明取消门控会改善效果 |
| 0碰撞意味着0安全事件/总体安全 | unsupported | safety-frame-audit.json | 保留3模型硬违例和未观测部分 |
| 舒适偏好已经恢复 | unsupported | 44/44冻结窗口舒适正损失为0，但六个Full舒适阈值不变 | 仅可报告观察到阈值未被超越 |
| 新模型/新场景/真人泛化 | untested | 正式池未执行、仅一个本轮模型和模拟反馈 | 不外推真人满意度或额外家族 |
''')
text('limitations.md','# 限制\n\n'+passport+'''7个模拟目标/环境单位不是7名真人，也不是24510个独立样本。完成状态可能与上下文长度、目标或时间段相关，未证明MCAR/MAR。22/35完整槽与1/7完整五臂单位不能通过删除失败补成完整矩阵。模型服务的报告名不证明服务端权重永不变，运行按槽串行且跨日期，时间/服务状态可能构成混杂。

完整配对2—5个，无法可靠校验正态或估计总体尾部；小样本重抽样不修复选择性缺失。识别区间与抽样CI分开。未冻结正安全margin，零碰撞不消除已记录硬违例；近零车速的模型约束定义不等于道路事故严重度。风险比较未使用真人手动驾驶基线。舒适窗口没有正损失，不能证明舒适维度参数可恢复。

局部即时动作差和跨上下文合并观察到限制学习，但当前比较不隔离各机制因果贡献。未执行正式候选池，未证明未见场景/模型族/真人泛化。对算法的任何修订必须升版，不把本分析当作调参成功证据。
''')
text('scientific-conclusions.md','# 当前可成立的结论\n\n'+passport+'''观测：35槽全部有不可变终态，22完成、13失败/中断。Full六个完整运行中三次没有持久更新，全部保持跟车余量2.0；44个完整冻结窗口的舒适损失均为0。25条held_uninformative的原始动作差均为0。0已观察碰撞与3模型硬违例必须同时报告。

统计：所有主比较的原七单位偏好识别区间跨零；所列完整配对及正态精度均有条件，正式N尚未可辩护地确定。当前安全数据未认证总体风险不增加。开发主效果INCONCLUSIVE，机制独立增益与泛化UNTESTED。

解释：即时动作差门控可能与多秒行为反馈的学习目标存在时间尺度张力，需版本化离线反例设计后再谈修改。当前存档和代码相符，无依据称云端模型接入失效或任意降低门槛能解决问题。

决策：当前证据NO_GO进入正式实验；研究主线保留，转入有明确约束的下一方法修订准备。全局C1—C5不改成SUPPORTED/NOT_SUPPORTED；G6保持IN_PROGRESS，G7/G8未启动。
''')
fallacies=[
 ('Simpson反转','CAUTION','不同对照使用不同完成子集；逐单位差值全部保留，不对四行均值直接排名。'),
 ('生态谬误','CONTROLLED','推断限于模拟目标/环境单位，不推断真人或相邻帧独立性。'),
 ('Berkson选择偏差','CAUTION','运行成功可能由上下文和服务状态共同影响；未证明缺失随机。'),
 ('碰撞变量偏差','CAUTION','完成是处理后变量；完整配对只描述，主分母仍为七单位。'),
 ('基率忽略','CONTROLLED','0碰撞、3硬违例与未观测部分分开；不以帧数作为独立事件试验数。'),
 ('均值回归','CONTROLLED','七单位为事前清单，不挑最差目标补跑；不把适配前后变化作单独因果结论。'),
 ('幸存者偏差','CAUTION','13非完成槽保留，识别界逐项计算，不填零或删除。'),
 ('多处寻找显著','CONTROLLED','四主比较及八端点家族保留；成分与门控诊断为事后探索。'),
 ('分析分叉路径','DISCLOSED','v3只修正未冻结草案的一致性和陈旧身份；保留原版本与本轮全部计算，不改变.035门槛。'),
 ('相关当因果','CAUTION','未用现有完整矩阵分解CoT/快慢/门控的独立因果效应。'),
 ('反向因果','CONTROLLED','只核验原反馈对应的已记录决策及到达时间；没有未来目标反馈回流。')]
ft='| 项 | 结论 | 处置 |\n| --- | --- | --- |\n'+''.join(f'| {name} | {status} | {note} |\n' for name,status,note in fallacies)
text('phase7-validation.md','# 开发分析核验\n\n'+passport+'''本轮在G6内完成统计分析，不是项目G7/G8验收。输入5份manifest/8848成员逐项核验；222个当前源码摘要与v11执行身份一致；259候选池成员hash一致。主均值/SD/识别区间重算与封存v11一致；44窗口损失逐成分分解后重合；正态SD上界与最小精度N重新求解；二项界由逆分布复算，并核对零事件闭式及最低N前一整数反例。

49条Full反馈的原局部差值重算一致；25条held_uninformative全部是相同即时候选和最终加速度。原始outcome扫描24510帧与累计记录一致，3帧硬违例分类重现。生产代码、固定评价器、协议活动冻结、效应阈值、历史状态不变。633回归是v11已封存工程证据的引用，本轮没有重新运行或冒充新的633测试。

统计/方法谬误11/11项已检查；CAUTION保留，不把“检查过”写成“均无风险”。

'''+ft+'\n完整数值见analysis.json，来源与角色范围见analysis-provenance.md。\n')
text('results-analysis-report.md','# G6开发结果分析报告\n\n'+passport+'完整报告见[README.md](README.md)。\n\n'+table+'\n不确定性、样本量、安全、机制和下一工作包在README中逐项说明。\n')
text('phase7-handoff.md','# G6内的分析交接\n\n'+passport+'''交接给下一方法设计/离线开发工作包，不交接为论文或G7正式实验READY。必读analysis.json、feedback-chain-diagnostic.json、safety-frame-audit.json、hypothesis-evaluation.md与limitations.md。

下一工作包按计划README的R1→R4推进。先固定原决策即时可辨识性与反馈行为窗口的适用边界、保护反例和可反驳预测；如需修订，仅形成v2方法规范及离线验收后再落代码。不得直接放宽0.01阈值、删双上下文或删失败样本。旧七单位仍是开发用途，正式256候选池保持未用。

当前版本停止于正式执行入口之前。DEV-04/05/06仍HOLD，工程PASS不变。任何后续付费调用、新版本实验预算和manifest需单独满足门禁与实际授权，原v11授权不继承成无限额度。
''')
(PLAN/'README.md').write_text('''# G6当前版本去留与下一工作包

当前决策：NO_GO_FORMAL_CURRENT_EVIDENCE。这里完成开发证据收口，不把G6标为PASS，不启动正式实验。决策及新v3非执行草案已落盘；活动冻结与原历史文件不改。

| 优先级 | 工作 | 具体产物和通过条件 | 范围 |
| --- | --- | --- | --- |
| R0 已完成 | 35槽/七单位结果、故障、精度与安全口径复核 | 22/10/3终态、4/3/2/5配对、8848封存成员、49反馈、24510帧可复算；v3口径一致 | 0新模型调用、0源码改动 |
| R1 下一项 | 反馈可辨识性与行为窗口的版本化设计审查 | 针对25条零即时动作差，以及3/6完整Full无更新，固定适用条件、反例、可反驳预测和风险 | 不直接降低阈值或挑有利目标 |
| R2 | 必要时形成v2方法规范和离线验收清单 | 明确旧/新更新规则及原反馈所有权、临时/长期、强制制动、未知、旧版本和重复证据的保护；写明预期被推翻结果 | 主线内局部修订，不新增模型族/数据集/人工标注/训练 |
| R3 | 按新规范实现并返验实际调用链 | 新版源码身份、适配/冻结隔离、完整五对照离线闭环和原机制反例；修改前失效受影响门禁，不改历史结果 | 新目录/版本，费用为0的工程验收优先 |
| R4 | 重新审查有限真实开发及正式可行性 | 预定全部单位、对照、N依据、未知/失败/停止规则和精确预算；安全界限有可用依据；新方法证据不能借旧结果 | 只有实际授权且门禁满足才调用模型；不使用正式池调参 |

R1/R2属于后续方法设计，尚未声称完成，也未修改现行算法。若新设计不需要改变方法，保留现行版本并记录理由；不能为获得正结果而强行升版。

## 已纠正的准备问题

新protocol-draft-v3.json引用同版本v7—v11真实开发证据、当前模型和源代码身份；补入已实现的执行证据、当前24目标/65上下文的已登记曝光。旧v2仍保留。安全风险差统一为p10−p01，置信上界使用两项discordance区间。正安全margin仍未选择，0仅是保守候选。正式N仍null，不生成正式run ID或冒充可运行清单。

## 冻结限制

DEV-04：候选delta=.035不变，四比较八上界家族不变；安全政策及其可验证含义待可辩护决定。

DEV-05：存在缺失与正常性/独立性假设限制，正式N尚不能由当前完整子集方差直接确定。条件敏感性N不是正式N，也不授权巨额扩跑。

DEV-06：上述问题及正式runner/manifest预算未收口，不冻结活动协议。256候选池仍未分配正式前缀、未进入正式执行。

证据报告见 ../../verification/20261125_g6_decision_v1/README.md。
''')
print(json.dumps(dict(status=draft['status'],draft=str((PLAN/'protocol-draft-v3.json').relative_to(ROOT)),exposure=[len(targets),len(contexts)],pool_members_verified=259,formal_N=None,new_model_calls=0),ensure_ascii=False))
