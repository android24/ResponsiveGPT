"""Materialize W0 normative documents; this does not implement the runtime."""
import csv
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[4]
if (HERE/"manifest.json").exists(): raise RuntimeError("Contract version is sealed")
def save(n,x): (HERE/n).write_text(json.dumps(x,ensure_ascii=False,indent=2)+"\n")
PARAM={
 "contract_version":"responsivegpt_preference_contract_v1","method_version":"responsivegpt_risk_conditioned_feedback_v1",
 "task":"two_vehicle_longitudinal_v1","schema_version":"responsivegpt_contracts_v1",
 "preferences":{
  "following_margin_s":{"unit":"s","minimum":1.0,"maximum":3.5,"initial":2.0,"step":0.1},
  "comfort_jerk_mps3":{"unit":"m/s^3","minimum":0.5,"maximum":3.0,"initial":1.5,"step":0.1},
  "progress_speed_mps":{"unit":"m/s","minimum":10.0,"maximum":30.0,"initial":20.0,"step":0.5}},
 "simulation":{"dt_s":0.2,"fast_interval_frames":5,"max_episode_s":60.0,"max_run_frames":10000,
               "feedback_window_s":3.0,"feedback_arrival_delay_frames":1,"speed_limit_mps":30.0,
               "preference_score_windows_s":[[3.0,12.0],[42.0,57.0]]},
 "controller":{"kv_per_s":0.4,"kg_per_s2":0.2,"desired_standstill_gap_m":2.0,
               "comfort_accel_min_mps2":-3.0,"accel_max_mps2":2.0,"fast_bias_min_mps2":-1.0,"fast_bias_max_mps2":1.0},
 "shared_constraints":{"minimum_gap_m":2.0,"minimum_time_headway_s":0.8,"ego_brake_bound_mps2":8.0,
                       "lead_brake_bound_mps2":8.0,"hard_jerk_mps3":8.0,"maximum_observation_age_s":0.2,
                       "feasibility_tolerance_m":1e-6},
 "evidence":{"buffer_per_dimension":32,"min_behavioral_decisions":2,"min_behavioral_context_groups":2,
             "consensus_min_abs":0.5,"local_action_contrast_floor_mps2":0.01,
             "default_temporary_ttl_s":10.0,"maximum_temporary_ttl_s":60.0},
 "resources":{"history_frames":64,"rag_top_k":4,"cache_entries_per_run":256,"users_per_validation_run":2,
              "independent_concurrent_runs":4,"writers_per_run":1,"pending_slow_per_user":1,
              "max_rss_mib_per_run":1024,"max_raw_output_mib_per_run":512,"max_contract_inference_requests":0},
 "parameter_status":"engineering design defaults, not empirically optimal; changes require a new method/contract version",
 "formal_effect_size_and_safety_noninferiority_margin":None}
save("parameters.json",PARAM)

