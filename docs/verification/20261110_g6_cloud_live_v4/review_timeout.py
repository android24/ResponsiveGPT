"""Correlate terminal v4 request timing with owned power assertions."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess

HERE = Path(__file__).resolve().parent
RAW = HERE/'raw'
SHANGHAI = timezone(timedelta(hours=8))

def read(path):
    return json.loads(path.read_text())

def local(iso):
    return datetime.fromisoformat(iso).astimezone(SHANGHAI)

batch = read(RAW/'batch-status.json')
marker = read(RAW/'batch-started.json')
failed, = [item for item in batch['runs'] if item['status'] == 'FAILED']
source = RAW/'runs'/failed['slot_id']
ledger = source/'requests.sqlite'
trace, = [json.loads(line) for line in (source/'g6-transport-errors.jsonl').read_text().splitlines()]
attempt_id = trace['attempt_id']
wal = ledger.with_name(ledger.name+'-wal')
assert not wal.exists() or wal.stat().st_size == 0
with closing(sqlite3.connect(ledger.resolve().as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
    db.row_factory = sqlite3.Row
    request = db.execute('SELECT * FROM attempts WHERE attempt_id=?', (attempt_id,)).fetchone()
    events = {r['state']: r for r in db.execute(
        'SELECT state,occurred_at,detail FROM events WHERE attempt_id=? ORDER BY seq', (attempt_id,))}
    previous = db.execute("""SELECT e.occurred_at, a.context, a.latency_ms
        FROM events e JOIN attempts a ON a.attempt_id=e.attempt_id
        WHERE e.state='response_recorded' AND a.context!='retrieval'
            AND e.occurred_at < ? ORDER BY e.seq DESC LIMIT 1""",
        (events['dispatch_started']['occurred_at'],)).fetchone()
dispatch = local(events['dispatch_started']['occurred_at'])
unknown = local(events['unknown']['occurred_at'])
started = datetime.fromtimestamp(marker['started_epoch_s'], SHANGHAI)
finished = started + timedelta(seconds=batch['wall_elapsed_s'])
pid = marker['power_guard']['caffeinate_pid']
pmset = ['/usr/bin/pmset','-g','log']
raw = subprocess.run(pmset, capture_output=True, text=True, timeout=25, check=True)
sleep_wake = []
assertion_rows = []
for line in raw.stdout.splitlines():
    match = re.match(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4})\s+(Sleep|Wake|DarkWake|Assertions)\s+(.*)$',line)
    if not match:
        continue
    stamp = datetime.strptime(match[1],'%Y-%m-%d %H:%M:%S %z').astimezone(SHANGHAI)
    if not started-timedelta(seconds=1) <= stamp <= finished+timedelta(seconds=15):
        continue
    if match[2] in ('Sleep','Wake','DarkWake'):
        sleep_wake.append(line.rstrip())
    elif f'PID {pid}(caffeinate)' in match[3]:
        assertion_rows.append(line.rstrip())
assert any('Created PreventSystemSleep' in line for line in assertion_rows)
assert all(any('ClientDied '+name in line for line in assertion_rows) for name in marker['power_guard']['assertions'])
wall = (unknown-dispatch).total_seconds()
sdk = request['latency_ms']/1000
error = json.loads(events['unknown']['detail'])
assert request['state']=='unknown' and request['response'] is None and request['latency_status']=='observed'
assert error['error_class']=='APITimeoutError' and error['status_code'] is None
assert not sleep_wake and abs(wall-sdk)<1 and trace['exception_classes'][1]=='ReadTimeout'
prepared = json.loads(events['prepared']['detail'])
result = dict(slot=failed['slot_id'], context=request['context'], phase=request['phase'],
    attempt_id=attempt_id, request_scope=prepared['request_scope'],
    dispatch=dispatch.isoformat(), unknown_recorded=unknown.isoformat(), sdk_seconds=sdk,
    wall_seconds=wall, wall_minus_sdk_seconds=wall-sdk,
    exception_classes=trace['exception_classes'], reserved_tokens=request['reservation'],
    previous_cloud_response=dict(context=previous['context'],
        at=local(previous['occurred_at']).isoformat(), sdk_latency_ms=previous['latency_ms']),
    provider_response_present=False, http_status=error['status_code'],
    ledger_sha256=hashlib.sha256(ledger.read_bytes()).hexdigest(),
    power_log_command=pmset, sleep_wake_events=sleep_wake, owned_assertion_events=assertion_rows,
    classification='HTTP_RESPONSE_READ_TIMEOUT_NO_HOST_SUSPEND_EVIDENCE',
    limitation='Provider receipt, processing and upstream cause remain unknown. No resend.')
(HERE/'timeout-content-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k!='owned_assertion_events'}))
