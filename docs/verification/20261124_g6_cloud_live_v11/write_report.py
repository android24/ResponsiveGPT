"""Describe actual terminal evidence without selecting favorable complete cases."""
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
def read(name):return json.loads((HERE/name).read_text())

live=read('live-content-review.json')
total=live['totals']
cumulative=read('cumulative-content-review.json')
variance=read('variance-review.json')
proof=read('calibration-content-review.json')
timeouts=read('read-timeout-content-review.json')
plan=read('raw/development-plan.json')
batch=read('raw/batch-status.json')
marker=read('raw/batch-started.json')
assert batch['pending']==0 and len(live['records'])==7
assert not any(r['status'] in ('STARTED_WITHOUT_FINAL_STATUS','NOT_STARTED') for r in batch['runs'])
comparisons=[]
for arm,row in variance['comparisons'].items():
    comparisons.append(dict(control=arm,observed_complete_pairs=row['observed_complete_pairs'],
        full_minus_control_reference_mean=row['reference_mean'],sample_sd=row['reference_sample_sd'],
        full_cohort_identification_interval=row['full_cohort_identification_interval']))
interpretation=dict(status='DEVELOPMENT_DESCRIPTION_NOT_FORMAL_TEST',comparisons=comparisons,
    sign='Negative loss difference favors Full; positive favors control. Complete pairs are descriptive only.',
    all_seven_original_units_retained=True,formal_N=None,scientific_claims='NOT_EVALUATED',
    conditional_precision_numbers_are_not_formal_n_or_new_call_authorization=True)
(HERE/'development-interpretation.json').write_text(json.dumps(interpretation,ensure_ascii=False,indent=2)+'\n')
tz=timezone(timedelta(hours=8))
start=datetime.fromtimestamp(marker['started_epoch_s'],tz)
end=start+timedelta(seconds=live['elapsed_seconds'])
rows='\n'.join(f"| {r['control']} | {r['observed_complete_pairs']}/7 | {r['full_minus_control_reference_mean']} | {r['sample_sd']} |" for r in comparisons)
ct=cumulative['totals']
(HERE/'README.md').write_text(f'''# G6 v11 七槽真实开发续批及累计复核

用户明确回复“已恢复，可以继续剩余 7 槽”后，按精确清单 `{live['plan_sha256']}` 执行。开始 {start.isoformat()}，终止 {end.isoformat()}。本批实际终态：`{json.dumps(live['statuses'],ensure_ascii=False)}`；原 35 槽累计终态：`{json.dumps(cumulative['statuses'],ensure_ascii=False)}`。所有失败、中断、未决预留和原始执行 ID 保留，不重跑旧失败槽，不新增目标。

## 工程与真实资源

执行前 633/633 断网回归通过，4500 SDK 替身物理帧重积分、1500 冻结核验及 2293 原始响应 hash 已复核。云端账户 401/403 整批停止、供电/时钟/源代码/预算及有界进程组核验均维持。替身轨迹只证明工程；以下数据来自本批真实模型调用。

本批 {total.get('attempts',0)} 次尝试，其中云端 {total.get('chat_attempts',0)} 次、本地嵌入 {total.get('local_attempts',0)} 次；已知 {total.get('known_total_tokens',0)} tokens，预留 {total.get('reserved_tokens',0)} tokens，{total.get('unresolved_requests',0)} 未决。物理帧 {total.get('executed_frames',0)}，冻结物理帧 {total.get('frozen_frames',0)}，墙钟 {live['elapsed_seconds']:.6f} 秒。成功但缺计数的本地嵌入预留与云端未知分别保留；403 不自动按零费用处理。

本次两个失败均为 APITimeoutError→ReadTimeout：单位6近邻槽在10帧后，单位7透明槽在641帧后（含41冻结帧）。两笔未知云端预留合计 {timeouts['unknown_cloud_reservations_retained']} tokens，保持未决且不重发。执行窗口未发现 Sleep/Wake，未返回401/403；不能由客户端日志进一步区分服务端排队、生成延迟或传输停顿。详见 read-timeout-content-review.json，不能继续归因为余额不足或休眠。

原七单位累计 {ct.get('attempts',0)} 尝试、{ct.get('known_total_tokens',0)} 已知 + {ct.get('reserved_tokens',0)} 预留 tokens、{cumulative['elapsed_seconds']:.6f} 秒。仍按原 21000 尝试、70000000 known+reserved tokens、63000 秒核验。账本、原始响应、轨迹、600→300 冻结和隐藏评价反馈均已逐项复核；未决不重发。

## 开发配对与限制

完整五臂技术单位为 `{json.dumps(cumulative['method_equivalent_five_arm_units'])}`。下表仅描述实际完成且终点 observed 的配对。差值为 Full 损失减对照损失，负值倾向 Full、正值倾向对照。保留全部原七单位的识别区间，失败和缺失不从总体分母剔除。

| 对照 | 已观察完整配对 | 参考差值均值 | 样本标准差 |
| --- | --- | --- | --- |
{rows}

不能由小样本完整配对、零碰撞或 SDK 替身推断全面占优、安全非劣或模型泛化。`variance-review.json` 中的正态理论精度计算是有条件的规划描述，不是正式 N，不授权额外调用。正式 N 为 null，候选效应 0.035 和既定统计口径未变；无可直接移植的正仿真事件安全 margin。

DEV-01/02/03/07 为工程返验，DEV-04/05/06 继续 HOLD，G6 IN_PROGRESS，G7/G8 未启动，正式协议未冻结，C1—C5 NOT_EVALUATED。本批单次授权已消耗。终态、进程收尾、供电历史与当前源码身份在本证据包封存；后续工作必须以这些实际证据推进，不能自动补跑失败槽。
''')
print(json.dumps(dict(statuses=live['statuses'],cumulative=cumulative['statuses'],comparisons=comparisons),ensure_ascii=False))