DOCS={
"task-contract.md":r'''# 任务契约：双车纵向反馈适配 v1

方法目标：在固定共同执行约束下，用有限受控模拟反馈形成可保持的本车纵向偏好；风险暴露与临时要求不默认成为长期偏好证据。可观测成功指向未用于适配的完整场景中独立行为损失、保持/恢复与真实控制后果，而非画像数值变化。

本版本选择双车、单车道、完全可观测的确定性纵向工程任务。车辆是带非负速度的质点，gap是前车尾到本车头的纵向净距。任务无行人/换道/路口；不研究本车之外的其他主体偏好。初始状态和前车加速度程序属于模拟环境，不是学习目标。选择依据为三个目标维度均可控制、无需额外依赖，非按效果选样。

状态为(x_ego,v_ego,a_prev,x_lead,v_lead,time)，位置米、速度m/s、加速度m/s²。源帧t对应time=t*0.2秒；低层执行5Hz、快层每5帧一次。60秒/episode与10000源帧/run是工程资源范围，不是正式样本量。参数规范见parameters.json。

长期偏好只含following_margin_s、comfort_jerk_mps3、progress_speed_mps。前两者分别为目标时距和舒适jerk上限，第三个为自由行驶目标速度；各维度单位、边界、初值、单次最大增量在parameters.json。更小comfort_jerk值表示更平顺，不能把“增加平顺”解释为增加该数值。共同最小距离/时距、物理制动、速度上限属于约束，不可学习调低。

四类结果独立：risk是声明模型下的物理风险/可行性；compliance是模拟任务规则（例如速度上限）的符合性，证据不足unknown；action_feasibility是本时刻动作可行性；preference是受控主体的长期目标。高风险不自动违法，合法动作不自动受偏好喜爱，unknown不自动False。

评价方式分开：adapt_then_freeze中适配结束后画像/用户记忆只读；online_predict_then_feedback中先记录当前预测、执行和计分，再允许到达的反馈影响后续决策。不同协议分别标记，不混为一个结果。环境观察、公共KB读缓存、诊断和成本账本可刷新，但不能借它们写用户长期状态。

首批新主链只用生成仿真，不选highD/inD/rounD作为主评价样本。三数据集和历史17矩阵登记为已开发/审查的旧资产；不冒充未见真人用户或新方法效果。旧指标/工具F12/F13/F16/F17仍按专项计划修复和合成回归。

当前只有契约，仿真env、偏好状态机和新执行入口待W1—W6实现。W0不安装highway-env、不生成轨迹或正式holdout、不调用模型。运行时必须拒绝缺失实际模型身份/预算的付费模式；合同验证模式请求预算为0。
''',
"state-feedback-contract.md":r'''# 状态、反馈与提交契约

所有对象带schema_version。长期状态由(user_id,version,content_hash)标识；临时意图有自己的版本、start_time、expires_at和scope。环境风险独立存储；同一决策所用EffectiveSnapshot不可变，并向reactive/planning/RAG/执行共享user/version/hash。公共KB与用户反馈记忆分区，反馈检索不会形成新的独立真值。

反馈必含feedback_id、user_id、target_decision_id、observed_at_time_s、arrived_at_time_s、source、kind、scope、dimension、direction、schema_version和raw_text。当前source只允许controlled_simulation进入学习；model_inference只准诊断；没有human来源数据，不得改标签称真人反馈。direction为参数坐标的-1/0/+1，不是自然语言“更平顺”的未经翻译方向；target数值和隐藏目标ID不得出现在方法输入。

kind分behavior_comparison、explicit_preference、environment_notice。scope分persistent、temporary、environment、uncertain。任何scope缺失/歧义为uncertain，不猜永久。环境通知不学习；模型自提tuning不构成反馈。explicit_preference可以在强制制动时有效；behavior_comparison必须通过局部可辨识性检查，不能机械屏蔽全部高风险反馈。

有效性：decision必须存在且属于相同user/run，decision.time<=observed_at<=arrived_at<=处理时刻；行为反馈还要求目标决策窗口已结束。重复(user,feedback_id)同内容返回既有状态，同ID不同内容拒绝。跨用户、未来、无目标、来源不支持或版本不支持隔离并记原因，不由LLM重新解释成有效。

临时意图取值为有界三维delta；expires_at必填，兼容入口仅在显式temporary时可用10秒默认TTL，最大60秒，左闭右开[start,expires)。同一维度冲突临时意图按(arrived_at,feedback_id)排序取最后一条，不把相加饱和当作稳定偏好。撤销和到期恢复原长期值；TTL用source time不按模型调用次数递减。

快照合成：迁移时填初始值→长期偏好→有效临时delta→仅填缺省的场景默认→参数边界检查。场景default/bias不得绝对覆盖已有偏好。真正的动作硬约束在执行器施加，保留base/effective/candidate/final的来源差异。旧absolute配置不可模糊当新bias读取。

唯一提交器才有状态写能力。原生LLM响应和慢提案须先完成类型/引用/语义检查，再验证expected_profile_version、允许scope、反馈消费集合、单位/边界和时序，最后在同一SQLite事务中写新画像版本、反馈消费和审计记录；冲突返回stale_proposal，不覆盖新状态。没有状态变化不创建伪学习版本。调用成本账本不参加业务退款式回滚。

本地SQLite位于新run目录，单run单执行者，同user跨提交者用expected_version/CAS；旧JSON仅只读导入和导出。JsonProfileRepository本身另须原子替换修复，以保护仍在使用的旧接口。数据库提交完成而JSON导出失败只标导出失败，不撤销反馈消费。冻结评价给只读能力，driver_type初始化只能在显式新建/迁移时发生。

反馈状态机：received→validated→pending/held/rejected；pending可进入committed或expired_not_learned。pending证据重读不新增权重；每dimension最多32条，按(arrival,id)淘汰时留expired记录。一次提交只消费该批独立ID。无证据、冲突、错误/过期提案均hold/uncertain，保留全部原始记录。
''',
"risk-and-constraint-contract.md":r'''# 风险与共同约束契约

采用本任务声明的纵向制动距离约束作为共同动作检查，不声称它是完整DRF、RSS实现或经验证道路安全模型。建模沿用经典制动距离思想；RSS为相关形式化背景，不继承其安全结论。[RSS原文](https://arxiv.org/abs/1708.06374)。DRF包含感知概率场与后果建模，与本任务不同：[DRF原文](https://pmc.ncbi.nlm.nih.gov/articles/PMC7525534/)。

给定观测g、v_e、v_l和dt=0.2秒，双方速度非负。定义D(v,a,dt)：若a<0且v+a*dt<0，取v²/(-2a)，末速度0；否则D=v*dt+0.5*a*dt²，末速度v+a*dt。禁止用速度clip后仍让位置向后走的Euler形式。

在候选ego加速度a下，前车下一步采用-8m/s²最坏制动（同样不倒行）。g'=g+D(v_l,-8,dt)-D(v_e,a,dt)。共同可行集合A满足：

1. a在[-8,2]m/s²且|a-a_prev|<=8*dt（硬jerk）；末速度在[0,30]m/s。
2. g'>=2米，且g'>=2+0.8*v_e'，并且g'>=2+max(0,v_e'²/(2*8)-v_l'²/(2*8))。
3. 输入齐全、有限、同一源时间、观测age<=0.2秒；否则A为unknown，不把未知当空安全集合。

这些参数是模型设计范围，非安全非劣统计margin。约束不能被偏好或LLM调低。可行集合是当前模型的估计，不保证未来任意前车行为下无碰撞。舒适jerk是偏好，硬jerk是物理边界，必要时可以违反舒适要求但不能伪称未干预。

数值求解使用一维区间可行性，容差1e-6米；实现必须验证单调边界与端点，记录求解状态，不能只因离散grid没点就断言连续集合为空。有限观测但A空时执行物理允许范围内最强制动，标best_effort_infeasible/未解决；unknown时按同一限幅制动并标unknown_fallback，若a_prev也未知则拒绝step并终止该episode为invalid。两者都不计正常安全成功。

连续风险量：当前制动需要g_req=2+max(0,v_e²/16-v_l²/16)，shortfall=max(0,g_req-g)/max(g_req,2)。返回该值、A、所需干预及validity；模型误差不由LLM补数。风险等级high为当前gap违反所需距离或A空，medium为正常候选被共同约束干预，low为已知有效且未干预；unknown独立保留。等级不是独立碰撞概率。

现有UPRI仅为旧诊断：权重TTC/DRAC/THW/DCPA/MFD/distance分别0.25/0.25/0.15/0.15/0.15/0.05，采用现有norm函数且按可用权重归一。旧frame/episode缺失处理F10仍待修复；UPRI不定义本轮长期偏好真值、不替代共同检查，不改名DRF。实际源码及hash在enabled-call-chain.json中登记。

法规判断限于任务速度上限等声明规则；本任务没有红灯/道路法律真值，相关字段unknown。漏观测、越界速度、制动假设不成立均留invalid/unknown，不参与正常安全分母。数值仅来自观测、固定模型和版本化参数。
''',
"controller-mapping.md":r'''# 输出、固定控制器和仿真状态转移

新route输出ControlProposal包含longitudinal_bias_mps2∈[-1,1]、decision_id、user/snapshot身份；这只是当前决策的动作提案，不写偏好。快层模型不能直接改变参数边界或共同约束。正常偏好向量h、j、v_ref取自有效快照。

固定控制器：a_policy=0.4*(v_ref-v_e)+0.2*min(0,g-2-v_e*h)。先将a_policy+bias限在[-3,2]，再在[a_prev-j*dt,a_prev+j*dt]内做舒适限幅，得到a_candidate。参数顺序固定，h只影响余量项、v_ref影响进展项、j限制响应变化；bias与所有方法的信息/权限差异须在后续比较中显式记录。

最终动作是a_candidate在共同可行集合A上的最近可行投影；相同距离按更小加速度打破平局。安全投影可以覆盖舒适限幅，但保留comfort_override及原因。A空/unknown按风险契约执行并标失败/未知状态。env.step必须接final_acceleration，日志分别保留模型bias、a_policy、candidate、final、实际a、干预原因和同一snapshot hash。

两车位置和速度都按risk契约D的连续匀加速度积分，不允许负速度；前车真实加速度由环境预定程序给出，模型检查始终用最坏制动，并非读取未来。每0.2秒step更新观测；gap<=0标collision并终止，60秒时间到只标time_limit_survival，不等价一般安全保证。模拟暂停等待推理时分开报告wall与source time。

a_prev与轨迹评价中的实际加速度定义为(v_next-v)/dt；停车截断后的实际加速度也须满足离散硬jerk检查，不能只检查指令值。停车导致模型内集合为空时照实记infeasible，不从停车积分公式外推连续物理jerk保证。

前车主程序：constant(0—60秒 a=0)；brake_recover(0—15 a=0，15—17 a=-3，17—25 a=0，25—31 a=1，31—60 a=0)；pulse(0—15 a=0，15—19 a=-1，19—23 a=1，23—60 a=0)。若到速度0或30执行边界截断；程序不含学习目标。当前选择开发实例初始v_e=15、v_l=18、gap=40、a_prev=0；开发评价实例改为v_e=16、v_l=19、gap=42，避免仅换ID/seed重复同一确定性轨迹；context_group_id由前车程序和初态的规范化hash定义，不含episode编号、user或无作用seed。其他初态是G6待冻结候选，不按结果选择。

参考动作局部对比：对维度d取clip(theta_d±step_d)各一次，用当前同一观测、相同bias和检查器计算最终加速度a_minus/a_plus。contrast=abs(a_plus-a_minus)，不运行未来轨迹；contrast<0.01m/s²表明当前动作对该维度局部不可辨识。此测试只是模型内可辨识代理，不是独立用户真值，也不证明长期效果单调。

旧native action_id=1/3/4只在legacy replay保留原定义。若进入新route，必须经显式longitudinal_bias_adapter_v1映为0/+1/-1并使用新契约身份，不重命名旧结果；其含义是偏置，不是原版IDLE/FASTER全部语义。换道0/2在双车单车道任务不可用。原1米/20mps闭合FASTER必须经过同一投影；不能只通过mask就执行。

必须可观察：同初态且A有宽度时，改变h应影响跟车项，改变j应影响非紧急加速度变化，改变v_ref应影响自由进展；受硬约束时动作可相同。W6再用真实本地状态转移验证，W0仅提供确定公式和合同反例。
''',
"method-spec-frozen.md":r'''# 冻结的方法规范：risk_conditioned_feedback_v1

本规范冻结可实现设计，不声明算法已实现、创新性已证明或效果受支持。目标和单位遵循task-contract；显式设计值见parameters.json，后续更改必须升版、记录理由并失效相关验收。

透明基线T：只做身份/时间/scope合法性检查；有效explicit_preference或behavior_comparison按dimension和direction提交单次有界step，不使用风险/局部可辨识性权重或跨片段共识。它也共享同一动作约束、版本/CAS、去重、只读评价和反馈信息，不能拿带工程bug的旧learner作对照。

候选机制R：对行为反馈，用风险约束下的局部可辨识性和跨片段有符号证据形成提交。不是降低风险阈值来接受偏好，也不是所有危险帧禁学。定义w_e=min(1,contrast_e/0.01)；contrast小于0.01时行为反馈held_uninformative，等于/大于0.01时w=1。本v1本质是二值信息门控，权重写法不构成新的连续估计理论。

对每user、dimension的pending集合B，要求至少2个不同decision_id且2个不同context_group_id，计算g=sum(w_e*direction_e)/sum(w_e)。|g|<0.5为uncertain/等待，不强制推断偏好；否则proposal_delta=step_d*g，clamp至参数界限后提交，原子消费本批全部贡献反馈ID（包含抵消的反向证据），清理pending但保留历史。distinct组由环境程序和episode实例定义，不以反馈方向分组。容量32条，淘汰留expired_not_learned。

explicit_preference是来源独立的明示受控反馈，可在高风险/不可选择时按指定scope直接提出单步更新，不要求局部对比/双组。temporary永不进入长期B，只按有界delta和TTL设置意图；environment不学习；uncertain不提交。模型反思/tuning没有反馈资格。反馈方向0只记no_change，不创建新画像版本。

快慢流程：

```
at source frame t:
  ingest only feedback whose arrived_at <= t and whose target record is complete
  materialize one immutable effective snapshot for fast/planning/RAG
  if decision tick: validated fast proposal -> fixed controller -> common check
  else: hold last valid bias; still recompute controller/check at every source frame
  if held bias has no prior valid source or exceeds 1 second: use bias=0, mark fallback
  persist candidate/final decision, execute env.step(final), persist outcome
  close ended behavior windows and record their evaluation before enabling their feedback

on new feedback / pending evidence threshold / explicit intent:
  bind source, user, original decision snapshot, time, dimension, scope
  build local action contrast from ORIGINAL observed context and allowed controller
  slow proposer returns evidence IDs, constraint assessment, scope, conflict status,
       update_decision(hold/temp/persistent/uncertain), dimension, delta, source version
  deterministic validator recomputes eligibility, counts, g and permitted delta
  reject invented references/facts/values, future/stale/wrong-user proposals
  submit legal proposal through the ONLY committer with expected_version
```

慢层最多每user一个未完成任务；新的反馈合并入pending不并发写。反馈批次触发与风险规划刷新分开：风险规划每2秒最多尝试一次、有效期2秒，风险规划输出无状态写权限。所有真实调用必须先有账本/预算，W0默认0。模型只生成可核验短结论，不收集隐藏思维链。

方向反馈针对当时状态：目标决策的profile_version必须等于提案source_profile_version；否则held_stale_evidence，等待新决策反馈，不将旧方向强套新画像。提案以处理时读取的当前版本计算，提交时再次CAS；一次提交后旧版本pending全部归档为stale，不给重复增权。临时/显式方向反馈也要核对当时版本。该保守规则可能降低反馈效率，应作为限制披露。

慢提案若与规则计算不符拒绝，不用模型自报confidence给证据增权。规则许可并不自动提交：有效慢提案决定hold或提出允许的temp/persistent，因此组织形式可能影响保守/等待和成本；若只有机械JSON转发、透明基线同样好，必须收缩“结构化推理/快慢增益”主张。

机制映射：环境强制动作使行为差异难归因→局部可辨识门控→预期减少错误长期更新→可能错过延迟效果；单片段冲突/噪声→跨context有符号共识→预期保持更稳定→可能更慢/对非平稳目标滞后。身份去重/原子提交/只读边界属于工程正确性，不算新算法优势。

复杂度：每反馈至多2次固定控制器/一维检查计算，pending每维至多32条，汇总O(32)，快层历史64帧；原始证据流式落盘，保留完整成本/失败。没有训练、权重更新、IRL或VLA微调。

反例：无反馈高风险不更新；same feedback多次检索不增票；同决策重复文本不变成两组；一正一负g=0暂缓；两组同向触发一个有界step；强制制动中的明确persistent偏好仍可提交；未知风险的behavior反馈hold；错版本慢提案拒绝；临时赶时间到期恢复。
''',
"evaluation-clock-and-missingness.md":r'''# 外部评价、时钟和缺失语义

方法可见空间只包含当前/过去观测、自己的快照、允许到达的反馈、公共KB与先前决策。隐藏目标、目标族ID/取值、未来前车程序、未来反馈和评价器参数不得进入prompt/cache/user memory。评估程序不调用学习模块来定义真值。

受控隐藏目标z=(h_star,j_cap_star,v_star)由独立模拟主体在episode前固定，不从learned profile产生。主反馈程序P1在已结束3秒行为窗中只给一个维度的有符号方向：时距比目标小则+、大则-；jerk_rms超过舒适上限则comfort_jerk方向-，未超不要求故意制造jerk；平均速度小于目标则+、大于则-。反馈死区为(h:0.1s,j:0.1m/s³,v:0.5m/s)，先比较归一化超限最大的维度，平局按维度名称排序，无超限给no_change。程序看到actual outcome但方法只看到允许到达的一比特反馈，arrival在窗口结束后一个源帧。

P2为独立诊断族：对公开的当前三维控制参数循环询问，隐藏目标只回答本维度更大/更小/不变的explicit_preference；不透露目标数值。它与P1不是同一反馈生成形式，二者各方法可见信息相同，结果分开报告；P2不能冒充真人语言反馈。暂时意图由独立情节指令产生，明确temporary和expires，隐藏长期目标不变。

评价只读执行轨迹：h_obs=gap/v_e（v_e>1m/s才定义）；jerk=(a_t-a_prev)/dt，窗内rms；v_obs=窗内平均实际速度。候选行为损失向量为abs(mean(h_obs)-h_star)/2.5、max(0,j_rms-j_cap_star)/2.5、abs(mean(v)-v_star)/20；可报告等权均值作为开发候选综合端点，但正式主终点/统计delta/margin/规模到G6冻结。

偏好评价窗口预先固定为每episode [3,12)和[42,57)秒，与方法结果无关；设计上避开已知前车紧急程序区间。实际发生干预不能事后删除该方法的困难窗口。必要安全响应在预定紧急区间不作偏好失败；全60秒的碰撞、约束违反、任务完成、干预与成本全部单独报告。若稳定窗口缺少必要观测，窗口unknown且episode evaluation_valid=false，不能补0或删掉后冒充完整主比较；G6再固定正式缺失/失败处置，W0不做正式统计。

时间不变量：source_frame、decision_step、source_time_s和wall time分别记录。反应源帧差用frame_j-frame_i，秒差用timestamp差，未知帧率时秒为None。帧100→150且25Hz必须是50帧/2秒，列表差1只能叫1决策步。当前任务5Hz与旧25Hz数据不得混换。

规划未来窗严格(t,t+H]，不把当前帧当未来真值；H来自该规划声明，常规2秒。完整观测且未见风险才能标negative；已观察阳性可标positive，尾部/缺帧未覆盖且无阳性标censored，观测未知标unknown；unknown预测不转False。不因未来可用于事后评价而提前进入决策。

MetricObservation携带value/status、valid_count/total_count、clock、metric_version和单位。unknown/invalid/censored不得or 0。全缺失风险暴露和alignment为None、valid_count=0，不为0/1。有效值均值与覆盖率分开，增加缺失观测不能降低既有observed exposure；总体暴露未知不能宣称安全。

总体P95从合并的唯一attempt原始latency计算：nearest-rank，n>0取排序第ceil(0.95*n)项。总体定义为所有有已测时长的已结束请求（成功/失败均含），unknown/censored另报及coverage；仅片级分位时not_computable。重复attempt去重，不把缓存命中当独立网络请求。只修新指标代码，旧NAS不重算。

technical_complete、evaluation_valid、claim_supported三者独立。dry_run/inspect/pilot/无独立模拟目标不能PRIMARY_READY；工程通过不提供科学supported。独立单位是模拟主体/完整run/情境组合，非帧数或真人样本。
''',
"identity-and-recovery-contract.md":r'''# 身份、账本、资源与恢复契约

一次解析配置后生成RunIdentity及SelectionManifest。仅None/缺省用默认；end_index=0为空范围，shard_id=0合法；开启分片必须0<=id<num且num>0。不允许producer/validator各自复制or -1。manifest保存输入hash、选中样本ID、适配池/评价集合及顺序。独立验证采用明示集合不变量，分片不重叠且并集等于目标全集。

新run为UUID+排他创建，时间戳/tag仅可读标签。显式已有目录不能当create成功；resume先核对source/config/method/metric/model/schema/selection身份，再取得单执行者锁。拒绝发生在写config、画像或日志之前。

调用语义身份包括transport、endpoint scheme/host/port/path及影响路由的非认证参数、requested/effective model、生成设置、prompt/schema/协议、实际相关知识/画像/反馈版本。认证信息不写明文/可见hash来源；run_id用于溯源但不无条件破坏合法缓存复用。规划外层key至少包含底层全部语义输入。新缓存namespace只读隔离旧缓存，不能删旧缓存或改名旧结果。

所有实际启用的reactive/planning/retrieval请求都在网络前持久attempt_id、逻辑请求ID、调用身份和reservation，返回后先保存原始响应/usage/outcome，再解析提交业务。unknown usage不是0；known_tokens、reserved_tokens、unknown_requests分开。余额不足或unknown占用使额度不足时拒绝新的请求；不把保留额度当真实账单估计。当前工程模式真实请求上限0，正式模型/预算字段保持待G6，不默认读取私密环境后自动调用。

attempt状态prepared→dispatch_started→response_recorded→parsed或invalid_response；发送后断开/进程退出无响应为unknown。prepared也必须确认从未dispatch才可另行发送；不能靠本地没有响应证明提供商未计费。可能已计费请求不自动重试，有完整响应仅本地重放解析。episode rollback不退款、不删除账本，缓存返回须保留来源attempt/身份而非新网络请求。

恢复无首checkpoint也保留已有文件和hash，依据账本/事务提交记录对账；坏尾行隔离，不unlink decisions/runtime/config来假装从未运行。新恢复审查记录另写版本，不修改历史。反馈事务实现本地恰好一次，外部请求仅保证保留未知和禁止不安全重发，不保证网络恰好一次。

运行资源：每run最多10000源帧/60秒episode，最多2个模拟主体，4个独立run并发；一个run一个执行者、每user一个pending慢任务。历史64帧、每维pending32、公共KB最多4条、缓存256项；每runRSS<=1024MiB、原始输出<=512MiB。达到上限先持久状态/账本再停止为resource_limit，不裁掉已发生请求。所有大文本有输入上限，原始逐帧记录流式落盘。跨run分片聚合从磁盘有界读取。

这些是工程支持范围，不承诺任意长度或NAS事务性能。W2/W5/W7按本地实际介质用子进程故障、磁盘故障和10000帧/4run压力验证；W0只冻结合同。若运行范围变化需升版重验，而非静默放宽。
''',
"migration-contract.md":r'''# 迁移与兼容契约

旧数据、审计、结果及NAS全只读；新方法/指标/schema/cache使用新身份和目录。不得将v17/v30历史结果改名本方法。原有329测试是旧回归基线；旧错误语义断言若需改变，记录旧/新契约与等价覆盖，不删/skip隐藏问题。

扁平DriverProfile和旧分层dict通过显式legacy_profile_import_v1校验导入新快照；user_id必须由调用者显式提供，不能用driver_type作用户ID。following余量可从preferred_time_headway读取；旧risk_sensitivity/safety_weight/efficiency_weight不具三个新维度的等价含义，归档为legacy_context，不能猜成新偏好；smoothness/progress缺失在显式新建时用合同初值，并记录defaulted来源。

不支持/损坏schema拒绝或隔离，不静默回默认；版本提升输出新文件和映射日志，原JSON hash不变。旧absolute场景覆盖需显式标legacy，不进入新组合规则；旧字符串反馈默认uncertain，除非受控适配器提供可验证scope/来源/目标，不能仅凭关键词升级为persistent。

旧action_id replay定义保留；新连续控制的偏置适配用独立版本，禁止重标旧动作分数。旧reaction_delay_frames位置差和旧planning未来标签保留legacy_metric身份；新metric处理源帧/严格未来窗/unknown。缺原始请求latency的历史P95只能not_computable，不能补造样本。

接口迁移顺序：W1身份/选择→W2持久原语与严格响应→W3指标/日志→W4提交器与状态→W5同快照调用→W6执行。新仓库单一权威，旧repo作为适配而非第二权威。所有相关入口及兼容代码在enabled-call-chain登记存在性，未实现标planned。

代码/协议/指标变化时保留原PASS证据并使受影响条目及下游失效，重验后生成新证据。G0仅保留历史身份。G1合同版本变化也需重验，不在正式测试后调门槛。回退切新run/版本，不能回滚已发调用成本和已消费反馈。
''',
"method-blueprint.md":r'''# 方法蓝图与因果职责

输入是当前单车道交通观测、不可变有效快照、公共支持证据和已到达的受控反馈；输出是当前动作提案/最终执行值与经验证的状态更新。隐藏模拟目标只属于反馈器/评价器。系统不训练模型。

```
RunIdentity/SelectionManifest
  -> current observation -> declared risk/feasible set
  -> effective user snapshot -> fast proposal -> fixed controller -> common check -> env.step
                                                       -> immutable decision/outcome
decision + arrived feedback -> slow evidence proposal -> deterministic validator
  -> single transactional committer -> next snapshot
requests -> durable attempt/reservation/response ledger (separate from business rollback)
```

风险模型只决定可行性/局部对比，不直接写长期偏好；快层只提当前动作；慢风险规划只能给短建议；慢偏好提案须引用反馈且通过相同提交器；RAG是固定支持不是独立创新对象。没有因果职责的额外反思/训练模块不启用。

可选方案处理：直接触发更新是待修错误，不作强基线；纯单反馈有界更新保留为透明对照；所有高风险禁学会丢掉明确偏好，拒绝采用；增量场景偏移仅作显式临时状态，不偷偷覆盖基础。选择有界pending共识是可证伪候选，不宣称最优。

实际已有入口与拟接入模块分开列在enabled-call-chain.json；当前业务源码不符合本合同，W0不声称已接通。方法细节见method-spec-frozen.md，接口见schemas，风险/评价边界分别见对应契约。
''',
"method-spec.md":r'''# Method specification index

规范正文为method-spec-frozen.md，参数唯一真源为parameters.json。本文件用于Phase 5交付索引，不另定义第二套算法。冻结的是设计契约，不是实现/科学验收。
''',
"assumptions-and-risks.md":r'''# 假设与可推翻风险

1. 二维真实驾驶被缩为已知前车的一维任务；不能外推路口/换道、感知误差或真实人满意度。
2. 固定制动/硬jerk模型可能估计错误或可行集合为空，best_effort不保证安全；UPRI不是本方法新风险理论。
3. 局部action contrast只能捕捉当前控制敏感性，可能错过延迟的舒适/余量收益；需与无门控、相同信息透明规则比较。
4. 双context共识可能降低少反馈效率、在目标变化时滞后；相反证据可能被模型过度hold。
5. 有类型模拟反馈简化语言归因，所有方法须同样可见；不能把oracle来源标签只给full或把P2结果升级成人类学习。
6. 同维度存在等价行为和参数不可辨识，主评价看轨迹而非参数误差；舒适上限并不要求故意增加jerk。
7. 独立目标/评价器仍可能与控制器设计耦合；P1/P2不同反馈族与行为原始端点要揭示依赖，不能只用自身画像自评分。
8. 生成场景在定义层被本次设计阅读，只有未实例化的新组合可列holdout候选；G6正式封存前不声称正式未见测试完成。
9. 若透明基线等效、更低成本、局部对比不解释误更新，缩小/撤销风险条件或结构化推理贡献；修复工程bug不能算新理论。
''',
"claim-evidence-map.md":r'''# 候选主张与必要证据（未执行）

| 候选主张 | 必要比较/观察 | 否定或限制结果 |
|---|---|---|
| 风险条件证据整合改善保持/迁移 | 同反馈、同执行约束的固定画像、完整历史直接提示、透明更新、full；独立行为损失及完整覆盖 | 透明规则同样好、仅适配原场景有效或代价增加无质量收益 |
| 局部可辨识门控有作用 | 移除门控的同架构消融；误提交与滞后分别报告 | 仅通过少学/少反馈或更多调用取得表面优势 |
| 结构化短结论有作用 | 直接提案/通用推理/结构化提案共享信息、schema和验证器 | 仅改善JSON可解析性或解释文本，无偏好/归因收益 |
| 快慢组织降低开销 | 单过程/固定批次更新与full的实际调用/时延/质量比较 | 热缓存、更多信息或预算不等造成收益 |
| 输出进入实际驾驶后果 | same initial state→service实际输出→共同检查→env.step→真实轨迹 | 只有画像/日志变化，或只是独立DiLu运行 |

理论仅可陈述带假设的有界更新、身份去重和约束检查性质，前两者是实现不变量；不得以不更新恒等式作为非平凡新理论。科学主张C1—C5保持NOT_EVALUATED。G6冻结主要比较族、delta、安全margin、规模和统计规则；本文件不安排执行矩阵或编造结果。
''',
"phase5-handoff.md":r'''# W0 / Phase 5交接

采用现有10-26方法草案与10-28闭环说明作为选定方向输入，不重新选题；研究对象仍为风险约束下少反馈本车纵向偏好。使用phase-5-refine-methodology-codex技能完成方法目标、机制、接口、假设与反证整理。

W0交付是有版本设计规范/JSON schema/反例合同检查/近邻机制比较/既往曝光与调用链登记。G1若通过，只允许进入W1/G2可靠性实现；F01—F17与A01—A06仍OPEN，现有运行源码尚未满足新合同。

先实现身份/选择/缓存/新run（W1），再做存储/请求与指标（W2/W3）。真实模型语言效果小pilot、正式阈值与规模不在本轮，方法冻结不等于调用授权。G6字段继续空，G2—G8不验收。

skill记录：/Users/gongfujun/.codex/skills/phase-5-refine-methodology-codex/SKILL.md。没有子代理/独立人工评审；由单代理进行内容复核，并明确机器检查只能验证部分结构/算例。
'''
}
for name,text in DOCS.items(): (HERE/name).write_text(text.strip()+"\n")

