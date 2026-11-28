"""Render the terminal calibration coverage and variance review."""
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent

def read(name):
    return json.loads((HERE/name).read_text())

live=read('live-content-review.json')
proof=read('calibration-content-review.json')
variance=read('variance-review.json')
owner=read('raw/batch-started.json')
start=datetime.fromtimestamp(owner['started_epoch_s'],timezone(timedelta(hours=8)))
end=start+timedelta(seconds=live['elapsed_seconds'])
totals=live['totals']
slots=['| 单位 | 方法 | 终态 | 执行帧 | 冻结终点 |','| --- | --- | --- | ---: | --- |']
for record in live['records']:
    trajectory=record.get('trajectory',{})
    frozen=trajectory.get('frozen',{})
    slots.append(f"| {record['unit_id']} | `{record['arm']}` | {record['batch_status']} | "
                 f"{trajectory.get('frames',0)} | {frozen.get('status','缺失')} |")
stats=['| 对照 | 观察完整配对数 | 差值样本 SD | 条件 SD 上界 | 条件精度样本数 |',
       '| --- | ---: | ---: | ---: | ---: |']
for arm,value in variance['comparisons'].items():
    sd=value['reference_sample_sd']
    upper=value['conditional_simultaneous_95_sd_upper']
    sd_text=f'{sd:.6f}' if sd is not None else '无法计算'
    upper_text=f'{upper:.6f}' if upper is not None else '无法计算'
    n=value['complete_pair_conditional_precision_n']
    stats.append(f"| `{arm}` | {value['observed_complete_pairs']} / 7 | {sd_text} | {upper_text} | {n if n is not None else '待定'} |")
complete=live['statuses'].get('COMPLETED',0)
unknown=totals.get('unresolved_requests',0)
freeze=sum(row['state_checks'] for row in proof['frozen_evaluation_checks'].values())
wire=sum(row.get('native_bias_only_verified',0) for row in proof['wire_contract'].values())
lines=[
 '# G6 v7 同版本开发批次执行记录','',
 f'{start.isoformat()} 开始，{end.isoformat()} 结束。按用户继续指令绑定精确的 7 单位 35 槽清单，'
 f'{complete}/35 槽技术完成，{len(proof["same_version_five_arm_units"])}/7 单位五臂技术完成。','',
 '整批因主机低电量休眠停止。系统日志记录 22:40:27 电池 1% 触发 Low Power Sleep，'
 '持续 605 秒，22:50:32 唤醒；两项 caffeinate 断言此前仍存在。'
 '第六槽固定画像仅完成 300 帧，29 槽按原整批停止规则未启动。','',
 '第三槽透明更新在 435 帧遇到云端 ConnectTimeout，保留 18,419 tokens；'
 '第六槽留下本机嵌入 dispatch_started 一项，保留 1,235 tokens。'
 '两项均保持未决，未重发。另有 1,092,940 tokens 属成功本机嵌入缺用量的保守预留。','',
 f'本轮复核 {totals.get("executed_frames",0):,} 物理帧、{totals.get("responses_verified",0):,} 原始响应哈希、'
 f'{freeze:,} 次冻结状态检查及 {wire:,} 个数值偏置模型输出。'
 f'运行结束的未决记录 {unknown} 条，所有停止、缺失和预留均保存。','',
 f'共 {totals.get("attempts",0):,} 次尝试，含 {totals.get("chat_attempts",0):,} 次云端聊天与 '
 f'{totals.get("local_attempts",0):,} 次本机嵌入。已知 {totals.get("known_total_tokens",0):,} tokens，'
 f'预留 {totals.get("reserved_tokens",0):,} tokens，墙钟 {live["elapsed_seconds"]:,.3f} 秒。'
 '原清单上限为 21,000 次、70,000,000 已用与预留 tokens、63,000 秒。','',
 '## 实际槽位覆盖','',*slots,'',
 '## DEV 05 方差与缺失','',
 '差值为 Full 减对照。下表只使用技术完成且终点 observed 的配对计算参考 SD。'
 '声明的七个单位全部保留原始终点区间，完整七单位识别区间及覆盖在 variance-review.json。'
 'SD 上界和精度 N 依赖独立单位和近似正态假设，并按四个比较校正。'
 '缺失、部分识别或非正态分布会限制这些条件计算的解释。','',*stats,'',
 '正式 N 仍待安全界限、缺失模式和资源审核。此前来源核对没有为本任务的碰撞或硬违例概率差提供可直接采用的正 margin。'
 'G6 仍进行中，DEV-04 至 DEV-06 保持 HOLD，正式协议待冻结。当前科学主张为 NOT_EVALUATED。','']
(HERE/'README.md').write_text('\n'.join(lines))
print(json.dumps(dict(statuses=live['statuses'],five_arm_units=len(proof['same_version_five_arm_units']),
                      all_pairs_observed=variance['all_predeclared_pairs_observed'],
                      precision_candidate_n=variance['conditional_preference_precision_candidate_n'])))
