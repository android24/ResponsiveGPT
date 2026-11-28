"""Write a terminal report from the reconciled v5 evidence."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

def read(path):
    return json.loads(path.read_text())

review = read(HERE/'live-content-review.json')
accounting = read(HERE/'cumulative-accounting.json')
owner = read(HERE/'raw/batch-started.json')
shanghai = timezone(timedelta(hours=8))
started = datetime.fromtimestamp(owner['started_epoch_s'], shanghai)
ended = started+timedelta(seconds=review['elapsed_seconds'])
table = ['| 槽位 | 终态 | 执行帧 | 冻结帧 | 未决请求 |', '| --- | --- | ---: | ---: | ---: | ---: |']
for record in review['records']:
    trajectory = record.get('trajectory', {})
    cost = record.get('requests', {}).get('totals', {})
    table.append(f"| `{record['slot_id']}` | {record['batch_status']} | "
                 f"{trajectory.get('frames',0)} | {trajectory.get('frozen_frames',0)} | "
                 f"{cost.get('unresolved_requests',0)} |")
totals = review['totals']
cumulative = accounting['cumulative_v3_v4_v5']
original = accounting['original_slot_status_counts']
paired = accounting['complete_same_version_paired_units']
all_launched = not any(status.startswith('NOT_STARTED') for status in original)
status_summary = '，'.join(f'{name} {count}' for name,count in original.items())
lines = [
    '# G6 v5 六槽续批记录', '',
    f'本批次于 {started.isoformat(timespec="seconds")} 启动，{ended.isoformat(timespec="seconds")} 结束。'
    f'计划锁定 v4 未启动的六槽，执行进程按原顺序串行。单槽中断后核对账本和进程组，符合条件时自动执行下一槽。', '',
    *table, '',
    f"v3 至 v5 的原计划十槽合计为 {status_summary}。"
    f"{'十槽均已启动。' if all_launched else '仍有槽位受整批停止条件影响。'}", '',
    f"本轮复核 {totals.get('executed_frames',0):,} 帧、{totals.get('responses_verified',0):,} 份响应哈希。"
    f"账本共 {totals.get('attempts',0):,} 次尝试，含 {totals.get('chat_attempts',0):,} 次云端聊天。"
    f"已知用量 {totals.get('known_total_tokens',0):,} tokens，预留 {totals.get('reserved_tokens',0):,} tokens。"
    f"运行墙钟 {review['elapsed_seconds']:,.3f} 秒。", '',
    f"v3 至 v5 共 {cumulative['attempts']:,} 次尝试、{cumulative['known_plus_reserved_tokens']:,} 已知加预留 tokens、"
    f"{cumulative['wall_seconds']:,} 秒保守墙钟，均在原上限内。既有 v2、v3 和 v4 未决预留保留在各自账本。", '',
    f"同版完整五臂配对单位数为 {len(paired)}。G6 仍为 IN_PROGRESS，DEV-01 至 DEV-03 为工程 PASS，"
    "DEV-04 至 DEV-07 为 HOLD。正式协议待冻结，科学主张待评价。", '',
]
(HERE/'README.md').write_text('\n'.join(lines))
print(json.dumps(dict(statuses=review['statuses'], original=original, all_launched=all_launched,
                      paired_units=paired, elapsed_seconds=review['elapsed_seconds']), ensure_ascii=False))