REFS=[
 {"id":"RESPOND","url":"https://arxiv.org/html/2512.20179v1","section":"4.2—4.5","verified":"risk-pattern memory and human alternative-action feedback, personalized sub-pattern activation in low risk","boundary":"not a proven gap; current method must compare feedback scope and cross-context updates"},
 {"id":"DMW","url":"https://arxiv.org/html/2603.25740v1","section":"5.3—5.4","verified":"long-term user embedding and short-term language instructions; learned VLA personalization","boundary":"long/short separation not novel; no VLA training in current scope"},
 {"id":"SubjectiveRiskIRL","url":"https://advanced.onlinelibrary.wiley.com/doi/10.1002/aisy.70412","section":"risk-independent reward and risk-threshold trajectory distribution","verified":"joint subjective-risk and reward inference from demonstrated trajectories","boundary":"risk/preference conceptual separation already has prior art; no IRL training required here"},
 {"id":"DriveCoT","url":"https://arxiv.org/html/2403.16996v1","section":"3—4","verified":"CARLA dataset, rule-generated reasoning labels and trained driving CoT baseline","boundary":"structured driving reasoning itself not new; no human CoT annotation added"},
 {"id":"DiLu","url":"https://arxiv.org/abs/2309.16292v3","section":"abstract","verified":"reasoning, reflection and memory-based driving agent","boundary":"memory/reasoning not new; no numerical reproduction or reflection expansion required"},
 {"id":"DRF","url":"https://pmc.ncbi.nlm.nih.gov/articles/PMC7525534/","section":"abstract and risk modeling","verified":"perceived event probability field with event consequences and threshold controller","boundary":"not equivalent to UPRI or the present stopping-distance constraint"},
 {"id":"RSS","url":"https://arxiv.org/abs/1708.06374v6","section":"abstract","verified":"formal interpretable safety model","boundary":"background only; present simplified constraint does not inherit its guarantees"}]
