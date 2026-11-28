"""Verify failure boundaries and power events against the terminal ledger."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import re
import sqlite3
import subprocess

HERE = Path(__file__).resolve().parent
report = json.loads((HERE/'live-content-review.json').read_text())
marker = json.loads((HERE/'raw/batch-started.json').read_text())
tz = timezone(timedelta(hours=8))
started = datetime.fromtimestamp(marker['started_epoch_s'], tz)
ended = started + timedelta(seconds=report['elapsed_seconds'])
pid = marker['power_guard']['caffeinate_pid']
log = subprocess.check_output(['/usr/bin/pmset','-g','log'], text=True)
sleep_wake = []
assertions = []
for line in log.splitlines():
    match = re.match(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4})\s+(Sleep|Wake|DarkWake|Assertions)\s+\t', line)
    if not match:
        continue
    stamp = datetime.strptime(match[1], '%Y-%m-%d %H:%M:%S %z')
    if match[2] != 'Assertions' and started <= stamp <= ended:
        sleep_wake.append(line.rstrip())
    if match[2] == 'Assertions' and f'PID {pid}(caffeinate)' in line and started-timedelta(seconds=1) <= stamp <= ended+timedelta(seconds=2):
        assertions.append(line.rstrip())
assert not sleep_wake
assert all(any('ClientDied '+name in row for row in assertions) for name in marker['power_guard']['assertions'])
failed = []
for row in report['records']:
    if row['batch_status'] != 'FAILED':
        continue
    stop, = row['trajectory']['stops']
    assert stop['status'] == 'budget_stop'
    assert stop['reason'] == 'LLM invalid_response_count budget exhausted for g6: 3'
    unresolved, = row['requests']['unresolved']
    db = HERE/'raw/runs'/row['slot_id']/'requests.sqlite'
    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro&immutable=1', uri=True)) as conn:
        events = [row[0] for row in conn.execute('SELECT state FROM events WHERE attempt_id=? ORDER BY seq',
                                               (unresolved['attempt_id'],))]
    assert events == ['prepared']
    failed.append(dict(slot_id=row['slot_id'], frames=row['trajectory']['frames'], stop=stop,
                       invalid_response_count=len(row['requests']['invalid']),
                       blocked_before_dispatch=dict(attempt_id=unresolved['attempt_id'],
                                                    reservation=unresolved['reservation'], states=events)))
assert report['totals']['unresolved_requests'] == len(failed)
reserved = sum(row['blocked_before_dispatch']['reservation'] for row in failed)
data = dict(sleep_wake_events=sleep_wake, assertion_events=assertions, failed_slots=failed,
            new_dispatched_without_response=0, prepared_not_dispatched_count=len(failed))
(HERE/'terminal-diagnostics.json').write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n')
with (HERE/'README.md').open('a') as f:
    f.write('两次中断均达到三次无效响应的原定上限。两槽各留有一笔在派发前被守卫拦截的 `prepared` 记录，'
            f'合计预留 {reserved:,} tokens。批次新增已派发且无响应的请求数为零。'
            '电源日志确认两项防休眠断言持续到批次退出，运行区间无休眠事件。\n')
print(json.dumps(dict(prepared_not_dispatched=len(failed), new_dispatched_without_response=0,
                      failed=[row['slot_id'] for row in failed])))
