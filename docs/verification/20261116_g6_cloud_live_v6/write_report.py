"""Write a terminal execution report from the reconciled results."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent

def read(name):
    return json.loads((HERE/name).read_text())

report = read('live-content-review.json')
paired = read('paired-feasibility-review.json')
started, ended = paired['power']['sample_window']
table = ['| 对照 | 版本 | 终态 | 执行帧 | 冻结评价状态 | 行为损失 |', '| --- | --- | --- | ---: | --- | ---: |']
for record in paired['records']:
    frozen = record['frozen'] or {}
    value = frozen.get('value')
    score = f'{value:.6f}' if value is not None else '待定'
    table.append(f"| `{record['arm']}` | {record['version']} | {record['status']} | "
                 f"{record['frames']} | {frozen.get('status','无记录')} | {score} |")
totals = report['totals']
cumulative = paired['cumulative_v3_v4_v5_v6']
complete = report['statuses'].get('COMPLETED',0)
wire = sum(row.get('native_bias_only_verified',0) for row in paired['wire_contract'].values())
scopes = sum(row.get('matching_redundant_scope',0) for row in paired['wire_contract'].values())
history = paired['wire_contract'].get('full_history_direct',{})
stops = []
for record in report['records']:
    if record['batch_status']=='COMPLETED':
        continue
    events = [entry['status'] for entry in record.get('trajectory',{}).get('stops',[])]
    states = [e['state'] for e in record.get('requests',{}).get('unresolved',[])]
    stops.append(f"- `{record['arm']}` 终态 {record['batch_status']}，停止记录 {events or '无'}，未决状态 {states or '无'}。")
frozen_checks = sum(row['state_checks'] for row in paired['frozen_evaluation_checks'].values())
withheld = sum(row['withheld_feedback'] for row in paired['frozen_evaluation_checks'].values())
lines = [
    '# G6 v6 双槽真实开发执行', '',
    f'{started} 开始，{ended} 结束。计划 SHA-256 为 `{report["plan_sha256"]}`。'
    f'按已批准的两槽范围执行，{complete}/2 槽技术完成。表内同时列出同一开发单位的三个 v5 伴随槽。', '',
    *table, '', *stops,
    f"复核 {totals.get('executed_frames',0):,} 帧、{totals.get('responses_verified',0):,} 条原始响应哈希、"
    f"{frozen_checks} 次冻结状态校验和 {withheld} 条隔离反馈。"
    f"复验 {wire} 条只含数值偏置的快层响应，发现 {scopes} 条合法冗余作用域。"
    f"核验 {history.get('complete_history_prompts',0)} 次完整历史提示，其中 {history.get('frozen_complete_history_prompts',0)} 次处于冻结阶段。"
    f"新槽账本保留 {totals.get('unresolved_requests',0)} 笔未决记录及全部原始状态。", '',
    f"v6 有 {totals.get('attempts',0):,} 次账本尝试，含 {totals.get('chat_attempts',0):,} 次云端聊天。"
    f"已知 {totals.get('known_total_tokens',0):,} tokens，预留 {totals.get('reserved_tokens',0):,} tokens，"
    f"墙钟 {report['elapsed_seconds']:,.3f} 秒。v3 至 v6 合计 {cumulative['attempts']:,} 次、"
    f"{cumulative['known_plus_reserved_tokens']:,} 已知与预留 tokens、{cumulative['wall_seconds']:,} 秒保守墙钟。", '',
    f"原四个中断槽与其原始账本保留。第二开发单位 {'形成一组跨版本五臂工程可行性记录' if complete==2 else '仍缺完整五臂工程可行性记录'}。"
    f"DEV-07 {'通过开发可行性验收' if complete==2 else '仍待验收'}，DEV-04 至 DEV-06 继续待定。"
    "单个开发单位与跨版本输出协议限制了统计推断。G6 保持进行中，正式样本量、界限和协议冻结待定。", '',
]
(HERE/'README.md').write_text('\n'.join(lines))
print(json.dumps(dict(statuses=report['statuses'],feasibility_complete=complete==2,
                      bias_only_verified=wire, elapsed_seconds=report['elapsed_seconds']),ensure_ascii=False))
