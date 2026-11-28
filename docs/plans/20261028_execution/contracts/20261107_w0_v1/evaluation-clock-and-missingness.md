# 外部评价、时钟和缺失语义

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