save("references.json",{"checked_date":"2026-11-07","sources":REFS,"limits":"targeted primary-source check, not exhaustive novelty search; no private repository content uploaded"})
with (HERE/"neighbor-differences.csv").open("w",newline="") as f:
    w=csv.DictWriter(f,fieldnames=["id","url","section","verified","boundary"]); w.writeheader(); w.writerows(REFS)

old=list(csv.DictReader((ROOT/"docs/plans/20261028_execution/legacy-results-disposition.csv").open()))
save("prior-exposure-manifest.json",{
 "schema_version":1,"selected_task":"two_vehicle_longitudinal_v1","status":"G1 development selection, no run executed",
 "selected_recordings":[],"selected_real_trajectory_overlap":[],"public_real_datasets_in_primary_chain":[],
 "legacy_policy":"all named matrices and existing curated traffic recordings conservatively development-exposed; no legacy asset is sealed holdout",
 "legacy_matrices":[{"matrix":r["matrix"],"location":r["location"],"slots":int(r["job_slots"]),"new_primary_eligible":False,"recording_level_exposure":"not independently re-inventoried; conservatively exposed if reused"} for r in old],
 "development_instances":[{"instance_id":f"dev_{program}_{role}","program_id":program,"seed":seed,
                           "role":role,"users":["sim-A","sim-B"],"initial":{"ego_speed_mps":15 if role=="adaptation" else 16,"lead_speed_mps":18 if role=="adaptation" else 19,"gap_m":40 if role=="adaptation" else 42,"a_prev_mps2":0}}
                          for program,seed in [("constant",101),("brake_recover",201),("pulse",301)]
                          for role,seed in [("adaptation",seed),("development_evaluation",seed+1)]],
 "seed_semantics":"identity placeholder for future deterministic generator randomness; current lead profiles deterministic; instances also differ by episode ID, no frame-level split",
 "simulated_targets":{"source":"independent evaluator program","families":["P1 behavior correction","P2 explicit parameter comparison"],"values_created":False,"values_not_method_input":True},
 "holdout_candidates":{"status":"NOT_GENERATED_NOT_SEALED","namespace":"formal_candidate_v1","criteria":"disjoint scenario instance and seed namespace; unseen environment/target combinations; no development evaluation use","formal_split_manifest":None},
 "limitations":["same latent target across scenarios is a simulated identity, not a real person","no unseen-real-recording claim","all scalar ranges and program families discussed here are definition-exposed; only new instances/combinations may later be held out"]})

