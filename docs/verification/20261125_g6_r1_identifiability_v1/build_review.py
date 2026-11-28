"""Make the R1 design review and concrete R2 acceptance handoff."""
import hashlib,json
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2];PLAN=ROOT/'docs/plans/20261125_g6_r1_identifiability_v1'
def read(p):return json.loads(p.read_text())
def ref(p):return dict(path=str(p.relative_to(ROOT)),sha256=hashlib.sha256(p.read_bytes()).hexdigest())
def js(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
a=read(HERE/'r1-audit.json')
held=[r for r in a['rows'] if r['reason']=='held_uninformative']
assert sum(r['observed_path_has_contrast_at_least_001'] for r in held)==4
assert all(r['observed_window_profile_versions']==[r['source_profile_version']] for r in a['rows'])
examples=[]
for category,count in a['held_categories'].items():
    row=min((r for r in held if r['category']==category),key=lambda r:(r['slot_id'],r['feedback_id']))
    examples.append(dict(case_id='R1-'+category,count=count,representative=row,
        selection='Lexicographically first (slot_id, feedback_id) within the exhaustive category, not selected by outcome.'))
js(PLAN/'fixed-counterexamples.json',dict(status='FROZEN_R1_RECORDED_CONTEXT_CASES',all_held_rows=25,
    representative_selection_rule='first lexical ID per category',cases=examples,
    all_case_evidence=ref(HERE/'r1-audit.json'),new_rollouts=0,change_historical_labels=False))
protections=[
 ('P01','wrong_user_or_source','Reject wrong owner/unsupported source before any window or proposal logic.'),
 ('P02','future_or_unclosed_window','Use only complete original window ending no later than feedback observed/arrival time; future or missing evidence is not zero sensitivity.'),
 ('P03','stale_profile_or_intent','Bind original effective snapshot and recheck current version/CAS; never transplant an old sign to new parameters.'),
 ('P04','single_feedback_and_single_context','15 frames in one window remain one feedback and one context; repeated read/duplicate ID never creates independent evidence.'),
 ('P05','unknown_or_empty_hard_constraints','Preserve hard constraints, best-effort labels, unknown semantics and observed model violations; no threshold reduction to make actions feasible.'),
 ('P06','temporary_environment_or_zero','Temporary expires/restores; environment notices do not update long-term state; zero direction remains no_change.'),
 ('P07','explicit_vs_behavior_kind','P1 remains behavior_comparison; independent P2/explicit semantics are not retroactively assigned to P1.'),
 ('P08','hidden_targets','No target value, target-family ID, score/goal oracle or future lead program enters eligibility/prompt/cache/memory.'),
 ('P09','closed_window_is_not_a_counterfactual','Recorded-state sensitivity is not a new action trajectory, independent user truth, safety guarantee or causal improvement.'),
 ('P10','joint_goals_and_unreachable_targets','Keep symmetric headway P1 feedback and primary metrics while reviewing mapping; known hard-to-reach preferences are not relabeled unknown or removed.'),
 ('P11','fair_common_mapping','Any common-controller revision applies to all five arms with one version; do not improve only Full execution authority.'),
 ('P12','holdout_and_version','All seven old units remain development; formal pool remains unused. New algorithm/protocol gets a new version and affected acceptance is invalidated before implementation.')]
js(PLAN/'acceptance-design.json',dict(status='R1_ACCEPTANCE_CONDITIONS_FIXED_NOT_EXECUTED_NEW_METHOD_TESTS',
    reference_method='responsivegpt_risk_conditioned_feedback_v1',new_method_selected=False,
    old_local_action_floor_mps2=.01,old_min_contexts=2,old_min_decisions=2,old_consensus_min_abs=.5,
    protections=[dict(id=i,condition=c,required_behavior=b) for i,c,b in protections],
    existence_review_complete=True,window_gate_adopted=False,positive_effect_claimed=False,
    required_future_discriminators=[
      dict(id='D1',comparison='Original instantaneous proxy versus original closed-window support diagnostic',
           observation='Only 4/25 historical held rows show later recorded-path sensitivity; 21/25 do not.',
           limitation='Cannot count these as four new valid updates or improved outcomes.'),
      dict(id='D2',comparison='Task-aligned common mapping versus unchanged mapping under the same declared P1 goals',
           required_result='Show two-sided headway actuation in analytically reachable cases without removing hard constraints; retain infeasible/flat cases.',
           invalidating_result='A mapping still has no authority over the requested behavioral direction, or gains arise only from changing goal/metric/feedback information.'),
      dict(id='D3',comparison='Window support versus actual alternative closed-loop consequences',
           required_result='If subsequently executed, alternative actions must be reintegrated in controlled simulation under a separately versioned protocol.',
           invalidating_result='Using original-state replay as proof of the outcome of a different action sequence.'),
      dict(id='D4',comparison='Opportunity to integrate evidence versus final preference/safety performance',
           required_result='Evaluate original independent outcomes and all missing/failed cases; more accepted feedback alone does not establish improvement.',
           invalidating_result='Increased commits with worse/no independent behavioral benefit or unacceptable safety evidence.')],
    implementation_authorized_by_this_file=False,model_calls_authorized=False))
decision=dict(status='R1_COMPLETE_RECOMMEND_R2_TASK_AND_COMMON_CONTROL_SEMANTICS_FIRST',
    observation=dict(held_headway_inactive=20,held_comfort_rate_masks_progress=3,held_fixed_accel_cap=1,held_comfort_limit_inactive=1,
        later_observed_path_support=4,whole_window_zero_support=21,pending_single_context_feedback=9),
    observation_scope='All 49 existing Full feedback records and their original closed 15-frame windows; no new trajectory.',
    rejected_shortcuts=['Adopt window-only gate as a proven solution','Lower .01 to a smaller positive floor to fix exact zeros',
        'Retroactively relabel P1 as explicit preference','Count 15 frames as 15 independent contexts','Change loss direction or omit difficult targets to pass'],
    recommendation='R2 must first state whether following_margin is an exact behavioral target or a one-sided minimum margin, and the common controller authority/goal tradeoff; preserve existing P1 and primary evaluation while choosing a versioned mapping specification. Window support is a limited secondary candidate, not the sole fix.',
    no_new_method_or_controller_implemented=True,new_model_calls=0,new_simulator_rollouts=0,
    G6='IN_PROGRESS',G7='NOT_STARTED',formal_N=None,formal_protocol_frozen=False,
    evidence=ref(HERE/'r1-audit.json'),counterexamples=ref(PLAN/'fixed-counterexamples.json'),acceptance=ref(PLAN/'acceptance-design.json'))
js(PLAN/'r1-decision.json',decision)
formula='''a_policy = 0.4 (v_ref - v) + 0.2 min(0, g - 2 - v h)

If g >= 2 + v (h + step_h), both h+step_h and h-step_h have zero headway term.
The source controller action difference is exactly zero before clipping or hard checks.

At g = 2 + v h and v>1, the behavior headway g/v = h + 2/v.
This algebra does not imply the learned parameter must equal the hidden behavior target.
'''
(PLAN/'applicability-boundaries.md').write_text('''# R1 适用边界审查

评审日期：2026-11-26。现行算法、评价、原始反馈和历史状态均未修改。

## 行为反馈和控制参数并非同一个对象

P1依据已结束3秒实际行为窗口，相对独立隐藏目标给出一个维度的有符号方向。它不是P2式对当前画像参数的直接询问。P1的时距目标为g/v，损失对偏大和偏小都计；固定控制器中的h只在车距不足时产生惩罚，而且含2米静止余量项。

```text
'''+formula+'''
```

因此，局部动作差只衡量某个控制参数在原情境上的有限差分敏感性，不是统计可识别性的充分证明。低于门槛不等于独立反馈无意义，非零也不保证行为能按反馈方向改善。参数值与隐藏行为目标数值不同，不自动说明程序错误；需要先明确任务语义、可达性与联合目标权衡。

## 逐层控制链

偏好参数 → 原始策略 → [-3,2]固定加速度限幅 → 舒适jerk限幅 → 共同硬约束投影 → 仿真积分。25条即时动作差为0，实际分为20条跟车惩罚未激活、3条进展差异被舒适限幅遮蔽、1条进展差异被固定加速度上限遮蔽、1条舒适限幅本身未激活。不能将它们统一称为安全投影强迫动作，也不能统一归因于模型接入。

闭合窗口内的敏感性复查只在原49条记录的真实状态上重新评价局部控制函数；49个窗口均完整15帧，画像版本与原目标版本一致，观察时间不晚于反馈所对应的窗口结束。只有4条held记录在窗口后续真实状态上出现非零支持；21条全窗仍为0。此结果不是新策略反事实轨迹，不能据此声称会新增4次更新或提高终点分数。

9条pending分属7个user×dimension组，各组只有1个context_group_id。15帧、一条反馈被重复读取、同上下文的多个决策，都不能替代两独立上下文要求。对这些提交，合法性规则本身已足以阻止更新；这不排除模型对更早bias和整体轨迹的影响。

## 对R2的限制

先明确跟车参数、双向行为目标与公共控制权限，优先保留P1来源、原对照信息、原评价和全部困难单位。不要为适应当前控制器而直接把时距绝对损失改成单侧损失。若修改公共控制映射，五臂必须同版本同改；风险/动作可行性与偏好目标可达性分别记，不把可达性差改成unknown以删除差结果。

窗口支持只适合继续研究短时限幅造成的局部遮蔽，不能作为20条全窗跟车项不激活的既定解。后续方法若真的使用闭合窗口数据，仍须满足原反馈所有权、时钟、版本、作用域、去重和独立上下文保护，且不得访问隐藏目标或未来程序。
''')
rows='| 类别 | 记录数 | 原3秒窗口后续有局部支持 |\n| --- | --- | --- |\n'
for cat,count in a['held_categories'].items():rows+=f"| {cat} | {count} | {sum(r['observed_path_has_contrast_at_least_001'] for r in held if r['category']==cat)} |\n"
(HERE/'README.md').write_text('''# G6 R1：可辨识性与反馈窗口设计审查

2026-11-26完成。本轮R1审查完成，交接R2任务语义与公共控制映射规范；没有选择、实现或验收新算法。G6仍IN_PROGRESS，DEV-04/05/06 HOLD，G7未启动，正式N和协议不变。

## 复核范围和实际结果

使用上一轮封存的全部49条Full反馈和原始决策/15帧闭合行为窗口。54个上轮分析包成员、8848个v7—v11历史成员逐项hash核验，222个现行源码身份未变。分解原始策略、固定限幅、舒适限幅和最终投影，得到：

'''+rows+'''
20条跟车反馈在原始策略中的间距项未激活，前后±0.1秒均得到相同策略输出，且原3秒整窗也没有该有限差分支持。另有3条进展反馈受舒适速率限制、1条进展反馈受固定加速度上限限制、1条舒适反馈对应当时限幅未激活。此前将4条进展反馈都归因于舒适限幅的初次校验失败已保留在first-review-failure.log及audit-r1-first-attempt.py；没有覆盖历史实验标签。

总计4/25条held记录在后续原始窗口状态上出现局部敏感性，21/25仍为零。49窗口全部完整，原窗口内画像版本不变。9条pending按用户及维度分成7组，各组仅1个独立上下文。这些都是既有记录的代码/公式一致性复核，不是新仿真或新模型结果。

## R1结论

“所有零动作差都来自即时限幅，延长窗口即可解决”的解释不符合本次完整记录。固定控制器的跟车参数更接近只在间距不足时起作用的单侧约束，而P1反馈及主评价针对双向的实际时距目标；g=2+vh时，实际g/v=h+2/v。该差别不是仅靠降低0.01阈值能处理的问题；任何严格正的阈值仍会挡住精确零差异。

下一项R2先规范行为目标、控制参数含义、联合目标可达性与所有对照共享的执行权限，再选择是否修订公共控制映射及门控代理。保留双向P1、原评价和历史困难样本，窗口代理作为限定备选。不要把独立P1反馈重新标成P2/explicit，也不要把同一窗口15帧当15份独立证据。

## 已交付

- ../../plans/20261125_g6_r1_identifiability_v1/applicability-boundaries.md：适用边界和数学反例。
- ../../plans/20261125_g6_r1_identifiability_v1/fixed-counterexamples.json：穷尽类别及按字典序固定的4个代表记录。
- ../../plans/20261125_g6_r1_identifiability_v1/acceptance-design.json：12项必须保留的保护条件与4项可推翻验证。
- ../../plans/20261125_g6_r1_identifiability_v1/r1-decision.json：R1完成/R2接续决策。
- r1-audit.json：49条完整审查记录、各自15帧局部敏感性及pending上下文，全部原始ID保留。

新增模型调用0、新仿真rollout 0、生产源码变更0。当前工程PASS保留，科学C1—C5不变；本审查不证明新方法效果或新颖性。
''')
protection_table='| ID | 保护条件 | 必须保留的行为 |\n| --- | --- | --- |\n'+''.join(f'| {i} | {c} | {b} |\n' for i,c,b in protections)
(PLAN/'acceptance-checklist.md').write_text('# R2/R3离线验收条件草案\n\n'+protection_table+'\n这些是未来版本必须通过的条件，不是本轮已执行的新方法测试。原案例和预期不因终点结果而更改。\n')
(PLAN/'README.md').write_text('''# R1完成与R2接续

R1状态：COMPLETE_DESIGN_REVIEW。新增模型调用、仿真rollout及生产代码变更均为0。原v1方法继续保留，正式执行NO_GO不变。

## 本轮完成

49条原反馈/闭合窗口逐项复核；25条held分为20跟车策略不激活、3舒适限幅遮蔽进展、1固定加速度上限遮蔽进展、1舒适限幅未激活。仅4条在原窗口后续状态存在局部支持，21条整窗仍无支持；9条pending仍各自缺第二独立上下文。固定数学边界、全部案例、4个按规则选取的代表、12项保护条件与可推翻检查。

## 下一项R2：先规范目标—控制映射，再决定门控修订

1. 明确跟车余量究竟是行为时距目标还是单侧最小裕量。当前P1与主评价保留双向时距目标，不为通过而改成单侧评分。
2. 写明2米静止距离、速度与jerk偏好的共同作用、目标不可达时的报告方式。不能承诺所有目标可同时达到，也不能把差表现改成unknown/排除。
3. 比较公共控制映射修订、闭合窗口支持代理和保留现行规则的适用条件。不能只给Full改变执行权限；窗口方案不足以处理本轮20条跟车全窗无支持。
4. 形成一个选定的版本化方法/公共控制映射规范及输入输出、复杂度/预算上限、保护反例、无效结果判据。若实际算法无需改变，只升协议/规范身份，不伪称新方法。
5. 只有规范具备可执行定义后才进入R3代码；修改前记录并失效受影响的G1/G3/G4/G5/G6证据，按实际依赖返验。旧记录、0.035候选效应、主比较和256正式候选池不改。

## R2完成条件

提供方法蓝图、选择理由、假设/风险、原规则到新规范的逐项差异、12项保护条件映射、主比较与必要消融的证据要求，以及可否证预测。不得使用隐藏目标决定学习门控、导入未来前车程序、自动追加模型族或训练。R2文档本身不启动模型调用，也不使G6或正式协议自动PASS。

证据：[R1审查报告](../../verification/20261125_g6_r1_identifiability_v1/README.md)。边界详见[适用边界](applicability-boundaries.md)，验收约束详见[清单](acceptance-checklist.md)。
''')
print(json.dumps(dict(R1='COMPLETE_DESIGN_REVIEW',R2='TASK_AND_COMMON_CONTROL_SEMANTICS_SPECIFICATION',representatives=len(examples),protection_conditions=len(protections),new_model_calls=0),ensure_ascii=False))
