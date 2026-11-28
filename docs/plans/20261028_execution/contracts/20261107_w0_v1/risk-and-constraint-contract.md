# 风险与共同约束契约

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