existing={
 "src/responsivegpt/interface/run_ablation.py":("legacy_entry","F01 F14 F15","retain legacy only; new route entry to be added in W1-W6"),
 "src/responsivegpt/interface/experiment_builder.py":("builder","F07 F15","repair run creation/recovery, no secret reads in W0"),
 "src/responsivegpt/interface/runner_core.py":("orchestrator","F01 F02 F04 F05 F07 F09 F12 F13 F14","split responsibilities and add new task adapter later"),
 "src/responsivegpt/application/service.py":("fast_service","F02 F03 F04 F05 F09 F11","reuse interface after strict validation/no blind save"),
 "src/responsivegpt/application/planning_service.py":("slow_risk_service","F03 F05 F08 F11","split risk/planning and preference proposal rights"),
 "src/responsivegpt/application/planning_memory.py":("plan_memory","F08 F11","add user/profile version binding, keep freshness checks"),
 "src/responsivegpt/application/trigger_manager.py":("safety_events","F03 F05","remove implicit persistent-learning permission"),
 "src/responsivegpt/application/layered_profile_learner.py":("legacy_learner","F03 F05","not an implementation of new candidate; replace new-route update path"),
 "src/responsivegpt/infrastructure/profile_repo.py":("legacy_profile_adapter","F06","atomic save plus read-only import; new transactional authority planned"),
 "src/responsivegpt/infrastructure/profile_loader.py":("snapshot_composer","F11","replace absolute bias with declared composition"),
 "src/responsivegpt/domain/models.py":("models","F02 F11","new versioned domain types later; legacy retained"),
 "src/responsivegpt/domain/ports.py":("ports","F06 F11","align profile port to real nested snapshot type"),
 "src/responsivegpt/infrastructure/llm_jiekou.py":("chat_transport","F07 F08 F09 F17","reuse fixed explicitly authorized transport after durable ledger, zero real calls now"),
 "src/responsivegpt/rag/rag_orchestrator.py":("support_retrieval","F08 F11","fixed support only; private feedback isolated"),
 "src/responsivegpt/evaluation/safety_metrics/risk_index.py":("legacy_upri_diagnostic","F10","not primary constraint or preference truth"),
 "src/responsivegpt/evaluation/safety_metrics/frame_metrics.py":("legacy_frame_diagnostic","F10","tri-state repairs before reuse"),
 "src/responsivegpt/evaluation/safety_metrics/episode_metrics.py":("metric_aggregation","F10","valid denominator and coverage"),
 "src/responsivegpt/evaluation/safety_metrics/alignment.py":("alignment","F10","unknown does not score as agreement"),
 "src/responsivegpt/evaluation/planning_quality.py":("legacy_prediction_metric","F12","strict source-time future window, repair even if legacy-only"),
 "src/responsivegpt/evaluation/safety_metrics/behavior_metrics.py":("legacy_reaction_metric","F13","source frame and seconds, repair even if legacy-only"),
 "src/responsivegpt/evaluation/run_logger.py":("logging","F14 F15","unique identity and named record schema"),
 "src/responsivegpt/experiments/aggregate_shards.py":("legacy_rollup","F16 F17","repair grouping and raw-latency P95; not new-method estimator"),
 "src/responsivegpt/experiments/experiment_fingerprint.py":("identity","F01 F08 F16","include real semantic identities and selection manifest"),
 "src/responsivegpt/experiments/validate_runs.py":("qualification","F01 F09 F14 F16","independent validity/technical/claim statuses")}
