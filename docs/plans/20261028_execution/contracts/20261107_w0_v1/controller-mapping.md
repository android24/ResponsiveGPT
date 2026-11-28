# 输出、固定控制器和仿真状态转移

新route输出ControlProposal包含longitudinal_bias_mps2∈[-1,1]、decision_id、user/snapshot身份；这只是当前决策的动作提案，不写偏好。快层模型不能直接改变参数边界或共同约束。正常偏好向量h、j、v_ref取自有效快照。

固定控制器：a_policy=0.4*(v_ref-v_e)+0.2*min(0,g-2-v_e*h)。先将a_policy+bias限在[-3,2]，再在[a_prev-j*dt,a_prev+j*dt]内做舒适限幅，得到a_candidate。参数顺序固定，h只影响余量项、v_ref影响进展项、j限制响应变化；bias与所有方法的信息/权限差异须在后续比较中显式记录。

最终动作是a_candidate在共同可行集合A上的最近可行投影；相同距离按更小加速度打破平局。安全投影可以覆盖舒适限幅，但保留comfort_override及原因。A空/unknown按风险契约执行并标失败/未知状态。env.step必须接final_acceleration，日志分别保留模型bias、a_policy、candidate、final、实际a、干预原因和同一snapshot hash。

两车位置和速度都按risk契约D的连续匀加速度积分，不允许负速度；前车真实加速度由环境预定程序给出，模型检查始终用最坏制动，并非读取未来。每0.2秒step更新观测；gap<=0标collision并终止，60秒时间到只标time_limit_survival，不等价一般安全保证。模拟暂停等待推理时分开报告wall与source time。

a_prev与轨迹评价中的实际加速度定义为(v_next-v)/dt；停车截断后的实际加速度也须满足离散硬jerk检查，不能只检查指令值。停车导致模型内集合为空时照实记infeasible，不从停车积分公式外推连续物理jerk保证。

前车主程序：constant(0—60秒 a=0)；brake_recover(0—15 a=0，15—17 a=-3，17—25 a=0，25—31 a=1，31—60 a=0)；pulse(0—15 a=0，15—19 a=-1，19—23 a=1，23—60 a=0)。若到速度0或30执行边界截断；程序不含学习目标。当前选择开发实例初始v_e=15、v_l=18、gap=40、a_prev=0；开发评价实例改为v_e=16、v_l=19、gap=42，避免仅换ID/seed重复同一确定性轨迹；context_group_id由前车程序和初态的规范化hash定义，不含episode编号、user或无作用seed。其他初态是G6待冻结候选，不按结果选择。

参考动作局部对比：对维度d取clip(theta_d±step_d)各一次，用当前同一观测、相同bias和检查器计算最终加速度a_minus/a_plus。contrast=abs(a_plus-a_minus)，不运行未来轨迹；contrast<0.01m/s²表明当前动作对该维度局部不可辨识。此测试只是模型内可辨识代理，不是独立用户真值，也不证明长期效果单调。

旧native action_id=1/3/4只在legacy replay保留原定义。若进入新route，必须经显式longitudinal_bias_adapter_v1映为0/+1/-1并使用新契约身份，不重命名旧结果；其含义是偏置，不是原版IDLE/FASTER全部语义。换道0/2在双车单车道任务不可用。原1米/20mps闭合FASTER必须经过同一投影；不能只通过mask就执行。

必须可观察：同初态且A有宽度时，改变h应影响跟车项，改变j应影响非紧急加速度变化，改变v_ref应影响自由进展；受硬约束时动作可相同。W6再用真实本地状态转移验证，W0仅提供确定公式和合同反例。