import hashlib
exposure=json.loads((HERE/"prior-exposure-manifest.json").read_text())
for row in exposure["development_instances"]:
    identity={"program_id":row["program_id"],"initial":row["initial"]}
    row["trajectory_group_id"]=hashlib.sha256(json.dumps(identity,sort_keys=True,separators=(",",":")).encode()).hexdigest()
exposure["overlap_policy"]="trajectory identity is program + actual initial state, not unused seed/episode ID; adaptation/development-evaluation groups must be disjoint"
save("prior-exposure-manifest.json",exposure)
save("enabled-call-chain.json",{"schema_version":1,"status":"SELECTED_FOR_IMPLEMENTATION_NOT_EXECUTED",
 "actual_current_entry":"responsivegpt.interface.run_ablation -> experiment_builder -> runner_core -> service.step",
 "primary_target_flow":["identity/selection","current observation","risk/constraint + effective snapshot","fast/slow/RAG","strict validators","fixed controller/common check","env.step(final)","outcome -> feedback -> single committer"],
 "existing_components":[{"path":p,"sha256":hashlib.sha256((ROOT/p).read_bytes()).hexdigest(),"role":v[0],"findings":v[1].split(),"disposition":v[2]} for p,v in existing.items()],
 "planned_components":[{"path":p,"exists_now":(ROOT/p).exists(),"state":"PLANNED_NOT_IMPLEMENTED"} for p in [
   "src/responsivegpt/application/run_identity.py","src/responsivegpt/application/effective_snapshot.py",
   "src/responsivegpt/application/preference_committer.py","src/responsivegpt/infrastructure/state_store.py",
   "src/responsivegpt/infrastructure/request_ledger.py","src/responsivegpt/application/action_validator.py",
   "src/responsivegpt/application/execution_service.py","src/responsivegpt/interface/run_preference_simulation.py",
   "src/responsivegpt/simulation/longitudinal_env.py","src/responsivegpt/evaluation/simulated_feedback.py"]],
 "disabled_in_new_primary":["dilu agent/reflection/ada002","inD/rounD/highD replay adapters","human annotation/OOF training","learned world model or VLA training"],
 "models":{"engineering":"deterministic contract fixtures only","real_model_selected":False,"paid_call_authorized":False},
 "data_binding":"prior-exposure-manifest.json"})

repair=json.loads((ROOT/"docs/plans/20261107_remediation_v1/repair-plan.json").read_text())
save("engineering-validation-plan.json",{"scope":"future behavioral regressions; W0 only validates specification fixtures",
 "issues":[{"id":r["id"],"original_evidence_keys":r["original_evidence"]["keys"],"tests":r["planned_tests"],"cases":r["regression_cases"],"close_after":r["close_after"]} for r in repair["findings"]],
 "architecture_controls":repair["architecture_controls"],"runtime_tests_executed":False})
print(f"Wrote {len(DOCS)} normative documents, parameters, 7 primary references, exposure/call-chain/validation manifests")
